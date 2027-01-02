"""A job: a one-shot call, which outlives main (the design, "Sessions": jobs outlive the
kernel that started them). Its result is kept in its temp scope as well as sent; what it
prints goes to its log; told to stop, it is interrupted; and killing main mid-job leaves it
running to its end, on every OS."""

from __future__ import annotations

import importlib
import io
import os
import subprocess
import sys
import time
import warnings
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from toft.contracts import BatchMessage, Call, DeferredGrant, RuntimeResult, Status, Ticket
from toft.core import paths
from toft.core.interrupts import pressed_again
from toft.dispatch._ticketrun import TicketRun
from toft.dispatch.channel import read_frame, write_frame
from toft.dispatch.jobs import (
    LOG_FILE,
    RESULT_FILE,
    STOP_FILE,
    UNSENT_FILE,
    ask_to_stop,
    log_chunks,
    mark_unsent,
    never_began,
    read_result,
)
from toft.dispatch.runlog import Capture
from toft.dispatch.values import ticket_temp
from toft.testing import held_open
from toft.worker import __main__ as worker_main
from toft.worker.__main__ import (
    EXIT_NO_TICKET,
    EXIT_OK,
    STDIN_GRACE_S,
    STOP_POLL_S,
    _LogScrubber,
    serve,
)

from ..conftest import start_main

KEEP = Call("probe", "probe.keep", {"name": "kept"})


def _wait_for(path: Path, wait_s: float, *, alive=None) -> None:
    deadline = time.monotonic() + wait_s
    while not path.exists():
        assert time.monotonic() < deadline, f"{path.name} never came"
        assert alive is None or alive(), "the process ended first"
        time.sleep(0.05)


def test_a_jobs_result_is_kept_in_its_temp_scope_as_the_frame_says(worker, make_ticket):
    ticket = make_ticket("probe.job", {"wait": False}, deferred=(DeferredGrant(KEEP),))
    write_frame(worker.process.stdin, "ticket", ticket.to_bytes())
    kind, payload = read_frame(worker.process.stdout)
    assert worker.exit_code() == 0
    kept = Path(ticket.temp) / RESULT_FILE
    assert kind == "result" and kept.read_bytes() == payload  # the frame's very bytes
    result = read_result(ticket.temp)
    assert result is not None and result.ticket_id == ticket.ticket_id
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert [e.call for e in result.effects] == [KEEP]


def test_a_job_begins_only_once_its_ticket_is_whole(start_worker, make_ticket):
    """`unsent`, which main leaves in the temp scope before it starts the worker, tells a later
    session that nothing of the job ran (`never_began`): it goes with the whole ticket, before
    the job runs, and stays when the ticket's end never comes. The worker then ends itself."""
    ticket = make_ticket("probe.job", {"wait": True}, deferred=(DeferredGrant(KEEP),))
    frame = io.BytesIO()
    write_frame(frame, "ticket", ticket.to_bytes())
    mark_unsent(ticket_temp(ticket))
    for part in (b"", frame.getvalue()[:-1]):
        killed = start_worker()
        killed.process.stdin.write(part)
        killed.process.stdin.close()  # as main's death closes it
        assert killed.exit_code() == EXIT_NO_TICKET
        assert never_began(ticket.temp)
    worker = start_worker()
    worker.process.stdin.write(frame.getvalue())
    worker.process.stdin.flush()
    _wait_for(Path(ticket.temp) / "waiting", 60, alive=lambda: worker.process.poll() is None)
    assert not never_began(ticket.temp)  # it runs
    ask_to_stop(ticket.temp)
    assert worker.exit_code() == 0


def test_a_job_goes_on_where_unsent_can_not_be_made(make_ticket, caplog):
    """The file only makes a later message say more: a scope that can't have it stops no job.
    The log says so, for who looks for it."""
    ticket = make_ticket("probe.job", {"wait": False}, deferred=(DeferredGrant(KEEP),))
    (Path(ticket.temp) / UNSENT_FILE).mkdir()  # no file can be made there
    with caplog.at_level("DEBUG"):
        mark_unsent(ticket_temp(ticket))
    assert [r.levelname for r in caplog.records if r.name == "toft.jobs"] == ["DEBUG"]


