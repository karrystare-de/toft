"""What an operation says when it sets `reads_only`: it changes nothing, so it may run with
recording off (`Dispatcher.read`, the console's page loads). Each one that says so is run here,
over a level that has something of everything, and nothing in the home may differ after it."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from toft.core.ages import stamp
from toft.core.config import ModuleConfig
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import (
    Dispatcher,
    Handler,
    ModuleSpec,
    NullRunStore,
    Opener,
    Outcome,
    Request,
    sealing,
)
from toft.modules import MODULES
from toft.session import Session, TenantCommands
from toft.sessions.catalog import JobRecord
from toft.storage import MODULE as STORAGE
from toft.testing import add_profile
from toft_day import show as day
from toft_db.catalog import Load, Named, NamesCatalog, Whose
from toft_db.names import points_at

from .conftest import job_starter, watched

# each operation that sets `reads_only`, with params that make it read what the level has:
# {artifact} is one of its artifacts, {document} a document, {design} one that is a design, {task}
# a task, {query} a query, {run} a run that ended, {job} one that runs
CASES: dict[str, dict[str, Any] | str] = {
    "artifacts.away": {"type": "task"},
    "artifacts.carried": {"ids": ["{artifact}"]},
    "artifacts.has": {"ids": ["{artifact}"]},
    "artifacts.copies": {},
    "artifacts.counts": {"level": "all", "tags": ["star"]},
    "artifacts.find": {"text": "raw", "status": "all", "level": "all", "wide": True},
    "artifacts.get": {"id": "{artifact}"},
    "artifacts.graph": {"id": "{artifact}", "depth": 2},
    "artifacts.drafts": {"save": "artifacts.describe"},
    "artifacts.graph_filters": {},
    "artifacts.linkable": {"text": "raw"},
    "artifacts.near_names": {"names": ["raw"]},
    "artifacts.linked": {"ids": ["{artifact}"]},
    "artifacts.mentioned": {
        "texts": {"{document}": ["raw", "Plan#x"]},
        "as_if": {"{artifact}": "x"},
    },
    "artifacts.mentioning": {"ids": ["{artifact}"]},
    "artifacts.marks": {"ids": ["{artifact}"]},
    "artifacts.named": {"ids": ["{artifact}", "01MAENN4PR486KWMXGZ5NGHNR0"]},
    "artifacts.names": {},
    "artifacts.needs_runs": {},
    "artifacts.pages": {},
    "artifacts.recent": {},
    "artifacts.visits": {},
    "artifacts.related": {"id": "{artifact}", "depth": 2},
    "artifacts.saved": {"counted": True},
    "artifacts.screen": {"screen": "runs"},
    "artifacts.search": {"text": "raw", "part": True, "wide": True},
    "artifacts.typed": {"save": "artifacts.describe", "of": "{artifact}"},
    "artifacts.types": {},
    "artifacts.undoable": {},
    "artifacts.unfinished": {"id": "{design}"},
    "artifacts.whereabouts": {"id": "{artifact}"},
    "backup.doctor": {},
    "backup.list": {},
    "dataset.columns": {"tables": ["sales.orders", "sales.gone"]},
    "dataset.facts": {"tables": ["sales.orders", "sales.gone"]},
    "dataset.history": {"table": "sales.orders"},
    "dataset.contracts": {},
    "dataset.needs_runs": {},
    "dataset.newest": {"tables": ["sales.orders", "sales.orders@0", "sales.gone"]},
    "dataset.rule_query": {"table": "sales.orders", "place": 1, "checked_as": "{checked}"},
    "dataset.show": {"table": "sales.orders"},
    "dataset.tables": {},
    "dataset.whereabouts": {"ids": ["{artifact}"]},
    "day.needs_runs": {},
    "db.needs_runs": {},
    "day.show": {"wide": True, "parts": [*day.PARTS, *day.NAMED]},
    "day.undoable": {},
    "day.unseen": {},
    "day.week": {"wide": True},
    "db.connector_schema": {"platform": "oracle"},
    "db.names": {"profile": "app"},
    "db.object_names": {"profile": "app"},
    "db.screen": {"sql": "SELECT 1", "platform": "oracle"},
    "db.whose_names": "a child of db.load_names, which the plugin's own tests run",
    "docs.backlinks": {"of": "{document}", "sources": ["{document}"]},
    "docs.unlinked": {"of": "{document}"},
    "docs.daily_days": {},
    "docs.daily_lines": {},
    "docs.daily_show": {},
    "docs.design_list": {"stages": ["captured", "archived"], "sort": "checklist"},
    "docs.design_show": {"doc": "{design}"},
    "docs.diff": {"doc": "{document}"},
    "docs.broken_links": {"doc": "{document}"},
    "docs.first_lines": {"doc": "{document}"},
    "docs.kinds": {},
    "docs.library_list": {"status": "all"},
    "docs.library_show": {"file": "{library_file}"},
    "docs.library_look": {"path": "{file}"},
    "docs.library_open": {"file": "{library_file}"},
    "docs.library_plan": {"files": [{"name": "paper.txt", "bytes": 5}]},
    "docs.library_shown": {"doc": "{document}", "links": ["![[a.pdf]]"]},
    "docs.library_text": {"file": "{library_file}"},
    "docs.library_uses": {"files": ["{library_file}"], "sentences": True},
    "docs.list": {"status": "all", "tags": ["star"]},
    "docs.needs": {"ids": ["{document}"], "for_someone": True},
    "docs.out": {"ids": ["{document}"], "for_someone": True},
    "docs.review": {},
    "docs.search": {"text": "two", "part": True},
    "docs.settings": {},
    "docs.show": {"doc": "{document}"},
    "docs.template_show": {"template": "decision"},
    "docs.template_versions": {"template": "decision"},
    "docs.templates": {},
    "docs.undo_refused": {
        "restore": ["{document}"],
        "restore_files": ["{library_file}"],
        "kinds": {"{document}": "note"},
    },
    "docs.undoable": {},
    "docs.unfinished": {"id": "{design}"},
    "docs.versions": {"doc": "{document}"},
    "docs.whereabouts": {"ids": ["{document}"]},
    "docs.written": {"first": "2026-12-01", "last": "2026-12-31"},
    "httpapi.connector_schema": {"platform": "http"},
    "inbox.list": {},
    "inbox.read": {"text": "Call Anna fri #oracle", "keep": ["fri"]},
    "inbox.undoable": {},
    "mail.connector_schema": {"platform": "owa"},
    "notebook.list": {},
    "notebook.reach": {},
    "parcel.half": {"folder": "{parcels}", "file": f".{'0' * 26}.toft-part"},
    "parcel.look": {"file": "{parcel}"},
    "parcel.plan": {"things": ["{document}"], "for_whom": "me"},
    "parcel.undoable": {},
    "pipeline.dates": {"name": "daily"},
    "pipeline.diff": {"name": "daily", "a": 1, "b": 2},
    "pipeline.doctor": {},
    "pipeline.list": {},
    "pipeline.load": {"name": "daily"},
    "pipeline.named": {"document": {"steps": [{"op": "lake", "args": {"table": "raw.a"}}]}},
    "pipeline.names_profile": {"profile": "app"},
    "pipeline.needs_runs": {},
    "pipeline.new_look": {"name": "daily_2", "table": "raw.b"},
    "pipeline.overview": {},
    "pipeline.ran_queries": {"last": 5},
    "pipeline.runs": {"name": "daily"},
    "pipeline.show": {"name": "daily"},
    "pipeline.uses": {"table": "raw.b"},
    "query.binds": {"sql": "SELECT :x", "engine": "sqlite"},
    "query.reads": {"table": "sales.orders"},
    "query.compare": {"name": "orders", "sql": "SELECT 1"},
    "query.diff": {"name": "orders", "a": 1, "b": 1},
    "query.drafts": {},
    "query.list": {"wide": True},
    "query.needs_runs": {},
    "query.overview": {},
    "query.search": {"text": "raw", "part": True, "wide": True},
    "query.show": {"name": "orders"},
    "query.typed": {"of": "{query}"},
    "query.values": {"of": "{query}"},
    "runs.cancellable": {},
    "runs.counts": {"all": True},
    "runs.kept": {"run_id": "{run}"},
    "runs.latest": {"operations": ["query.save"], "key": "id"},
    "runs.ran": {"operations": ["query.fetch_many"], "last": 5, "of": ["orders"]},
    "runs.list": {"all": True, "wide": True},
    "runs.ended": {"since": "1h"},
    "runs.failures": {"since": "3d"},
    "runs.log": {"run_id": "{job}"},
    "runs.log_find": {"run_id": "{job}", "text": "a"},
    "runs.names_profile": {"profile": "app"},
    "runs.preset_show": {"name": "raw"},
    "runs.makers": {"runs": ["{run}"]},
    "runs.named": {"ids": ["{run}"]},
    "runs.presets": {},
    "runs.recent": {},
    "runs.show": {"run_id": "{run}"},
    "runs.touching": {"artifacts": {"one": ["{artifact}"]}},
    "runtimes.conflicts": "a child of pipeline.save, which its own tests run",
    "runtimes.refusals": "a child of pipeline.doctor, which its own tests run",
    "runtimes.explain": {
        "operation": "db.fetch_one",
        "params": {"profile": "app", "sql": "SELECT 1"},
    },
    "runtimes.overview": {},
    "runtimes.show": "one there is, and none, in tests/unit/runtimes/test_overview.py",
    "runtimes.whereabouts": {"names": ["default"]},
    "sessions.jobs": {"token": "{session}"},
    "sessions.list": {},
    "sessions.notebooks": {"names": ["orders.ipynb"]},
    "sessions.waiting_jobs": {},
    "sessions.running_job": "a child of runs.show, runs.log and runs.log_find",
    "storage.browse": {"scope": "raw"},
    "storage.contents": {"scope": "raw"},
    "storage.env_status": "a child of runtimes.explain, which another test runs",
    "storage.list": {},
    "storage.project_files": {"scope": "work/fx"},
    "storage.project_look": {"scope": "work/fx"},
    "storage.project_place": {"scope": "work/fy"},
    "storage.projects": {},
    "storage.projects_git": {},
    "storage.context_choices": "what completion asks: storage's own tests run it",
    "storage.copy_limits": "a child of docs.library_plan",
    "storage.names_profile": {"profile": "app"},
    "storage.needs_runs": {},
    "storage.read_path": "a child of query.show and query.diff",
    "storage.show": {"scope": "raw", "size": True},
    "storage.since_made": "a child of docs.start_project and docs.undo",
    "storage.trash_list": {},
    "storage.trash_place": {"trash_id": "{trashed}"},
    "storage.whereabouts": {"ids": ["{artifact}"]},
    "tenant.list": {},
    "tenant.overview": "through a gateway, by itself: tests/unit/test_overview.py",
    "tenant.elsewhere": "a child, through one too: tests/unit/tenants/test_elsewhere.py",
    "tenant.week": "the same: tests/unit/test_week.py",
    "tenant.made_from": {"id": "{artifact}"},
    "tenant.personal_things": {"typed": "personal:"},
    "tenant.promote_kinds": {},
    "tenant.settings": {"name": "acme"},
    "tenant.show": {"name": "acme"},
    "toolkit.connector_schema": {"platform": "netpath"},
    "toolkit.list": {"kind": "utility", "ready": True},
    "toolkit.zip_open": {"zip": "{zip}"},
    "toolkit.zip_sizes": {"name": "sqlite"},
    "toolkit.zips": {},
    "transfer.connector_schema": {"platform": "sftp"},
    "vault.asks": {"platform": "sqlite", "name": "new"},
    "vault.copied": {},
    "vault.check_settings": {"settings": {"host": "db1"}},
    "vault.forms": {},
    "vault.list": {},
    "vault.needs_runs": {},
    "vault.named_by": {"name": "app"},
    "vault.overview": {},
    "vault.platforms": {},
    "vault.whereabouts": {"ids": ["{artifact}"]},
    "vault.resolve": "a child of runtimes.explain",
    "vault.holds_secret": "a child of query.remember, whose own tests ask it",
    "vault.show": {"name": "app"},
    "vault.secrets_here": "a child of backup.restore, whose dry run its own tests run",
    "work.counts": {},
    "work.initiative_counts": {},
    "work.initiative_names": {},
    "work.initiative_show": {"initiative": "{initiative}"},
    "work.initiative_things": {"initiative": "{initiative}"},
    "work.initiatives": {"archived": True},
    "schedule.free": {"when": "month", "length": "30 min"},
    "schedule.list": {"when": "2026-12-01..2027-01-31", "title": "raw"},
    "schedule.names": {},
    "schedule.read": {"entry": "{entry}", "every": True, "on": "2026-12-31", "day": "fri"},
    "schedule.set_aside": {"tasks": ["{task}"]},
    "schedule.show": {"entry": "{entry}"},
    "schedule.undoable": {},
    "schedule.unplanned": {"when": "2031-01-31"},
    "work.initiatives_of": {"things": ["{task}", "{artifact}"]},
    "work.list": {"status": "all", "due": "2026-12-01..2031-01-31", "title": "raw"},
    "work.made_for": "a child of docs.make_task: work's test_create_for.py runs it",
    "work.names": {},
    "work.read_line": {"line": "Load raw again fri !high #raw", "keep": ["fri"]},
    "work.search": {"text": "raw", "part": True},
    "work.show": {"task": "{task}"},
    "work.add_refused": {"line": "Load raw again fri", "description": "x"},
    "work.undo_refused": {"run_ids": ["{task_made_by}"], "but": ["{artifact}"]},
    "work.undoable": {},
    "work.unfinished": {},
}
TOLD_FOR = "a child of tenant.overview, for every module at once: tests/unit/test_overview.py"
CASES |= {m.tally.operation: TOLD_FOR for m in MODULES if m.tally is not None}
# where a module keeps what its changes replaced, for the hour that each can be undone in
KEPT_FOR_UNDO = {
    "artifacts": "changes", "day": "changes", "docs": "design_changes", "inbox": "changes",
    "schedule": "changes", "work": "changes",
}  # fmt: skip
MARKED = {h.name: h for m in MODULES for h in m.handlers if h.reads_only}


@contextmanager
def filled_level(folder: Path) -> Iterator[dict[str, str]]:
    """Tenant acme with artifacts, runs, a saved query, a preset, a document with two versions
    and a draft, today's daily log, a design with a baseline and a ticked line, a library file, a
    task that repeats and has a subtask, an initiative, a meeting that repeats, a backup, a job that
    runs and an open session; the ids that CASES name. No change of it can be undone any more, and
    what each replaced is still there. All of it is in `folder`, TOFT_HOME too (`use_level_in`)."""
    with pytest.MonkeyPatch.context() as mp, watched() as watch:
        use_level_in(folder, mp)
        mp.setattr(sealing, "LOG2_N", min(sealing.LOG2_N_ACCEPTED))  # a quick export
        with filling(folder, job_starter(folder, watch)) as ids:
            yield ids


def use_level_in(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOFT_HOME", str(folder / "toft_home"))
    monkeypatch.setenv("TOFT_BACKUP_DIR", str(folder / "toft_backups"))


@pytest.fixture(scope="module")
def read_level(tmp_path_factory) -> Iterator[tuple[Path, dict[str, str]]]:
    """The level that `test_it_changes_nothing` reads, made once (it takes a second or two) as
    each case holds that it is as it was: so the next one finds it as it was made. After the last,
    all of it still is."""
    folder = tmp_path_factory.mktemp("read")
    with filled_level(folder) as ids:
        made = contents()
        yield folder, ids
        assert contents() == made


@pytest.fixture
def level(read_level, monkeypatch) -> dict[str, str]:
    folder, ids = read_level
    use_level_in(folder, monkeypatch)
    return ids


@pytest.fixture(scope="module")
def other_level(tmp_path_factory) -> Iterator[Path]:
    """One more, for the tests that open a session, which changes it."""
    folder = tmp_path_factory.mktemp("other")
    with filled_level(folder):
        yield folder


@contextmanager
def filling(folder: Path, start_job: Callable[[Session], JobRecord]) -> Iterator[dict[str, str]]:
    with TenantCommands() as commands:
        commands.dispatch("tenant.create", name="acme").raise_for_error()
        words = {"name": "acme", "words": ["Contoso"]}
        commands.dispatch("tenant.set_promote_words", **words).raise_for_error()
    with Session("acme", opened_by="script") as s:
        made = s.dispatch("storage.create", scope="raw", kind="folder").raise_for_error()
        s.dispatch("artifacts.tag", id=made.artifacts[0], tags=["star"]).raise_for_error()
        s.dispatch("storage.create", scope="sales", kind="lake").raise_for_error()
        rows = pa.table({"id": [1, 2]})
        s.dispatch("dataset.write", rows, table="sales.orders").raise_for_error()
        half = {"save": "artifacts.describe", "of": made.artifacts[0], "texts": {"text": "half"}}
        s.dispatch("artifacts.draft", **half).raise_for_error()
        noted = {"table": "sales.orders", "note": "One row an order."}
        s.dispatch("dataset.annotate", **noted).raise_for_error()
        ruled = {"table": "sales.orders", "rules": [{"type": "not_null", "column": "id"}]}
        s.dispatch("dataset.contract", **ruled).raise_for_error()
        promised = s.dispatch("dataset.show", table="sales.orders").raise_for_error().report
        saved = {"name": "orders", "sql": "SELECT * FROM raw", "engine": "sqlite"}
        query = s.dispatch("query.save", **saved).raise_for_error().artifacts[0]
        s.dispatch("query.draft", of=query, sql="SELECT 'half").raise_for_error()
        s.dispatch("query.remember", of=query, profile="app", size=50).raise_for_error()
        s.dispatch("storage.create", scope="work/fx", kind="project").raise_for_error()
        app = add_profile(s, "app", "sqlite", settings={"path": str(folder / "app.db")})
        whose, orders = Whose(app["id"], points_at(app)), Named("main", True, "orders", "table")
        names = Load(whose, "2026-12-28T09:00:00.000+00:00", None, False, 0, [[orders]])
        with NamesCatalog.for_tenant(s.context) as cat:  # as a job of db.load_names does
            assert cat.keep(names, whose) is None
        for table in ("raw.a", "raw.b"):
            read = {"op": "lake", "args": {"table": table}}
            pipeline = {"schema_version": 1, "name": "daily", "steps": [read]}
            s.dispatch("pipeline.save", document=pipeline).raise_for_error()
        assert not s.dispatch("pipeline.run", name="daily").ok  # a run, for its row
        call = {"name": "raw", "operation": "storage.show", "params": {"scope": "raw"}}
        s.dispatch("runs.preset_save", **call).raise_for_error()
        s.dispatch("docs.template_save", template="decision", text="## Why").raise_for_error()
        doc = s.dispatch("docs.new", title="Plan", tags=["star"]).raise_for_error().artifacts[0]
        s.dispatch("docs.save", doc=doc, text="two").raise_for_error()
        edit = s.dispatch("docs.show", doc=doc).raise_for_error().report["edit"]
        s.dispatch("docs.draft", id=doc, text="three", base=edit).raise_for_error()
        s.dispatch("docs.daily").raise_for_error()
        design = {"title": "Extract", "template": "data pipeline", "derived_from": doc}
        made_design = s.dispatch("docs.new", **design).raise_for_error().artifacts[0]
        s.dispatch("docs.design_tick", doc=made_design, line=1).raise_for_error()
        s.dispatch("docs.design_baseline", doc=made_design).raise_for_error()
        paper = folder / "paper.txt"
        paper.write_text("four", "utf-8")
        added = s.dispatch("docs.library_add", file=str(paper)).raise_for_error()
        s.dispatch("docs.new", title="By it", text="![[paper.txt]]").raise_for_error()
        task = {"title": "Load raw", "due": "2031-01-06", "repeat": "weekly"}
        created = s.dispatch("work.create", **task).raise_for_error()
        made_task = created.artifacts[0]
        s.dispatch("work.create", title="Ask for it", parent=made_task).raise_for_error()
        larger = {"name": "Raw", "goal": "All of raw is loaded."}
        billing = s.dispatch("work.initiative_create", **larger).raise_for_error().artifacts[0]
        inside = {
            "initiative": billing,
            "things": [made_task, made.artifacts[0], f"run:{made.run_id}"],
        }
        s.dispatch("work.initiative_link", **inside).raise_for_error()
        s.dispatch("inbox.capture", text="Call Anna").raise_for_error()
        meeting = {"title": "Raw review", "day": "2026-12-24", "at": "14:30", "repeat": "weekly"}
        entry = s.dispatch("schedule.create", **meeting).raise_for_error().artifacts[0]
        one_day = {"entry": entry, "on": "2026-12-31", "at": "10:00"}
        s.dispatch("schedule.update", **one_day).raise_for_error()
        failed = s.dispatch("docs.archive", doc="no such document")
        s.dispatch("day.seen", runs=[failed.run_id]).raise_for_error()
        s.dispatch("storage.create", scope="old", kind="folder").raise_for_error()
        trashed = s.dispatch("storage.trash", scope="old").raise_for_error().report["trash_id"]
        s.dispatch("backup.create", passphrase="a passphrase").raise_for_error()
        zipped = s.dispatch("toolkit.zip", name="sqlite", size="slim").raise_for_error().report
        parcels = folder / "parcels"
        parcels.mkdir()
        going = {"things": [doc], "for_whom": "me", "to": str(parcels)}
        parcel = s.dispatch("parcel.export", **going).raise_for_error().report["file"]
        hours_later()
        job = start_job(s)
        ids = {"artifact": made.artifacts[0], "document": doc, "task": made_task}
        ids |= {"query": query, "design": made_design, "entry": entry}
        ids |= {"initiative": billing, "task_made_by": created.run_id, "zip": zipped["id"]}
        ids["checked"] = promised["contract"]["checked_as"]
        ids |= {"library_file": added.artifacts[0], "file": str(paper), "trashed": trashed}
        ids |= {"parcels": str(parcels), "parcel": parcel}
        yield ids | {"run": made.run_id, "job": job.run_id, "session": str(s.token)}


def hours_later() -> None:
    """The changes so far as if they were made before the hour that each can be undone in."""
    acme = TenantContext.at(toft_home(), "acme")
    then = stamp(datetime.now(UTC) - timedelta(hours=3))
    for module, table in KEPT_FOR_UNDO.items():
        with closing(sqlite3.connect(acme.catalog_path(module))) as db, db:
            assert db.execute(f"UPDATE {table} SET made_at = ?", (then,)).rowcount


def contents() -> dict[str, Any]:
    """Every file of the home: a database as its rows, so that opening it is no change; and of
    the backups, which nothing opens."""
    home, backups = toft_home(), Path(os.environ["TOFT_BACKUP_DIR"])
    kept = [p for p in backups.rglob("*") if p.is_file()]
    found: dict[str, Any] = {str(p): p.read_bytes() for p in kept}
    for path in sorted(p for p in home.rglob("*") if p.is_file()):
        name = path.relative_to(home).as_posix()
        if path.suffix == ".sqlite":
            with closing(sqlite3.connect(path)) as db:
                found[name] = list(db.iterdump())
        elif path.suffix == ".lock":  # empty; Windows lets only its holder read it
            found[name] = None
        elif not name.endswith((".sqlite-wal", ".sqlite-shm")):
            found[name] = path.read_bytes()
    return found


def filled(value: Any, ids: dict[str, str]) -> Any:
    if isinstance(value, list):
        return [filled(v, ids) for v in value]
    if isinstance(value, dict):
        return {filled(k, ids): filled(v, ids) for k, v in value.items()}
    return value.format(**ids) if isinstance(value, str) else value


def test_each_operation_that_says_it_only_reads_has_a_case_here():
    assert sorted(CASES) == sorted(MARKED), "run a new one here: does it change nothing?"


@pytest.mark.parametrize("operation", [n for n, given in CASES.items() if isinstance(given, dict)])
def test_it_changes_nothing(level, operation):
    # as a page of the console asks, which alone may ask some; the tenant commands without a tenant
    acme = TenantContext.at(toft_home(), "acme") if MARKED[operation].needs_tenant else None
    page = Opener(kind="console", typed=True)
    with Dispatcher(acme, {}, NullRunStore(), session_id=new_id(), opener=page) as d:
        for spec in MODULES:
            d.register(spec)
        before = contents()
        params = {k: filled(v, level) for k, v in CASES[operation].items()}
        d.read(operation, **params).raise_for_error()
        assert contents() == before
    assert len(before) > 3


class LookAtRuntime(Handler):
    """Make a runtime's scope as the runtimes module does, and look at it with recording off."""

    name = "runtimes.look"
    module = "runtimes"
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        for scope, kind in (("runtimes/store", "store"), ("runtimes/dev", "runtime")):
            self.context.dispatch("storage.create", scope=scope, kind=kind)
        before = contents()
        seen = self.context.read("storage.env_status", scope="runtimes/dev")
        assert contents() == before
        return Outcome(report={"built": seen.report["built"]})


