"""Temp scopes: one folder per call that needs scratch space, made and thrown away by
storage's hidden, child-only operations, each owned by the module it was made for in the
session that made it."""

from __future__ import annotations

import errno
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import ExecutionResult, Status
from toft.core.config import ModuleConfig
from toft.core.ids import new_id
from toft.core.locks import try_lock, unlock
from toft.core.paths import LONG_PATHS_HINT
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.storage import MODULE as STORAGE
from toft.storage import projects, temp_folders, temp_locks, temp_problems, temp_sweep, tree
from toft.storage.catalog import ScopeRow, StorageCatalog, now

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
    for spec in (STORAGE, ARTIFACTS, RUNTIMES, PROBE):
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
        if temp_folders.NAME.fullmatch(self.name):  # the temp scope's own folder
            seen.append([r["name"] for r in catalog_rows(home)])
        return real(self, **kwargs)

    monkeypatch.setattr(ScopedPath, "mkdir", watching)
    report = make(d)
    assert seen == [[report["scope"]]]


def test_a_folder_that_cannot_be_made_leaves_no_row(d, home, monkeypatch):
    real = ScopedPath.mkdir

    def refused(self, **kwargs):
        if not temp_folders.NAME.fullmatch(self.name):  # temp/ and temp/sessions/ are made
            return real(self, **kwargs)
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


def read_only_outside(tmp_path: Path) -> Path:
    """A read-only file outside TOFT_HOME that a temp scope gets a hard link to (a cache can
    link files instead of copying them)."""
    other = tmp_path / "outside-ro" / "kept.txt"
    other.parent.mkdir()
    other.write_text("kept", encoding="utf-8")
    other.chmod(stat.S_IREAD)
    return other


def still_read_only(other: Path) -> bool:
    return (
        other.read_text(encoding="utf-8") == "kept" and not os.stat(other).st_mode & stat.S_IWRITE
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' read-only attribute")
def test_a_read_only_hard_link_goes_and_the_file_elsewhere_stays_read_only(d, home, tmp_path):
    """Windows keeps one read-only mark for every name of a hard-linked file: making the
    link writable to delete it would make the file elsewhere writable too. So it is deleted
    as it is (FileDispositionInfoEx, ignoring the mark), never made writable."""
    other = read_only_outside(tmp_path)
    made = make(d)
    os.link(other, Path(made["path"]) / "linked.txt")
    ok(by(d, "runtimes", "storage.temp_discard", scope=made["scope"]))
    assert not os.path.lexists(made["path"]) and still_read_only(other)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' read-only attribute")
def test_a_read_only_hard_link_this_windows_cannot_delete_as_it_is_stays(
    d, home, tmp_path, monkeypatch
):
    """Before Windows 10 1809, or on a file system without POSIX deletion, a read-only file
    can't be deleted without making it writable: one with another name stays
    (TEMP_READ_ONLY_LINK), with a fix that says what deleting it by hand does."""
    from toft.core import scoped_paths

    def unsupported(path: Path) -> None:
        raise OSError(22, "The parameter is incorrect", str(path), 87)

    monkeypatch.setattr(scoped_paths, "_delete_as_it_is", unsupported)
    own = make(d)
    (Path(own["path"]) / "own.txt").write_text("x", encoding="utf-8")
    Path(own["path"], "own.txt").chmod(stat.S_IREAD)
    ok(by(d, "runtimes", "storage.temp_discard", scope=own["scope"]))  # its only name: goes
    assert not os.path.lexists(own["path"])
    other = read_only_outside(tmp_path)
    made = make(d)
    os.link(other, Path(made["path"]) / "linked.txt")
    gone = by(d, "runtimes", "storage.temp_discard", scope=made["scope"])
    assert gone.report["problem"] == "TEMP_READ_ONLY_LINK" and still_read_only(other)
    assert os.listdir(made["path"]) == ["linked.txt"]
    (warning,) = gone.warnings
    assert "hard link" in warning.message and str(other) not in warning.hint
    assert "1809" in warning.hint and "del" in warning.hint


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="a POSIX folder's write bit; not root"
)
def test_a_read_only_hard_link_toft_may_not_delete_is_never_made_writable(d, tmp_path):
    """A file's mode on POSIX never stops its deletion: toft changes no mode to delete it, so
    a hard link to a read-only file elsewhere leaves that file as it was."""
    other = read_only_outside(tmp_path)
    made = make(d)
    sub = Path(made["path"]) / "sub"
    sub.mkdir()
    os.link(other, sub / "linked.txt")
    sub.chmod(0o500)  # its files can't be deleted
    try:
        gone = by(d, "runtimes", "storage.temp_discard", scope=made["scope"])
        assert gone.report["problem"] == "TEMP_ACCESS_DENIED" and still_read_only(other)
    finally:
        sub.chmod(0o700)
    assert ok(sweep(d, closing=True))["discarded"] == [made["scope"]] and still_read_only(other)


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
    given = by(d, "runtimes", "storage.path", scope=scope, relative="a.txt", write=True)
    assert given.value.read_text() == "x" and given.value.writable
    assert given.report["path"] == str(folder / "a.txt") and given.report["kind"] == "temp"
    assert (given.report["scope_level"], given.report["level"]) == ("internal", "internal")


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