def served(ticket: Ticket) -> RuntimeResult:
    """The result of `ticket`, run by a worker in this process."""
    sent, got = io.BytesIO(), Kept()
    write_frame(sent, "ticket", ticket.to_bytes())
    sent.seek(0)
    assert serve(sent, got) == EXIT_OK
    return RuntimeResult.from_bytes(read_frame(io.BytesIO(got.getvalue()))[1])


@pytest.mark.skipif(os.name != "nt", reason="POSIX deletes a file that is held open")
def test_a_job_begins_though_a_scanner_reads_its_new_file_just_then(
    probe_here, make_ticket, monkeypatch
):
    """A virus scanner opens each new file for a moment, and may let nobody delete it."""
    import _winapi

    ticket = make_ticket("probe.job", {"wait": False}, deferred=(DeferredGrant(KEEP),))
    mark_unsent(ticket_temp(ticket))
    file = str(Path(ticket.temp) / UNSENT_FILE)
    share = 1 | 2  # to read and to write, not to delete
    scanner = _winapi.CreateFile(file, _winapi.GENERIC_READ, share, 0, _winapi.OPEN_EXISTING, 0, 0)
    unlink, refused = os.unlink, []

    def until_let_go(path, *args, **kwargs) -> None:
        try:
            unlink(path, *args, **kwargs)
        except PermissionError as exc:  # Windows' own: the scanner lets go after it
            refused.append(exc.winerror)
            _winapi.CloseHandle(scanner)
            raise

    monkeypatch.setattr(os, "unlink", until_let_go)
    result = served(ticket)
    assert result.outcome.errors == () and refused == [32]
    assert not never_began(ticket.temp)


def test_a_job_whose_begin_can_not_be_said_is_not_run(probe_here, make_ticket, monkeypatch):
    """Another program holds `unsent` and doesn't let go: the job would look as if it had
    never begun, whatever it did, so it isn't run, and says what to do."""
    ticket = make_ticket("probe.job", {"wait": False}, deferred=(DeferredGrant(KEEP),))
    mark_unsent(ticket_temp(ticket))
    unlink = os.unlink

    def held(path, *args, **kwargs) -> None:
        if os.path.basename(path) == UNSENT_FILE:
            raise held_open()
        unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", held)
    monkeypatch.setattr(paths, "DENIED_S", 0.05)  # how long it is tried again
    result = served(ticket)
    (error,) = result.outcome.errors
    assert error.code == "JOB_NOT_BEGUN" and "Run the call again" in (error.hint or "")
    assert result.effects == () and never_began(ticket.temp)
    assert not (Path(ticket.temp) / RESULT_FILE).exists()


class Kept(io.BytesIO):
    """A channel whose bytes can still be read once the worker closed it."""

    def close(self) -> None:
        self.flush()


def test_what_a_job_prints_is_scrubbed_of_its_secrets(worker, make_ticket):
    """A job's stderr is its run log, which a session may write after main is gone, so the
    worker scrubs it of the secrets the call met (a secret param here)."""
    secret = "tok-5ecret-value-91"
    ticket = make_ticket(
        "probe.job", {"wait": False, "token": secret}, deferred=(DeferredGrant(KEEP),)
    )
    worker.channel.send_ticket(ticket)
    result = worker.channel.receive()
    assert isinstance(result, RuntimeResult) and result.outcome.status is Status.SUCCESS
    assert worker.exit_code() == 0
    said = worker.stderr()
    assert "probe token " in said and secret not in said
    assert secret.encode() not in (Path(ticket.temp) / RESULT_FILE).read_bytes()


def test_what_a_job_writes_past_python_is_scrubbed_before_its_log(worker, make_ticket):
    """What reaches descriptors 1 and 2 directly (os.write, a driver's C code, a child
    process), a secret split over two writes too, is scrubbed before it reaches the log
    file: nothing unscrubbed is ever written to disk. After a restart main can't know the
    call's secrets, so this is the only scrub a resumed job's log gets."""
    marker = "MRKsecret-7Q4Z"
    ticket = make_ticket(
        "probe.job",
        {"wait": False, "token": marker, "leak": True},
        deferred=(DeferredGrant(KEEP),),
    )
    result = worker.run(ticket)
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert worker.exit_code() == 0
    on_disk = worker.err_path.read_bytes().decode("utf-8")
    for said in ("fd1-write <redacted>", "split-write <redacted> end", "child-write <redacted>"):
        assert said in on_disk, on_disk
    assert marker[:6] not in on_disk and marker[-6:] not in on_disk
    assert marker.encode() not in (Path(ticket.temp) / RESULT_FILE).read_bytes()


