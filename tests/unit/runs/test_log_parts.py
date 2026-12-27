"""`runs.log` a part at a time, as the console's log viewer reads it: a running job's log live,
from its worker's `worker.log`, and a kept one; and what `runs.show` says of a running job."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from toft.core.redact import Scrubber
from toft.core.tenant import TenantContext
from toft.dispatch import RunLog
from toft.dispatch.jobs import LOG_FILE
from toft.runs.catalog import RunHistory, RunsConfig
from toft.session import Session

from .conftest import CONNECTIONS, LEAK, MARKER, err, ok, show


def write(job, text: str | bytes, *, more: bool = False) -> None:
    """What the job's worker has written to its log so far (`more`: after what is there)."""
    data = text if isinstance(text, bytes) else text.encode("utf-8")
    with (Path(job.temp_folder) / LOG_FILE).open("ab" if more else "wb") as log:
        log.write(data)


def part(s: Session, run_id: str, **bounds: Any) -> dict[str, Any]:
    return ok(s.read("runs.log", run_id=run_id, **bounds))


# -- live -----------------------------------------------------------------------------------------


def test_a_running_jobs_log_is_read_live_and_followed(s, running_job):
    write(running_job, "reading\nrow 1\nrow")  # its last line is half written
    first = part(s, running_job.run_id)
    assert first["live"] is True and first["log"] == "reading\nrow 1\n"
    write(running_job, " 2\n", more=True)
    then = part(s, running_job.run_id, after=first["end"])
    assert then["log"] == "row 2\n" and then["start"] == first["end"]
    nothing = part(s, running_job.run_id, after=then["end"])
    assert (nothing["log"], nothing["end"]) == ("", then["end"])


def test_a_live_log_shows_its_end_first_and_goes_back_by_parts(s, running_job):
    write(running_job, "".join(f"line {i:04d}\n" for i in range(1000)))  # 10,000 bytes
    last = part(s, running_job.run_id, limit=25)
    assert last["log"] == "line 0998\nline 0999\n" and last["end"] == last["size"] == 10_000
    before = part(s, running_job.run_id, before=last["start"], limit=25)
    assert before["log"] == "line 0996\nline 0997\n" and before["end"] == last["start"]
    top = part(s, running_job.run_id, before=20, limit=100)
    assert (top["start"], top["log"]) == (0, "line 0000\nline 0001\n")
    assert part(s, running_job.run_id, after=0, limit=25)["log"] == "line 0000\nline 0001\n"


def test_a_live_log_is_scrubbed_again_and_a_part_shows_no_rest_of_a_secret(s, running_job):
    """Its worker scrubbed it before it was written; what still looks like a secret goes."""
    write(running_job, f"PGPASSWORD={MARKER}\nnext\n")
    assert part(s, running_job.run_id)["log"] == "PGPASSWORD=<redacted>\nnext\n"
    cut = len("PGPASSWORD=hunter")
    rest = part(s, running_job.run_id, after=cut)["log"]
    assert rest == "\nnext\n"


@pytest.mark.parametrize("secret", [f"PGPASSWORD={MARKER}", f"ghp_{'aB3x' * 9}", *CONNECTIONS])
def test_a_part_that_ends_in_a_secret_shows_no_beginning_of_it(s, running_job, secret):
    """In a long line that its worker did not scrub: the part before a place in it, the one from
    there on, and one that a limit ends there."""
    lead = "." * 60 + " "
    log = f"{lead}{secret} {'.' * 60}\n"
    write(running_job, log)
    shown = Scrubber().scrub(log)
    assert LEAK not in shown and secret not in shown
    for at in range(len(lead) - 3, len(lead) + len(secret) + 3):
        before = part(s, running_job.run_id, before=at)
        assert before["log"] + part(s, running_job.run_id, after=at)["log"] == shown, at
        assert part(s, running_job.run_id, after=0, limit=at)["log"] == before["log"]


def test_a_part_that_ends_in_a_long_secret_shows_nothing_of_it_either(s, running_job):
    """What tells that it is one, its `@`, stands 2 KB behind its beginning."""
    write(running_job, f". postgres://bob:{'Zq8k' * 500}@db/x and on\n")
    for at in (20, 1000, 2000):
        assert part(s, running_job.run_id, before=at)["log"] == ". <connection string>"
        assert part(s, running_job.run_id, after=at)["log"] == " and on\n"


def test_a_secret_whose_end_is_not_written_yet_shows_no_more_of_itself_in_the_next_part(
    s, running_job
):
    """What nobody can tell for a secret yet shows as it is; the next part leaves its rest out."""
    write(running_job, "." * 60 + " postgres://bob:Zq8k")
    first = part(s, running_job.run_id, after=0, limit=80)
    assert first["log"].endswith("postgres://bob:Zq8k")
    write(running_job, "LmW2xYt5@db/x and on\n", more=True)
    assert part(s, running_job.run_id, after=first["end"])["log"] == " and on\n"
    assert "Zq8k" not in part(s, running_job.run_id, after=0, limit=80)["log"]


def test_a_long_line_and_a_split_character_come_in_parts_that_go_on(s, running_job):
    write(running_job, "é" * 5000 + "\n")  # one line, longer than a part
    got, at = "", 0
    for _ in range(100):
        now = part(s, running_job.run_id, after=at, limit=999)
        got, at = got + now["log"], now["end"]
        if at == now["size"]:
            break
    assert got == "é" * 5000 + "\n"
    assert "�" not in part(s, running_job.run_id, before=at, limit=999)["log"]


