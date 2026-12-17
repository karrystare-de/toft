"""Temp scopes: one folder per call that needs scratch space, made and thrown away by
storage's hidden, child-only operations, each owned by the module it was made for in the
session that made it."""

from __future__ import annotations

import os
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core.config import ModuleConfig
from toft.core.locks import try_lock, unlock
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.storage import MODULE as STORAGE
from toft.storage import temp

from .conftest import CallParams, err, ok

TEMP_OPS = ("storage.temp_create", "storage.temp_discard", "storage.temp_sweep")


def maker(name: str) -> ModuleSpec:
    """A module whose `<name>.call` child-dispatches a storage operation and passes its whole
    result on (warnings, errors and value too), so `caller` is real. S0, as the executor's
    calls are, so it runs in an archived tenant too."""

    class Call(Handler):
        module = name
        params_cls = CallParams
        safety_tier = "S0"

        def on_handle(self, request: Request) -> Outcome:
            p = request.params
            res = self.context.dispatch(p.op, check=False, **p.args)
            return Outcome(res.status, res.report, res.warnings, res.errors, value=res.value)

    Call.name = f"{name}.call"
    return ModuleSpec(name, ModuleConfig, (Call,))


RUNTIMES, PROBE = maker("runtimes"), maker("probe")


def dispatcher(home: Path, store: Any = None, *, archived: bool = False) -> Dispatcher:
    d = Dispatcher(TenantContext.at(home, "acme", archived=archived), {}, store or NullRunStore())
    for spec in (STORAGE, RUNTIMES, PROBE):
        d.register(spec)
    return d


@pytest.fixture
def d(home) -> Iterator[Dispatcher]:
    """A Dispatcher on acme, as one session's, with storage and two stand-in modules."""
    with dispatcher(home) as d:
        yield d


def by(d: Dispatcher, who: str, op: str, **args: Any) -> ExecutionResult:
    return d.dispatch(f"{who}.call", op=op, args=args)


def make(d: Dispatcher, who: str = "runtimes") -> dict[str, Any]:
    return ok(by(d, who, "storage.temp_create", purpose="echo.say run R1", session=d.session_id))


def scopes_folder(home: Path) -> Path:
    return home / "tenants" / "acme" / "temp" / "scopes"


def lock_of(home: Path, session: str) -> Path:
    return home / "tenants" / "acme" / "temp" / "sessions" / f"{session}.lock"


def temp_rows(d: Dispatcher) -> list[str]:
    return [r["name"] for r in ok(d.dispatch("storage.list", kind="temp"))["scopes"]]


def catalog_rows(home: Path) -> list[dict[str, Any]]:
    """The temp rows, read with sqlite3 itself."""
    path = home / "tenants" / "acme" / "catalogs" / "storage.sqlite"
    with closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute("SELECT * FROM scopes WHERE kind = 'temp'")]


# -- create and discard -----------------------------------------------------------------------


def test_temp_create_makes_a_private_folder_in_temp_and_a_row(d, home):
    made = by(d, "runtimes", "storage.temp_create", purpose="echo.say run R1", session=d.session_id)
    report = ok(made)
    folder = scopes_folder(home) / report["scope"]
    assert report["path"] == str(folder) and folder.is_dir()
    if sys.platform != "win32":
        assert folder.stat().st_mode & 0o777 == 0o700
    assert not (home / "tenants" / "acme" / "files" / report["scope"]).exists()  # never in files/
    # its value is a path to write in it, for the module it was made for
    path = made.value
    assert isinstance(path, ScopedPath) and path.writable and path.scope == report["scope"]
    (path / "value.arrow").write_bytes(b"ARROW1")
    assert (folder / "value.arrow").read_bytes() == b"ARROW1"
    (row,) = catalog_rows(home)
    assert (row["name"], row["kind"], row["made_for"], row["session_id"]) == (
        report["scope"],
        "temp",
        "runtimes",
        d.session_id,
    )
    assert row["purpose"] == "echo.say run R1" and row["discard_failed"] is None


def test_the_row_is_written_before_the_folder(d, home, monkeypatch):
    seen: list[list[str]] = []
    real = ScopedPath.mkdir

    def watching(self, **kwargs):
        seen.append([r["name"] for r in catalog_rows(home)])
        return real(self, **kwargs)

    monkeypatch.setattr(ScopedPath, "mkdir", watching)
    report = make(d)
    assert seen == [[report["scope"]]]