def test_a_jobs_log_has_no_secret_in_whatever_page_a_program_wrote_it(worker, make_ticket):
    """A secret with letters beyond ASCII, from a program that writes Windows' own page, its
    console's, UTF-16, or a `?` for each such letter: the rest of it stood there plain."""
    marker = "Größenwahn-Käfer-77"
    params = {"wait": False, "token": marker, "leak": True}
    ticket = make_ticket("probe.job", params, deferred=(DeferredGrant(KEEP),))
    result = worker.run(ticket)
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert worker.exit_code() == 0
    on_disk = worker.err_path.read_bytes().decode("utf-8").replace("\0", "")
    for page in ("cp1252", "cp437", "utf-16-le", "ascii"):
        assert f"{page} <redacted> end" in on_disk, on_disk
    assert "nwahn" not in on_disk and "fer-77" not in on_disk


def test_a_jobs_log_ends_with_the_last_letter_that_it_wrote(tmp_path):
    """One that ends as a secret begins is held until it is known what comes: nothing did."""
    source, writes = os.pipe()
    log = tmp_path / "log"
    sink = os.open(log, os.O_WRONLY | os.O_CREAT)
    scrubber = _LogScrubber(source, sink, lambda: ["Größe-1234"])
    scrubber.start()
    os.write(writes, "Größe-1234 no line end: G".encode("cp437"))
    os.close(writes)
    scrubber.drain(30)
    assert log.read_text(encoding="utf-8") == "<redacted> no line end: G"


def test_a_cursor_keeps_no_result_file(worker, make_ticket):
    """A cursor is not a job: its result goes over the channel only."""
    ticket = make_ticket("echo.fetch_many", {"n": 1, "size": 5})
    worker.channel.send_ticket(ticket)
    first = worker.channel.receive()  # its one batch, the last
    result = worker.channel.receive()
    assert isinstance(first, BatchMessage) and first.done
    assert isinstance(result, RuntimeResult) and result.outcome.status is Status.SUCCESS
    assert worker.exit_code() == 0
    assert read_result(ticket.temp) is None


def test_a_job_told_to_stop_is_interrupted_and_still_answers(worker, make_ticket, wait_s):
    """`toft runs cancel` writes the stop file: the call is interrupted, as Ctrl-C would,
    and the worker still sends and keeps its (failed) result, its effects dropped."""
    ticket = make_ticket("probe.job", {}, deferred=(DeferredGrant(KEEP),))
    worker.channel.send_ticket(ticket)
    _wait_for(Path(ticket.temp) / "waiting", wait_s, alive=lambda: worker.process.poll() is None)
    assert ask_to_stop(ticket.temp) and (Path(ticket.temp) / STOP_FILE).exists()
    result = worker.channel.receive()
    assert isinstance(result, RuntimeResult)
    assert result.outcome.status is Status.FAILED
    assert [error.code for error in result.outcome.errors] == ["JOB_STOPPED"]
    assert result.effects == ()
    assert worker.exit_code() == 0
    assert read_result(ticket.temp) == result
    assert "probe job interrupted" in worker.stderr()


def test_a_job_told_to_stop_in_code_whose_errors_python_drops_is_interrupted(
    probe_here, make_ticket, monkeypatch
):
    """The one press it gets comes in a `__del__`. Lost there, it would leave the job running until
    the canceller ends its worker, and its result with it."""
    probe = importlib.import_module("toft_probe")

    class Used:
        def __del__(self) -> None:
            asked.append("asked")  # first: the press may come as soon as it is
            ask_to_stop(ticket.temp)
            ends = time.monotonic() + 5
            while time.monotonic() < ends:
                time.sleep(0.001)

    def drops(seconds: float) -> None:
        if not asked:
            Used()
        time.sleep(seconds)

    asked: list[str] = []
    monkeypatch.setattr(probe, "time", SimpleNamespace(sleep=drops, monotonic=time.monotonic))
    monkeypatch.setattr(probe, "WAIT_S", 10.0)  # it fails with PROBE_NO_GO when it goes on
    ticket = make_ticket("probe.job", {}, deferred=(DeferredGrant(KEEP),))
    (error,) = served(ticket).outcome.errors
    assert asked == ["asked"] and error.code == "JOB_STOPPED"