def test_the_session_s_lock_makes_the_scopes_folder_so_a_scratch_leaves_nothing(home):
    """temp/scopes/ is made with temp/sessions/, as the session takes its lock: a call's
    temp scope made and discarded later (a dry run's) leaves the tenant's folder as it was."""
    d = dispatcher(home)
    d.session_call("storage.temp_hold", session=d.session_id).raise_for_error()
    assert scopes_folder(home).is_dir() and os.listdir(scopes_folder(home)) == []
    tenant = home / "tenants" / "acme"
    first = make(d)  # storage's catalog is made with the first row it keeps
    ok(by(d, "runtimes", "storage.temp_discard", scope=first["scope"]))
    before = sorted(p.relative_to(tenant).as_posix() for p in tenant.rglob("*"))
    made = make(d)
    ok(by(d, "runtimes", "storage.temp_discard", scope=made["scope"]))
    assert sorted(p.relative_to(tenant).as_posix() for p in tenant.rglob("*")) == before
    d.close()


def test_a_link_at_the_scopes_folder_is_left_to_the_doctor_as_the_lock_is_taken(
    home, link, link_kind, tmp_path
):
    """The lock is taken all the same, and nothing is made through the link."""
    outside = tmp_path / "outside"
    outside.mkdir()
    scopes_folder(home).parent.mkdir(parents=True, exist_ok=True)
    link(scopes_folder(home), outside, link_kind)
    d = dispatcher(home)
    held = d.session_call("storage.temp_hold", session=d.session_id)
    assert held.ok, held.errors
    assert os.listdir(outside) == [] and lock_of(home, d.session_id).is_file()
    d.close()


def test_os_safety_of_names_on_disk(d, home):
    """A temp scope is named by a lower-case id: a valid scope name, never a path."""
    report = make(d)
    name = report["scope"]
    assert temp_folders.NAME.fullmatch(name) and name == name.lower()
    assert os.sep not in report["scope"]


# -- a discard the OS refuses -----------------------------------------------------------------


def sweep(d: Dispatcher, closing: bool = False) -> ExecutionResult:
    return d.session_call("storage.temp_sweep", session=d.session_id, closing=closing)


def refusing(winerror: int | None, error: type[OSError] = PermissionError, code: int = 13):
    """A ScopedPath.unlink the OS refuses: Windows' sharing violation (32) is a file still
    open, its access denied is 5; `winerror` None is a POSIX refusal."""

    def unlink(self, *args, **kwargs):
        exc = error(code, "the OS's own words, which may name any path")
        if winerror is not None:
            exc.winerror = winerror
        raise exc

    return unlink


def test_a_busy_file_keeps_the_scope_and_its_row_for_the_next_sweep(home, monkeypatch):
    d = dispatcher(home)
    made = make(d)
    folder = Path(made["path"])
    (folder / "value.arrow").write_bytes(b"ARROW1")
    with monkeypatch.context() as m:  # until the block ends, the file is still open
        m.setattr(ScopedPath, "unlink", refusing(32))
        gone = by(d, "runtimes", "storage.temp_discard", scope=made["scope"])
        assert gone.status is Status.SUCCESS and not gone.errors  # no exception, no error
        assert gone.report == {"scope": made["scope"], "discarded": False, "problem": "TEMP_BUSY"}
        (w,) = gone.warnings
        assert w.code == "TEMP_NOT_REMOVED" and "TEMP_BUSY" in w.message
        assert str(folder) in w.hint and temp_problems.BUSY_FIX in w.hint
        assert "the OS's own words" not in w.message + w.hint
        shown = ok(d.dispatch("storage.show", scope=made["scope"]))
        assert shown["discard_failed"] and shown["discard_problem"] == "TEMP_BUSY"
        assert folder.is_dir()  # both kept, the row marked
        # the session's closing sweep tries again: still busy, still kept, still no error
        closing = sweep(d, closing=True)
        assert closing.status is Status.SUCCESS and closing.report["left"] == [made["scope"]]
        assert [w.code for w in closing.warnings] == ["TEMP_NOT_REMOVED"]
        d.close()  # the session ends; its lock is released
    with dispatcher(home) as later:  # the file is free now: the next sweep removes it
        swept = ok(sweep(later))
        assert swept["discarded"] == [made["scope"]] and swept["sessions_gone"] == 1
        assert not folder.exists() and temp_rows(later) == []


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses an open file")
def test_a_file_really_held_open_is_temp_busy(d, home):
    made = make(d)
    held = Path(made["path"]) / "value.arrow"
    with open(held, "wb") as fh:
        fh.write(b"ARROW1")
        gone = by(d, "runtimes", "storage.temp_discard", scope=made["scope"])
        assert gone.report["problem"] == "TEMP_BUSY" and held.is_file()
    assert ok(sweep(d, closing=True))["discarded"] == [made["scope"]]
    assert not Path(made["path"]).exists()


