"""Run history: every dispatch is a run with what the design lists, no secret reaches the
catalog, statuses, and `runs.list`, `show`, `recent` and `@last-run`. Through sessions, as
the owner reaches it; the logs are in test_logs.py."""

from __future__ import annotations

import json
import logging
import os
import os.path
import sqlite3
import subprocess
import sys
import warnings
from contextlib import closing
from datetime import datetime, timedelta
from typing import Any

import pytest

from toft.cli import main
from toft.core import processes
from toft.runs import RunsConfig
from toft.runs.catalog import RunCatalog
from toft.session import Session
from toft.testing import ctrl_c_at

from .conftest import (
    LEAK,
    MARKER,
    VAULT_SECRET,
    Login,
    Stop,
    catalog_bytes,
    err,
    ok,
    rows,
    runs,
    show,
)


def log(s, run_id: str) -> dict:
    return ok(s.dispatch("runs.log", run_id=run_id))


# -- every dispatch is a run ------------------------------------------------------------------


def test_every_dispatch_is_a_run_with_what_the_design_lists(s, home):
    s.use(environment="dev")
    res = s.dispatch("probe.ok", text="one", token=MARKER)
    (row,) = [r for r in rows(home) if r["id"] == res.run_id]
    assert (row["operation"], row["module"], row["safety_tier"]) == ("probe.ok", "probe", "S0")
    assert (row["tenant"], row["environment"], row["session_id"]) == ("acme", "dev", s.token)
    assert (row["parent_run_id"], row["caller"], row["status"]) == (None, None, "success")
    assert (row["pid"], row["process_started"]) == (os.getpid(), processes.own_start())
    started, finished = (datetime.fromisoformat(row[k]) for k in ("started_at", "finished_at"))
    assert timedelta(0) <= finished - started < timedelta(minutes=1)
    assert json.loads(row["params_json"])["token"] == "<redacted>"
    result = json.loads(row["result_json"])  # the result contract, as history keeps it
    assert result["schema_version"] == 1 and result["run_id"] == res.run_id
    assert result["status"] == "success"
    assert result["report"] == {"text": "one", "n": 3, "flag": True}
    assert json.loads(row["artifacts_json"]) == ["A1"]


def test_runs_are_listed_newest_first_with_status_and_duration(s):
    a = s.dispatch("probe.ok", text="one")
    b = s.dispatch("probe.partial")
    listed = runs(s)
    assert [r["run_id"] for r in listed] == [b.run_id, a.run_id]
    assert [r["status"] for r in listed] == ["partial", "success"]
    assert listed[1]["operation"] == "probe.ok" and listed[1]["duration"].endswith("s")
    assert listed[1]["started"] and listed[1]["children"] == 0


def test_reading_run_history_is_not_itself_a_run(s):
    s.dispatch("probe.ok")
    for op, params in (
        ("runs.list", {}),
        ("runs.recent", {}),
        ("runs.show", {"run_id": "@last-run"}),
        ("runs.log", {"run_id": "@last-run"}),
    ):
        ok(s.dispatch(op, **params))
    assert [r["operation"] for r in runs(s, all=True)] == ["probe.ok"]


def test_the_sessions_bookkeeping_is_not_recorded(home, specs):
    with Session("acme", specs=specs) as s:
        s.dispatch("probe.ok")
        s.use(environment="dev")
        s.dispatch("probe.ok")
    with Session("acme", specs=specs) as s:
        assert [r["operation"] for r in runs(s, all=True)] == ["probe.ok", "probe.ok"]


def test_child_runs_carry_their_parents_id(s):
    top = s.dispatch("probe.parent")
    assert top.ok
    (row,) = runs(s)  # top-level runs only, with how many direct children each has
    assert row["run_id"] == top.run_id and row["children"] == 2
    assert len(runs(s, all=True)) == 4  # parent, ok, nest, nested ok
    kids = show(s, top.run_id)["children"]
    assert [k["operation"] for k in kids] == ["probe.ok", "probe.nest", "  probe.ok"]
    assert [k["about"] for k in kids] == ["child", "hi", "grandchild"]  # as a wide list says it
    assert {k["runs_in"] for k in kids} == {"main"}
    child = show(s, kids[0]["run_id"])
    assert child["parent_run_id"] == top.run_id and child["caller"] == "probe"
    assert show(s, kids[2]["run_id"])["parent_run_id"] == kids[1]["run_id"]


