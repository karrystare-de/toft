"""Who keeps the id of a run, and what each needs of it (the design, "Cleaning up run history"): the
list that `runs.gc` goes by. A column that is not in it, or one of a new module's, fails here until
somebody says what it needs; and what the pages show is the same before and after a clean-up."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts.catalog import ArtifactCatalog
from toft.console.screens.queries import FETCHES
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.dispatch.needed_runs import NEEDS_RUNS, NeedsRuns
from toft.modules import MODULES
from toft.runs.catalog import RunCatalog
from toft.session import Session
from toft.storage.catalog import OutdatedThen, StorageCatalog, TaskResult
from toft_query.runs_needed import FETCHES as OF_QUERIES
from toft_schedule import clock

from .runs.test_cleaning import aged
from .test_module_catalogs import CATALOGS
from .test_reads_only import CASES, MARKED, filled, filled_level, use_level_in

HISTORY = "run history's own: it goes and stays with its run"
UNDO = "its key alone, for an undo within the hour, which `runs.gc` never comes to"
KEY = "its key alone: the module asks run history nothing about it"
NEEDED = "`<module>.needs_runs` tells it"
KEPT: dict[str, str] = {
    "artifacts.changes.run_id": UNDO,
    "artifacts.drafts.run_id": NEEDED,
    "artifacts.links.target": NEEDED,  # `run:ID`
    "day.changes.run_id": UNDO,
    "day.seen.by_run": UNDO,
    "day.seen.run_id": "a run that need not show again: when it is gone, it doesn't",
    "day.ticks.line_run": UNDO,
    "day.ticks.run_id": UNDO,
    "day.ticks.task_run": UNDO,
    "day.weeks.run_id": UNDO,
    "docs.carried.run_id": KEY,
    "docs.carried.undoes": KEY,
    "docs.design_changes.run_id": UNDO,
    "docs.kept_changes.run_id": UNDO,
    "docs.question_ticks.run_id": KEY,
    "docs.question_ticks.undoes": KEY,
    "docs.starts.held_by": KEY,
    "docs.starts.run_id": KEY,
    "inbox.changes.run_id": UNDO,
    "inbox.changes.steps": UNDO,
    "pipeline.runs.run_id": NEEDED,
    "runs.logs.run_id": HISTORY,
    "runs.runs.handed_by": HISTORY,
    "runs.runs.id": HISTORY,
    "runs.runs.parent_run_id": HISTORY,
    "runs.runs.params_json": "a call's own words: an undo's `run_id` keeps the two together",
    "runs.runs.rerun_of": "nothing: who follows it reads RUN_NOT_FOUND, and why",
    "runs.runs.result_json": "a report's own words, which nothing follows",
    "runs.touched.run_id": HISTORY,
    "schedule.begun.run_id": KEY,
    "schedule.changes.run_id": UNDO,
    "schedule.changes.what": UNDO,
    "schedule.entries.edit": "it is only compared: another change came between, or none did",
    "sessions.jobs.run_id": "a job nobody was told the end of: its run has none, so it stays",
    "storage.project_outdated.run_id": NEEDED,
    "storage.project_results.run_id": NEEDED,
    "work.begun.run_id": KEY,
    "work.changes.run_id": UNDO,
    "work.changes.what": UNDO,
}
# modules that keep no id of what they need: they ask run history for the last run of each thing
ASK_HISTORY = {"dataset", "day", "query", "vault"}
NAMES_A_RUN = re.compile(r"(^|_)runs?(_ids?)?$|^handed_by$|^rerun_of$")
AN_ID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")


def columns(path: Path) -> Iterator[tuple[str, str]]:
    with closing(sqlite3.connect(path)) as db:
        tables = "SELECT name FROM sqlite_schema WHERE type = 'table' AND sql NOT LIKE '%VIRTUAL%'"
        for (table,) in db.execute(tables).fetchall():
            for column in db.execute("SELECT name FROM pragma_table_info(?)", (table,)):
                yield table, column[0]


def test_each_column_that_names_a_run_is_in_the_list(tmp_path):
    found = set()
    for module, cls in CATALOGS.items():
        with cls(tmp_path / f"{module}.sqlite") as catalog:
            pass
        found |= {
            f"{module}.{table}.{column}"
            for table, column in columns(catalog.path)
            if NAMES_A_RUN.search(column)
        }
    others = {name for name in KEPT if not NAMES_A_RUN.search(name.rpartition(".")[2])}
    assert found == set(KEPT) - others, "what does a new one need of its run, once that is old?"


def test_a_module_that_needs_runs_can_be_asked():
    needs = {name.partition(".")[0] for name, why in KEPT.items() if why == NEEDED} | ASK_HISTORY
    asks = {h.name: h for m in MODULES for h in m.handlers if h.name.endswith(f".{NEEDS_RUNS}")}
    assert set(asks) == {f"{module}.{NEEDS_RUNS}" for module in needs}
    assert all(issubclass(handler, NeedsRuns) for handler in asks.values())


@pytest.fixture(scope="module")
def made(tmp_path_factory) -> Iterator[tuple[Path, dict[str, str]]]:
    folder = tmp_path_factory.mktemp("kept")
    with filled_level(folder) as ids:
        with Session("acme") as s:
            s.personal.dispatch("artifacts.find").raise_for_error()  # its run is the tenant's
            s.dispatch("tenant.promote", items=[ids["query"]], confirm=True).raise_for_error()
        yield folder, ids


@pytest.fixture
def level(made, monkeypatch) -> dict[str, str]:
    """A level that has something of everything."""
    folder, ids = made
    use_level_in(folder, monkeypatch)
    return ids


def ids_in(name: str) -> dict[str, set[str]]:
    """Every id in the catalogs of level `name`, by the column that it is in."""
    found: dict[str, set[str]] = {}
    for path in sorted((toft_home() / "tenants" / name / "catalogs").glob("*.sqlite")):
        with closing(sqlite3.connect(path)) as db:
            for table, column in columns(path):
                texts = db.execute(f'SELECT "{column}" FROM "{table}"')
                ids = {id_ for (text,) in texts for id_ in AN_ID.findall(str(text))}
                found[f"{path.stem}.{table}.{column}"] = ids
    return found


def runs_of(name: str) -> set[str]:
    path = toft_home() / "tenants" / name / "catalogs" / "runs.sqlite"
    with closing(sqlite3.connect(path)) as db:
        return {id_ for (id_,) in db.execute("SELECT id FROM runs")}


def test_no_other_column_holds_the_id_of_a_run(level):
    """What a name does not say: a link's target, a list of steps."""
    runs = runs_of("acme") | runs_of("personal")
    held = {column for name in ("acme", "personal") for column, ids in ids_in(name).items()
            if ids & runs}  # fmt: skip
    assert held <= set(KEPT), "what does it need of the run, once that is old?"
    assert {"artifacts.links.target", "pipeline.runs.run_id", "docs.design_changes.run_id"} <= held