@pytest.mark.parametrize(
    ("winerror", "error", "code", "problem", "fix"),
    [
        (5, PermissionError, 13, "TEMP_ACCESS_DENIED", "permissions"),
        (None, PermissionError, 13, "TEMP_ACCESS_DENIED", "permissions"),
        (None, OSError, 5, "TEMP_DISCARD_FAILED", "delete it by hand"),
    ],
)
def test_each_refusal_has_its_problem_and_fix(
    d, home, monkeypatch, winerror, error, code, problem, fix
):
    made = make(d)
    (Path(made["path"]) / "value.arrow").write_bytes(b"ARROW1")
    with monkeypatch.context() as m:
        m.setattr(ScopedPath, "unlink", refusing(winerror, error, code))
        gone = by(d, "runtimes", "storage.temp_discard", scope=made["scope"])
    assert gone.report["problem"] == problem
    (w,) = gone.warnings
    assert problem in w.message and fix in w.hint and "close the session" not in w.hint.lower()
    (row,) = catalog_rows(home)
    assert (row["discard_problem"], bool(row["discard_failed"])) == (problem, True)


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="a POSIX folder's write bit; not root"
)
def test_a_folder_toft_may_not_change_is_temp_access_denied(d):
    made = make(d)
    sub = Path(made["path"]) / "sub"
    sub.mkdir()
    (sub / "value.arrow").write_bytes(b"ARROW1")
    sub.chmod(0o500)  # its files can't be deleted
    try:
        gone = by(d, "runtimes", "storage.temp_discard", scope=made["scope"])
        assert gone.report["problem"] == "TEMP_ACCESS_DENIED"
        assert (sub / "value.arrow").is_file()
    finally:
        sub.chmod(0o700)
    assert ok(sweep(d, closing=True))["discarded"] == [made["scope"]]


def insert_temp_row(home: Path, name: str, session: str | None) -> str:
    """A temp row as a crash, an old version or a hand edit could leave it."""
    moment, ident = "2026-12-07T00:00:00+00:00", new_id()
    path = home / "tenants" / "acme" / "catalogs" / "storage.sqlite"
    with closing(sqlite3.connect(path)) as con, con:
        con.execute(
            "INSERT INTO scopes (id, name, kind, status, owner, made_for, session_id, "
            "created_at, updated_at) VALUES (?, ?, 'temp', 'open', 'storage', 'runtimes', ?, "
            "?, ?)",
            (ident, name, session, moment, moment),
        )
    return ident


def test_a_row_naming_no_temp_folder_deletes_nothing_and_is_marked(d, home):
    make(d)  # the catalog and the temp folder are there
    ident = insert_temp_row(home, "../outside", None)
    outside = home / "tenants" / "acme" / "temp" / "outside"  # where the name points
    outside.mkdir()
    (outside / "keep.txt").write_text("x", encoding="utf-8")
    swept = sweep(d)
    assert swept.status is Status.SUCCESS and swept.report["left"] == ["../outside"]
    (w,) = swept.warnings
    assert w.code == "TEMP_NOT_REMOVED" and "TEMP_BAD_NAME" in w.message
    assert "'../outside'" in w.message and ident in w.hint and "storage.sqlite" in w.hint
    assert (outside / "keep.txt").is_file()
    (row,) = [r for r in catalog_rows(home) if r["name"] == "../outside"]
    assert row["discard_problem"] == "TEMP_BAD_NAME"


def test_sweep_takes_rows_no_session_can_hold(d, home):
    """A row whose session no session can have (none, or not a session id): nobody comes
    back for it, so the sweep removes it, folder and row."""
    make(d)
    names = []
    for session in (None, "", "not a session", "../x"):
        name = new_id().lower()
        insert_temp_row(home, name, session)
        (scopes_folder(home) / name).mkdir()
        names.append(name)
    swept = ok(sweep(d))
    assert sorted(swept["discarded"]) == sorted(names) and swept["left"] == []
    assert swept["sessions_gone"] == 0  # no session was found gone
    assert not any((scopes_folder(home) / n).exists() for n in names)
    assert len(catalog_rows(home)) == 1  # the session's own, open


# -- the sweep and other processes ------------------------------------------------------------

HOLDER = """
import os, sys
from pathlib import Path
from toft.core.locks import try_lock, unlock
fh = try_lock(Path(sys.argv[1]))
ready = Path(sys.argv[2])
staged = ready.with_name(ready.name + ".part")  # whole once it is there: never read half
staged.write_text("locked" if fh else "busy", encoding="utf-8")
os.replace(staged, ready)
sys.stdin.read()
if fh:
    unlock(fh)
"""


@contextmanager
def held_by_another_process(lock: Path, ready: Path) -> Iterator[None]:
    """Another process holds `lock`, as a session open there does, until the block ends."""
    lock.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(lock), str(ready)], stdin=subprocess.PIPE
    )
    try:
        deadline = time.monotonic() + 60
        while True:
            try:
                said = ready.read_text(encoding="utf-8")
                break
            except (FileNotFoundError, PermissionError):  # not yet, or a scanner holds it
                assert proc.poll() is None, "the lock holder died"
                assert time.monotonic() < deadline, "the lock holder did not start"
                time.sleep(0.05)
        assert said == "locked"
        yield
    finally:
        assert proc.stdin is not None
        proc.stdin.close()
        proc.wait(timeout=60)
    assert proc.returncode == 0


def test_sweep_discards_a_gone_sessions_scopes_and_keeps_an_open_ones(home, tmp_path):
    gone_d, open_d, me = dispatcher(home), dispatcher(home), dispatcher(home)
    gone, kept, mine = make(gone_d), make(open_d), make(me)
    gone_d.close()
    open_d.close()  # its lock is free here; another process takes it below
    with held_by_another_process(lock_of(home, open_d.session_id), tmp_path / "ready"):
        swept = ok(sweep(me))
        assert swept["discarded"] == [gone["scope"]] and swept["sessions_gone"] == 1
        assert not Path(gone["path"]).exists() and not lock_of(home, gone_d.session_id).exists()
        assert Path(kept["path"]).is_dir()  # its session is open in the other process
        assert Path(mine["path"]).is_dir()  # the sweeping session's own stay while it is open
        assert sorted(temp_rows(me)) == sorted([kept["scope"], mine["scope"]])
    # the other process ended: that session is gone too
    swept = ok(sweep(me, closing=True))
    assert sorted(swept["discarded"]) == sorted([kept["scope"], mine["scope"]])
    assert not Path(kept["path"]).exists() and not Path(mine["path"]).exists()
    assert temp_rows(me) == [] and not lock_of(home, open_d.session_id).exists()
    me.close()