def test_a_read_of_personal_is_in_the_tenants_history_at_the_personal_level(s, home):
    s.personal.dispatch("sessions.list")
    s.dispatch("probe.ok")
    listed = [show(s, r["run_id"]) for r in runs(s)]
    assert [(r["operation"], r["tenant"], r["level"]) for r in listed] == [
        ("probe.ok", "acme", "tenant"),
        ("sessions.list", "personal", "personal"),
    ]
    assert [r["level"] for r in runs(s)] == ["tenant", "personal"]
    assert [r["operation"] for r in runs(s, level="personal")] == ["sessions.list"]
    assert [r["operation"] for r in runs(s, level="tenant")] == ["probe.ok"]
    assert not (home / "tenants" / "personal" / "catalogs" / "runs.sqlite").exists()


def test_personal_read_from_a_tenant_session_finding_no_run_says_where_they_are(s):
    """`s.personal.runs.*` reads personal's own history, which a tenant session never writes:
    finding nothing there, it names where the session's personal runs are."""
    s.personal.dispatch("sessions.list")
    for operation, params in [
        ("runs.list", {}),
        ("runs.recent", {}),
        ("runs.show", {"run_id": "01J"}),
        ("runs.log", {"run_id": "01J"}),
    ]:
        error = err(s.personal.dispatch(operation, **params))
        assert error.code in ("NO_RUNS", "RUN_NOT_FOUND")
        assert 's.runs.list(level="personal")' in error.hint
    error = err(s.personal.dispatch("runs.show", run_id="@last-run"))
    assert error.code == "NO_RUNS" and 's.runs.list(level="personal")' in error.hint


def test_a_cli_command_records_its_run_without_a_session_token(home, capsys, specs):
    assert main(["--tenant", "acme", "probe", "ok", "hello"], specs) == 0
    (row,) = rows(home)
    assert row["operation"] == "probe.ok" and row["status"] == "success"
    assert row["session_id"]  # the command's own session, which keeps no record of itself


def test_each_run_keeps_what_its_session_was_opened_by(home, capsys, monkeypatch, specs):
    with Session("acme", opened_by="console", specs=specs) as console:
        ok(console.dispatch("probe.parent"))
    with Session("acme", specs=specs) as script:
        ok(script.dispatch("probe.ok"))
    assert main(["--tenant", "acme", "probe", "ok"], specs) == 0
    monkeypatch.setenv("JPY_SESSION_NAME", str(home / "secret-client" / "orders.ipynb"))
    with Session("acme", specs=specs) as notebook:
        ok(notebook.dispatch("probe.ok"))
    kept = [(r["opened_by"], r["notebook"]) for r in rows(home)]
    assert kept == [
        *[("console", None)] * 4,  # its child runs too
        ("script", None),
        ("cli", None),
        ("notebook", "orders.ipynb"),  # its file's name, never the folders above it
    ]


def test_tenant_commands_and_completion_record_no_run(home, capsys, specs):
    assert main(["tenant", "list"], specs) == 0
    assert main(["_complete", "runs", "show", ""], specs) == 0
    assert not (home / "tenants" / "acme" / "catalogs" / "runs.sqlite").exists()


# -- no secret reaches the catalog -------------------------------------------------------------


