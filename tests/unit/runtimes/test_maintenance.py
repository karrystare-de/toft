"""Runtime maintenance (ticket 28): `doctor NAME` and `test` under a use lock, `remove` and `gc`,
the size column of `runtimes list` and the recent runs of `runtimes show`. Storage is the fake
one (`conftest.fake_storage`), which records every operation.

Ported from debox 1291f13: tests/unit/runtimes/test_maintenance.py (its `check` is `doctor
NAME`, its `fetch` is `download`)."""

from __future__ import annotations

import dataclasses
import errno
import json
import shlex
import sqlite3
import subprocess
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.cli.render import plain
from toft.contracts import Issue, Status
from toft.core import catalog as core_catalog
from toft.core import locks as core_locks
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.runs import MODULE as RUNS
from toft.runtimes import MODULE as RUNTIMES
from toft.runtimes import locks
from toft.runtimes.catalog import RuntimeCatalog
from toft.runtimes.configs import RuntimesConfig
from toft.runtimes.select import auto_name
from toft.session import Session
from toft.sessions import MODULE as SESSIONS
from toft.storage import MODULE as STORAGE
from toft.storage import wheels

from .conftest import (
    BUILT_AT,
    DEV,
    STORE,
    acme,
    ago,
    err,
    failure,
    fake_storage,
    ok,
    row,
    set_row,
)
from .test_manual import files_of
from .test_select import ensure, refused

GC_NOTE = "toft storage gc --older-than 0s"  # what frees the disk at once


def artifacts_catalog() -> Path:
    """Acme's artifacts catalog, which the real artifacts module keeps."""
    return toft_home() / "tenants" / "acme" / "catalogs" / "artifacts.sqlite"


@contextmanager
def writing(path: Path) -> Iterator[None]:
    """Another process holding the catalog's write lock, as a long write would."""
    other = sqlite3.connect(path, autocommit=True)
    try:
        other.execute("BEGIN IMMEDIATE")
        yield
    finally:
        other.close()


def lock_folder(name: str):
    return locks.folder(acme(), name)


def hold(name: str) -> locks.UseLock:
    """A call or an open cursor using runtime `name`."""
    return locks.for_use(lock_folder(name), wait_s=1)


def artifact(d, name: str, type_: str = "runtime") -> dict | None:
    got = d.dispatch("artifacts.get", type=type_, name=name)
    return got.report if got.ok else None


@dataclass(frozen=True, kw_only=True)
class CallParams(Params):
    op: str = field(metadata={"help": "The operation."})
    args: dict = field(default_factory=dict, metadata={"help": "Its params."})


def calling(who: str, *, artifact_types: tuple[str, ...] = ()) -> ModuleSpec:
    """A module `who` whose `<who>.call` dispatches an operation as `who`."""

    class Call(Handler):
        name = f"{who}.call"
        module = who
        params_cls = CallParams
        safety_tier = "S1"

        def on_handle(self, request: Request) -> Outcome:
            got = self.context.dispatch(request.params.op, **request.params.args)
            return Outcome(report=got.report, warnings=got.warnings)

    return ModuleSpec(who, ModuleConfig, (Call,), artifact_types=artifact_types)


def as_(d, who: str, op: str, **args: Any):
    return d.dispatch(f"{who}.call", op=op, args=args)


def pipelines(d) -> None:
    """A pipeline module that registers pipelines, as the pipeline module will."""
    d.register(calling("pipeline", artifact_types=("pipeline",)))


# -- the ticket's tests -----------------------------------------------------------------------


def test_default_cannot_be_removed(make_d, storage):
    d = make_d()
    ok(d.dispatch("runtimes.create", name="default"))
    for dry in (False, True):
        e = err(d.dispatch("runtimes.remove", name="default", dry_run=dry), "DEFAULT_RESET_ONLY")
        assert "toft runtimes reset default" in e.hint
    assert "storage.trash" not in storage.ops() and row("default") is not None
    # refused before anything: default is never marked (REMOVING), so gc never removes it
    assert (row("default").status, row("default").last_error_code) == ("ready", None)
    # the config names the default runtime
    other = make_d(runtimes=RuntimesConfig(default="main"))
    ok(other.dispatch("runtimes.create", name="main"))
    err(other.dispatch("runtimes.remove", name="main"), "DEFAULT_RESET_ONLY")
    ok(other.dispatch("runtimes.remove", name="default"))


def test_gc_dry_run_lists_expired_auto_and_orphaned_pipeline_runtimes(make_d, storage):
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    pipelines(d)
    register = ("pipeline", "artifacts.register")
    kept, due = (ok(as_(d, *register, type="pipeline", name=n))["id"] for n in ("kept", "due"))
    for name in ("default", "old", "auto-1a2b", "auto-fresh", "pipeline-sales"):
        ok(d.dispatch("runtimes.create", name=name))
    for name in ("pipeline-kept", "pipeline-due", "dev"):
        ok(d.dispatch("runtimes.create", name=name))
    set_row("default", status="expired", expires_at=ago(1))  # rebuilt, never removed
    set_row("old", status="expired", expires_at=ago(2))
    set_row("dev", expires_at=ago(0.5))  # past it, not marked yet
    set_row("auto-1a2b", made_by="auto", last_used_at=ago(40))
    set_row("auto-fresh", made_by="auto", last_used_at=ago(1))
    set_row("pipeline-sales", made_by="pipeline", made_for=f"pipeline:{new_id()}")
    set_row("pipeline-kept", made_by="pipeline", made_for=f"pipeline:{kept}")
    set_row("pipeline-due", made_by="pipeline", made_for=f"pipeline:{due}", expires_at=ago(1))
    storage.sizes = {"runtimes/old": 1000, "runtimes/auto-1a2b": 2000}
    storage.wheels = {
        "requests-2.32.3-py3-none-any.whl": (300, ("runtimes/old",), 40),
        "pyarrow-26.0.1-py3-none-any.whl": (500, ("runtimes/default", "runtimes/old"), 40),
    }
    before = len(storage.calls)
    with locks.for_change(lock_folder("old"), wait_s=1):  # a change runs: a lock would wait
        res = d.dispatch("runtimes.gc", dry_run=True)
    got = ok(res)
    assert got["dry_run"] is True
    items = {(i["kind"], i["name"]): i for i in got["items"]}
    assert sorted(items) == [
        ("runtime", "auto-1a2b"),
        ("runtime", "dev"),
        ("runtime", "old"),
        ("runtime", "pipeline-sales"),
        ("wheel", "requests-2.32.3-py3-none-any.whl"),
    ]
    assert "expired" in items[("runtime", "old")]["reason"]
    assert "expired" in items[("runtime", "dev")]["reason"]
    assert "unused for 40 days" in items[("runtime", "auto-1a2b")]["reason"]
    assert "keep_unused_days 30" in items[("runtime", "auto-1a2b")]["reason"]
    assert "its pipeline is gone" in items[("runtime", "pipeline-sales")]["reason"]
    wheel = items[("wheel", "requests-2.32.3-py3-none-any.whl")]
    assert wheel["reason"] == "no runtime uses it, fetched 40 days ago"
    assert items[("runtime", "old")]["bytes"] == 1000 and got["bytes"] == 1000 + 2000 + 300
    # the store's dry run counts the runtimes gc would remove as gone already
    gone = storage.last("storage.env_gc_store")
    assert gone["dry_run"] is True
    assert sorted(gone["gone"]) == [
        f"runtimes/{n}" for n in ("auto-1a2b", "dev", "old", "pipeline-sales")
    ]
    # nothing changed, and nothing was locked: a dry run asks storage dry runs only
    assert storage.trashed == [] and len(storage.wheels) == 2
    assert all(row(n) is not None for n in ("old", "auto-1a2b", "pipeline-sales"))
    assert artifact(d, "old") is not None
    assert {op for op, _, _ in storage.calls[before:]} == {"storage.trash", "storage.env_gc_store"}
    assert all(p["dry_run"] for _, _, p in storage.calls[before:])
    assert json.loads(json.dumps(res.to_dict()))["report"]["items"] == got["items"]  # --json
    assert "reason" in plain(got)


