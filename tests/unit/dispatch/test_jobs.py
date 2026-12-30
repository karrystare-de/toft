"""A job's grant record and the files of its temp scope (`toft.dispatch.jobs`): what the record
keeps of the ticket (no secret: a job whose deferred write holds one keeps none and ends with
main), the ticket read back from it, the result and the log a worker kept, and the stop file."""

from __future__ import annotations

import dataclasses
import json
import os
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest

from toft.contracts import Call, DeferredGrant, Ticket
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.processes import ProcessIdentity
from toft.dispatch import Handler, Outcome, Request
from toft.dispatch.handler import Planned
from toft.dispatch.jobs import (
    LOG_FILE,
    RESULT_FILE,
    JobReport,
    ask_to_stop,
    grant_ticket,
    job_grants,
    log_chunks,
    read_result,
)
from toft.dispatch.progress import PROGRESS_FILE, read_progress, write_progress
from toft.dispatch.writes import left_in_tables, read_writes, say_no_write, say_write
from toft.sessions.jobs import job_report

from ..conftest import job_grants_text, job_record

# `code`: a field the operation keeps secret, named so that only its field says so
KEEP = Call("probe", "probe.keep", {"name": "kept", "code": ""})
GONE = ProcessIdentity(1, "a start long gone")


@dataclass(frozen=True, kw_only=True)
class KeepParams(Params):
    name: str = field(metadata={"help": "What it keeps."})
    code: str = field(default="", metadata={"help": "A secret.", "secret": True})


@dataclass(frozen=True, kw_only=True)
class CallParams(Params):
    token: str = field(default="", metadata={"help": "A secret.", "secret": True})


class Keep(Handler):
    """A main-side write a job defers."""

    name = "probe.keep"
    module = "probe"
    safety_tier = "S1"
    params_cls = KeepParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


def handler_for(operation: str) -> type[Handler]:
    """The Dispatcher's `handler_for`, for the one operation a job defers here."""
    assert operation == Keep.name
    return Keep


def a_ticket(*deferred: DeferredGrant) -> Ticket:
    return Ticket(
        ticket_id=new_id(),
        toft_version="0",
        tenant="acme",
        run_id=new_id(),
        operation="probe.call",
        params={},
        deferred=deferred,
        temp="t",
        planned_at=datetime.now(UTC),
    )


def test_a_job_whose_deferred_write_holds_a_secret_keeps_none_and_ends_with_main():
    """A deferred write whose params hold a secret (a value the call met as one, or a field
    its operation keeps secret) is never kept for a later session: the job ends with main
    (the owner's call), and its record keeps no deferred write at all. One with none keeps
    them all, and outlives main."""
    marker = "jg-5ecret-marker-77"
    met = DeferredGrant(Call("probe", "probe.keep", {"name": marker, "code": ""}))
    field_secret = DeferredGrant(Call("probe", "probe.keep", {"name": "x", "code": "other"}))
    for deferred in (met, field_secret):
        granted = job_grants(
            a_ticket(deferred, DeferredGrant(KEEP)), CallParams(token=marker), handler_for
        )
        assert granted.ends_with_main and json.loads(granted.text)["deferred"] == []
        assert marker not in granted.text and "other" not in granted.text
    free = job_grants(a_ticket(DeferredGrant(KEEP)), CallParams(token=marker), handler_for)
    assert not free.ends_with_main
    assert [g["call"] for g in json.loads(free.text)["deferred"]] == [KEEP.to_dict()]


def test_a_secret_in_the_name_of_a_job_s_file_ends_the_job_with_main():
    """The name the plan gave the file is in the record as it is, so a job with a value there is
    kept no more than one with it in the write's params. The folder alone says nothing."""
    marker = "jg-5ecret-marker-79"
    named = DeferredGrant(KEEP, "out", files=("out/a.csv", f"out/{marker}.csv"))
    granted = job_grants(a_ticket(named), CallParams(token=marker), handler_for)
    assert granted.ends_with_main and json.loads(granted.text)["deferred"] == []
    assert marker not in granted.text
    clean = DeferredGrant(KEEP, "out", files=("out/a.csv",))
    free = job_grants(a_ticket(clean), CallParams(token=marker), handler_for)
    assert not free.ends_with_main
    assert [g["files"] for g in json.loads(free.text)["deferred"]] == [["out/a.csv"]]