def test_a_secret_reaches_no_byte_of_the_runs_catalog(s, home):
    """The marker goes in as a secret field, a bind value and a nested config's password; it
    comes back in a report, an error's message and hint, a bug's message, stderr and the
    report of an operation that names no history key. It is in none of the catalog's bytes."""
    s.use(environment="dev")
    calls = [
        ("probe.ok", {"token": MARKER, "binds": {"id": MARKER}, "say": f"using {MARKER}"}),
        ("probe.ok", {"login": Login(password=MARKER), "text": "nested"}),
        ("probe.ok", {"login": {"user": "a", "password": MARKER}}),
        ("probe.fail", {"token": MARKER}),
        ("probe.boom", {"token": MARKER}),
        ("probe.secret", {"token": MARKER}),
    ]
    for operation, params in calls:
        s.dispatch(operation, **params)
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("probe.stop", token=MARKER)
    assert len(runs(s)) == len(calls) + 1
    failed = show(s, runs(s, operation="probe.fail")[0]["run_id"])
    (error,) = failed["result"]["errors"]
    assert error == {
        "code": "PROBE_BAD",
        "message": "bad token <redacted>",
        "hint": "fix <redacted>",
        "category": "INVALID_INPUT",
    }
    s.close()
    data = catalog_bytes(home)
    assert data and MARKER.encode() not in data
    assert MARKER.encode("utf-16-le") not in data


def test_no_secret_any_other_way_reaches_the_catalog_or_what_runs_prints(
    s, home, capsys, monkeypatch, specs
):
    """The review's leak probe as a test: logging, a warning, a printed traceback, connection
    strings in an error and in stderr, a child's secret printed by its parent, and a secret
    the vault resolved, printed and raised. No byte of the catalog holds any of them, and
    neither does `toft --json runs show` or `runs log` of any run."""
    logger = logging.getLogger("probe.leak")
    monkeypatch.setattr(logger, "propagate", False)  # pytest's own handler keeps no stderr
    monkeypatch.setattr(logger, "handlers", [logging.StreamHandler()])  # an app's

    def shown(message, category, filename, lineno, file=None, line=None):  # Python's own
        sys.stderr.write(warnings.formatwarning(message, category, filename, lineno, line))

    monkeypatch.setattr(warnings, "showwarning", shown)  # pytest's records warnings instead
    with warnings.catch_warnings():
        warnings.simplefilter("always")
        res = s.dispatch("probe.leak", token=f"{LEAK}-token")
    assert res.errors[0].code == "PROBE_DOWN" and VAULT_SECRET in res.errors[0].message
    capsys.readouterr()
    printed = ""
    for run in runs(s, all=True):
        for command in ("show", "log"):
            assert main(["--tenant", "acme", "--json", "runs", command, run["run_id"]], specs) == 0
            printed += capsys.readouterr().out
    text = log(s, res.run_id)["log"]
    assert "logged <redacted>" in text and "warned <redacted>" in text
    assert "inner <redacted>" in text and "the child's is <redacted>" in text
    assert "connecting with <redacted>" in text and "<connection string>" in text
    s.close()
    assert LEAK not in printed and LEAK.encode() not in catalog_bytes(home)


def test_a_child_dispatched_from_an_operations_thread_is_its_child(s):
    top = s.dispatch("probe.threaded")
    (child,) = show(s, top.run_id)["children"]
    assert child["operation"] == "probe.ok"
    assert show(s, child["run_id"])["parent_run_id"] == top.run_id
    assert [r["operation"] for r in runs(s)] == ["probe.threaded"]  # never top level
    assert log(s, top.run_id)["log"] == "from a thread\n"


def test_only_short_history_keys_of_a_report_are_kept(s, home):
    res = s.dispatch("probe.ok", text="x" * 300)
    assert len(res.report["text"]) == 300  # the caller still gets it all
    result = show(s, res.run_id)["result"]
    assert result["report"] == {"n": 3, "flag": True}  # past 200 characters: not kept


# -- statuses -------------------------------------------------------------------------------


def test_each_way_a_call_ends_is_its_runs_status(s):
    done = {
        "success": s.dispatch("probe.ok").run_id,
        "partial": s.dispatch("probe.partial").run_id,
        "failed": s.dispatch("probe.fail").run_id,
    }
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("probe.stop")
    statuses = {r["run_id"]: r["status"] for r in runs(s)}
    for status, run_id in done.items():
        assert statuses[run_id] == status
    (stopped,) = runs(s, status="cancelled")
    assert show(s, stopped["run_id"])["result"] == {
        "status": "cancelled",
        "reason": "KeyboardInterrupt",
    }