def test_a_session_id_another_process_holds_is_session_in_use(d, home, tmp_path, monkeypatch):
    monkeypatch.setattr(temp_locks, "LOCK_WAIT", 0.3)  # how long it retries before giving up
    with held_by_another_process(lock_of(home, d.session_id), tmp_path / "ready"):
        e = err(sweep(d), "SESSION_IN_USE")
    assert d.session_id in e.message and "session_id" in e.hint


def test_sweep_removes_the_free_locks_of_ended_sessions(d, home, tmp_path):
    sessions = lock_of(home, "x").parent
    sessions.mkdir(parents=True)
    ended = sessions / "01ENDED.lock"  # a session that ended with nothing left
    ended.write_text("", encoding="utf-8")
    odd = sessions / "not-a-session.lock"  # no session has this name: left alone
    odd.write_text("", encoding="utf-8")
    held = sessions / "01HELDELSEWHERE.lock"  # open in another process
    with held_by_another_process(held, tmp_path / "ready"):
        ok(sweep(d))
        assert not ended.exists() and held.is_file() and odd.is_file()
        assert lock_of(home, d.session_id).is_file()  # its own, held while it is open


SWEEPER = """
import sys, time
from pathlib import Path
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE
go = Path(sys.argv[1])
while not go.exists():
    time.sleep(0.01)
with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
    d.register(MODULE)
    res = d.session_call("storage.temp_sweep", session=d.session_id, closing=True)
    print(res.status.value, len(res.warnings), len(res.errors))
    for issue in (*res.warnings, *res.errors):  # what a failure shows
        print(issue.code, issue.message, issue.hint, file=sys.stderr)
"""


def test_two_sessions_sweeping_at_once_remove_everything_once(home, tmp_path):
    made = []
    for _ in range(3):  # sessions that ended, each with temp scopes full of files
        with dispatcher(home) as gone:
            for _ in range(2):
                scope = make(gone)
                folder = Path(scope["path"])
                for i in range(20):
                    (folder / f"part-{i}").mkdir()
                    (folder / f"part-{i}" / "value.arrow").write_bytes(b"ARROW1")
                made.append(scope["scope"])
        # it ended without a sweep: a crash, as far as the sweep can tell
    for _ in range(3):
        (scopes_folder(home) / new_id().lower() / "sub").mkdir(parents=True)  # no rows
    go = tmp_path / "go"
    env = {**os.environ, "TOFT_HOME": str(home)}
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", SWEEPER, str(go)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(2)
    ]
    go.write_text("", encoding="utf-8")
    outs = [p.communicate(timeout=120) for p in procs]
    for proc, (out, errs) in zip(procs, outs, strict=True):
        assert proc.returncode == 0, errs
        assert out.split() == ["success", "0", "0"], (out, errs)
    assert os.listdir(scopes_folder(home)) == [] and catalog_rows(home) == []
    assert os.listdir(lock_of(home, "x").parent) == []


def test_a_sweep_leaves_alone_what_another_one_is_removing(home, monkeypatch):
    """One sweep is stopped as it deletes a folder in a leftover, while it holds the folder
    around it (on Windows nobody else can delete that one then), and another sweep runs
    whole. The other says nothing of the leftover: the first removes it."""
    leftover = scopes_folder(home) / new_id().lower()
    (leftover / "sub").mkdir(parents=True)
    real, meanwhile = os.rmdir, []

    def rmdir(path, *args, **kwargs):
        if Path(path).name == "sub" and not meanwhile:
            meanwhile.append(None)  # once: the other sweep's own deletions are let through
            with dispatcher(home) as other:
                meanwhile[0] = sweep(other, closing=True)
        real(path, *args, **kwargs)

    monkeypatch.setattr(os, "rmdir", rmdir)
    with dispatcher(home) as me:
        mine = sweep(me, closing=True)
    for swept in (mine, *meanwhile):
        assert ok(swept) and swept.warnings == ()
    assert os.listdir(scopes_folder(home)) == []


def test_a_temp_scope_made_as_a_sweep_looks_for_leftovers_is_kept(home, monkeypatch):
    """A live session makes one just as the sweep lists the folder: its row is found."""
    real, made = os.listdir, []

    def listdir(path="."):
        if os.path.basename(os.fspath(path)) == "scopes" and not made:
            made.append({})  # once: making it lists the folder too
            made[0] = make(other)
        return real(path)

    with dispatcher(home) as other, dispatcher(home) as me:
        make(me)
        monkeypatch.setattr(os, "listdir", listdir)
        ok(sweep(me))
        assert len(made) == 1 and Path(made[0]["path"]).is_dir()
        assert ok(by(other, "runtimes", "storage.temp_discard", scope=made[0]["scope"]))


