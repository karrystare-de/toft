"""Each call's log: what it wrote to stderr, redacted, its end kept up to
`RunsConfig.max_log_bytes`, pruned after `keep_log_days` while its run stays, and shown by
`toft runs log`. The clock is injected; nothing sleeps."""

from __future__ import annotations

import io
import logging
import sys
from datetime import UTC, datetime, timedelta

import pytest

from toft.cli import main
from toft.contracts import ExecutionResult, Status
from toft.dispatch import RunLog, RunStart
from toft.runs import RunHistory, RunsConfig
from toft.runs.catalog import RunCatalog
from toft.session import Session

from .conftest import MARKER, catalog_bytes, ok, rows, runs, show


def log(s, run_id: str = "@last-run") -> dict:
    return ok(s.dispatch("runs.log", run_id=run_id))


def test_what_a_call_writes_to_stderr_is_its_runs_log_with_secrets_redacted(s, home):
    s.dispatch("probe.ok", token=MARKER, say=f"using {MARKER} password={MARKER}x")
    got = log(s)
    assert got["log"] == "using <redacted> password=<redacted>\n"
    assert got["written"] == len(f"using {MARKER} password={MARKER}x\n") and got["cut"] == 0
    assert "note" not in got
    s.close()
    assert MARKER.encode() not in catalog_bytes(home)


def test_a_password_that_sql_sets_is_in_no_log(s, home):
    said = f"near: ALTER ROLE bob PASSWORD '{MARKER}'; CREATE USER a IDENTIFIED BY {MARKER}"
    s.dispatch("probe.ok", say=said)
    assert log(s)["log"] == (
        "near: ALTER ROLE bob PASSWORD '<redacted>'; CREATE USER a IDENTIFIED BY <redacted>\n"
    )
    s.close()
    assert MARKER.encode() not in catalog_bytes(home)


def test_a_logging_handler_made_before_the_first_call_writes_to_the_log(home, monkeypatch, specs):
    """`logging.basicConfig()` in a notebook's first cell, after its session opened: its handler
    binds the stream sys.stderr is then, the session's tee, so its lines are caught."""
    terminal = io.StringIO()
    monkeypatch.setattr(sys, "stderr", terminal)
    logger = logging.getLogger("probe")
    monkeypatch.setattr(logger, "propagate", False)
    with Session("acme", specs=specs) as s:
        handler = logging.StreamHandler()  # binds sys.stderr now
        logger.addHandler(handler)
        try:
            s.dispatch("probe.ok", logs=f"logged {MARKER}", token=MARKER)
        finally:
            logger.removeHandler(handler)
        assert log(s)["log"] == "logged <redacted>\n"
    assert terminal.getvalue() == f"logged {MARKER}\n"  # once, as it was written


def test_a_logging_handler_made_before_the_session_opened_writes_to_the_log(
    home, monkeypatch, specs
):
    """An app's handler, made at start-up before its session opened, holds the stream stderr was
    then: the session points it at its tee while it is open, and back when it closes."""
    terminal = io.StringIO()
    monkeypatch.setattr(sys, "stderr", terminal)
    logger = logging.getLogger("probe")
    monkeypatch.setattr(logger, "propagate", False)
    handler = logging.StreamHandler()  # binds the terminal: no session yet
    monkeypatch.setattr(logger, "handlers", [handler])
    with Session("acme", specs=specs) as s:
        s.dispatch("probe.ok", logs=f"logged {MARKER}", token=MARKER)
        assert log(s)["log"] == "logged <redacted>\n"
    assert handler.stream is terminal  # put back when the session closed
    assert terminal.getvalue() == f"logged {MARKER}\n"  # once, as it was written


def test_the_session_puts_stderr_back_when_it_closes(home, monkeypatch, specs):
    terminal = io.StringIO()
    monkeypatch.setattr(sys, "stderr", terminal)
    s = Session("acme", specs=specs)
    assert sys.stderr is not terminal  # the tee, from the session's start
    s.close()
    assert sys.stderr is terminal
    with Session("acme", configs={"runs": RunsConfig(max_log_bytes=0)}, specs=specs):
        assert sys.stderr is terminal  # a session that keeps no log leaves it alone


def test_a_failed_or_cancelled_call_keeps_its_log(s, home):
    s.dispatch("probe.fail", token=MARKER)
    assert log(s)["log"] == "failing with <redacted>\n"
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("probe.stop")
    assert runs(s)[0]["status"] == "cancelled" and log(s)["log"] == "stopping\n"


def test_a_child_writes_to_the_log_of_the_call_it_is_part_of(s):
    top = s.dispatch("probe.parent")
    assert log(s, top.run_id)["log"] == "parent says\nchild says\n"
    child = show(s, top.run_id)["children"][0]["run_id"]
    got = log(s, child)
    assert got["log"] is None and f"toft runs log {top.run_id}" in got["note"]


def test_a_log_keeps_its_end_and_says_how_much_was_cut(home, specs):
    with Session("acme", configs={"runs": RunsConfig(max_log_bytes=100)}, specs=specs) as s:
        s.dispatch("probe.ok", say="0123456789 line", times=50)  # 16 bytes a line, 800 in all
        got = log(s)
    assert got["log"] == "0123456789 line\n" * 6  # whole lines only: 96 bytes of the end
    assert (got["written"], got["cut"]) == (800, 704)
    assert "704 B were cut" in got["note"] and "at most 100 B" in got["note"]


