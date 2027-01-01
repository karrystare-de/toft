"""`runs.doctor`: what it finds out of step in the run history, that `--repair` mends it, and that
what is all right, or somebody else's to end, is no finding."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.cli import main
from toft.contracts import Status
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext
from toft.dispatch import ModuleSpec
from toft.runs import doctor
from toft.runs.catalog import RunHistory, RunsConfig
from toft.runs.doctor import REPAIR
from toft.session import Session

from .conftest import err, ok, rows, show
from .test_cleaning import MAKER, aged, gc, ids, ran
from .test_session_finished import ENDS, KEPT, started

NOBODY = 4_000_000  # the pid of no process
LOST = "01J00000000000000000000GNE"  # a session that no record names, as a command's is


@pytest.fixture
def specs(specs) -> tuple[ModuleSpec, ...]:
    """With an operation that changes what it is told to."""
    return (*specs, MAKER)


def change(home: Path, sql: str, *args: Any) -> None:
    """Change the history by itself, as no toft does: no key holds, and no trigger is missed."""
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con, con:
        con.execute(sql, args)


def looked(s, **params: Any) -> dict[str, Any]:
    return s.dispatch("runs.doctor", **params).report


def found(s) -> list[str]:
    return [one["code"] for one in looked(s)["findings"]]


def left(home: Path, run_id: str, session: str | None = LOST) -> str:
    """Have the run as a killed process leaves it."""
    change(
        home,
        "UPDATE runs SET status = 'running', finished_at = NULL, result_json = NULL, pid = ?, "
        "session_id = ? WHERE id = ?",
        NOBODY, session, run_id,
    )  # fmt: skip
    return run_id


def test_a_history_in_step_has_no_finding_and_a_look_makes_none(s, home):
    assert found(s) == []
    assert not (home / "tenants/personal/catalogs/runs.sqlite").exists()
    ran(s, "probe.parent"), ran(s, "probe.fail")
    ok(s.dispatch("runs.doctor"))
    assert found(s) == [] and looked(s)["runs"] > 4


def test_a_run_whose_process_was_killed_gets_its_end(s, home):
    tree = ran(s, "probe.parent")
    (child, *_) = [r["id"] for r in rows(home) if r["parent_run_id"] == tree]
    aged(home, 3)
    left(home, tree), left(home, child)
    done = s.dispatch("runs.doctor")
    (said,) = done.report["findings"]
    assert said["code"] == "RUNS_INTERRUPTED" and "2 runs" in said["what"] and tree in said["what"]
    assert said["fix"].startswith(REPAIR) and not done.errors
    assert show(s, tree)["finished_at"] is None  # it only looked

    mended = s.dispatch("runs.doctor", repair=True)
    assert mended.ok and [one["outcome"] for one in mended.report["repaired"]] == ["fixed"]
    assert found(s) == []
    run = show(s, tree)
    assert run["status"] == "interrupted" and run["result"]["errors"][0]["code"] == "INTERRUPTED"
    # it ended then, not now: Today would show it as new, and it would never be old enough to go
    assert run["finished_at"][:10] == run["started_at"][:10]
    assert run["finished_at"] >= show(s, child)["finished_at"]


def test_what_keeps_how_a_run_ends_is_told(home, specs):
    ENDS.clear()
    with Session("acme", specs=(*specs, KEPT)) as s:
        history = RunHistory(TenantContext.at(home, "acme"), RunsConfig())
        one = left(home, started(history, LOST, operation="kept.work"))
        dry = left(home, started(history, LOST, operation="kept.work", dry_run=True))
        ok(s.dispatch("runs.doctor", repair=True))
        assert [(one, "interrupted")] == ENDS and show(s, dry)["status"] == "interrupted"


def test_a_run_that_goes_on_is_none_and_one_that_does_for_long_is_noted(s, home):
    run = ran(s)
    change(home, "UPDATE runs SET status = 'running', finished_at = NULL WHERE id = ?", run)
    assert looked(s)["findings"] == [] and "notes" not in looked(s)
    change(home, "UPDATE runs SET started_at = '2026-01-01T00:00:00.000+00:00' WHERE id = ?", run)
    said = looked(s)
    assert said["findings"] == []  # it may have to
    (note,) = said["notes"]
    assert note["code"] == "RUN_GOES_ON" and run in note["message"]
    assert f"toft runs cancel {run}" in note["hint"]


def test_what_an_open_session_left_is_its_own_to_end(s, home):
    left(home, ran(s), session=str(s.token))
    assert found(s) == []


def test_a_job_whose_end_its_main_still_tells_is_left_to_it(s, home, running_job):
    """Its worker is done, and the command that began it does what is left, such as to put 1,000
    files in place."""
    left(home, running_job.run_id)
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/sessions.sqlite")) as con, con:
        con.execute("UPDATE jobs SET pid = ?, session = ?, started_by = ?", (NOBODY, LOST, LOST))
    assert ok(s.dispatch("runs.doctor", repair=True))["repaired"] == []
    (run,) = rows(home, f"SELECT finished_at FROM runs WHERE id = '{running_job.run_id}'")
    assert run["finished_at"] is None


def test_a_log_without_its_run_is_deleted(s, home):
    gone, stays = ran(s, say="gone"), ran(s, say="stays")
    change(home, "DELETE FROM runs WHERE id = ?", gone)  # its log goes with it only in toft
    (said,) = looked(s)["findings"]
    assert (said["code"], said["what"]) == ("RUNS_LOG_ORPHANED", "1 log of runs that are gone")
    ok(s.dispatch("runs.doctor", repair=True))
    assert [r["run_id"] for r in rows(home, "SELECT run_id FROM logs")] == [stays]
    assert found(s) == []


BROKEN = {
    "a row is gone": "DELETE FROM touched WHERE run_id = ?",
    "a row too many": "INSERT INTO touched VALUES ('A9', '2026-01-01', ?)",
    "nothing keeps it": "DROP TRIGGER runs_touched_ended",
}


@pytest.mark.parametrize("how", BROKEN)
def test_an_index_out_of_step_is_made_anew_and_no_run_is_deleted_before(s, home, how):
    first, last = (ran(s, "maker.write", text="A1") for _ in range(2))
    before = rows(home, "SELECT * FROM touched ORDER BY 1, 2, 3")
    aged(home)
    ok(s.dispatch("runs.doctor", repair=True))  # the ages, which no toft changes
    assert found(s) == []
    change(home, BROKEN[how], *([last] if "?" in BROKEN[how] else []))
    assert found(s) == ["RUNS_INDEX_STALE"]
    refused = err(s.dispatch("runs.gc"))
    assert refused.code == "RUNS_INDEX_STALE" and refused.hint.startswith(REPAIR)
    assert {first, last} <= set(ids(home))

    assert ok(s.dispatch("runs.doctor", repair=True))["repaired"][0]["outcome"] == "fixed"
    assert found(s) == [] and len(rows(home, "SELECT * FROM touched")) == len(before)
    new = ran(s, "maker.write", text="A1")  # it is kept again
    assert new in {row["run_id"] for row in rows(home, "SELECT * FROM touched")}
    assert found(s) == [] and gc(s)["removed"] >= 1


def test_a_large_history_says_what_makes_it_smaller(s, home, monkeypatch):
    ran(s, say="a line", times=2000)
    assert found(s) == []
    monkeypatch.setattr(doctor, "LARGE", 1000)
    (new,) = looked(s)["findings"]
    assert new["code"] == "RUNS_HISTORY_LARGE" and "older-than 30d" in new["fix"]
    aged(home)
    (old,) = looked(s)["findings"]
    assert "toft runs gc (with --dry-run" in old["fix"] and "logs take" not in old["what"]
    # only the owner can say which runs may go
    left_so = s.dispatch("runs.doctor", repair=True)
    assert left_so.status is Status.PARTIAL and ids(home, "probe.ok")
    ran(s, say="a line of a log that is long" * 20, times=2000)
    (logs,) = looked(s)["findings"]
    assert "logs take" in logs["what"] and "keep_log_days" in logs["fix"]


def test_from_a_tenant_personal_is_looked_at_and_not_mended(s, home):
    ok(s.personal.dispatch("probe.ok"))
    with pytest.raises(HandlerError) as refused:
        s.personal.dispatch("runs.doctor", repair=True).raise_for_error()
    assert refused.value.code == "PERSONAL_READ_ONLY"


def test_from_a_tenant_why_personal_s_runs_can_t_be_read(s, home, specs):
    with Session("personal", opened_by="script", specs=specs) as mine:
        ok(mine.dispatch("probe.ok"))
    assert found(s) == []
    file = home / "tenants/personal/catalogs/runs.sqlite"
    with closing(sqlite3.connect(file)) as con, con:
        con.execute("PRAGMA user_version = 1")
    (one,) = looked(s)["findings"]
    assert one["code"] == "CATALOG_OUTDATED" and "toft --tenant personal runs presets" in one["fix"]


def test_an_archived_tenant_is_looked_at_and_not_mended(s, home, capsys, specs):
    left(home, ran(s))
    s.close()
    assert main(["tenant", "archive", "acme"], specs) == 0
    assert main(["--tenant", "acme", "runs", "doctor"], specs) == 0
    assert "RUNS_INTERRUPTED" in "".join(capsys.readouterr())
    assert main(["--tenant", "acme", "runs", "doctor", "--repair"], specs) != 0
    assert "TENANT_ARCHIVED" in "".join(capsys.readouterr())


def test_toft_doctor_gathers_it(s, home, capsys, specs):
    run = left(home, ran(s))
    assert main(["--tenant", "acme", "doctor"], specs) == 5
    said = capsys.readouterr().out
    assert "RUNS_INTERRUPTED" in said and run in said and REPAIR.removeprefix("toft ") in said