def leftover_and_backlog(home: Path) -> tuple[Path, Path]:
    """What a sweep that ran out of time left: a folder no row owns, and its note."""
    leftover = scopes_folder(home) / new_id().lower()
    leftover.mkdir(parents=True)
    backlog = home / "tenants" / "acme" / "temp" / "backlog"
    backlog.write_text(now(), encoding="utf-8")
    return leftover, backlog


def leftovers_lock(home: Path) -> Path:
    return home / "tenants" / "acme" / "temp" / "leftovers.lock"


def test_a_sweep_that_leaves_leftovers_to_another_keeps_the_note_of_them(home, tmp_path):
    leftover, backlog = leftover_and_backlog(home)
    with dispatcher(home) as me:
        with held_by_another_process(leftovers_lock(home), tmp_path / "ready"):
            swept = sweep(me)
            assert ok(swept)["backlog"] is True and swept.warnings == ()
            assert leftover.is_dir() and backlog.is_file()
        assert ok(sweep(me))["backlog"] is False
        assert not leftover.exists() and not backlog.exists()


def test_a_sweep_that_finds_no_leftovers_removes_the_note_another_holds_nothing_of(home, tmp_path):
    leftover, backlog = leftover_and_backlog(home)
    leftover.rmdir()
    with (
        dispatcher(home) as me,
        held_by_another_process(leftovers_lock(home), tmp_path / "ready"),
    ):
        assert ok(sweep(me))["backlog"] is False and not backlog.exists()


@pytest.fixture(params=["a folder", "read-only"])
def unusable(request) -> Iterator[Callable[[Path], None]]:
    """`unusable(lock)`: something in a lock file's place that no lock can be taken on."""
    made: list[Path] = []

    def put(lock: Path) -> None:
        lock.parent.mkdir(parents=True, exist_ok=True)
        if request.param == "a folder":
            lock.mkdir()
        else:
            lock.touch()
            lock.chmod(stat.S_IREAD)
        made.append(lock)

    yield put
    for lock in made:
        if lock.is_file():
            lock.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_a_leftovers_lock_that_cannot_be_used_is_named_and_stops_nothing_else(home, unusable):
    with dispatcher(home) as gone:
        scope = make(gone)["scope"]
    leftover, backlog = leftover_and_backlog(home)
    unusable(leftovers_lock(home))
    with dispatcher(home) as me:
        swept = sweep(me)
        report = ok(swept)
        assert (report["discarded"], report["sessions_gone"], report["backlog"]) == (
            [scope],
            1,
            True,
        )
        (warning,) = swept.warnings
        assert warning.code == "TEMP_LOCK_FAILED" and "temp/leftovers.lock" in warning.message
        assert "temp/leftovers.lock" in (warning.hint or "") and "session" not in warning.message
        assert leftover.is_dir() and backlog.is_file()


def test_a_gone_session_s_lock_that_cannot_be_used_is_named_and_stops_no_other(home, unusable):
    with dispatcher(home) as stuck, dispatcher(home) as gone:
        make(stuck)
        taken = make(gone)["scope"]
    lock = lock_of(home, stuck.session_id)
    unusable(lock)
    with dispatcher(home) as me:
        swept = sweep(me)
        assert ok(swept)["discarded"] == [taken]
        (warning,) = swept.warnings
        assert warning.code == "TEMP_LOCK_FAILED"
        assert f"temp/sessions/{lock.name}" in warning.message


def test_an_interrupted_sweep_is_finished_by_the_next(home, monkeypatch):
    with dispatcher(home) as gone:
        made = make(gone)
        folder = Path(made["path"])
        for i in range(5):
            (folder / f"file-{i}").write_bytes(b"x")
    real, calls = ScopedPath.unlink, []

    def interrupted(self, *args, **kwargs):
        calls.append(self.name)
        if len(calls) == 3:
            raise KeyboardInterrupt  # Ctrl-C midway
        return real(self, *args, **kwargs)

    with dispatcher(home) as me:
        with monkeypatch.context() as m:
            m.setattr(ScopedPath, "unlink", interrupted)
            with pytest.raises(KeyboardInterrupt):
                sweep(me)
        assert folder.is_dir() and len(os.listdir(folder)) == 3  # half done
        assert temp_rows(me) == [made["scope"]]  # the row stays until the folder is gone
        swept = ok(sweep(me))
        assert swept["discarded"] == [made["scope"]] and not folder.exists()
        assert temp_rows(me) == []


# -- links ------------------------------------------------------------------------------------


@pytest.fixture
def outside(tmp_path) -> Path:
    """A folder outside TOFT_HOME with a file that must survive every sweep."""
    folder = tmp_path / "outside"
    (folder / "deep").mkdir(parents=True)
    (folder / "keep.txt").write_text("x", encoding="utf-8")
    (folder / "deep" / "keep.txt").write_text("x", encoding="utf-8")
    return folder


def survived(outside: Path) -> bool:
    return (outside / "keep.txt").is_file() and (outside / "deep" / "keep.txt").is_file()


def test_a_link_in_a_temp_scope_goes_as_a_link(d, link, link_kind, outside):
    made = make(d)
    folder = Path(made["path"])
    (folder / "sub").mkdir()
    link(folder / "sub" / "elsewhere", outside, link_kind)
    link(folder / "top", outside, link_kind)
    ok(by(d, "runtimes", "storage.temp_discard", scope=made["scope"]))
    assert not os.path.lexists(folder) and survived(outside)