def test_list_shows_each_runtime_size_from_storage(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    ok(d.dispatch("runtimes.create", name="erp"))
    storage.sizes = {DEV: 1288490189, "runtimes/erp": 512}
    before = len(storage.calls)
    rows = {r["name"]: r for r in ok(d.dispatch("runtimes.list"))["runtimes"]}
    assert (rows["dev"]["size"], rows["dev"]["bytes"]) == ("1.2 GiB", 1288490189)
    assert (rows["erp"]["size"], rows["erp"]["bytes"]) == ("512 B", 512)
    # one storage.show --size per runtime: storage measures, the runtimes module never does
    shown = [c for c in storage.calls[before:] if c[0] == "storage.show"]
    assert [(c[2]["scope"], c[2]["size"]) for c in shown] == [(DEV, True), ("runtimes/erp", True)]
    assert {c[0] for c in storage.calls[before:]} == {"storage.show", "storage.env_status"}
    # a runtime storage can't measure says so, and the list goes on
    storage.fail["storage.show"] = failure("SCOPE_NOT_FOUND", ErrorCategory.NOT_FOUND)
    res = d.dispatch("runtimes.list")
    assert res.status is Status.SUCCESS
    assert {r["name"]: r["bytes"] for r in res.report["runtimes"]} == {"dev": None, "erp": None}
    assert {r["name"]: r["size"] for r in res.report["runtimes"]} == {"dev": None, "erp": None}
    assert [w.code for w in res.warnings] == ["SIZE_UNKNOWN", "SIZE_UNKNOWN"]
    assert "dev" in res.warnings[0].message
    # its folder is gone: storage's close scope name would be the same name; remove says how
    assert res.warnings[0].hint == (
        "Its folder is gone: remove the runtime (toft runtimes remove dev), then make it "
        "again if you need it"
    )


def test_list_shows_people_the_readable_size_and_json_the_bytes(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    storage.sizes = {DEV: 1288490189}
    got = d.dispatch("runtimes.list")
    header = plain(got.report).splitlines()[0].split()
    assert "size" in header and "bytes" not in header
    assert got.report["runtimes"][0]["bytes"] == 1288490189  # --json and to_arrow() keep it


def test_list_says_a_half_removed_runtime_has_a_remove_to_finish(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    set_row("dev", status="broken", last_error_code="REMOVING")
    storage.trashed.append(DEV)
    storage.scopes.pop(DEV)  # its remove stopped after the trash
    before = len(storage.calls)
    (w,) = d.dispatch("runtimes.list").warnings
    assert w.code == "SIZE_UNKNOWN" and "a remove of it stopped part-way" in w.message
    assert w.hint == "Finish the remove: toft runtimes remove dev" and "Did you mean" not in w.hint
    assert "storage.show" not in [c[0] for c in storage.calls[before:]]  # nothing to measure


@dataclass(frozen=True, kw_only=True)
class RanParams(Params):
    runtime: str | None = field(default=None, metadata={"help": "The runtime it ran in."})


class Ran(Handler):
    """A call that ran in a runtime: history keeps `runtime`, as the executor's calls do."""

    name = "probe.ran"
    module = "probe"
    params_cls = RanParams
    safety_tier = "S0"
    history_keys = ("runtime",)

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        return Outcome(report={"runtime": p.runtime} if p.runtime else {"done": True})


PROBE = ModuleSpec("probe", ModuleConfig, (Ran,))


def test_show_lists_recent_runs_of_that_runtime_only(tenant, storage, checkout):
    specs = (fake_storage(storage), RUNS, ARTIFACTS, RUNTIMES, SESSIONS, PROBE)
    with Session("acme", specs=specs, record=False) as s:
        ok(s.dispatch("runtimes.create", name="dev"))
        assert ok(s.dispatch("runtimes.show", name="dev"))["recent_runs"] == []
        mine = [s.dispatch("probe.ran", runtime="dev").run_id for _ in range(12)]
        s.dispatch("probe.ran", runtime="erp")
        s.dispatch("probe.ran", runtime="dev-x")
        s.dispatch("probe.ran")
        got = ok(s.dispatch("runtimes.show", name="dev"))
    recent = got["recent_runs"]
    assert [r["run_id"] for r in recent] == mine[::-1][:10]  # the last 10, newest first
    assert {r["operation"] for r in recent} == {"probe.ran"}
    assert {r["status"] for r in recent} == {"success"}
    assert all(r["started"] for r in recent)
    assert set(recent[0]) == {"run_id", "operation", "status", "started"}


def test_maintenance_goes_through_storage_only(make_d, storage, checkout, monkeypatch):
    """Like every runtimes operation, these change nothing themselves: storage does, as a
    child run of the runtimes module, and no process starts in main."""
    d = make_d(history=False)

    def no_process(*args, **kwargs):
        raise AssertionError("the runtimes module started a process")

    for name in ("Popen", "run"):
        monkeypatch.setattr(subprocess, name, no_process)
    ok(d.dispatch("runtimes.create", name="dev", features=["dataset"]))
    ok(d.dispatch("runtimes.create", name="old"))
    set_row("old", status="expired", expires_at=ago(1))
    home_before, checkout_before = files_of(toft_home()), files_of(checkout)
    start = len(storage.calls)
    ok(d.dispatch("runtimes.doctor", name="dev"))
    ok(d.dispatch("runtimes.test", name="dev", plugin="dataset"))
    ok(d.dispatch("runtimes.remove", name="dev", dry_run=True))
    ok(d.dispatch("runtimes.gc", dry_run=True))
    ok(d.dispatch("runtimes.remove", name="dev"))
    ok(d.dispatch("runtimes.gc"))
    assert [op for op, _, _ in storage.calls[start:]] == [
        "storage.env_doctor",
        "storage.env_test",
        "storage.trash",  # remove --dry-run
        "storage.trash",  # gc --dry-run: what removing old frees
        "storage.env_gc_store",
        "storage.trash",  # remove dev
        "storage.trash",  # gc: old
        "storage.env_gc_store",
    ]
    assert {caller for _, caller, _ in storage.calls} == {"runtimes"}
    # beyond its catalog and the artifact registry, it only deleted its own lock folders
    home_after = files_of(toft_home())
    every = home_before.keys() | home_after.keys()
    changed = {k for k in every if home_before.get(k) != home_after.get(k)}
    catalogs, lock_root = "tenants/acme/catalogs/", "tenants/acme/temp/runtimes/"
    own = (catalogs + "runtimes.sqlite", catalogs + "artifacts.sqlite")
    assert all(k.startswith(own) for k in changed if k not in home_before), sorted(changed)
    assert sorted(k for k in home_before if k not in home_after) == [
        lock_root + "dev/change.lock",
        lock_root + "old/change.lock",
    ]
    assert files_of(checkout) == checkout_before


# -- doctor NAME and test ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("runtimes.reset", {}),
        ("runtimes.doctor", {}),
        ("runtimes.test", {"plugin": "echo"}),
        ("runtimes.remove", {}),
        ("runtimes.remove", {"dry_run": True}),
    ],
)
def test_an_unknown_runtime_gets_close_names(d, storage, op, args):
    ok(d.dispatch("runtimes.create", name="dev"))
    before = storage.ops()
    e = err(d.dispatch(op, name="dve", **args), "RUNTIME_NOT_FOUND")
    assert "Did you mean dev?" in e.hint
    assert storage.ops() == before
    assert not lock_folder("dve").path.exists()  # a typo leaves no lock folder


@pytest.mark.parametrize(
    ("op", "args"),
    [("runtimes.reset", {}), ("runtimes.doctor", {}), ("runtimes.remove", {})],
)
def test_a_runtime_named_before_a_name_was_reserved_is_invalid_name(d, storage, op, args):
    """A runtime made before Windows' list of device names grew (`com0`): its name is
    refused as any runtime name is (INVALID_NAME), never let through, and never an
    unexpected error; nothing is changed and no lock folder made."""
    ok(d.dispatch("runtimes.create", name="dev"))
    with RuntimeCatalog.for_tenant(acme()) as cat:
        cat.execute("UPDATE runtimes SET name = 'com0' WHERE name = 'dev'")
    before = storage.ops()
    e = err(d.dispatch(op, name="com0", **args), "INVALID_NAME")
    assert storage.ops() == before and row("com0") is not None
    assert "com0" not in e.message
    assert not (acme().temp / locks.FOLDER / "com0").exists()


def test_doctor_name_runs_the_workers_doctor_while_holding_the_runtime(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    held = []

    def look():  # a change could not start now: the doctor uses the runtime
        uses = list(lock_folder("dev").path.glob("use-*.lock"))
        held.extend(fh is None for fh in map(core_locks.try_lock, uses))

    storage.hooks["storage.env_doctor"] = look
    got = ok(d.dispatch("runtimes.doctor", name="dev"))
    assert got["name"] == "dev" and got["ok"] is True and got["toft"] == "0.1.0"
    assert "scope" not in got
    assert held == [True]
    assert storage.last("storage.env_doctor") == {"scope": DEV}
    assert not list(lock_folder("dev").path.glob("use-*.lock"))  # released after
    # a stale runtime: a partial result, with what to do
    storage.stale[DEV] = {"source": {"runtime": "/old", "main": "/src/toft"}}
    res = d.dispatch("runtimes.doctor", name="dev")
    assert res.status is Status.PARTIAL and res.report["ok"] is False
    (w,) = res.warnings
    assert w.code == "RUNTIME_DOCTOR_FAILED" and "toft runtimes reset dev" in w.hint
    assert "toft runtimes test dev PLUGIN" in w.hint
    # storage's failure carries storage's hint
    storage.fail["storage.env_doctor"] = failure("DOCTOR_FAILED")
    e = err(d.dispatch("runtimes.doctor", name="dev"), "DOCTOR_FAILED")
    assert "fix DOCTOR_FAILED" in e.hint


def test_a_doctor_that_does_not_pass_gives_storages_warnings(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    said = Issue("IMPORT_FAILED", "in runtime dev, db failed to import", "Rebuild it: ...")
    storage.doctor_warnings[DEV] = [said]
    res = d.dispatch("runtimes.doctor", name="dev")
    assert res.status is Status.PARTIAL and res.report["ok"] is False
    assert res.warnings == (said,)  # storage's own, with its hint; no RUNTIME_DOCTOR_FAILED besides


def test_test_runs_a_plugins_tests_in_the_runtime(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    held = []
    storage.hooks["storage.env_test"] = lambda: held.append(
        [core_locks.try_lock(p) is None for p in lock_folder("dev").path.glob("use-*.lock")]
    )
    got = ok(d.dispatch("runtimes.test", name="dev", plugin="db"))
    assert got == {"name": "dev", "plugin": "db", "passed": True, "exit_code": 0}
    assert held == [[True]]  # it held the runtime while the tests ran
    assert storage.last("storage.env_test") == {"scope": DEV, "plugin": "db"}
    storage.fail["storage.env_test"] = failure("TESTS_FAILED")
    e = err(d.dispatch("runtimes.test", name="dev", plugin="db"), "TESTS_FAILED")
    assert "fix TESTS_FAILED" in e.hint
    assert not list(lock_folder("dev").path.glob("use-*.lock"))


def test_test_of_a_plugin_the_checkout_lacks_names_the_close_ones(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    e = err(d.dispatch("runtimes.test", name="dev", plugin="dbb"), "FEATURE_UNKNOWN")
    assert "Did you mean db?" in e.hint and "toft runtimes plugins" in e.hint
    assert "toft runtimes install" not in e.hint  # installing an unknown plugin fails too
    assert "storage.env_test" not in storage.ops()


def test_doctor_name_and_test_wait_for_a_change(make_d, storage):
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    with locks.for_change(lock_folder("dev"), wait_s=1):  # a reset runs
        e = err(d.dispatch("runtimes.doctor", name="dev"), "RUNTIME_BUSY")
        err(d.dispatch("runtimes.test", name="dev", plugin="db"), "RUNTIME_BUSY")
    assert "being changed" in e.message
    assert "storage.env_doctor" not in storage.ops() and "storage.env_test" not in storage.ops()


@pytest.mark.parametrize(
    ("op", "args"), [("runtimes.doctor", {}), ("runtimes.test", {"plugin": "db"})]
)
def test_doctor_and_test_of_a_runtime_removed_before_its_lock_say_it_is_gone(
    d, storage, monkeypatch, op, args
):
    """A remove between the row's read and the use lock: the row is read again under the
    lock, so the answer is RUNTIME_NOT_FOUND with close names, not storage's; and the lock
    folder the lock made again is deleted."""
    for name in ("dev", "devs"):
        ok(d.dispatch("runtimes.create", name=name))
    real = locks.for_use

    def removed_first(where, **kwargs):
        monkeypatch.setattr(locks, "for_use", real)
        ok(d.dispatch("runtimes.remove", name="dev"))
        assert not where.path.exists()
        return real(where, **kwargs)

    monkeypatch.setattr(locks, "for_use", removed_first)
    calls = len(storage.calls)
    e = err(d.dispatch(op, name="dev", **args), "RUNTIME_NOT_FOUND")
    assert "Did you mean devs?" in e.hint
    assert not [
        c for c in storage.calls[calls:] if c[0] in ("storage.env_doctor", "storage.env_test")
    ]
    assert not lock_folder("dev").path.exists()


def test_doctor_of_a_runtime_removed_before_its_lock_says_why_its_lock_folder_stays(
    d, storage, monkeypatch
):
    """The folder the use lock made again stays when a call took a lock in it meanwhile:
    RUNTIME_NOT_FOUND says so, with why, and that the next gc deletes it."""
    ok(d.dispatch("runtimes.create", name="dev"))
    real = locks.for_use
    taken = []

    def removed_first(where, **kwargs):
        monkeypatch.setattr(locks, "for_use", real)
        ok(d.dispatch("runtimes.remove", name="dev"))
        use = real(where, **kwargs)
        taken.append(core_locks.try_lock(where.path / "use-other.lock"))  # another call
        return use

    monkeypatch.setattr(locks, "for_use", removed_first)
    try:
        e = err(d.dispatch("runtimes.doctor", name="dev"), "RUNTIME_NOT_FOUND")
        assert lock_folder("dev").path.is_dir()
        assert "its lock folder stays: use-other.lock is held by a call or an open cursor" in (
            e.hint
        )
        assert "toft runtimes gc deletes it" in e.hint and "Make it: " in e.hint
    finally:
        core_locks.unlock(taken[0])


def test_download_says_gc_deletes_what_no_runtime_installs(make_d, storage):
    d = make_d(runtimes=RuntimesConfig(keep_unused_days=7))
    storage.unused = ["a.whl", "b.whl"]
    got = ok(d.dispatch("runtimes.download", features=["db[oracle]"], kit=["fixedwidth"]))
    assert storage.last("storage.env_download")["runtime"] is None  # no runtime is a user
    assert "no runtime uses 2 of these wheels yet" in got["note"]
    assert "toft runtimes gc" in got["note"] and "keep_unused_days (7)" in got["note"]
    # the command that installs what was downloaded, quoted for every shell
    assert 'toft runtimes install NAME "db[oracle]" "toolkit[fixedwidth]"' in got["note"]


def test_download_says_nothing_of_gc_when_runtimes_use_every_wheel(d, storage):
    storage.unused = []  # dev and default use all of them
    got = ok(d.dispatch("runtimes.download", features=["db"]))
    assert "note" not in got and "gc" not in plain(got)


# -- remove ---------------------------------------------------------------------------------


def test_remove_trashes_the_runtime_and_says_storage_gc_frees_the_disk(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    aid = artifact(d, "dev")["id"]
    storage.sizes[DEV] = 3 * 1024 * 1024
    dry = ok(d.dispatch("runtimes.remove", name="dev", dry_run=True))
    assert dry["dry_run"] is True and dry["bytes"] == 3 * 1024 * 1024
    assert dry["artifact_id"] == aid and dry["test_logs"] == ["test-dev-echo.log"]
    assert dry["store_wheels"] == 2
    assert GC_NOTE in dry["note"] and row("dev") is not None and storage.trashed == []
    assert storage.last("storage.trash") == {"scope": DEV, "path": None, "dry_run": True}
    got = ok(d.dispatch("runtimes.remove", name="dev"))
    assert got["name"] == "dev" and got["trash_id"] == "T1" and got["dry_run"] is False
    assert got["bytes"] == 3 * 1024 * 1024 and got["artifact_id"] == aid
    assert got["store_wheels"] == 2 and got["test_logs"] == ["test-dev-echo.log"]
    assert GC_NOTE in got["note"] and "3.0 MiB" in got["note"]
    assert "restore" not in got
    assert GC_NOTE in plain(got)  # what the CLI prints
    # as its owner, through storage: the scope, then the artifact, then the row
    (trash,) = [c for c in storage.calls if c[0] == "storage.trash" and not c[2]["dry_run"]]
    assert trash[1] == "runtimes" and storage.trashed == [DEV]
    assert artifact(d, "dev") is None and row("dev") is None
    assert not lock_folder("dev").path.exists()
    err(d.dispatch("runtimes.remove", name="dev"), "RUNTIME_NOT_FOUND")


def test_a_busy_runtime_is_not_removed(make_d, storage):
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    ok(d.dispatch("runtimes.create", name="dev"))
    use = hold("dev")
    try:
        e = err(d.dispatch("runtimes.remove", name="dev"), "RUNTIME_BUSY")
        assert "close its open cursors" in e.hint and "busy_wait_s" in e.hint
        assert use.held  # nothing was killed or taken from it
    finally:
        use.release()
    assert storage.trashed == [] and row("dev").status == "ready"
    assert artifact(d, "dev") is not None
    ok(d.dispatch("runtimes.remove", name="dev"))
    assert row("dev") is None


def test_a_remove_that_fails_part_way_can_be_run_again(d, storage, monkeypatch):
    ok(d.dispatch("runtimes.create", name="dev"))
    # storage refuses: nothing changed
    storage.fail["storage.trash"] = failure("RESOURCE_BUSY", ErrorCategory.RESOURCE)
    e = err(d.dispatch("runtimes.remove", name="dev"), "RESOURCE_BUSY")
    assert "fix RESOURCE_BUSY" in e.hint
    assert row("dev").status == "ready" and artifact(d, "dev") is not None
    del storage.fail["storage.trash"]
    # the scope went to the trash, then the artifact's removal failed (another process
    # holds the artifacts catalog's write lock): the row stays marked
    monkeypatch.setattr(core_catalog, "BUSY_TIMEOUT_MS", 50)  # wait 50 ms for it, not 5 s
    with writing(artifacts_catalog()):
        e = err(d.dispatch("runtimes.remove", name="dev"), "CATALOG_BUSY")
    assert "toft runtimes remove dev" in e.hint
    assert storage.trashed == [DEV] and artifact(d, "dev") is not None
    assert (row("dev").status, row("dev").last_error_code) == ("broken", "REMOVING")
    # again: the scope is in the trash already, the rest goes
    got = ok(d.dispatch("runtimes.remove", name="dev"))
    assert got["trash_id"] is None and "already" in got["note"] and GC_NOTE in got["note"]
    assert artifact(d, "dev") is None and row("dev") is None


def test_a_trash_that_failed_unexpectedly_leaves_a_runtime_remove_finishes(d, storage):
    """A bug's error from storage.trash (UNEXPECTED_ERROR: an OSError after the scope moved)
    proves nothing was refused: the runtime stays marked (broken, REMOVING), so no call picks
    it, and the hint says to run the remove again, which finishes it."""
    ok(d.dispatch("runtimes.create", name="dev"))

    def moved_then_failed():
        del storage.scopes[DEV]
        storage.trashed.append(DEV)
        raise PermissionError(errno.EACCES, "store.toml is open")

    storage.hooks["storage.trash"] = moved_then_failed
    e = err(d.dispatch("runtimes.remove", name="dev"), "UNEXPECTED_ERROR")
    assert "toft runtimes remove dev" in e.hint
    assert (row("dev").status, row("dev").last_error_code) == ("broken", "REMOVING")
    assert artifact(d, "dev") is not None
    del storage.hooks["storage.trash"]
    got = ok(d.dispatch("runtimes.remove", name="dev"))
    assert got["trash_id"] is None and "already" in got["note"]
    assert row("dev") is None and artifact(d, "dev") is None


def test_a_runtime_is_marked_before_its_trash_so_a_remove_that_stops_is_finished(
    d, storage, monkeypatch
):
    """The row is broken before its folder goes: a remove killed between the trash and the
    row's delete leaves a runtime no call picks, which the next remove finishes."""
    ok(d.dispatch("runtimes.create", name="dev"))
    seen = []
    storage.hooks["storage.trash"] = lambda: seen.append(
        (row("dev").status, row("dev").last_error_code)
    )
    real_delete = RuntimeCatalog.delete

    def locked(self, name):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(RuntimeCatalog, "delete", locked)
    err(d.dispatch("runtimes.remove", name="dev"), "UNEXPECTED_ERROR")  # a bug's own hint
    assert seen == [("broken", "REMOVING")]  # a process killed from here on leaves this
    assert storage.trashed == [DEV]
    assert (row("dev").status, row("dev").last_error_code) == ("broken", "REMOVING")
    monkeypatch.setattr(RuntimeCatalog, "delete", real_delete)
    del storage.hooks["storage.trash"]
    got = ok(d.dispatch("runtimes.remove", name="dev"))
    assert "already" in got["note"] and row("dev") is None


def test_a_refused_remove_puts_the_runtime_back_as_it_was(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    set_row("dev", status="expired", expires_at=ago(1), last_error_code="RUNTIME_UNREAD")
    storage.fail["storage.trash"] = failure("SCOPE_BUSY", ErrorCategory.CONFLICT)
    err(d.dispatch("runtimes.remove", name="dev"), "SCOPE_BUSY")
    assert (row("dev").status, row("dev").last_error_code) == ("expired", "RUNTIME_UNREAD")
    assert storage.trashed == [] and artifact(d, "dev") is not None


def test_a_remove_interrupted_before_the_trash_marks_the_runtime_and_reraises(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))

    def ctrl_c():
        raise KeyboardInterrupt

    storage.hooks["storage.trash"] = ctrl_c
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("runtimes.remove", name="dev")
    assert (row("dev").status, row("dev").last_error_code) == ("broken", "REMOVING")
    del storage.hooks["storage.trash"]
    ok(d.dispatch("runtimes.remove", name="dev"))
    assert row("dev") is None


def stop_a_remove(d, storage, name: str, *, trashed: bool) -> None:
    """A remove of runtime `name` stopped by Ctrl-C, after its folder went to the trash or
    before: it leaves the row a killed remove leaves, broken with REMOVING."""
    scope = f"runtimes/{name}"

    def stopped():
        if trashed:
            del storage.scopes[scope]
            storage.defs.pop(scope, None)
            storage.trashed.append(scope)
        raise KeyboardInterrupt

    storage.hooks["storage.trash"] = stopped
    try:
        with pytest.raises(KeyboardInterrupt):
            d.dispatch("runtimes.remove", name=name)
    finally:
        del storage.hooks["storage.trash"]
    assert (row(name).status, row(name).last_error_code) == ("broken", "REMOVING")


def being_removed(e, name: str) -> None:
    assert (e.code, e.message) == (
        "RUNTIME_BEING_REMOVED",
        f"runtime {name} is being removed, or a remove of it stopped part-way",
    )
    assert e.hint == (
        "If a remove is running, wait for it; otherwise finish it: "
        f"toft runtimes remove {name} (or: toft runtimes gc, which finishes it too)"
    )
    assert (row(name).status, row(name).last_error_code) == ("broken", "REMOVING")


@pytest.mark.parametrize("trashed", [True, False], ids=["after-the-trash", "before-the-trash"])
def test_a_call_never_rebuilds_a_runtime_whose_remove_stopped(d, storage, trashed):
    """Neither the plan's runtime nor a pipeline's own is rebuilt: one whose remove stopped
    after the trash would fail (its folder is gone) and lose the marker, and one stopped
    before would quietly come back. Only remove (or gc) finishes it."""
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    stop_a_remove(d, storage, "dev", trashed=trashed)
    ensure(d, "db", runtime="pipe", made_for="pipeline:sales")
    stop_a_remove(d, storage, "pipe", trashed=trashed)
    calls = len(storage.calls)
    being_removed(refused(lambda: ensure(d, "db", runtime="dev"), "RUNTIME_BEING_REMOVED"), "dev")
    plan = {"runtime": "pipe", "made_for": "pipeline:sales"}
    being_removed(refused(lambda: ensure(d, "db", **plan), "RUNTIME_BEING_REMOVED"), "pipe")
    assert storage.calls[calls:] == []  # nothing was changed, nor looked at
    for name in ("dev", "pipe"):
        got = ok(d.dispatch("runtimes.remove", name=name))
        assert row(name) is None and ("already" in got["note"]) is trashed


def test_a_runtime_marked_under_the_lock_is_refused_there(d, storage, monkeypatch):
    """A remove that marks the runtime while a call waits for its change lock: the call
    reads the row again under the lock and refuses it, changing nothing."""
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    real = locks.for_change

    def marked_meanwhile(where, **kwargs):
        set_row("dev", status="broken", last_error_code="REMOVING")
        return real(where, **kwargs)

    monkeypatch.setattr(locks, "for_change", marked_meanwhile)
    calls = len(storage.calls)
    e = refused(lambda: ensure(d, "db", runtime="dev"), "RUNTIME_BEING_REMOVED")
    being_removed(e, "dev")
    assert [c for c in storage.calls[calls:] if c[0] != "storage.env_status"] == []


def test_an_auto_runtime_whose_remove_stopped_is_refused_after_a_conflict(d, storage):
    ensure(d, "db[oracle]")

    def conflict():
        params = storage.calls[-1][2]
        if params["scope"] == "runtimes/default" and "db[postgres]" in params["features"]:
            raise HandlerError(
                ErrorCategory.CONFLICT, "ENV_CONFLICT", "db[postgres] clashes", "fix ENV_CONFLICT"
            )

    storage.hooks["storage.env_add"] = conflict
    name = ensure(d, "db[postgres]", "dataset").row.name
    assert name == auto_name({"db[postgres]", "dataset"})
    stop_a_remove(d, storage, name, trashed=True)
    e = refused(lambda: ensure(d, "db[postgres]", "dataset"), "RUNTIME_BEING_REMOVED")
    being_removed(e, name)
    assert storage.last("storage.env_add")["scope"] == "runtimes/default"  # tried first
    assert row("default").status == "ready"


def test_doctor_test_and_changes_by_hand_refuse_a_runtime_whose_remove_stopped(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    stop_a_remove(d, storage, "dev", trashed=False)
    calls = len(storage.calls)
    for op, params in [
        ("runtimes.doctor", {}),
        ("runtimes.test", {"plugin": "echo"}),
        ("runtimes.reset", {}),
        ("runtimes.reset", {"dry_run": True}),
        ("runtimes.install", {"features": ["dataset"]}),
        ("runtimes.install", {"features": ["dataset"], "dry_run": True}),
        ("runtimes.uninstall", {"features": ["db"]}),
        ("runtimes.create", {}),
    ]:
        being_removed(err(d.dispatch(op, name="dev", **params), "RUNTIME_BEING_REMOVED"), "dev")
    assert storage.calls[calls:] == []  # storage was never asked
    ok(d.dispatch("runtimes.remove", name="dev"))
    assert row("dev") is None and storage.trashed == [DEV]


def test_the_remove_report_says_how_to_have_the_runtime_again(d, storage):
    """storage restore refuses a runtime's scope (SCOPE_OWNED: only the runtimes module
    writes there), so the report offers no restore command: it says how to make the runtime
    again, with its features, its expiry and its packages."""
    ok(d.dispatch("runtimes.create", name="dev", features=["db", "dataset"], expires_after=7))
    marked = "idna; python_version >= '3.12'"
    ok(d.dispatch("runtimes.install", name="dev", package=["requests>=2.31", marked]))
    expires_at = (datetime.fromisoformat(BUILT_AT) + timedelta(days=7)).isoformat()
    assert (row("dev").built_at, row("dev").expires_at) == (BUILT_AT, expires_at)
    got = ok(d.dispatch("runtimes.remove", name="dev"))
    assert "restore" not in got
    install = f'toft runtimes install dev --package "requests>=2.31" --package "{marked}"'
    assert (
        "toft runtimes create dev --features dataset --features db --expires-after 7; then "
        f"{install} (--expires-after 7: the days it was made with)"
    ) in got["note"]
    # each package one word in a shell: double quotes paste into cmd.exe and PowerShell too
    assert shlex.split(install)[4:] == ["--package", "requests>=2.31", "--package", marked]
    ok(d.dispatch("runtimes.create", name="bare"))
    note = ok(d.dispatch("runtimes.remove", name="bare"))["note"]
    assert "toft runtimes create bare" in note and "install" not in note
    assert "--expires-after" not in note  # it had none
    # a row that keeps no build time: the days it had left, rounded up
    ok(d.dispatch("runtimes.create", name="left"))
    set_row("left", built_at=None, expires_at=ago(-2.5))
    note = ok(d.dispatch("runtimes.remove", name="left"))["note"]
    assert (
        "toft runtimes create left --expires-after 3 (--expires-after 3: the days it had "
        "left, rounded up)"
    ) in note
    ok(d.dispatch("runtimes.create", name="past"))  # none left: no expiry to give
    set_row("past", built_at=None, expires_at=ago(1))
    assert "--expires-after" not in ok(d.dispatch("runtimes.remove", name="past"))["note"]


def test_the_remove_note_quotes_a_bracketed_feature(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db[oracle]"]))
    note = ok(d.dispatch("runtimes.remove", name="dev"))["note"]
    again = note.split("make it anew: ", 1)[1].split(";")[0].split(" (")[0]
    assert shlex.split(again)[-2:] == ["--features", "db[oracle]"]


def test_remove_leaves_a_lock_folder_someone_holds_and_says_why(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    held = []
    folder = lock_folder("dev").path
    # another process takes a use lock as the change ends (its row is gone; it will fail)
    storage.hooks["storage.trash"] = lambda: held.append(
        core_locks.try_lock(folder / "use-other.lock")
    )
    got = ok(d.dispatch("runtimes.remove", name="dev"))
    try:
        assert row("dev") is None and got["trash_id"]
        assert folder.is_dir() and (folder / "use-other.lock").exists()
        assert "use-other.lock is held by a call or an open cursor" in got["note"]
        assert "runtimes gc" in got["note"]
    finally:
        core_locks.unlock(held[0])
    # the next gc deletes it
    ok(d.dispatch("runtimes.gc"))
    assert not folder.exists()


# -- gc -------------------------------------------------------------------------------------


def test_gc_removes_through_remove_and_skips_a_busy_runtime(make_d, storage):
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    for name in ("old", "auto-1a2b", "dev"):
        ok(d.dispatch("runtimes.create", name=name))
    set_row("old", status="expired", expires_at=ago(2))
    set_row("auto-1a2b", made_by="auto", last_used_at=ago(40))
    storage.sizes["runtimes/old"] = 1000
    storage.wheels = {"requests-2.32.3-py3-none-any.whl": (300, ("runtimes/old",), 40)}
    use = hold("auto-1a2b")
    try:
        res = d.dispatch("runtimes.gc")
        assert use.held
    finally:
        use.release()
    assert res.status is Status.PARTIAL
    got = res.report
    assert [(i["kind"], i["name"]) for i in got["items"]] == [
        ("runtime", "old"),
        ("wheel", "requests-2.32.3-py3-none-any.whl"),
    ]
    assert got["removed"] == 2 and got["bytes"] == 1300 and GC_NOTE in got["note"]
    (w,) = res.warnings
    assert w.code == "RUNTIME_BUSY" and "auto-1a2b" in w.message and "close" in w.hint
    assert storage.trashed == ["runtimes/old"] and row("old") is None
    assert artifact(d, "old") is None and storage.wheels == {}
    assert row("auto-1a2b") is not None and row("dev") is not None
    assert storage.last("storage.env_gc_store") == {"dry_run": False, "gone": (), "keep_days": 30}
    # once it is free, the next gc removes it
    got = ok(d.dispatch("runtimes.gc"))
    assert [i["name"] for i in got["items"]] == ["auto-1a2b"] and row("auto-1a2b") is None


def test_gc_keeps_a_runtime_used_after_it_looked(d, storage):
    """gc looks at each runtime again under its change lock: one a call used (or a reset
    rebuilt) since gc listed it stays."""
    for name in ("auto-a", "auto-b"):
        ok(d.dispatch("runtimes.create", name=name))
        set_row(name, made_by="auto", last_used_at=ago(40))
    storage.hooks["storage.trash"] = lambda: set_row("auto-b", last_used_at=ago(0))
    got = ok(d.dispatch("runtimes.gc"))
    assert [i["name"] for i in got["items"]] == ["auto-a"]
    assert row("auto-a") is None and row("auto-b") is not None
    assert storage.trashed == ["runtimes/auto-a"]


def test_gc_keeps_a_runtime_a_call_took_since_it_looked_without_waiting(make_d, storage):
    """A runtime a call took since gc listed it is kept as soon as gc holds its change lock,
    before it would wait for that call (busy_wait_s, then RUNTIME_BUSY). The wait is so short
    that one would end in RUNTIME_BUSY, a warning: the result says it never waited."""
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.01))
    for name in ("auto-a", "auto-b"):
        ok(d.dispatch("runtimes.create", name=name))
        set_row(name, made_by="auto", last_used_at=ago(40))
    taken = []

    def a_call_takes_auto_b():
        taken.append(hold("auto-b"))
        set_row("auto-b", last_used_at=ago(0))

    storage.hooks["storage.trash"] = a_call_takes_auto_b
    try:
        res = d.dispatch("runtimes.gc")
    finally:
        for use in taken:
            use.release()
    assert res.status is Status.SUCCESS and res.warnings == ()
    assert [i["name"] for i in res.report["items"]] == ["auto-a"] and row("auto-b") is not None


def test_gc_counts_a_runtime_removed_meanwhile_as_done(d, storage):
    """One that another process removed after gc listed it is gone, as gc wanted: no
    warning, and the result is no partial one."""
    for name in ("auto-a", "auto-b"):
        ok(d.dispatch("runtimes.create", name=name))
        set_row(name, made_by="auto", last_used_at=ago(40))

    def removed_meanwhile():
        with RuntimeCatalog.for_tenant(acme()) as cat:
            cat.delete("auto-b")

    storage.hooks["storage.trash"] = removed_meanwhile
    res = d.dispatch("runtimes.gc")
    assert res.status is Status.SUCCESS and res.warnings == ()
    assert [i["name"] for i in res.report["items"]] == ["auto-a"]
    assert not lock_folder("auto-b").path.exists()


def test_gc_keeps_the_runtime_of_an_archived_pipeline(d, storage):
    """An archived pipeline can be restored, so its runtime stays: gc removes a pipeline's
    runtime only when artifacts.get finds that pipeline no more."""
    pipelines(d)
    aid = ok(as_(d, "pipeline", "artifacts.register", type="pipeline", name="old"))["id"]
    ok(as_(d, "pipeline", "artifacts.set_status", id=aid, status="archived"))
    ok(d.dispatch("runtimes.create", name="pipeline-old"))
    set_row("pipeline-old", made_by="pipeline", made_for=f"pipeline:{aid}")
    assert ok(d.dispatch("runtimes.gc", dry_run=True))["items"] == []
    assert ok(d.dispatch("runtimes.gc"))["items"] == [] and row("pipeline-old") is not None


def test_gc_keeps_a_runtime_whose_pipeline_it_cannot_look_up_and_warns(d, storage):
    ok(d.dispatch("runtimes.create", name="pipeline-sales"))
    set_row("pipeline-sales", made_by="pipeline", made_for=f"pipeline:{new_id()}")
    # a newer toft migrated the artifacts catalog: this one can't read it
    with closing(sqlite3.connect(artifacts_catalog(), autocommit=True)) as con:
        con.execute("PRAGMA user_version = 999")
    for dry in (True, False):
        res = d.dispatch("runtimes.gc", dry_run=dry)
        assert res.status is Status.PARTIAL and res.report["items"] == []
        (w,) = res.warnings
        assert w.code == "CATALOG_TOO_NEW" and "pipeline-sales" in w.message
        assert "whether its pipeline is gone is unknown" in w.message and w.hint.startswith(
            "A newer toft migrated it: upgrade toft to open it."
        )
    assert row("pipeline-sales") is not None and storage.trashed == []


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    inputs: bool = True  # whether it looks at the tables they read, which gc needs none of


@pytest.mark.parametrize("unreadable", ["pipeline.list", "pipeline.load"])
def test_gc_keeps_an_expired_runtime_when_the_pipelines_can_t_be_read(d, storage, unreadable):
    """One of them may name it."""

    def read(operation: str) -> None:
        if operation == unreadable:
            raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_CORRUPT", "it is damaged", "mend")

    class List(Handler):
        name, module, params_cls, safety_tier = "pipeline.list", "pipeline", ListParams, "S0"

        def on_handle(self, request: Request) -> Outcome:
            assert request.params.inputs is False
            read(self.name)
            return Outcome(report={"pipelines": [{"name": "sales"}]})

    class Load(Handler):
        name, module, params_cls, safety_tier = "pipeline.load", "pipeline", NameParams, "S0"

        def on_handle(self, request: Request) -> Outcome:
            read(self.name)
            raise HandlerError(ErrorCategory.NOT_FOUND, "PIPELINE_NOT_FOUND", "it is gone")

    call = calling("pipeline", artifact_types=("pipeline",))
    d.register(dataclasses.replace(call, handlers=(*call.handlers, List, Load)))
    ok(d.dispatch("runtimes.create", name="dev"))
    set_row("dev", expires_at=ago(1))
    res = d.dispatch("runtimes.gc")
    assert res.status is Status.PARTIAL and res.report["items"] == []
    (w,) = res.warnings
    assert (w.code, w.hint) == ("CATALOG_CORRUPT", "mend") and row("dev") is not None
    assert "runtime dev is kept: whether a pipeline names it is unknown" in w.message


def test_gc_finishes_a_remove_that_stopped(d, storage):
    """A runtime a stopped remove left marked is one someone asked to remove: gc finishes it
    through remove, whether its folder went to the trash or not; the dry run lists it."""
    for name in ("dev", "half", "kept"):
        ok(d.dispatch("runtimes.create", name=name))
    storage.sizes["runtimes/half"] = 500
    stop_a_remove(d, storage, "dev", trashed=True)
    stop_a_remove(d, storage, "half", trashed=False)
    why = "a remove that did not finish"
    listed = [
        {"kind": "runtime", "name": "dev", "reason": why, "bytes": 0},
        {"kind": "runtime", "name": "half", "reason": why, "bytes": 500},
    ]
    dry = ok(d.dispatch("runtimes.gc", dry_run=True))
    assert [i for i in dry["items"] if i["kind"] == "runtime"] == listed
    assert row("dev").last_error_code == row("half").last_error_code == "REMOVING"
    got = ok(d.dispatch("runtimes.gc"))
    assert [i for i in got["items"] if i["kind"] == "runtime"] == listed
    assert row("dev") is None and row("half") is None and row("kept").status == "ready"
    assert storage.trashed == [DEV, "runtimes/half"]
    assert artifact(d, "dev") is None and artifact(d, "half") is None


def test_gc_removes_store_wheels_no_runtime_uses(d, storage):
    assert ok(d.dispatch("runtimes.gc")) == {
        "dry_run": False,
        "items": [],
        "kept": [],
        "lock_folders_kept": [],
        "bytes": 0,
        "removed": 0,
    }  # no runtime, no store: nothing to do
    ok(d.dispatch("runtimes.create", name="dev"))
    storage.wheels = {
        "pyarrow-26.0.1-py3-none-any.whl": (500, (DEV,), 40),
        "requests-2.32.3-py3-none-any.whl": (300, (), 40),  # fetched ahead, never used
    }
    dry = ok(d.dispatch("runtimes.gc", dry_run=True))
    assert dry["items"] == [
        {
            "kind": "wheel",
            "name": "requests-2.32.3-py3-none-any.whl",
            "reason": "no runtime uses it, fetched 40 days ago",
            "bytes": 300,
        }
    ]
    assert len(storage.wheels) == 2
    got = ok(d.dispatch("runtimes.gc"))
    assert got["removed"] == 1 and got["bytes"] == 300
    assert list(storage.wheels) == ["pyarrow-26.0.1-py3-none-any.whl"]
    assert "note" not in got  # no runtime went to the trash


def test_gc_says_when_the_store_could_not_be_cleaned(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    storage.fail["storage.env_gc_store"] = failure("STORE_BUSY", ErrorCategory.RESOURCE)
    res = d.dispatch("runtimes.gc")
    assert res.status is Status.PARTIAL
    (w,) = res.warnings
    assert w.code == "STORE_BUSY" and "package store was not cleaned" in w.message
    assert w.hint.startswith("fix STORE_BUSY")


def test_gc_keeps_the_wheels_fetched_within_keep_unused_days(make_d, storage):
    """A wheel no runtime uses stays until its last fetch is keep_unused_days old, so a fetch
    ahead of time, or the pytest wheels runtimes test fetched, survive a gc soon after."""
    d = make_d(runtimes=RuntimesConfig(keep_unused_days=7))
    ok(d.dispatch("runtimes.create", name="dev"))
    storage.wheels = {
        "pytest-8.3.4-py3-none-any.whl": (200, (), 2),  # runtimes test fetched it lately
        "requests-2.32.3-py3-none-any.whl": (300, (), 9),
    }
    dry = ok(d.dispatch("runtimes.gc", dry_run=True))
    assert storage.last("storage.env_gc_store")["keep_days"] == 7
    (item,) = dry["items"]
    assert item["name"] == "requests-2.32.3-py3-none-any.whl" and "9 days ago" in item["reason"]
    (kept,) = dry["kept"]
    assert (kept["kind"], kept["name"]) == ("wheel", "pytest-8.3.4-py3-none-any.whl")
    assert "2 days ago" in kept["reason"] and "kept 7 days" in kept["reason"]
    assert dry["bytes"] == 300 and "kept" in plain(dry)
    got = ok(d.dispatch("runtimes.gc"))
    assert got["removed"] == 1 and [k["name"] for k in got["kept"]] == [kept["name"]]
    assert list(storage.wheels) == ["pytest-8.3.4-py3-none-any.whl"]


def test_gc_deletes_the_lock_folders_of_runtimes_that_are_gone(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    ghost = lock_folder("ghost")
    with locks.for_change(ghost, wait_s=1):
        pass  # made, then let go: a runtime removed while its folder was held
    held = locks.for_change(lock_folder("busy"), wait_s=1)  # one being made right now
    try:
        got = ok(d.dispatch("runtimes.gc"))
        assert not ghost.path.exists() and lock_folder("busy").path.is_dir()
        assert lock_folder("dev").path.is_dir()  # a runtime that exists keeps its folder
        # the one that stays is in the report, with why: the next gc tries again
        assert got["lock_folders_kept"] == [
            {"name": "busy", "reason": "another process holds its change lock"}
        ]
    finally:
        held.release()
    assert ok(d.dispatch("runtimes.gc"))["lock_folders_kept"] == []
    assert not lock_folder("busy").path.exists()


# -- the fakes answer like the real storage -----------------------------------------------------


OLD_WHEEL, YOUNG_WHEEL = "old-1.0-py3-none-any.whl", "young-1.0-py3-none-any.whl"


def fill_the_real_store() -> None:
    """In real storage's folders: two wheels no runtime uses, one fetched 40 days ago (gc
    deletes it) and one today (gc keeps it), and an env_test log of runtime dev."""
    store = acme().root / "files" / "runtimes" / "store"
    (store / "wheels").mkdir(parents=True, exist_ok=True)
    records = {}
    for name, days in ((OLD_WHEEL, 40), (YOUNG_WHEEL, 0)):
        (store / "wheels" / name).write_bytes(b"12345")
        at = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
        records[name] = wheels.StoreWheel("ab" * 32, 5, users=(DEV, "runtimes/x"), fetched_at=at)
    (store / wheels.STORE_TOML).write_text(wheels.store_text(records), encoding="utf-8")
    logs = acme().temp / "envs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "test-dev-echo.log").write_text("1 failed", encoding="utf-8")


def shape(value):
    """A report's keys and value types, all the way down (a list: its first item's); a
    `str` enum is a str."""
    if isinstance(value, Mapping):
        return {k: shape(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [shape(v) for v in value[:1]]
    return "str" if isinstance(value, str) else type(value).__name__


class _AsRuntimes(Handler):
    name = "runtimes.call_through"
    module = "runtimes"
    params_cls = CallParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        got = self.context.dispatch(request.params.op, **request.params.args)
        return Outcome(report=got.report)


def test_the_fake_trash_and_store_gc_answer_like_the_real_ones(tenant, storage):
    """The fake storage's trash and env_gc_store reports have the real ones' keys and value
    types, down to the items of their lists (the wheels gc deletes and keeps, the test logs a
    trash clears), so a change to storage's reports breaks this test, not only the module in
    use."""
    storage.wheels = {OLD_WHEEL: (5, (DEV,), 40), YOUNG_WHEEL: (5, (DEV,), 0)}
    reports = []
    for spec in (STORAGE, fake_storage(storage)):
        with Dispatcher(tenant, {}, NullRunStore()) as disp:
            disp.register(spec)
            disp.register(ModuleSpec("runtimes", ModuleConfig, (_AsRuntimes,)))

            def as_runtimes(op: str, disp=disp, **args) -> dict:
                got = disp.dispatch("runtimes.call_through", op=f"storage.{op}", args=args)
                return ok(got)

            as_runtimes("create", scope=STORE, kind="store")
            as_runtimes("create", scope=DEV, kind="runtime")
            if spec is STORAGE:
                fill_the_real_store()
            reports.append(
                [
                    as_runtimes("trash", scope=DEV, dry_run=True),
                    as_runtimes("trash", scope=DEV),
                    as_runtimes("env_gc_store", dry_run=True, keep_days=30),
                    as_runtimes("env_gc_store", keep_days=30),
                ]
            )
    real = reports[0]
    assert real[0]["test_logs"] == ["test-dev-echo.log"]  # each list has an item to compare
    assert [w["wheel"] for w in real[2]["wheels"]] == [OLD_WHEEL]
    assert [w["wheel"] for w in real[2]["kept"]] == [YOUNG_WHEEL]
    for real_report, fake_report in zip(*reports, strict=True):
        assert shape(fake_report) == shape(real_report)