def test_a_job_whose_press_was_lost_is_told_again(probe_here, make_ticket, monkeypatch, tmp_path):
    """C code may drop a press and tell nobody, as Python does for a file that nobody holds any
    more. A person would press once more; the worker does it for them, before it is ended."""
    probe = importlib.import_module("toft_probe")

    def loses(*warned: object, **more: object) -> None:
        asked.append(time.monotonic())  # first: the press may come as soon as it is
        ask_to_stop(ticket.temp)
        ends = time.monotonic() + 5
        while time.monotonic() < ends:
            time.sleep(0.001)
        lost.append("nothing: no press came here")

    def drops(seconds: float) -> None:
        if not asked:
            with warnings.catch_warnings():
                warnings.simplefilter("always", ResourceWarning)
                monkeypatch.setattr(warnings, "showwarning", loses)
                open(tmp_path / "a.txt", "wb")  # noqa: SIM115 - nobody holds it
        time.sleep(seconds)

    asked: list[float] = []
    lost: list[str] = []
    monkeypatch.setattr(probe, "time", SimpleNamespace(sleep=drops, monotonic=time.monotonic))
    monkeypatch.setattr(probe, "WAIT_S", 10.0)  # it fails with PROBE_NO_GO when it goes on
    monkeypatch.setattr(worker_main, "PRESS_AGAIN_S", 0.5)
    ticket = make_ticket("probe.job", {}, deferred=(DeferredGrant(KEEP),))
    (error,) = served(ticket).outcome.errors
    assert lost == [] and error.code == "JOB_STOPPED"


def test_a_job_that_cleans_up_after_its_press_is_not_pressed_again(
    probe_here, make_ticket, monkeypatch
):
    """A clean-up that waits for something cuts that short when somebody presses again."""
    probe = importlib.import_module("toft_probe")
    asked: list[bool] = []

    def cleans_up(seconds: float) -> None:
        ask_to_stop(ticket.temp)
        try:
            while True:
                time.sleep(0.01)
        finally:
            ends = time.monotonic() + 0.5
            while time.monotonic() < ends:
                time.sleep(0.01)
                asked.append(pressed_again())

    monkeypatch.setattr(probe, "time", SimpleNamespace(sleep=cleans_up, monotonic=time.monotonic))
    monkeypatch.setattr(worker_main, "PRESS_AGAIN_S", 0.1)
    ticket = make_ticket("probe.job", {}, deferred=(DeferredGrant(KEEP),))
    (error,) = served(ticket).outcome.errors
    assert error.code == "JOB_STOPPED"
    assert asked and not any(asked)


def test_a_job_in_a_long_query_cleans_up_whole(probe_here, make_ticket, monkeypatch):
    """DuckDB hears the press, and ends the work at hand first. One that came again meanwhile would
    be raised at the first step of the clean-up."""
    import duckdb

    probe = importlib.import_module("toft_probe")
    done: list[str] = []

    def works(seconds: float) -> None:
        con = duckdb.connect()
        con.execute("SET threads = 2")
        try:  # told as it begins: it takes half a second here, and less on a fast computer
            ask_to_stop(ticket.temp)
            con.execute(LONG_QUERY).fetchall()
        finally:
            ends = time.monotonic() + 0.5
            while time.monotonic() < ends:
                time.sleep(0.01)
            done.append("whole")

    monkeypatch.setattr(probe, "time", SimpleNamespace(sleep=works, monotonic=time.monotonic))
    monkeypatch.setattr(worker_main, "STOP_POLL_S", 0.02)
    monkeypatch.setattr(worker_main, "PRESS_AGAIN_S", 0.1)
    ticket = make_ticket("probe.job", {}, deferred=(DeferredGrant(KEEP),))
    (error,) = served(ticket).outcome.errors
    assert done == ["whole"], error.message


# a few parts, and DuckDB says that it heard a press once those at hand are done
LONG_QUERY = """SELECT count(*) FROM (
    SELECT a.range r FROM range(60000) a, range(800) b WHERE (a.range * b.range) % 7 = 3
) WHERE r % 11 = 3"""