def test_a_folder_swapped_for_a_link_while_emptied_is_never_followed(
    d, home, link, link_kind, outside, monkeypatch
):
    made = make(d)
    folder = Path(made["path"])
    (folder / "sub").mkdir()
    (folder / "sub" / "a.txt").write_text("x", encoding="utf-8")
    real = tree._empty

    def swapping(path: ScopedPath, *rest: Any) -> None:
        if path.name == "sub":  # listed as a folder; now a link to outside
            shutil.rmtree(folder / "sub")
            link(folder / "sub", outside, link_kind)
        real(path, *rest)

    with monkeypatch.context() as m:
        m.setattr(tree, "_empty", swapping)
        gone = by(d, "runtimes", "storage.temp_discard", scope=made["scope"])
    assert gone.report["problem"] == "PATH_OUTSIDE_SCOPE" and survived(outside)
    (warning,) = gone.warnings
    assert "removes that link as a link" in warning.hint and "by hand" not in warning.hint
    assert folder.is_dir()  # kept, with its row, for the next sweep
    ok(sweep(d, closing=True))  # the link goes as a link now
    assert not os.path.lexists(folder) and survived(outside)


def test_sweep_removes_what_no_row_owns_and_never_follows_a_link(d, home, link, link_kind, outside):
    """Whatever is in temp/scopes without a row, by any name (the reviewer's junk.py), and the
    temp/inline folder of earlier versions, go; a link there goes as a link."""
    root = home / "tenants" / "acme" / "temp"
    kept = make(d)  # a row: kept while its session is open
    orphan = scopes_folder(home) / new_id().lower()
    (orphan / "sub").mkdir(parents=True)
    (orphan / "sub" / "value.arrow").write_bytes(b"ARROW1")
    strays = [scopes_folder(home) / n for n in ("junk", "x.parked", new_id())]  # upper case
    for stray in strays:
        stray.mkdir()
        (stray / "f").write_text("x", encoding="utf-8")
    (scopes_folder(home) / "loose.txt").write_text("x", encoding="utf-8")
    legacy = root / "inline" / "01OLDCALL"  # where earlier versions kept a call's files
    legacy.mkdir(parents=True)
    (legacy / "value.arrow").write_bytes(b"ARROW1")
    linked = scopes_folder(home) / "elsewhere"
    link(linked, outside, link_kind)
    swept = sweep(d)
    assert swept.status is Status.SUCCESS and not swept.warnings, swept.warnings
    assert not orphan.exists() and not (root / "inline").exists()
    assert not os.path.lexists(linked) and survived(outside)
    assert os.listdir(scopes_folder(home)) == [kept["scope"]] and temp_rows(d) == [kept["scope"]]


def test_a_temp_scope_s_folder_in_other_case_is_its_own_not_a_leftover(d, home):
    """On a file system that ignores case one folder has both names: the row owns it."""
    kept = make(d)
    upper = scopes_folder(home) / kept["scope"].upper()
    if not upper.is_dir():
        pytest.skip("this file system tells the two names apart")
    os.rename(Path(kept["path"]), upper)
    ok(sweep(d))
    assert upper.is_dir() and temp_rows(d) == [kept["scope"]]


def test_an_inline_folder_that_is_a_link_goes_as_a_link(d, home, link, link_kind, outside):
    link(home / "tenants" / "acme" / "temp" / "inline", outside, link_kind)
    assert ok(sweep(d))["discarded"] == []
    assert not os.path.lexists(home / "tenants" / "acme" / "temp" / "inline")
    assert survived(outside)


def test_a_scopes_folder_that_leads_elsewhere_is_never_used(d, home, link, link_kind, outside):
    made = make(d)
    shutil.rmtree(scopes_folder(home))
    link(scopes_folder(home), outside, link_kind)
    e = err(
        by(d, "runtimes", "storage.temp_create", purpose="p", session=d.session_id),
        "TEMP_NOT_CREATED",
    )
    assert "PATH_OUTSIDE_SCOPE" in e.message and len(catalog_rows(home)) == 1
    swept = sweep(d, closing=True)  # nothing is deleted through it, and the sweep goes on
    assert swept.status is Status.SUCCESS and swept.report["left"] == [made["scope"]]
    assert [w.code for w in swept.warnings] == ["TEMP_NOT_REMOVED"] * 2
    assert all("PATH_OUTSIDE_SCOPE" in w.message for w in swept.warnings)
    for w in swept.warnings:  # the link to remove, never a folder to delete through it
        assert f"Remove the link (or junction) at {scopes_folder(home)}" in w.hint
        assert "by hand" not in w.hint and str(outside) not in w.hint
    assert sorted(os.listdir(outside)) == ["deep", "keep.txt"] and survived(outside)


def test_a_temp_folder_that_leads_elsewhere_gets_nothing_made_or_deleted_there(
    d, home, link, link_kind, outside
):
    temp_folder = home / "tenants" / "acme" / "temp"
    shutil.rmtree(temp_folder, ignore_errors=True)
    link(temp_folder, outside, link_kind)
    made = by(d, "runtimes", "storage.temp_create", purpose="p", session=d.session_id)
    assert err(made, "PATH_OUTSIDE_SCOPE").message.startswith("the tenant's temp folder")
    swept = sweep(d, closing=True)
    assert swept.status is Status.FAILED and survived(outside)
    assert sorted(os.listdir(outside)) == ["deep", "keep.txt"]  # nothing made there either