def test_ctrl_c_pressed_all_the_while_its_run_is_recorded_leaves_it_cancelled(s):
    """At every step after the first press, in the catalog's own code too."""
    Stop.stopped.clear()
    with ctrl_c_at(lambda: bool(Stop.stopped)) as got:
        s.dispatch("probe.stop")
    (run,) = [r for r in runs(s) if r["operation"] == "probe.stop"]
    assert run["status"] == "cancelled"
    assert log(s, run["run_id"])["log"] == "stopping\n"
    assert got.stopped and any(step.startswith("catalog.py") for step in got.pressed)
    ok(s.dispatch("probe.ok"))
    assert runs(s)[0]["operation"] == "probe.ok"  # a run of its own, not the stopped one's child


def test_a_run_whose_process_ended_shows_as_interrupted(s, home):
    res = s.dispatch("probe.ok")
    dead = subprocess.run(
        [sys.executable, "-c", "import os; print(os.getpid())"],
        capture_output=True,
        text=True,
        check=True,
    )
    with RunCatalog.for_tenant(s.context) as cat:
        cat.execute(
            "UPDATE runs SET status = 'running', finished_at = NULL, pid = ? WHERE id = ?",
            (int(dead.stdout), res.run_id),
        )
    assert runs(s)[0]["status"] == "interrupted" and runs(s)[0]["duration"] is None
    assert [r["run_id"] for r in runs(s, status="interrupted")] == [res.run_id]
    assert runs(s, status="running") == []
    with RunCatalog.for_tenant(s.context) as cat:  # our own process: alive, still running
        cat.execute("UPDATE runs SET pid = ? WHERE id = ?", (os.getpid(), res.run_id))
    assert [r["run_id"] for r in runs(s, status="running")] == [res.run_id]


def left_running(s: Session, **columns: Any) -> str:
    """A run of this process that never ended, its row's `columns` set so."""
    run_id = str(s.dispatch("probe.ok").run_id)
    sets = {"status": "running", "finished_at": None, "result_json": None, **columns}
    with RunCatalog.for_tenant(s.context) as cat:
        cat.execute(
            f"UPDATE runs SET {', '.join(f'{c} = ?' for c in sets)} WHERE id = ?",
            (*sets.values(), run_id),
        )
    return run_id


def test_a_run_whose_pid_another_process_has_now_stays_interrupted(s):
    """Windows gives a pid out again within seconds: the process that has it now, and began at
    another time, is not the run's."""
    mine = left_running(s)
    other = left_running(s, process_started="a start long gone")
    assert {r["run_id"]: r["status"] for r in runs(s)} == {mine: "running", other: "interrupted"}
    assert show(s, other)["status"] == "interrupted"
    counted = ok(s.dispatch("runs.counts"))["counts"]
    assert {c["value"]: c["runs"] for c in counted if c["filter"] == "status"} == {
        "running": 1,
        "interrupted": 1,
    }


def test_a_run_whose_process_is_known_by_its_pid_alone_runs_while_the_pid_does(s):
    """One kept before toft kept when its process began, or that couldn't be told."""
    for unknown in (None, ""):
        left_running(s, process_started=unknown)
    assert [r["status"] for r in runs(s)] == ["running", "running"]
    left_running(s, process_started=None, pid=0)
    assert runs(s)[0]["status"] == "interrupted"


def test_a_list_looks_each_process_up_once(s, monkeypatch):
    """However many runs a process left: each look asks the system."""
    for _ in range(3):
        left_running(s, process_started="a start long gone")
        left_running(s)
    looked_up: list[int] = []
    started_at = processes.started_at

    def counted(pid: int) -> str | None:
        looked_up.append(pid)
        return started_at(pid)

    monkeypatch.setattr(processes, "started_at", counted)
    for read in ("runs.list", "runs.recent", "runs.counts"):
        looked_up.clear()
        ok(s.dispatch(read))
        assert len(looked_up) <= 2, read  # two processes: this one, and one that is gone


# -- runs.list's filters ------------------------------------------------------------------------