def test_no_level_holds_the_id_of_another_one_s_run(level):
    """So `runs.gc` asks its own level alone."""
    in_personal = runs_of("personal")
    assert in_personal and not in_personal & runs_of("acme")
    for name, others in (("acme", in_personal), ("personal", runs_of("acme"))):
        held = {column for column, ids in ids_in(name).items() if ids & others}
        assert not held, f"{name} holds a run of the other level's"
    with Session("acme") as s:
        theirs = f"run:{max(in_personal)}"
        for target in (theirs, f"personal:{theirs}"):
            assert not s.dispatch(
                "artifacts.link", source=level["artifact"], type="related_to", target=target
            ).ok


# -- what is shown before and after ---------------------------------------------------------------

# they list the runs there are, or say how long ago something was
OF_NOW = {
    "day.show", "day.week", "runs.counts", "runs.ended", "runs.list", "runs.recent", "runs.tally",
    "storage.trash_list",
}  # fmt: skip


def had(cat: RunCatalog, operation: str, report: dict[str, Any], **params: Any) -> str:
    """A run of the level's that went well, as history keeps it, which a job would take long to
    make."""
    (row,) = cat.query("SELECT * FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1")
    body = {**json.loads(row["result_json"]), "report": report, "errors": []}
    row |= {
        "id": new_id(), "operation": operation, "module": operation.partition(".")[0],
        "status": "success", "params_json": json.dumps(params), "result_json": json.dumps(body),
        "artifacts_json": "[]", "parent_run_id": None, "preset": None,
    }  # fmt: skip
    marks = ", ".join("?" * len(row))
    cat.execute(f"INSERT INTO runs ({', '.join(row)}) VALUES ({marks})", tuple(row.values()))
    return str(row["id"])