# -- the temp folder, and the locks -----------------------------------------------------------


def test_a_deleted_temp_folder_is_made_again(d, home):
    shutil.rmtree(home / "tenants" / "acme" / "temp")
    made = make(d)
    assert Path(made["path"]).is_dir()
    assert lock_of(home, d.session_id).is_file()


def test_a_lock_that_cannot_be_opened_is_temp_lock_failed(d, home, monkeypatch):
    def denied(path):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(temp_locks, "try_lock", denied)
    e = err(
        by(d, "runtimes", "storage.temp_create", purpose="p", session=d.session_id),
        "TEMP_LOCK_FAILED",
    )
    assert "PermissionError" in e.message and str(home) not in e.message


def test_a_lock_past_the_path_limit_says_how_to_reach_it(d, home, monkeypatch):
    def too_long(path):
        raise OSError(errno.ENAMETOOLONG, "File name too long", str(path))

    monkeypatch.setattr(temp_locks, "try_lock", too_long)
    made = by(d, "runtimes", "storage.temp_create", purpose="p", session=d.session_id)
    assert err(made, "TEMP_LOCK_FAILED").hint == LONG_PATHS_HINT


def test_release_is_not_blocked_by_a_slow_lock(d, monkeypatch):
    """Taking a session's lock may wait up to LOCK_WAIT; another thread's release (a
    session closing, or a finalizer) goes on meanwhile."""
    entered, go = threading.Event(), threading.Event()
    real = temp_locks.take_free

    def slow(tenant, path):
        if path.stem == "SLOW":
            entered.set()
            go.wait(20)
        return real(tenant, path)

    monkeypatch.setattr(temp_locks, "take_free", slow)
    fast = temp_locks.hold(d.tenant, "FAST")
    taker = threading.Thread(target=temp_locks.hold, args=(d.tenant, "SLOW"), daemon=True)
    taker.start()
    try:
        assert entered.wait(20)
        releaser = threading.Thread(target=temp_locks.release, args=(fast,), daemon=True)
        releaser.start()
        releaser.join(5)
        assert not releaser.is_alive()  # it did not wait for the slow take
        assert not fast.exists()
    finally:
        go.set()
        taker.join(20)
    slow_lock = temp_locks.lock_path(d.tenant, "SLOW")
    assert slow_lock.is_file()
    temp_locks.release(slow_lock)
    assert not slow_lock.exists()


def test_two_threads_hold_one_session_at_once(d, monkeypatch):
    """The second holder waits for the first's lock instead of taking it again (which
    would find it held and give up after LOCK_WAIT)."""
    monkeypatch.setattr(temp_locks, "LOCK_WAIT", 0.3)
    entered, go = threading.Event(), threading.Event()
    real = temp_locks.take_free
    calls: list[str] = []

    def slow(tenant, path):
        calls.append(path.stem)
        if len(calls) == 1:
            entered.set()
            go.wait(20)
        return real(tenant, path)

    monkeypatch.setattr(temp_locks, "take_free", slow)
    errors: list[BaseException] = []

    def hold() -> None:
        try:
            temp_locks.hold(d.tenant, "SAME")
        except Exception as exc:  # the test's own boundary: what the thread raised
            errors.append(exc)

    first = threading.Thread(target=hold, daemon=True)
    first.start()
    assert entered.wait(20)
    second = threading.Thread(target=hold, daemon=True)
    second.start()
    time.sleep(0.6)  # longer than LOCK_WAIT: a second take would have given up by now
    go.set()
    first.join(20)
    second.join(20)
    assert errors == [] and calls == ["SAME"]
    path = temp_locks.lock_path(d.tenant, "SAME")
    temp_locks.release(path)
    assert path.is_file()  # one holder left
    temp_locks.release(path)
    assert not path.exists()


def test_release_from_a_finalizer_inside_the_guard(d):
    """gc can run a finalizer (a dropped session closing) while this thread is inside the
    registry's guard: its release must not wait for itself."""
    path = temp_locks.hold(d.tenant, "INNER")

    def nested() -> None:
        with temp_locks._guard:
            temp_locks.release(path)

    t = threading.Thread(target=nested, daemon=True)
    t.start()
    t.join(5)
    assert not t.is_alive()
    assert not path.exists()


def test_a_folder_in_flux_while_it_is_checked_is_refused_never_a_crash(d, monkeypatch):
    """Resolving a path can fail while a link is swapped in for a folder on its way (EINVAL
    from readlink, the reviewer's race on Linux): that path leads nowhere toft can place, so
    nothing is deleted through it and the call gets a warning, never UNEXPECTED_ERROR."""
    made = make(d)

    def in_flux(*args: Any) -> None:
        raise OSError(22, "Invalid argument")

    monkeypatch.setattr(temp_folders, "locate", in_flux)
    gone = by(d, "runtimes", "storage.temp_discard", scope=made["scope"])
    assert gone.status is Status.SUCCESS, gone.errors
    assert gone.report["problem"] == "PATH_OUTSIDE_SCOPE" and Path(made["path"]).is_dir()
    assert [w.code for w in gone.warnings] == ["TEMP_NOT_REMOVED"]


# -- the sweep's time -------------------------------------------------------------------------


class Clock:
    """A clock that moves `step` seconds each time it is read."""

    def __init__(self, step: float) -> None:
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