def test_a_grant_record_keeps_what_the_job_s_end_is_told_with_and_no_secret(tmp_path):
    """So whoever ends a job whose main is gone tells what its main would have. With a secret in
    it the record keeps none of it: its operation is told of the run and its status alone."""
    marker = "jg-5ecret-marker-78"

    def at_end(told):
        granted = job_grants(a_ticket(), CallParams(token=marker), handler_for, told)
        assert marker not in granted.text and not granted.ends_with_main
        job = job_record(temp=tmp_path, worker=GONE, grants=granted.text)
        return JobReport.from_dict(job_report(job)).at_end

    assert at_end({"name": "a", "rev": 3}) == {"name": "a", "rev": 3}
    assert at_end({"name": f"a {marker}", "rev": 3}) == {}
    assert at_end(None) is None  # told of nothing: a dry run, or no such operation


def a_request(temp: str | None) -> Request:
    planned = Planned(new_id(), datetime.now(UTC), temp)
    return Request(planned.run_id, "probe.call", CallParams(), planned=planned)


def test_a_job_s_progress_is_read_while_it_goes_on_and_whole(tmp_path):
    temp = tmp_path / "t-job"
    temp.mkdir()
    assert read_progress(str(temp)) is None  # it has said nothing yet
    write_progress(a_request(str(temp)), {"at": "half", "folder": tmp_path})
    assert read_progress(str(temp)) == {"at": "half", "folder": str(tmp_path)}
    write_progress(a_request(str(temp)), {"at": "home"})
    assert read_progress(str(temp)) == {"at": "home"}
    assert [f.name for f in temp.iterdir()] == [PROGRESS_FILE]  # nothing staged stays


@pytest.mark.parametrize(
    "written",
    [b"", b"{", b"[1]", b"\xff", b"[" * 200_000, b'{"at": "half"}', b'{"schema_version": 2}'],
    ids=len,
)
def test_a_progress_file_that_can_t_be_read_is_no_progress(written, tmp_path):
    """No object, or one of no schema version or another toft's."""
    (tmp_path / PROGRESS_FILE).write_bytes(written)
    assert read_progress(str(tmp_path)) is None


def test_a_progress_file_says_its_schema_version_and_none_is_told_of_it(tmp_path):
    write_progress(a_request(str(tmp_path)), {"at": "half"})
    kept = json.loads((tmp_path / PROGRESS_FILE).read_bytes())
    assert kept == {"schema_version": 1, "at": "half"}
    assert read_progress(str(tmp_path)) == {"at": "half"}


def test_each_write_of_a_job_says_its_own_and_keeps_what_the_others_said(tmp_path):
    """A pipeline's two writes, and one that `to` makes twice: the last word of each counts."""
    folder = str(tmp_path)
    orders, items = a_request(folder), a_request(folder)
    say_write(orders, "sales.orders")
    assert [issue.code for issue in left_in_tables(folder)] == ["MAY_BE_COMMITTED"]
    say_write(orders, "sales.orders", 0)
    say_write(items, "sales.items")
    said = [(write.table, write.run_id, write.version) for write in read_writes(folder)]
    assert said == [("sales.orders", orders.run_id, 0), ("sales.items", items.run_id, None)]
    say_no_write(items)
    (left,) = left_in_tables(folder)
    assert left.code == "COMMITTED_BEFORE_STOP" and "version 0 of sales.orders" in left.message


def test_progress_is_written_and_read_while_others_read_and_write_it(tmp_path):
    """As `toft pipeline runs` reads that of a run that goes on. Windows refuses to replace a file
    that is open, and to open one that is being replaced: for a moment only."""
    request, done, read = a_request(str(tmp_path)), threading.Event(), []
    write_progress(request, {"n": 0})

    def look() -> None:
        while not done.is_set():
            read.append(read_progress(str(tmp_path)))

    lookers = [threading.Thread(target=look) for _ in range(2)]
    for looker in lookers:
        looker.start()
    try:
        for n in range(1, 151):
            write_progress(request, {"n": n})
    finally:
        done.set()
        for looker in lookers:
            looker.join()
    assert None not in read and read_progress(str(tmp_path)) == {"n": 150}
    assert [f.name for f in tmp_path.iterdir()] == [PROGRESS_FILE]