def test_a_look_at_a_runtime_changes_nothing():
    with TenantCommands() as commands:
        commands.dispatch("tenant.create", name="acme").raise_for_error()
    with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        d.register(ModuleSpec("runtimes", ModuleConfig, (LookAtRuntime,)))
        assert d.dispatch("runtimes.look").raise_for_error().report["built"] is False


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("artifacts.doctor", {"repair": True}),
        ("artifacts.doctor", {}),
        ("artifacts.keep_screen", {"screen": "runs", "changed": {}}),
        ("artifacts.views", {}),
        ("artifacts.visit", {"page": "runs"}),
        ("notebook.stop", {}),
        ("sessions.finish", {"token": "x"}),
        ("storage.open", {"scope": "raw"}),
        ("storage.lint", {"scope": "raw"}),
        ("storage.test", {"scope": "raw"}),
    ],
)
def test_an_s0_operation_that_may_change_something_is_refused(
    other_level, monkeypatch, operation, params
):
    """Their tier says only how much they may break; each ends, repairs or starts something."""
    use_level_in(other_level, monkeypatch)
    with Session("acme") as s:
        before = len(s.read("runs.list", all=True, limit=1000).report["runs"])
        (error,) = s.read(operation, **params).errors
        assert error.code == "NOT_A_READ" and operation in error.message
        assert len(s.read("runs.list", all=True, limit=1000).report["runs"]) == before
