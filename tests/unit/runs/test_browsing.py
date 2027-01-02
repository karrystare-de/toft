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
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.ids import new_id
from toft.core.tenant import TenantContext
from toft.dispatch import Opener, RunStart
from toft.runs.catalog import RunCatalog, RunHistory, RunsConfig, end_session, utc_now
from toft.session import Session

from .conftest import MARKER, err, ok, rows, runs


def record(
    home: Path,
    operation: str = "etl.load",
    *,
    status: Status | None = Status.SUCCESS,
    runtime: str | None = None,
    errors: tuple[Issue, ...] = (),
    **start: Any,
) -> str:
    """A run in acme's history as the Dispatcher records it, ended with `status` (None: it is
    still running, in this process) and `errors`; `runtime`: where an executor ran it."""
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
                errors=errors,
                executor_keys=tuple(report),
            )
        )
    return run_id


@pytest.fixture
def reader(home, specs) -> Iterator[Session]:
    """A session that reads and records no run of its own."""
    with Session("acme", opened_by="console", specs=specs) as session:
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


SNAPSHOT = Issue(
    "ORACLE_ERROR",
    "ORA-01555: snapshot too old: rollback segment number 3 is too small. Ask the DBA.",
    "Run it again.",
)


def failed(home: Path, error: Issue = SNAPSHOT, **more: Any) -> str:
    return record(home, status=Status.FAILED, errors=(error,), **more)


def test_wide_says_the_code_of_a_failed_run_and_the_first_sentence_of_its_error(home, reader):
    failed(home)
    record(home)
    fine, bad = ok(reader.read("runs.list", wide=True))["runs"]
    assert (bad["error_code"], bad["error"]) == (
        "ORACLE_ERROR",
        "ORA-01555: snapshot too old: rollback segment number 3 is too small.",
    )
    assert (fine["error_code"], fine["error"]) == (None, None)
    assert "error" not in runs(reader)[0]  # the CLI's table stays short


@pytest.mark.parametrize(
    ("message", "says"),
    [
        ("no profile `dwh_prod`", "no profile `dwh_prod`"),
        ("cannot read raw/orders.csv, e.g. its 1.5 GB\nat line 3", "cannot read raw/orders.csv, "
         "e.g. its 1.5 GB"),
        ("\n  2 rules failed! Look below.", "2 rules failed!"),
        ("x" * 500, "x" * 199 + "…"),
        ("", None),
    ],
)  # fmt: skip
def test_the_first_sentence_of_an_error_is_one_line_and_not_too_long(home, reader, message, says):
    failed(home, Issue("BAD", message))
    assert ok(reader.read("runs.list", wide=True))["runs"][0]["error"] == says


def test_a_run_that_was_partly_done_or_interrupted_says_its_error_too(home, reader):
    token = new_id()
    partly = record(home, status=Status.PARTIAL, errors=(Issue("COPY_FAILED", "1 of 3 failed"),))
    record(home, status=None, session_id=token)
    with RunCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        end_session(cat, token, utc_now())
    said = {r["run_id"]: r for r in ok(reader.read("runs.list", wide=True))["runs"]}
    assert said.pop(partly)["error"] == "1 of 3 failed"
    assert [(r["status"], r["error_code"]) for r in said.values()] == [
        ("interrupted", "INTERRUPTED")
    ]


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


@pytest.mark.parametrize("operation", ["runs.list", "runs.counts"])
@pytest.mark.parametrize(
    ("filters", "said", "near"),
    [
        ({"operation": "etl.laod"}, "an operation that begins with 'etl.laod'", "etl.load"),
        ({"operation": "etl.lo", "exact": True}, "the operation 'etl.lo'", "etl.load"),
        ({"module": "vualt"}, "the module 'vualt'", "vault"),
        ({"in_environment": "prd"}, "the environment 'prd'", "prod"),
        ({"runtime": "sprak"}, "the runtime 'sprak'", "spark"),
        ({"module": "zqxzq"}, "the module 'zqxzq'", None),
    ],
)
def test_a_filter_with_a_name_that_no_run_has_says_so(
    mixed, reader, operation, filters, said, near
):
    """An empty list alone reads as if it never ran."""
    result = reader.dispatch(operation, **filters)
    ok(result)
    (warned,) = result.warnings
    assert warned.code == "FILTER_FINDS_NOTHING" and warned.message == f"no run here is of {said}"
    assert ("Did you mean" in warned.hint) == (near is not None) and "toft runs" in warned.hint
    assert near is None or f"Did you mean `{near}`?" in warned.hint


@pytest.mark.parametrize(
    "filters",
    [
        {"operation": "runs.gc"},  # there is one, and it never ran
        {"module": "runs"},
        {"runtime": "main", "module": "vault", "failed": True},  # the names are right
        {"operation": "etl", "in_environment": "-"},
        {"find": "nothing has it"},
    ],
)
def test_an_empty_list_of_right_names_is_no_mistake(mixed, reader, filters):
    result = reader.dispatch("runs.list", **filters)
    assert ok(result)["runs"] == [] and result.warnings == ()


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


def test_find_reads_the_code_and_the_first_sentence_of_an_error(home, reader):
    one = failed(home, params={"table": "sales.orders"})
    other = failed(home, Issue("PROFILE_NOT_FOUND", "no profile `dwh`"))
    record(home)
    for text in ("ORA-01555", "oracle_error", "old SNAPSHOT", "orders ora-01555 etl.load"):
        assert ids(reader, find=text) == [one], text
        assert counts(reader, find=text)["total"] == {None: 1}, text
    assert ids(reader, find="not_found dwh") == [other]
    # what no row says finds none: the rest of the message, the hint
    assert ids(reader, find="DBA") == ids(reader, find="again") == []