def test_the_cap_is_one_mib_by_default(s):
    s.dispatch("probe.ok", say="x" * 1023, times=1100)  # 1024 bytes a line: 1.07 MiB
    got = log(s)
    assert len(got["log"].encode()) == 1024 * 1024 and got["cut"] == 1024 * (1100 - 1024)


def test_a_call_that_wrote_nothing_or_kept_no_log_says_so(home, specs):
    with Session("acme", specs=specs) as s:
        s.dispatch("probe.ok")
        assert log(s) | {"run_id": None} == {
            "run_id": None,
            "operation": "probe.ok",
            "log": None,
            "note": "it wrote nothing to stderr",
        }
    with Session("acme", configs={"runs": RunsConfig(max_log_bytes=0)}, specs=specs) as s:
        s.dispatch("probe.ok", say="unkept")
        assert "no log was kept" in log(s)["note"] and "max_log_bytes" in log(s)["note"]


def test_a_run_that_is_still_running_or_was_interrupted_has_no_log_yet(s, home):
    history = RunHistory(s.context, RunsConfig())
    history.started(_run("01JRUNNING0000000000000000"))
    assert "still running" in log(s, "01JRUNNING")["note"]
    history.started(_run("01JDEAD0000000000000000000"))
    with RunCatalog.for_tenant(s.context) as cat:  # as a crashed process leaves it
        cat.execute("UPDATE runs SET pid = -1 WHERE id = '01JDEAD0000000000000000000'")
    assert "process ended" in log(s, "01JDEAD")["note"]


# -- pruning, with the clock injected ------------------------------------------------------------


def _run(run_id: str) -> RunStart:
    return RunStart(
        run_id=run_id,
        operation="probe.ok",
        module="probe",
        safety_tier="S0",
        caller=None,
        parent_run_id=None,
        tenant="acme",
        level="tenant",
        environment=None,
        session_id="01JSESSION0000000000000000",
        params={},
    )


def _logged(history: RunHistory, run_id: str, text: str) -> None:
    history.started(_run(run_id))
    result = ExecutionResult(run_id=run_id, operation="probe.ok", status=Status.SUCCESS)
    history.finished(result, log=RunLog(text, len(text.encode())))


def test_a_log_older_than_keep_log_days_is_pruned_and_its_run_stays(s, home):
    now = datetime.now(UTC)
    clock = {"now": now - timedelta(days=31)}
    history = RunHistory(s.context, RunsConfig(), clock=lambda: clock["now"])
    _logged(history, "01JOLD00000000000000000000", "old log\n")
    clock["now"] = now - timedelta(days=29)
    _logged(history, "01JRECENT00000000000000000", "recent log\n")
    assert log(s, "01JRECENT")["log"] == "recent log\n"
    old = log(s, "01JOLD")  # older than 30 days: pruned as it is read, too
    assert old["log"] is None and "pruned" in old["note"] and "30 days" in old["note"]
    assert "toft runs show 01JOLD00000000000000000000" in old["note"]
    assert len(rows(home, "SELECT * FROM logs")) == 2  # not deleted until a log is kept
    s.dispatch("probe.ok", say="new")  # keeping a log prunes the old ones
    kept = [r["run_id"] for r in rows(home, "SELECT run_id FROM logs ORDER BY run_id")]
    assert kept == ["01JRECENT00000000000000000", runs(s)[0]["run_id"]]
    assert show(s, "01JOLD")["status"] == "success"  # the run itself stays


def test_a_pruned_log_leaves_no_byte_of_its_text_on_disk(s, home):
    """secure_delete: the pruned text is overwritten, not left in the file's free pages or
    its write-ahead log."""
    now = datetime.now(UTC)
    clock = {"now": now - timedelta(days=31)}
    history = RunHistory(s.context, RunsConfig(), clock=lambda: clock["now"])
    _logged(history, "01JOLD00000000000000000000", "PRUNEDMARKER-" * 300 + "\n")
    clock["now"] = now
    _logged(history, "01JNEW00000000000000000000", "new log\n")  # prunes the old one
    assert rows(home, "SELECT run_id FROM logs") == [{"run_id": "01JNEW00000000000000000000"}]
    s.close()
    assert b"PRUNEDMARKER" not in catalog_bytes(home)


def test_keep_log_days_is_the_config(s, home):
    clock = {"now": datetime.now(UTC) - timedelta(days=3)}
    history = RunHistory(s.context, RunsConfig(keep_log_days=2), clock=lambda: clock["now"])
    _logged(history, "01JTHREE000000000000000000", "three days old\n")
    clock["now"] = datetime.now(UTC)
    _logged(history, "01JNOW0000000000000000000Z", "now\n")
    assert rows(home, "SELECT run_id FROM logs") == [{"run_id": "01JNOW0000000000000000000Z"}]


# -- the CLI -----------------------------------------------------------------------------------


def test_cli_runs_log_prints_the_log_as_lines(s, capsys, specs):
    s.dispatch("probe.parent")
    capsys.readouterr()
    assert main(["--tenant", "acme", "runs", "log", "@last-run"], specs) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[-3:] == ["log:", "  parent says", "  child says"]


def test_cli_runs_log_of_an_unknown_run_says_how_to_find_one(s, capsys, specs):
    assert main(["--tenant", "acme", "runs", "log", "01JZZZ"], specs) == 3
    err = capsys.readouterr().err
    assert "error RUN_NOT_FOUND" in err and "toft --tenant acme runs list" in err