def test_list_filters(s):
    s.dispatch("probe.ok")
    s.dispatch("probe.fail")
    s.dispatch("sessions.list")
    s.dispatch("probe.parent")
    assert {r["operation"] for r in runs(s, operation="probe")} == {
        "probe.ok",
        "probe.fail",
        "probe.parent",
    }
    assert [r["operation"] for r in runs(s, status="failed")] == ["probe.fail"]
    assert [r["operation"] for r in runs(s, failed=True)] == ["probe.fail"]
    assert len(runs(s, since="1h")) == 4 and runs(s, since="2999-01-01") == []
    assert len(runs(s, since=(datetime.now() - timedelta(hours=1)).isoformat())) == 4
    assert len(runs(s, limit=2)) == 2
    assert len(runs(s, all=True)) == 7  # with the parent's three child runs
    assert len(runs(s, operation="probe.ok", all=True)) == 3


@pytest.mark.parametrize(
    ("params", "example"),
    [
        ({"since": "yesterday"}, "2d"),
        ({"since": "2026-13-45"}, "2026-12-01"),
        ({"since": ""}, "2d"),
        ({"since": "  "}, "2d"),
        ({"level": "team"}, "personal"),
        ({"limit": 0}, "--limit 20"),
        ({"where": "text"}, "dry_run=true"),
        ({"where": "=one"}, "dry_run=true"),
        ({"where": "bad key=1"}, "dry_run=true"),
        ({"where": "text.x=1"}, "dry_run=true"),
        ({"failed": True, "status": "success"}, "--status failed"),
    ],
)
def test_a_bad_filter_is_invalid_params_with_an_example(s, params, example):
    error = err(s.dispatch("runs.list", **params))
    assert error.code == "INVALID_PARAMS" and example in error.hint


@pytest.mark.parametrize(
    "edge",
    [
        "0001-01-01",
        "9999-12-31T23:59:59",
        "99999d",
        "0001-01-01T00:00+01:00",
        "9999-12-31T23:00-05:00",
    ],
)
def test_a_time_at_the_edge_of_the_calendar_is_a_filter_or_refused_never_a_bug(s, edge):
    """In a zone east of UTC the first day of year 1 has no UTC time."""
    result = s.dispatch("runs.list", since=edge)
    assert result.ok or result.errors[0].code == "INVALID_PARAMS"


def test_where_matches_a_key_history_keeps_as_text(s):
    one = s.dispatch("probe.ok", text="one")
    s.dispatch("probe.ok", text="two")
    s.dispatch("probe.fail")  # keeps no key
    top = s.dispatch("probe.parent")  # its child keeps text=child
    more = [s.dispatch("probe.ok", text="one") for _ in range(2)]
    assert [r["run_id"] for r in runs(s, where="text=one")] == [
        more[1].run_id,
        more[0].run_id,
        one.run_id,
    ]
    assert [r["run_id"] for r in runs(s, where="text=one", limit=2)] == [
        more[1].run_id,
        more[0].run_id,
    ]
    assert len(runs(s, where="n=3")) == 4  # a number, compared as text; top-level runs
    for said in ("flag=true", "flag=True", "flag=TRUE"):  # a yes/no value, any case
        assert len(runs(s, where=said)) == 4
    assert len(runs(s, where="n=3", all=True)) == 6  # with the parent's two probe.ok
    assert runs(s, where="flag=false") == [] and runs(s, where="flag=1") == []
    assert runs(s, where="text=nope") == [] and runs(s, where="runtime=default") == []
    assert runs(s, where="text=child") == []  # child runs only with --all
    (child,) = runs(s, where="text=child", all=True)
    assert child["parent"] == top.run_id


# -- runs.show --------------------------------------------------------------------------------


def test_show_takes_a_full_id_a_unique_first_part_or_at_last_run(s):
    res = s.dispatch("probe.ok", text="one", token=MARKER)
    whole = show(s, res.run_id)
    assert whole["params"]["text"] == "one" and whole["params"]["token"] == "<redacted>"
    assert whole["result"]["report"] == {"text": "one", "n": 3, "flag": True}
    assert whole["artifacts"] == ["A1"] and whole["children"] == []
    assert whole["session_id"] == s.token and whole["tenant"] == "acme"
    assert whole["about"] == "one"
    assert show(s, res.run_id[:20].lower()) == whole
    assert show(s, "@last-run") == whole