def test_a_folder_that_cannot_be_made_leaves_no_row(d, home, monkeypatch):
    def refused(self, **kwargs):
        raise PermissionError(13, "Permission denied", str(self.os_path_to_write()))

    monkeypatch.setattr(ScopedPath, "mkdir", refused)
    e = err(
        by(d, "runtimes", "storage.temp_create", purpose="p", session=d.session_id),
        "TEMP_NOT_CREATED",
    )
    assert "PermissionError" in e.message and "Permission denied" not in e.message
    assert catalog_rows(home) == [] and os.listdir(scopes_folder(home)) == []


def test_temp_discard_deletes_the_folder_then_the_row(d, home):
    report = make(d)
    folder = scopes_folder(home) / report["scope"]
    (folder / "sub" / "deeper").mkdir(parents=True)
    (folder / "sub" / "deeper" / "value.arrow").write_bytes(b"ARROW1")
    (folder / "envelope.json").write_text("{}", encoding="utf-8")
    gone = by(d, "runtimes", "storage.temp_discard", scope=report["scope"])
    assert ok(gone) == {"scope": report["scope"], "discarded": True} and not gone.warnings
    assert not folder.exists() and catalog_rows(home) == [] and temp_rows(d) == []
    again = ok(by(d, "runtimes", "storage.temp_discard", scope=report["scope"]))
    assert again["discarded"] is False and "gone already" in again["note"]  # no error


def test_a_read_only_file_in_it_goes_too(d, home):
    """A file written read-only (git does it, uv may) is made writable and deleted."""
    report = make(d)
    folder = scopes_folder(home) / report["scope"]
    kept = folder / "readonly.txt"
    kept.write_text("x", encoding="utf-8")
    kept.chmod(0o400)
    ok(by(d, "runtimes", "storage.temp_discard", scope=report["scope"]))
    assert not folder.exists()


def test_only_the_module_it_was_made_for_discards_it(d, home, files):
    report = make(d)
    e = err(by(d, "probe", "storage.temp_discard", scope=report["scope"]), "SCOPE_OWNED")
    assert "runtimes" in e.message
    assert (scopes_folder(home) / report["scope"]).is_dir()
    ok(d.dispatch("storage.create", scope="raw"))  # temp_discard deletes temp scopes only
    e = err(by(d, "runtimes", "storage.temp_discard", scope="raw"), "NOT_A_TEMP_SCOPE")
    assert "toft storage trash raw" in e.hint and (files / "raw").is_dir()


def test_a_session_id_is_a_name_never_a_path(d, home):
    for bad in ("../x", "a/b", "", "C:\\x"):
        result = by(d, "runtimes", "storage.temp_create", purpose="p", session=bad)
        assert err(result, "INVALID_PARAMS").message.startswith("`session`")
    assert not scopes_folder(home).exists()


# -- who may run them -------------------------------------------------------------------------


class Store(NullRunStore):
    """A run store that keeps which operations it saw start."""

    def __init__(self) -> None:
        self.started_ops: list[str] = []

    def started(self, run):
        self.started_ops.append(run.operation)


def test_temp_operations_are_hidden_child_only_s0_and_not_recorded(home):
    store = Store()
    with dispatcher(home, store) as d:
        args = {
            "storage.temp_create": {"purpose": "x", "session": d.session_id},
            "storage.temp_discard": {"scope": "x"},
            "storage.temp_sweep": {"session": d.session_id},
        }
        for op in TEMP_OPS:
            e = err(d.dispatch(op, **args[op]), "CHILD_ONLY")
            assert op in e.message
        assert store.started_ops == [] and not scopes_folder(home).exists()
        infos = {o.name: o for o in d.operations()}
        for op in TEMP_OPS:
            assert (infos[op].hidden, infos[op].child_only, infos[op].safety_tier) == (
                True,
                True,
                "S0",
            )
        # as a child they run, and run history keeps only the call that needed them
        report = make(d)
        ok(by(d, "runtimes", "storage.temp_discard", scope=report["scope"]))
        assert store.started_ops == ["runtimes.call", "runtimes.call"]


def test_temp_operations_run_in_an_archived_tenant(home):
    with dispatcher(home, archived=True) as d:
        report = make(d)
        ok(by(d, "runtimes", "storage.temp_discard", scope=report["scope"]))
        swept = d.session_call("storage.temp_sweep", session=d.session_id, closing=True)
        assert swept.status is Status.SUCCESS


def test_another_sessions_id_or_scope_is_session_mismatch(home):
    with dispatcher(home) as a, dispatcher(home) as b:
        mine = make(a)
        refused = [
            by(b, "runtimes", "storage.temp_create", purpose="x", session=a.session_id),
            by(b, "runtimes", "storage.temp_discard", scope=mine["scope"]),
            b.session_call("storage.temp_sweep", session=a.session_id, closing=True),
        ]
        for result in refused:
            e = err(result, "SESSION_MISMATCH")
            assert "session_id" in e.hint
        assert (scopes_folder(home) / mine["scope"]).is_dir() and temp_rows(a) == [mine["scope"]]
        assert not lock_of(home, b.session_id).exists()  # b took no lock: it made nothing