def test_a_job_that_goes_on_after_its_press_is_pressed_again(probe_here, make_ticket, monkeypatch):
    """Its loop took the press for one file's error, and went on with the next one at the same
    line."""
    probe = importlib.import_module("toft_probe")
    presses: list[float] = []

    def takes_two(seconds: float) -> None:
        ask_to_stop(ticket.temp)
        ends = time.monotonic() + 5
        while len(presses) < 2 and time.monotonic() < ends:
            try:
                time.sleep(0.01)
            except KeyboardInterrupt:
                presses.append(time.monotonic())
        (Path(ticket.temp) / "go").touch()  # what the probe waits for

    monkeypatch.setattr(probe, "time", SimpleNamespace(sleep=takes_two, monotonic=time.monotonic))
    monkeypatch.setattr(worker_main, "STOP_POLL_S", 0.02)
    monkeypatch.setattr(worker_main, "PRESS_AGAIN_S", 0.3)
    ticket = make_ticket("probe.job", {}, deferred=(DeferredGrant(KEEP),))
    assert served(ticket).outcome.errors == ()
    assert len(presses) == 2 and presses[1] - presses[0] > 0.25


def test_a_short_job_that_was_told_to_stop_before_it_began_does_nothing(
    probe_here, make_ticket, monkeypatch
):
    """Its worker was still importing. A short call is over before the thread that looks for it
    has begun."""
    probe = importlib.import_module("toft_probe")
    done: list[str] = []

    def works(seconds: float) -> None:
        done.append("some")
        (Path(ticket.temp) / "go").touch()  # what the probe waits for

    monkeypatch.setattr(probe, "time", SimpleNamespace(sleep=works, monotonic=time.monotonic))
    ticket = make_ticket("probe.job", {}, deferred=(DeferredGrant(KEEP),))
    ask_to_stop(ticket.temp)
    monkeypatch.setattr(worker_main._WatchStop, "run", lambda self: self._ended.wait())
    result = served(ticket)
    assert [error.code for error in result.outcome.errors] == ["JOB_STOPPED"]
    assert result.effects == () and done == []


def test_a_job_that_answered_is_not_pressed_as_its_log_drains(
    probe_here, make_ticket, monkeypatch, process_watch
):
    """The call caught its press and gave a result. A program that it started has the log open for
    longer than the worker takes to press again."""
    probe = importlib.import_module("toft_probe")

    def answers(seconds: float) -> None:
        ask_to_stop(ticket.temp)
        try:
            while True:
                time.sleep(0.01)
        except KeyboardInterrupt:
            goes_on = "import time; time.sleep(60)"
            process_watch(subprocess.Popen([sys.executable, "-c", goes_on]).pid)
            (Path(ticket.temp) / "go").touch()  # what the probe waits for

    monkeypatch.setattr(probe, "time", SimpleNamespace(sleep=answers, monotonic=time.monotonic))
    # a slow computer takes a moment from the answer to the call's end: it has this long for it
    monkeypatch.setattr(worker_main, "PRESS_AGAIN_S", 0.6)
    monkeypatch.setattr(worker_main, "LOG_DRAIN_S", 1.6)
    ticket = make_ticket("probe.job", {}, deferred=(DeferredGrant(KEEP),))
    outcome = served(ticket).outcome
    assert outcome.errors == () and outcome.status is Status.SUCCESS


def test_a_job_that_ends_with_main_keeps_no_result_file(start_worker, make_ticket):
    """`--ends-with-main` (a deferred write the call asks for holds a secret): its result
    goes over the channel only, as a cursor's does, so nothing secret is kept."""
    worker = start_worker(args=("-m", "toft.worker", "--ends-with-main"))
    ticket = make_ticket("probe.job", {"wait": False}, deferred=(DeferredGrant(KEEP),))
    result = worker.run(ticket)
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    worker.process.stdin.close()  # main is done with it: the worker exits
    assert worker.exit_code() == 0
    assert read_result(ticket.temp) is None and not (Path(ticket.temp) / RESULT_FILE).exists()