def ran_long_ago(ids: dict[str, str]) -> tuple[set[str], set[str]]:
    """Runs of a hundred days ago of each thing whose page shows its last one, and of another thing
    after them, so none of these is the last of its operation: those that are needed, and the ones
    before them, which nobody needs."""
    needed, before = set(), set()
    with Session("acme", opened_by="script") as s:
        looks = [s.dispatch("storage.show", scope="raw").run_id for _ in range(5)]
        lead = {"initiative": ids["initiative"], "things": [f"run:{looks[1]}"]}
        s.dispatch("work.initiative_link", **lead).raise_for_error()
        ran = [s.dispatch("pipeline.run", name="daily").run_id for _ in range(2)]
        read = {"op": "lake", "args": {"table": "raw.c"}}
        other = {"schema_version": 1, "name": "other", "steps": [read]}
        s.dispatch("pipeline.save", document=other).raise_for_error()
        s.dispatch("pipeline.run", name="other")
        acme = s.context
    needed |= {looks[1], looks[2], ran[1]}
    before |= {looks[0], looks[3], ran[0]}
    checked = {"version": 0, "broken": []}
    with RunCatalog.for_tenant(acme) as cat, cat.transaction():
        for operation, report in (
            ("query.fetch_all", {"id": ids["query"]}),
            ("vault.test", {"name": "app"}),
            ("dataset.check", {"table": "sales.orders", "checked_as": ids["checked"], **checked}),
            ("dataset.write", {"table": "sales.orders", "table_id": "T"}),
            ("storage.lint", {}),
            ("storage.outdated", {}),
        ):
            before.add(had(cat, operation, report))
            needed.add(run := had(cat, operation, report))
            ran_as = {operation: run}
            other_one = dict.fromkeys(("id", "name", "table", "table_id", "checked_as"), "other")
            had(cat, operation, {**report, **{k: other_one[k] for k in report if k in other_one}})
            if operation.startswith("storage."):
                ids[operation] = ran_as[operation]
    with StorageCatalog.for_tenant(acme) as cat:
        (project, *_) = cat.query("SELECT id FROM scopes WHERE kind = 'project'")
        lint = TaskResult("lint", ids["storage.lint"], "storage.lint", 0, "2026-09-01")
        cat.task_ran(project["id"], lint)
        cat.keep_outdated(project["id"], OutdatedThen(ids["storage.outdated"], "2026-09-01", []))
    with ArtifactCatalog.for_tenant(acme) as cat:
        cat.execute("UPDATE drafts SET run_id = ?", (looks[2],))
    return {str(id_) for id_ in needed}, {str(id_) for id_ in before}


def reports(ids: dict[str, str]) -> dict[str, Any]:
    """What each operation that a page reads says of the level."""
    found = {}
    with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
        for spec in MODULES:
            d.register(spec)
        for name, given in CASES.items():
            if isinstance(given, dict) and MARKED[name].needs_tenant and name not in OF_NOW:
                params = {k: filled(v, ids) for k, v in given.items()}
                found[name] = d.read(name, **params).to_dict()["report"]
        for operations, key in LAST_RUNS:
            asked = {"operations": operations, "key": key, "tell": ["table"]}
            said = d.read("runs.latest", **asked).report["latest"]
            found[operations[0]] = [one for one in said if one["value"] != "other"]
    return found


# what the console's pages ask `runs.latest` for: when each thing ran last, and how that went
LAST_RUNS = (
    (list(FETCHES), "id"), (["dataset.write"], "table_id"), (["dataset.check"], "checked_as"),
)  # fmt: skip


def test_the_pages_show_after_it_what_they_showed_before(tmp_path, monkeypatch):
    at = clock.now()  # the schedule says it, to the minute, which may turn between the two looks
    monkeypatch.setattr(clock, "now", lambda: at)
    with filled_level(tmp_path) as ids:
        needed, before = ran_long_ago(ids)
        aged(toft_home(), where="finished_at IS NOT NULL")
        was = reports(ids)
        with Session("acme") as s:
            done = s.dispatch("runs.gc").raise_for_error()
        now = reports(ids)
        left = runs_of("acme")
    assert {name for name in was if was[name] != now[name]} == set()
    assert needed <= left and not before & left
    assert done.report["removed"] >= len(before)
    whys = {row["why"] for row in done.report["stays"]}
    asked = ("artifacts", "dataset", "pipeline", "query", "storage", "vault")
    assert whys >= {f"needed by {module}" for module in asked}


def test_a_page_and_the_module_mean_the_same_fetches():
    assert sorted(FETCHES) == sorted(OF_QUERIES)