def test_an_ambiguous_first_part_lists_the_runs_it_matches(s):
    a, b = s.dispatch("probe.ok").run_id, s.dispatch("probe.ok").run_id
    common = os.path.commonprefix([a, b])
    error = err(s.dispatch("runs.show", run_id=common))
    assert error.code == "RUN_ID_AMBIGUOUS" and a in error.message and b in error.message


def test_an_unknown_run_is_run_not_found_with_the_list_command(s):
    s.dispatch("probe.ok")
    for given in ("ZZZZ", "01ZZZZZZZZZZZZZZZZZZZZZZZZ"):
        error = err(s.dispatch("runs.show", run_id=given))
        assert error.code == "RUN_NOT_FOUND" and "toft runs list" in error.hint
    assert err(s.dispatch("runs.show", run_id="  ")).code == "INVALID_PARAMS"


def test_show_and_list_read_no_history_that_is_not_there(home, specs):
    """Before the first run the catalog does not exist, and reading it makes nothing."""
    with Session("acme", specs=specs) as s:
        assert runs(s) == [] and ok(s.dispatch("runs.recent")) == {"runs": []}
        assert err(s.dispatch("runs.show", run_id="01J")).code == "RUN_NOT_FOUND"
        assert not (home / "tenants" / "acme" / "catalogs" / "runs.sqlite").exists()


# -- runs.recent and @last-run --------------------------------------------------------------


def test_recent_gives_the_latest_runs_with_the_artifacts_they_touched(s):
    a = s.dispatch("probe.ok")
    top = s.dispatch("probe.parent")  # then probe.ok, probe.nest and its probe.ok
    recent = ok(s.dispatch("runs.recent", limit=3))["runs"]  # child runs too, newest first
    assert [r["operation"] for r in recent] == ["probe.ok", "probe.nest", "probe.ok"]
    assert recent[0]["parent_run_id"] == recent[1]["run_id"]
    assert [r["parent_run_id"] for r in recent[1:]] == [top.run_id, top.run_id]
    assert recent[0]["artifacts"] == ["A1"] and recent[1]["artifacts"] == []
    (only,) = ok(s.dispatch("runs.recent", limit=1, top_level=True))["runs"]
    assert only["run_id"] == top.run_id
    older = ok(s.dispatch("runs.recent", top_level=True))["runs"][1]
    assert older["run_id"] == a.run_id and older["artifacts"] == ["A1"]
    assert err(s.dispatch("runs.recent", limit=0)).code == "INVALID_PARAMS"


def test_at_last_run_is_the_latest_top_level_run_in_the_facade_and_the_cli(s, capsys, specs):
    error = err(s.dispatch("runs.show", run_id="@last-run"))
    assert error.code == "NO_RUNS"
    top = s.dispatch("probe.parent")  # its children are newer; @last-run is the parent
    assert s.runs.show(run_id="@last-run").run_id == top.run_id
    assert main(["--tenant", "acme", "runs", "show", "@last-run"], specs) == 0
    assert f"run_id: {top.run_id}" in capsys.readouterr().out


def test_run_ids_and_at_last_run_complete_in_the_shell(s, capsys, specs):
    top = s.dispatch("probe.ok")
    for op in ("show", "log"):
        assert main(["_complete", "--tenant", "acme", "runs", op, ""], specs) == 0
        words = capsys.readouterr().out.split()
        assert top.run_id in words and "@last-run" in words and "@last" not in words