def test_killing_main_mid_job_leaves_the_job_running_to_its_end(
    runtime_variables, tmp_path, make_ticket, wait_s, process_watch
):
    """Main is killed without warning while the job runs: the job runs on to its end,
    keeps its result in its temp scope, and what it printed is in its log."""
    ticket = make_ticket("probe.job", {"say": "job says hi"}, deferred=(DeferredGrant(KEEP),))
    main = start_main("job", ticket, runtime_variables, tmp_path)
    main_watch = process_watch(main.pid)
    worker = process_watch(int(main.stdout.readline()))
    temp = Path(ticket.temp)
    _wait_for(temp / "waiting", wait_s, alive=lambda: main.poll() is None)
    main.kill()  # without warning: nothing of main's runs again
    main.wait(timeout=wait_s)
    assert main_watch.gone_within(wait_s)
    # main is seen gone, and its worker still runs; the result it keeps once told to go on
    # proves it ran past main to its end, so no wait for something not to happen is needed
    assert not worker.gone_within(0), "the job ended with main"
    (temp / "go").touch()
    assert worker.gone_within(wait_s), "the job never ended"
    result = read_result(ticket.temp)
    assert result is not None and result.ticket_id == ticket.ticket_id
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert [e.call for e in result.effects] == [KEEP]
    assert "job says hi" in (temp / LOG_FILE).read_text(encoding="utf-8")
    assert os.environ.get("TOFT_HOME")  # the conftest's: nothing of the test's escaped it


def test_killing_main_mid_job_ends_a_job_that_ends_with_main(
    runtime_variables, tmp_path, make_ticket, wait_s, process_watch
):
    """A job started `--ends-with-main` closes with its kernel, as a cursor does: main
    killed without warning, its worker ends too (Windows: its job object kills on close;
    POSIX: it ends itself once stdin hangs up), and nothing of its result is kept."""
    ticket = make_ticket("probe.job", {}, deferred=(DeferredGrant(KEEP),))
    main = start_main("tied", ticket, runtime_variables, tmp_path)
    main_watch = process_watch(main.pid)
    worker = process_watch(int(main.stdout.readline()))
    _wait_for(Path(ticket.temp) / "waiting", wait_s, alive=lambda: main.poll() is None)
    main.kill()
    main.wait(timeout=wait_s)
    assert main_watch.gone_within(wait_s)
    assert worker.gone_within(STDIN_GRACE_S + wait_s), "the job outlived main"
    assert read_result(ticket.temp) is None


def test_a_long_log_a_killed_main_left_is_redacted_before_it_is_cut(
    runtime_variables, tmp_path, make_ticket, wait_s, process_watch
):
    """A job whose main was killed writes more log than run history keeps, its secret at the
    front: a session reads the log whole (`log_chunks`) into the run's `Capture`, which
    redacts it, then cuts it and says how much it cut. No byte of the secret is kept."""
    marker = "MRKlong-log-5ecret-3"
    params = {"wait": False, "token": marker, "leak": True, "filler": 64 * 1024}
    ticket = make_ticket("probe.job", params, deferred=(DeferredGrant(KEEP),))
    main = start_main("job", ticket, runtime_variables, tmp_path)
    process_watch(main.pid)
    worker = process_watch(int(main.stdout.readline()))
    main.kill()
    main.wait(timeout=wait_s)
    assert worker.gone_within(wait_s), "the job never ended"
    capture = Capture(4096)  # it knows none of the call's secrets, as after a restart
    for piece in log_chunks(ticket.temp):
        capture.write(piece)
    log = capture.log()
    assert log is not None and log.cut > 0 and log.written > 64 * 1024
    assert len(log.text.encode()) <= 4096 and marker[:6] not in log.text


def test_a_job_told_to_stop_once_its_call_is_over_answers_as_it_ended(
    probe_here, make_ticket, monkeypatch
):
    """The interrupt comes as the answer is made: main has to know what the call did."""
    ticket = make_ticket("probe.job", {"wait": False}, deferred=(DeferredGrant(KEEP),))
    real = TicketRun._envelope

    def told(self, *args: Any) -> RuntimeResult:
        ask_to_stop(ticket.temp)
        ends = time.monotonic() + 2 * STOP_POLL_S
        while time.monotonic() < ends:
            time.sleep(0.001)
        return real(self, *args)

    monkeypatch.setattr(TicketRun, "_envelope", told)
    result = served(ticket)
    assert result.outcome.status is Status.SUCCESS and len(result.effects) == 1
    assert read_result(ticket.temp) == result