def test_a_module_never_sweeps(d, home):
    mine = make(d)
    e = err(by(d, "runtimes", "storage.temp_sweep", session=d.session_id), "SESSION_ONLY")
    assert "toft doctor" in e.hint
    assert (scopes_folder(home) / mine["scope"]).is_dir()


def test_personal_read_from_a_tenant_session_gets_no_temp_scope(home):
    reader = TenantContext.at(home, "personal", read_only=True)
    with Dispatcher(reader, {}, NullRunStore()) as d:
        for spec in (STORAGE, RUNTIMES):
            d.register(spec)
        made = by(d, "runtimes", "storage.temp_create", purpose="p", session=d.session_id)
        err(made, "PERSONAL_READ_ONLY")
        err(d.session_call("storage.temp_sweep", session=d.session_id), "PERSONAL_READ_ONLY")
    assert not (home / "tenants" / "personal" / "temp" / "scopes").exists()
    assert not (home / "tenants" / "personal" / "temp" / "sessions").exists()


# -- what the owner may do with one -----------------------------------------------------------


def test_the_owner_can_list_and_show_a_temp_scope_and_nothing_more(d, home, files):
    report = make(d)
    scope = report["scope"]
    folder = scopes_folder(home) / scope
    (folder / "a.txt").write_text("x", encoding="utf-8")
    shown = ok(d.dispatch("storage.show", scope=scope, size=True))
    assert (shown["kind"], shown["made_for"], shown["session_id"]) == (
        "temp",
        "runtimes",
        d.session_id,
    )
    assert shown["path"] == str(folder) and shown["bytes"] == 1
    assert shown["discard_failed"] is None and shown["discard_problem"] is None
    assert temp_rows(d) == [scope]
    ok(d.dispatch("storage.create", scope="work"))
    listed = [r["name"] for r in ok(d.dispatch("storage.list"))["scopes"]]
    assert listed == ["work"]  # only asked for, so names and hints stay the owner's own
    assert "made_for" not in ok(d.dispatch("storage.show", scope="work"))
    refused = [
        d.dispatch("storage.mark", scope=scope, status="done"),
        d.dispatch("storage.rename", scope=scope, new="mine"),
        d.dispatch("storage.move", scope=scope, under="work"),
        d.dispatch("storage.trash", scope=scope),
        d.dispatch("storage.trash", scope=scope, path="a.txt"),
        d.dispatch("storage.path", scope=scope, relative="a.txt"),
        d.dispatch("storage.path", scope=scope, relative="a.txt", write=True),
    ]
    for result in refused:
        e = err(result, "TEMP_MANAGED")
        assert "toft storage list --kind temp" in e.hint
    e = err(by(d, "probe", "storage.path", scope=scope, relative="a.txt"), "SCOPE_OWNED")
    assert "runtimes" in e.message
    assert sorted(p.name for p in folder.iterdir()) == ["a.txt"] and temp_rows(d) == [scope]
    assert not (files / scope).exists()
    # its own module, in its session, gets a path in it
    path = by(d, "runtimes", "storage.path", scope=scope, relative="a.txt", write=True).value
    assert path.read_text() == "x" and path.writable


def test_a_near_miss_never_suggests_a_temp_scope(d):
    ok(d.dispatch("storage.create", scope="work"))
    report = make(d)
    typo = report["scope"][:-1] + ("0" if report["scope"][-1] != "0" else "1")
    e = err(d.dispatch("storage.show", scope=typo), "SCOPE_NOT_FOUND")
    assert report["scope"] not in e.hint
    e = err(d.dispatch("storage.show", scope="wrk"), "SCOPE_NOT_FOUND")
    assert "Did you mean `work`?" in e.hint


# -- the session's lock -----------------------------------------------------------------------


def test_the_first_temp_operation_takes_the_sessions_lock_until_shutdown(home):
    d = dispatcher(home)
    lock = lock_of(home, d.session_id)
    assert not lock.exists()
    make(d)
    assert lock.is_file() and try_lock(lock) is None  # held while the session is open
    d.close()
    assert not lock.exists()  # released and removed when storage shut down
    fh = try_lock(lock)
    assert fh is not None
    unlock(fh)
    lock.unlink()


def test_os_safety_of_names_on_disk(d, home):
    """A temp scope is named by a lower-case id: a valid scope name, never a path."""
    report = make(d)
    assert temp.NAME.fullmatch(report["scope"]) and report["scope"] == report["scope"].lower()
    assert os.sep not in report["scope"]