def test_the_filters_complete_with_what_history_has(s, home, capsys, specs):
    def offered(*words: str) -> list[str]:
        assert main(["_complete", "--tenant", "acme", "runs", *words], specs) == 0
        return capsys.readouterr().out.split()

    assert offered("list", "--module", "") == []  # nothing ran yet
    ok(s.dispatch("probe.parent"))
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con, con:
        con.execute(  # a child's, whose runtime was removed since
            "UPDATE runs SET runtime = 'gone', environment = 'prod' WHERE parent_run_id IS NOT NULL"
        )
    for op in ("list", "counts"):
        assert offered(op, "--module", "") == ["probe"]
        assert offered(op, "--runtime", "") == ["gone", "main"]
        assert offered(op, "--in-environment", "") == ["-", "prod"]
        assert {"probe.parent", "runs.list"} <= set(offered(op, ""))
        assert offered(op, "probe.paren") == ["probe.parent"]
    listed = ok(s.dispatch("runs.list", runtime="gone", all=True))["runs"]
    assert {run["operation"] for run in listed} == {"probe.nest", "probe.ok"}
    for filters in ({"runtime": "nosuch"}, {"module": "nosuch"}, {"in_environment": "nosuch"}):
        assert ok(s.dispatch("runs.list", **filters))["runs"] == []  # refuses nothing


# -- the CLI ----------------------------------------------------------------------------------


def test_cli_list_is_a_table(s, capsys, specs):
    s.dispatch("probe.ok")
    assert main(["--tenant", "acme", "runs", "list"], specs) == 0
    head, line = capsys.readouterr().out.splitlines()
    assert head.split() == ["run_id", "operation", "level", "status", "started", "duration",
                            "children", "parent"]  # fmt: skip
    assert "probe.ok" in line and "success" in line


@pytest.mark.parametrize(
    "argv",
    [
        ["list"],
        ["list", "--all", "--limit", "3"],
        ["show", "@last-run"],
        ["recent"],
        ["log", "@last-run"],
    ],  # fmt: skip
)
def test_every_runs_command_takes_json(s, capsys, argv, specs):
    s.dispatch("probe.ok", say="hello")
    assert main(["--tenant", "acme", "--json", "runs", *argv], specs) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["schema_version"] == 1 and printed["status"] == "success"
    assert printed["operation"] == f"runs.{argv[0]}"


def test_a_bad_filter_in_the_cli_names_its_flag(s, capsys, specs):
    assert main(["--tenant", "acme", "runs", "list", "--limit", "0"], specs) == 2
    assert "--limit 20" in capsys.readouterr().err
    assert main(["--tenant", "acme", "runs", "list", "--limit", "abc"], specs) == 2
    assert "whole number, e.g. --limit 50" in capsys.readouterr().err
    assert main(["--tenant", "acme", "runs", "list", "--since", ""], specs) == 2
    assert "--since" in capsys.readouterr().err


def test_runs_config_fields_have_help_and_refuse_a_value_out_of_range():
    import dataclasses

    from toft.core.errors import HandlerError

    for f in dataclasses.fields(RunsConfig):
        if f.name not in ("scope", "catalog"):
            assert f.metadata["help"], f.name
    assert (RunsConfig().max_log_bytes, RunsConfig().keep_log_days) == (1024 * 1024, 30)
    for bad in ({"max_log_bytes": -1}, {"keep_log_days": 0}):
        with pytest.raises(HandlerError) as e:
            RunsConfig(**bad)
        assert e.value.code == "INVALID_CONFIG" and e.value.hint


def test_the_sessions_running_jobs_are_read_without_recording_a_run(s):
    """Ticket 30's review: `current()` read them with `sessions.list`, a run of its own,
    which moved `@last-run` off the call the user made."""
    assert s.dispatch("probe.ok").ok
    assert s.current().jobs == ()
    assert [r["operation"] for r in runs(s, all=True)] == ["probe.ok"]


# -- reads with recording off (the console's own) -----------------------------------------------


def test_a_read_with_recording_off_adds_nothing_to_run_history(s):
    assert ok(s.read("probe.parent")) == {}  # its reading children neither
    assert ok(s.read("sessions.list"))["sessions"]
    assert runs(s, all=True) == []
    ok(s.dispatch("sessions.list"))
    assert [r["operation"] for r in runs(s, all=True)] == ["sessions.list"]
    assert ok(s.read("runs.show", run_id="@last-run"))["operation"] == "sessions.list"
