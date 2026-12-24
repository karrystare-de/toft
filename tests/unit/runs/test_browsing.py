"""Browsing run history, as the console's Runs and jobs screen does: `runs.list` in pages, with
its wide columns and the filters the screen offers, and `runs.counts`, how many runs each
filter would leave."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.cli import main
from toft.contracts import ExecutionResult, Status
from toft.core.ids import new_id
from toft.core.tenant import TenantContext
from toft.dispatch import Opener, RunStart
from toft.runs.catalog import RunCatalog, RunHistory, RunsConfig
from toft.session import Session

from .conftest import MARKER, err, ok, rows, runs


def record(
    home: Path,
    operation: str = "etl.load",
    *,
    status: Status | None = Status.SUCCESS,
    runtime: str | None = None,
    **start: Any,
) -> str:
    """A run in acme's history as the Dispatcher records it, ended with `status` (None: it is
    still running, in this process); `runtime`: where an executor ran it."""
    run_id = new_id()
    defaults: dict[str, Any] = {
        "module": operation.split(".")[0],
        "safety_tier": "S1",
        "caller": None,
        "parent_run_id": None,
        "tenant": "acme",
        "level": "tenant",
        "environment": None,
        "session_id": new_id(),
        "params": {},
    }
    history = RunHistory(TenantContext.at(home, "acme"), RunsConfig())
    history.started(RunStart(run_id=run_id, operation=operation, **{**defaults, **start}))
    if status is not None:
        report = {} if runtime is None else {"runtime": runtime, "ticket_id": new_id()}
        history.finished(
            ExecutionResult(
                run_id=run_id,
                operation=operation,
                status=status,
                report=report,
                executor_keys=tuple(report),
            )
        )
    return run_id


@pytest.fixture
def reader(home) -> Iterator[Session]:
    """A session that reads and records no run of its own."""
    with Session("acme", opened_by="console") as session:
        yield session


def ids(session: Session, **filters: Any) -> list[str]:
    return [r["run_id"] for r in ok(session.read("runs.list", **filters))["runs"]]


# -- pages --------------------------------------------------------------------------------------


def test_the_list_goes_on_from_the_last_run_of_the_page_before(home, reader):
    made = [record(home) for _ in range(5)][::-1]
    first = ids(reader, limit=2)
    second = ids(reader, limit=2, before=first[-1])
    record(home)  # a run made meanwhile moves no page after the first
    assert first + second + ids(reader, limit=2, before=second[-1]) == made
    assert ids(reader, before=made[-1]) == []


def test_a_page_before_what_is_no_run_id_is_refused(reader):
    error = err(reader.read("runs.list", before="last week"))
    assert error.code == "INVALID_PARAMS" and "toft runs list" in error.hint
    assert "last week" not in error.message + error.hint


def test_the_live_runs_page_too(home, reader):
    made = [record(home, status=None) for _ in range(3)][::-1]
    record(home)
    assert ids(reader, status="running", limit=2) == made[:2]
    assert ids(reader, status="running", limit=2, before=made[1]) == made[2:]


# -- wide ----------------------------------------------------------------------------------------


def test_wide_says_where_a_run_ran_what_opened_its_session_and_what_it_was_about(home, reader):
    job = record(
        home,
        "etl.load",
        runtime="spark",
        environment="dev",
        params={"dry_run": False, "limit": 3, "scope": "raw/orders.csv", "into": "lake"},
        opener=Opener(kind="notebook", notebook="orders.ipynb"),
    )
    plain = record(home, "sessions.list")
    (first, second) = ok(reader.read("runs.list", wide=True))["runs"]
    assert first["run_id"] == plain and first["runs_in"] == "main" and first["about"] is None
    assert second["run_id"] == job
    assert (second["module"], second["runs_in"], second["environment"]) == ("etl", "spark", "dev")
    assert (second["opened_by"], second["notebook"]) == ("notebook", "orders.ipynb")
    assert second["about"] == "raw/orders.csv"  # its first text param
    assert second["started_at"].endswith("+00:00")  # to count from, whatever the zone
    narrow = set(runs(reader)[0])
    assert not narrow & {"runs_in", "opened_by", "about"}  # the CLI's table stays short


def test_wide_shows_no_redacted_value_and_cuts_a_long_one(s):
    ok(s.dispatch("probe.ok", token=MARKER, text="x" * 500))
    (run,) = runs(s, wide=True)
    assert run["about"] == "x" * 79 + "…"
    ok(s.dispatch("probe.ok", token=MARKER, text=MARKER))
    assert runs(s, wide=True)[0]["about"] is None


def test_wide_passes_over_what_history_left_out_of_the_params(s):
    """`artifacts.find` keeps how many tags it was given, never which: that names no run."""
    ok(s.dispatch("artifacts.find", tags=["pay"], text="orders"))
    assert runs(s, wide=True)[0]["about"] == "orders"


def test_wide_names_the_operation_a_child_run_is_part_of(home, reader):
    top = record(home, "etl.load")
    child = record(home, "storage.path", parent_run_id=top)
    listed = {r["run_id"]: r for r in ok(reader.read("runs.list", wide=True, all=True))["runs"]}
    assert (listed[child]["parent"], listed[child]["parent_operation"]) == (top, "etl.load")
    assert listed[top]["parent_operation"] is None


# -- the screen's filters -----------------------------------------------------------------------


@pytest.fixture
def mixed(home) -> dict[str, str]:
    """One run for each way the filters tell runs apart, by name."""
    notebook = Opener(kind="notebook", notebook="orders.ipynb")
    return {
        "job": record(home, "etl.load", runtime="spark", environment="dev", opener=notebook),
        "failed": record(home, "etl.load", status=Status.FAILED, environment="prod"),
        "console": record(home, "vault.add", opener=Opener(kind="console")),
        "running": record(home, "db.download", status=None, params={"table": "Orders 2026"}),
    }


@pytest.mark.parametrize(
    ("filters", "left"),
    [
        ({"module": "etl"}, ["failed", "job"]),
        ({"module": "et"}, []),
        ({"in_environment": "dev"}, ["job"]),
        ({"in_environment": "-"}, ["running", "console"]),
        ({"runtime": "spark"}, ["job"]),
        ({"runtime": "main"}, ["running", "console", "failed"]),
        ({"opened_by": "console"}, ["console"]),
        ({"find": "ETL.LO"}, ["failed", "job"]),
        ({"find": "orders 2026"}, ["running"]),
        ({"find": "%"}, []),  # no wildcard
        ({"module": "etl", "status": "failed"}, ["failed"]),
    ],
)
def test_each_filter_leaves_the_runs_it_names(mixed, reader, filters, left):
    assert ids(reader, **filters) == [mixed[name] for name in left]


def test_exact_leaves_out_the_operations_whose_names_only_begin_so(home, reader):
    one = record(home, "db.fetch")
    many = record(home, "db.fetch_many")
    assert ids(reader, operation="db.fetch") == [many, one]
    assert ids(reader, operation="db.fetch", exact=True) == [one]
    assert ids(reader, operation="db.fet", exact=True) == []
    counted = ok(reader.read("runs.counts", operation="db.fetch", exact=True))["counts"]
    assert counted[0] == {"filter": "total", "value": None, "runs": 1}


@pytest.mark.parametrize("read", ["runs.list", "runs.counts"])
def test_exact_without_an_operation_is_refused_with_what_to_pass(reader, read):
    error = err(reader.read(read, exact=True))
    assert error.code == "INVALID_PARAMS" and "--exact" in error.hint


@pytest.mark.usefixtures("ids_apart")
def test_find_takes_the_first_part_of_a_run_id_and_an_artifacts_id(s):
    said = s.dispatch("probe.ok")  # it touched the artifact A1
    s.dispatch("probe.partial")
    assert [r["run_id"] for r in runs(s, find=said.run_id[:20].lower())] == [said.run_id]
    assert [r["run_id"] for r in runs(s, find="a1")] == [said.run_id]


def test_an_artifacts_runs_are_those_that_touched_it(home, reader):
    aid, other = new_id(), new_id()
    history = RunHistory(TenantContext.at(home, "acme"), RunsConfig())
    touched = []
    for artifacts in ((aid,), (other, f"personal:{aid}"), (other,), ()):
        run_id = record(home, status=None, params={"about": aid})  # named by each: not touched
        history.finished(
            ExecutionResult(
                run_id=run_id, operation="etl.load", status=Status.SUCCESS, artifacts=artifacts
            )
        )
        touched.append(run_id)
    assert ids(reader, artifact=aid) == touched[1::-1]
    assert ids(reader, artifact=f"personal:{aid.lower()}") == touched[1::-1]
    assert ids(reader, artifact=new_id()) == []
    e = err(reader.dispatch("runs.list", artifact="orders"))
    assert "toft artifacts find" in e.hint and "orders" not in e.message


def test_a_sessions_runs_are_those_it_made(home, reader):
    token = new_id()
    mine = [record(home, session_id=token) for _ in range(2)]
    record(home)

    def of(session: str, **more: Any) -> list[str]:
        return [r["run_id"] for r in ok(reader.read("runs.list", session=session, **more))["runs"]]

    assert of(token) == mine[::-1]
    assert of(token.lower(), limit=1) == mine[1:]
    assert of(new_id()) == []


def test_find_reads_text_history_keeps_escaped(home, reader):
    named = record(home, params={"name": 'Größe "42" \\ x'})
    record(home, params={"name": "other"})
    assert ids(reader, find='größe "42" \\ x') == [named]


def test_the_filters_are_in_the_cli_with_their_help(home, mixed, capsys):
    argv = ["--tenant", "acme", "runs", "list", "--wide", "--runtime", "spark"]
    assert main(argv) == 0
    head, line = capsys.readouterr().out.splitlines()
    assert "runs_in" in head and "spark" in line and "orders.ipynb" in line


# -- counts ---------------------------------------------------------------------------------------


def counts(session: Session, **filters: Any) -> dict[str, dict[str | None, int]]:
    """`runs.counts` as a mapping: filter, then value, then how many runs it leaves."""
    out: dict[str, dict[str | None, int]] = {}
    for row in ok(session.read("runs.counts", **filters))["counts"]:
        out.setdefault(row["filter"], {})[row["value"]] = row["runs"]
    return out


def test_counts_say_how_many_runs_each_filter_would_leave(mixed, reader):
    assert counts(reader) == {
        "total": {None: 4},
        "status": {"success": 2, "failed": 1, "running": 1},
        "module": {"etl": 2, "vault": 1, "db": 1},
        "in_environment": {"dev": 1, "prod": 1, "-": 2},
        "runtime": {"main": 3, "spark": 1},
        "opened_by": {"notebook": 1, "console": 1, "-": 2},
    }


def test_a_filter_narrows_the_other_counts_and_not_its_own(mixed, reader):
    found = counts(reader, module="etl")
    assert found["total"] == {None: 2}
    assert found["status"] == {"success": 1, "failed": 1}
    assert found["module"] == {"etl": 2, "vault": 1, "db": 1}  # what picking another gives
    assert counts(reader, find="etl.lo")["module"] == {"etl": 2}


def test_counts_tell_interrupted_runs_from_running_ones(home, reader):
    record(home, status=None)
    gone = record(home, status=None)
    with RunCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        cat.execute("UPDATE runs SET pid = 0 WHERE id = ?", (gone,))
    assert counts(reader)["status"] == {"running": 1, "interrupted": 1}
    assert counts(reader, status="interrupted")["total"] == {None: 1}


def test_counts_leave_child_runs_out_unless_asked(home, reader):
    record(home, "storage.path", parent_run_id=record(home))
    assert counts(reader)["total"] == {None: 1}
    assert counts(reader, all=True)["total"] == {None: 2}


def test_counts_of_no_history_are_none_and_it_makes_no_catalog(home, reader):
    assert counts(reader) == {"total": {None: 0}}
    assert not (home / "tenants" / "acme" / "catalogs" / "runs.sqlite").exists()


# -- a long history ----------------------------------------------------------------------------


@pytest.mark.parametrize("read", ["runs.list", "runs.counts"])
def test_a_long_history_is_read_quickly(home, reader, read):
    """100,000 runs: a page and its counts come within a poll (the console's is 2 s)."""
    long_history(home)
    filters = {"wide": True} if read == "runs.list" else {}
    best = min(_timed(reader, read, **filters) for _ in range(3))
    assert best < 1.0, f"{read} took {best:.2f} s"


def test_the_runs_of_one_operation_are_found_without_reading_the_others(home, reader):
    rare = record(home, "vault.add")
    long_history(home)
    assert ids(reader, operation="vault.add", exact=True, all=True) == [rare]
    of_it = {"operation": "vault.add", "all": True}
    exact, begun_so = (
        min(_timed(reader, "runs.list", **of_it, **how) for _ in range(3))
        for how in ({"exact": True}, {})
    )
    assert exact < begun_so / 2, f"{exact:.3f} s, and {begun_so:.3f} s for a look at every run"


def long_history(home: Path) -> None:
    """100,000 runs of `etl.load` in acme's history, older than any made here."""
    template = record(home, runtime="spark", params={"scope": "raw/orders.csv", "sql": "x" * 400})
    with RunCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        columns = [c for c in rows(home)[0] if c != "id"]
        cat.execute(
            f"INSERT INTO runs (id, {', '.join(columns)}) "
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 100000) "
            f"SELECT printf('00000000000000000000%06d', i), {', '.join(columns)} "
            "FROM n JOIN runs ON runs.id = ?",
            (template,),
        )