def test_a_progress_bar_that_ends_no_line_is_still_followed(s, running_job):
    write(running_job, "\r 10%\r 20%\r 30%")
    assert part(s, running_job.run_id)["log"] == "\r 10%\r 20%\r"


def test_bytes_that_are_no_text_are_shown_and_never_an_error(s, running_job):
    write(running_job, b"\xff\xfe\x00ok\n")
    assert part(s, running_job.run_id)["log"].endswith("ok\n")


def test_a_job_whose_log_is_not_there_yet_says_so(s, running_job):
    said = part(s, running_job.run_id)
    assert said["log"] is None and said["live"] is True and "nothing yet" in said["note"]


def test_a_position_past_the_end_reads_from_the_end(s, running_job):
    write(running_job, "one\n")
    now = part(s, running_job.run_id, after=99)
    assert (now["log"], now["start"], now["end"]) == ("", 4, 4)


@pytest.mark.parametrize(
    "bounds", [{"after": -1}, {"before": -1}, {"limit": 0}, {"after": 0, "before": 9}]
)
def test_bounds_that_name_no_part_are_refused(s, running_job, bounds):
    assert err(s.dispatch("runs.log", run_id=running_job.run_id, **bounds)).code == "INVALID_PARAMS"


def test_reading_a_live_log_adds_nothing_to_run_history(s, running_job):
    write(running_job, "one\n")
    before = ok(s.read("runs.list", all=True))["runs"]
    for _ in range(3):
        part(s, running_job.run_id)
        ok(s.read("runs.show", run_id=running_job.run_id))
    after = ok(s.read("runs.list", all=True))["runs"]
    assert [r["run_id"] for r in after] == [r["run_id"] for r in before]


def test_a_part_of_a_200_mb_log_is_read_quickly(s, running_job):
    line = b"2026-12-22 10:00:00 loaded one more row of the table\n"
    write(running_job, line * (200_000_000 // len(line)))
    began = time.perf_counter()
    last = part(s, running_job.run_id, limit=256 * 1024)
    part(s, running_job.run_id, before=last["start"] // 2, limit=256 * 1024)
    part(s, running_job.run_id)  # the CLI's: no more than a kept log's cap
    assert time.perf_counter() - began < 2.0
    assert last["size"] > 190_000_000 and len(last["log"]) <= 256 * 1024


# -- kept -----------------------------------------------------------------------------------------


def test_a_kept_log_is_read_by_parts_too(s):
    said = s.dispatch("probe.ok", say="hello", times=5)
    last = part(s, said.run_id, limit=13)
    assert (last["log"], last["live"], last["size"]) == ("hello\nhello\n", False, 30)
    before = part(s, said.run_id, before=last["start"], limit=100)
    assert before["log"] == "hello\n" * 3 and before["start"] == 0
    assert part(s, said.run_id, after=30)["log"] == ""
    whole = part(s, said.run_id)
    assert whole["log"] == "hello\n" * 5 and "start" not in whole  # as toft runs log prints it


def test_a_kept_log_with_no_line_end_at_its_end_is_read_to_its_end(home, s):
    said = s.dispatch("probe.ok")
    history = RunHistory(TenantContext.at(home, "acme"), RunsConfig())
    history.cancelled(said.run_id, "KeyboardInterrupt", log=RunLog("one\ntwo", 7, 0))
    assert part(s, said.run_id, limit=100)["log"] == "one\ntwo"


def test_a_kept_log_that_an_older_toft_did_not_scrub_shows_no_half_of_a_secret(home, s):
    said = s.dispatch("probe.ok")
    log = "." * 60 + " postgres://bob:Zq8kLmW2xYt5@db/x\nend\n"
    history = RunHistory(TenantContext.at(home, "acme"), RunsConfig())
    history.cancelled(said.run_id, "KeyboardInterrupt", log=RunLog(log, len(log), 0))
    for at in range(76, 94):
        assert part(s, said.run_id, before=at)["log"] == "." * 60 + " <connection string>"
        assert part(s, said.run_id, after=at)["log"] == "\nend\n"


def test_a_password_that_sql_sets_is_in_no_part_of_a_log(home, s):
    """What says that it is one stands in the part before. A log that was kept before toft knew
    these words is read so too."""
    said = s.dispatch("probe.ok")
    log = "." * 60 + "\nALTER USER bob\n  IDENTIFIED BY\n  Zq8kLmW2xYt5\nend\n"
    history = RunHistory(TenantContext.at(home, "acme"), RunsConfig())
    history.cancelled(said.run_id, "KeyboardInterrupt", log=RunLog(log, len(log), 0))
    assert "BY\n  <redacted>\nend" in part(s, said.run_id, limit=1000)["log"]
    for at in range(61, len(log)):
        shown = [part(s, said.run_id, **{side: at})["log"] for side in ("before", "after")]
        assert not any(piece in one for one in shown for piece in ("Zq8k", "mW2x", "xYt5"))


def test_a_childs_log_names_the_run_that_holds_it(s):
    top = s.dispatch("probe.parent")
    child = show(s, top.run_id)["children"][0]["run_id"]
    assert part(s, child)["kept_in"] == top.run_id


# -- runs.show of a job ---------------------------------------------------------------------------


def test_show_says_whether_a_run_is_a_running_job_and_what_opened_its_session(s, running_job):
    shown = show(s, running_job.run_id)
    assert shown["job"] is True and shown["runs_in"] == "etl"
    ok(s.dispatch("runs.cancel", run_id=running_job.run_id))
    assert show(s, running_job.run_id)["job"] is False
    said = s.dispatch("probe.ok")
    shown = show(s, said.run_id)
    assert (shown["job"], shown["runs_in"], shown["opened_by"]) == (False, "main", "script")