def left_by_a_gone_session(home: Path, files: int) -> Path:
    with dispatcher(home) as gone:
        folder = Path(make(gone)["path"])
        for i in range(files):
            (folder / f"part-{i}.arrow").write_bytes(b"ARROW1")
    return folder


@pytest.mark.parametrize("what", ["a gone session's temp scope", "a leftover"])
def test_the_sweep_when_a_session_opens_stops_after_about_a_second(d, home, monkeypatch, what):
    """Sweeping 10,000 files took 11.5 s and held up the session's start: the sweep when a
    session opens stops after OPEN_BUDGET_S and leaves the rest, unmarked, for the next
    sweep; the one when it closes has no limit."""
    if what == "a leftover":
        make(d)  # its own: the sweep when it opens leaves it alone
        folder = scopes_folder(home) / "junk"
        folder.mkdir()
        for i in range(40):
            (folder / f"part-{i}.arrow").write_bytes(b"ARROW1")
    else:
        folder = left_by_a_gone_session(home, 40)
    rows = catalog_rows(home)
    assert temp_sweep.OPEN_BUDGET_S == 1.0
    monkeypatch.setattr(temp_sweep, "clock", Clock(0.1))  # read before each deletion
    swept = ok(sweep(d))
    assert swept["backlog"] is True and swept["discarded"] == [] and swept["left"] == []
    assert folder.is_dir() and 0 < len(os.listdir(folder)) < 40  # part of it went
    assert catalog_rows(home) == rows  # its row as it was: not marked, the next sweep goes on
    swept = ok(sweep(d, closing=True))  # no limit when it closes
    assert swept["backlog"] is False and not os.path.lexists(folder)


# -- project runs' temp folders ---------------------------------------------------------------


def projects_folder(home: Path) -> Path:
    return home / "tenants" / "acme" / "temp" / "projects"


def make_project(d: Dispatcher, home: Path, monkeypatch, scope: str = "p") -> Path:
    """Project `scope`, made with a stand-in uv that never runs (git is real): its runs' temp
    folder, `temp/projects/<scope id>`, which its first commit made."""
    exe = home.parent / "uv-bin" / ("uv.exe" if os.name == "nt" else "uv")
    exe.parent.mkdir(exist_ok=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(projects, "find_uv", lambda: str(exe))
    made = ok(d.dispatch("storage.create", scope=scope, kind="project"))
    folder = projects_folder(home) / made["id"]
    assert folder.is_dir()
    return folder


def test_the_sweep_removes_a_project_s_temp_folder_once_its_project_is_gone(
    d, home, monkeypatch, link, link_kind, outside
):
    """Project runs keep a temp folder, temp/projects/<scope id>, and the trash removes it;
    one the trash could not remove (a program held a file in it) stays until the sweep
    removes it, as it removes anything there that no project's row names (a link as a
    link; the id of a scope of another kind). A live project's stays, whatever it holds."""
    live = make_project(d, home, monkeypatch)
    (live / "cache.bin").write_bytes(b"x")
    trashed = make_project(d, home, monkeypatch, "q")
    (trashed / "cache.bin").write_bytes(b"x")
    with monkeypatch.context() as m:
        m.setattr(ScopedPath, "unlink", refusing(32))  # a program held a file in it
        warned = d.dispatch("storage.trash", scope="q").warnings
    assert [w.code for w in warned] == ["PROJECT_TEMP_LEFT"] and trashed.is_dir()
    folder_id = ok(d.dispatch("storage.create", scope="work"))["id"]  # a scope, no project
    for name in ("junk", new_id(), folder_id):
        stray = projects_folder(home) / name
        (stray / "sub").mkdir(parents=True)
        (stray / "sub" / "f").write_text("x", encoding="utf-8")
    link(projects_folder(home) / "elsewhere", outside, link_kind)
    swept = sweep(d)
    assert swept.status is Status.SUCCESS and not swept.warnings, swept.warnings
    assert os.listdir(projects_folder(home)) == [live.name] and (live / "cache.bin").is_file()
    assert survived(outside)


def test_a_project_being_made_keeps_its_temp_folder_while_a_sweep_runs(d, home):
    """`storage.create` makes a project's temp folder (for its first commit) before its row
    is committed: the sweep reads the projects under the catalog's write lock, so it waits
    for that commit and sees the row, never removing the folder of a project being made."""
    moment = now()
    row = ScopeRow(
        id=new_id(), name="p", kind="project", status="open", alias=None, classification=None,
        purpose=None, owner=None, created_at=moment, updated_at=moment,
    )  # fmt: skip
    folder = projects_folder(home) / row.id
    swept: list[ExecutionResult] = []
    sweeper = threading.Thread(target=lambda: swept.append(sweep(d)))
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat, cat.transaction():
        cat.add(row)  # in another process: storage.create, not committed yet
        folder.mkdir(parents=True)  # its first commit's temp
        sweeper.start()
        sweeper.join(1.0)
    sweeper.join()
    assert ok(swept[0]) is not None and folder.is_dir()


def test_a_tenant_whose_temp_folder_is_gone_has_no_findings(d, home):
    """A user may delete the tenant's temp folder to free space: nothing is wrong."""
    ok(d.dispatch("storage.create", scope="work"))
    shutil.rmtree(home / "tenants" / "acme" / "temp", ignore_errors=False)
    found = d.dispatch("storage.doctor")
    assert found.status is Status.SUCCESS and not found.warnings, found.errors