def _timed(session: Session, read: str, **params: Any) -> float:
    began = time.perf_counter()
    assert json.dumps(ok(session.read(read, **params)))
    return time.perf_counter() - began


LATER_COLUMNS = ("rerun_of", "other_types_json", "process_started", "preset")


def test_history_kept_before_toft_said_where_a_run_ran_is_read_from_its_result(home, reader):
    job = record(home, runtime="spark")
    own = record(home, "runtimes.install")  # its own report names a runtime; it ran in main
    acme = home / "tenants" / "acme" / "catalogs" / "runs.sqlite"
    with closing(sqlite3.connect(acme)) as con:  # as schema version 1 left it
        later = ("runs_told_apart", "runs_by_status", "runs_handed_by", "runs_by_operation")
        for index in (*later, "runs_of_preset"):
            con.execute(f"DROP INDEX {index}")
        for trigger in ("runs_touched_new", "runs_touched_ended"):
            con.execute(f"DROP TRIGGER {trigger}")
        con.execute("DROP TABLE presets")
        con.execute("DROP TABLE touched")
        for column in ("opened_by", "notebook", "runtime", "handed_by", *LATER_COLUMNS):
            con.execute(f"ALTER TABLE runs DROP COLUMN {column}")
        report = json.dumps({"report": {"runtime": "other"}})
        con.execute("UPDATE runs SET result_json = ? WHERE id = ?", (report, own))
        con.execute("PRAGMA user_version = 1")
        con.commit()
        con.execute("UPDATE runs SET status = 'running', finished_at = NULL WHERE id = ?", (job,))
        con.commit()
    listed = {r["run_id"]: r for r in ok(reader.read("runs.list", wide=True))["runs"]}
    assert (listed[job]["runs_in"], listed[own]["runs_in"]) == ("spark", "main")
    assert listed[job]["status"] == "running"  # its process, by the pid that was kept
    assert listed[job]["opened_by"] is None  # nothing was kept to tell