def test_find_reads_the_first_error_alone_as_the_row_does(home, reader):
    two = (Issue("FIRST_CODE", "the first."), Issue("LAST_CODE", "the last."))
    one = record(home, status=Status.PARTIAL, errors=two)
    assert ids(reader, find="first_code") == [one]
    assert ids(reader, find="last_code") == ids(reader, find="last") == []
    (row,) = ok(reader.read("runs.list", wide=True))["runs"]
    assert (row["error_code"], row["error"]) == ("FIRST_CODE", "the first.")


def test_every_word_that_a_cut_error_shows_is_found(home, reader):
    """Its last one ends in the `…` that stands for the rest, which history does not hold."""
    failed(home, Issue("OTHER", "a short one"))
    for letters in range(3):
        one = failed(home, Issue("BAD", "x" * letters + " word and" * 40))
        shown = ok(reader.read("runs.list", wide=True))["runs"][0]["error"]
        last = shown.split()[-1]
        assert shown.endswith("…")
        for text in (last, f"{last} bad", "…", shown):
            assert one in ids(reader, find=text), text
        assert ids(reader, find=f"{last[:-1]}x…") == []


def test_find_takes_words_apart_and_each_may_be_in_another_place(home, reader):
    both = record(home, params={"scope": "raw/orders.csv", "note": "the Größe of March"})
    record(home, params={"scope": "raw/orders.csv", "note": "April"})
    for text in ("march orders", "größe ORDERS", "grosze", "Grö raw", "etl csv march"):
        assert ids(reader, find=text) == ([] if text == "grosze" else [both]), text
    assert ids(reader, find="note march") == []  # a param's name is none of its text


def test_find_reads_the_values_in_a_list_and_a_mapping_of_a_param(home, reader):
    params = {"tables": ["sales.orders", "sales.returns"], "where": {"region": ["north", 7]}}
    one = record(home, params=params)
    for text in ("sales.returns", "north", "returns north orders"):
        assert ids(reader, find=text) == [one], text
    assert ids(reader, find="region") == []


@pytest.mark.parametrize(
    ("kept", "text", "others"),
    [
        ("orders_2026|x", "s_2026|", "orders-2026|x"),
        ("100%", "0%", "100"),
        ("[a-z]*", "[a-z]*", "abc"),
        ('say "yes"', '"yes"', "yes"),
        ("raw\\orders", "w\\orders", "raworders"),
        ("한국어 자료", "자료", "한국어"),
        ("x" * 2000 + "y", "x" * 1500 + "y", "x" * 2000),
    ],
)
def test_find_takes_every_letter_as_itself(home, reader, kept, text, others):
    one = record(home, params={"name": kept})
    record(home, params={"name": others})
    assert ids(reader, find=text) == [one]
    said = failed(home, Issue("BAD", kept), params={"n": others})
    assert said in ids(reader, find=text) or len(kept) > 200  # a row says no more of an error


def test_find_takes_the_start_of_an_id_among_other_words(home, reader):
    one = failed(home)
    failed(home, operation="db.fetch_all")
    assert ids(reader, find=f"{one.lower()} snapshot") == [one]
    assert ids(reader, find=f"{one.lower()[3:]} snapshot") == []


def test_no_secret_is_found_or_shown_by_an_error(s):
    s.dispatch("probe.fail", token=MARKER)
    (run,) = runs(s, wide=True)
    assert run["error_code"] == "PROBE_BAD" and MARKER not in json.dumps(run)
    assert "<redacted>" in run["error"]
    for piece in (MARKER, MARKER[:6], MARKER[6:12], "secret"):
        assert runs(s, find=piece) == [], piece


@pytest.mark.parametrize("kept", ["", "{", '{"a": NaN, "b": "nan orders"}', "[1, 2]"])
def test_a_history_that_was_kept_badly_breaks_no_find(home, reader, kept):
    run = record(home, status=Status.FAILED)
    with RunCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        cat.execute("UPDATE runs SET params_json = ?, result_json = ?", (kept, kept))
    assert ids(reader, find="orders") == ([run] if "orders" in kept else [])
    assert ids(reader, find="etl") == [run]


def test_the_filters_are_in_the_cli_with_their_help(home, mixed, capsys, specs):
    argv = ["--tenant", "acme", "runs", "list", "--wide", "--runtime", "spark"]
    assert main(argv, specs) == 0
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


@pytest.mark.parametrize("find", [None, "no-such text"])
@pytest.mark.parametrize("read", ["runs.list", "runs.counts"])
def test_a_long_history_is_read_quickly(home, reader, read, find):
    """100,000 runs: a page and its counts come within a poll (the console's is 2 s), and within
    twice as long when each run is looked through for a text."""
    long_history(home)
    filters = {"wide": True} if read == "runs.list" else {}
    best = min(_timed(reader, read, find=find, **filters) for _ in range(3))
    assert best < (1.0 if find is None else 2.0), f"{read} took {best:.2f} s"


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


LATER_COLUMNS = ("rerun_of", "other_types_json", "process_started", "preset", "typed")


def test_history_kept_before_toft_said_where_a_run_ran_is_read_from_its_result(home, reader):
    job = record(home, runtime="spark")
    own = record(home, "runtimes.install")  # its own report names a runtime; it ran in main
    acme = home / "tenants" / "acme" / "catalogs" / "runs.sqlite"
    with closing(sqlite3.connect(acme)) as con:  # as schema version 1 left it
        later = ("runs_told_apart", "runs_by_status", "runs_handed_by", "runs_by_operation")
        for index in (*later, "runs_of_preset", "runs_of"):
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