def test_a_progress_file_that_is_a_link_elsewhere_is_not_read(tmp_path):
    temp = tmp_path / "t-job"
    temp.mkdir()
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_bytes(b'{"token": "x"}')
    os.link(elsewhere, temp / PROGRESS_FILE)
    assert read_progress(str(temp)) is None


def test_the_ticket_read_back_from_a_grant_record_is_the_one_it_kept(tmp_path):
    ticket = a_ticket(DeferredGrant(KEEP))
    granted = job_grants(ticket, CallParams(), handler_for)
    job = job_record(temp=tmp_path, worker=GONE, ticket_id=ticket.ticket_id, grants=granted.text)
    back = grant_ticket(JobReport.from_dict(job_report(job)), tenant="acme")
    assert (back.ticket_id, back.run_id, back.deferred) == (
        ticket.ticket_id,
        job.run_id,
        ticket.deferred,
    )
    assert back.planned_at == ticket.planned_at and back.params == {}


def test_a_grant_record_of_another_schema_version_is_refused(tmp_path):
    grants = job_grants_text(DeferredGrant(KEEP), schema_version=2)
    job = JobReport.from_dict(job_report(job_record(temp=tmp_path, worker=GONE, grants=grants)))
    with pytest.raises(HandlerError) as caught:
        grant_ticket(job, tenant="acme")
    assert caught.value.code == "UNSUPPORTED_SCHEMA_VERSION"
    assert "upgrade toft" in (caught.value.hint or "")


def test_a_result_file_that_is_no_file_of_its_scope_is_refused_never_read_as_none(tmp_path):
    """A result file hard linked to a file elsewhere: what failed is said (the run fails
    with it), never taken for a job that kept no result."""
    temp = tmp_path / "t-job"
    temp.mkdir()
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_bytes(b"{}")
    os.link(elsewhere, temp / RESULT_FILE)
    with pytest.raises(HandlerError) as caught:
        read_result(str(temp))
    assert caught.value.code == "HARD_LINKED_FILE"


def test_a_temp_scope_that_is_gone_holds_no_result_no_log_and_takes_no_stop(tmp_path):
    gone = str(tmp_path / "gone")
    assert not ask_to_stop(gone)
    assert read_result(gone) is None and read_progress(gone) is None
    with pytest.raises((OSError, HandlerError)):
        write_progress(a_request(gone), {"at": "half"})
    assert not (tmp_path / "gone").exists()
    assert list(log_chunks(gone)) == []


def test_a_jobs_log_is_read_whole_in_pieces_its_characters_never_split(tmp_path):
    """The whole log, so run history redacts it before it cuts it (`Capture.log`): a name
    and its secret are seen together, wherever the cut falls."""
    temp = tmp_path / "t-job"
    temp.mkdir()
    text = "é" * 100_000 + "\nPGPASSWORD=x\n" + "ü€" * 70_000
    (temp / LOG_FILE).write_bytes(text.encode("utf-8"))
    pieces = list(log_chunks(str(temp)))
    assert len(pieces) > 1 and "".join(pieces) == text


def test_a_log_that_is_no_file_of_its_scope_says_why_in_its_place(tmp_path):
    temp = tmp_path / "t-job"
    temp.mkdir()
    elsewhere = tmp_path / "elsewhere.log"
    elsewhere.write_text("someone else's\n", encoding="utf-8")
    os.link(elsewhere, temp / LOG_FILE)
    (said,) = log_chunks(str(temp))
    assert "HARD_LINKED_FILE" in said and "someone else's" not in said


def test_a_job_report_carries_where_it_ran(tmp_path):
    job = job_record(temp=tmp_path, worker=GONE, runtime="etl", installed="dataset")
    report = JobReport.from_dict(job_report(job))
    assert dataclasses.astuple(report.placement) == ("etl", "dataset", job.ticket_id)
    assert JobReport.from_dict({**report.to_dict(), "unknown": 1}) == report  # readers ignore it
    assert Path(report.temp_folder) == tmp_path
