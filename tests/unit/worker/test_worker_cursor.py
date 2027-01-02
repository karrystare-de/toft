"""A worker serving a cursor (`fetch_many`): it sends a batch, then answers each request on its
stdin with the next one, until the source runs out, a close arrives or main goes away; then it
closes the source and sends the final result with the cursor's effects and child runs.

Each test starts a real `python -m toft.worker` as a runtime does (see conftest.py), except
the few that run the worker's loop (`serve`) in this process to break its channel, and one
that watches a pipe as the worker watches its stdin. The test plugin probe's `Drip` source
yields one row per batch and says "probe source closed" on stderr when it is closed, and
"probe shut down" when its handler shuts down.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from unittest.mock import ANY

import pytest

from toft.contracts import (
    BatchMessage,
    BatchRequest,
    Call,
    DeferredGrant,
    RuntimeResult,
    Status,
    Ticket,
)
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.dispatch import channel as channel_module
from toft.dispatch.channel import read_frame, write_frame
from toft.dispatch.values import read_value, ticket_temp
from toft.worker import __main__ as worker_main

from ..conftest import start_main

SAY = Call("probe", "probe.say", {"text": "hi"})  # the child the source runs on opening
CLOSED = "probe source closed"  # what the source says on stderr when it is closed
SHUT_DOWN = "probe shut down"  # what its handler says when the Dispatcher shuts it down


@pytest.fixture
def drip(make_ticket, keep) -> Callable[..., Ticket]:
    """`drip(changes=None, **params)`: a probe.fetch_many ticket (with the ticket's `changes`):
    6 rows in batches of 2 unless `params` say otherwise. It grants the write (`keep`) and the
    child (`SAY`) the source makes on opening."""

    def make(changes: dict | None = None, **params) -> Ticket:
        return make_ticket(
            "probe.fetch_many",
            {"n": 6, "size": 2, **params},
            deferred=(DeferredGrant(keep),),
            children=(SAY,),
            **(changes or {}),
        )

    return make


def ids_of(ticket, message: BatchMessage) -> list[int]:
    """The ids in a batch's Arrow file, read as main reads it."""
    assert message.value_file is not None
    return ids_in(ticket, message.value_file)


def ids_in(ticket, name: str) -> list[int]:
    """The ids in the value file `name` of the ticket's temp scope."""
    table = read_value(ticket_temp(ticket), name)
    ids = table.column("id").to_pylist()
    del table  # Windows: the memory map holds the file until the table is gone
    return ids


def batch(worker, ticket) -> tuple[BatchMessage, list[int]]:
    message = worker.channel.receive()
    assert isinstance(message, BatchMessage), message
    return message, ids_of(ticket, message)


def final(worker) -> RuntimeResult:
    result = worker.channel.receive()
    assert isinstance(result, RuntimeResult), result
    return result


def failure(result: RuntimeResult):
    """The one error of a failed result."""
    assert result.outcome.status is Status.FAILED
    (error,) = result.outcome.errors
    return error


def finished(result: RuntimeResult) -> list[str]:
    """The child runs' operations; none of them is left running."""
    assert not [r for r in result.child_runs if r["status"] == "running"]
    return [r["operation"] for r in result.child_runs]


def frames_of(sent: bytes) -> list[tuple[str, bytes]]:
    stream = io.BytesIO(sent)
    frames = []
    while stream.tell() < len(sent):
        frames.append(read_frame(stream))
    return frames


# -- batches, then one final result ------------------------------------------------------------


def test_a_cursor_sends_its_batches_then_its_final_result(worker, make_ticket):
    ticket = make_ticket("echo.fetch_many", {"n": 5, "size": 2})
    worker.channel.send_ticket(ticket)
    first, ids = batch(worker, ticket)
    assert (first.rows, first.done, ids) == (2, False, [0, 1])
    worker.channel.request(BatchRequest(size=2))
    second, ids = batch(worker, ticket)
    assert (second.rows, second.done, ids) == (2, False, [2, 3])
    worker.channel.request(BatchRequest())  # no size: the cursor's own
    last, ids = batch(worker, ticket)
    assert (last.rows, last.done, ids) == (1, True, [4])  # the source ran out with it
    result = final(worker)  # unasked, after the done batch
    assert result.ticket_id == ticket.ticket_id
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert dict(result.outcome.metrics) == {"rows": 5, "batches": 3, "seconds": ANY}
    assert result.outcome.report["closed"] == 1 and result.value_file is None
    assert worker.exit_code() == 0


def test_a_request_names_the_next_batchs_size(worker, drip):
    ticket = drip(n=10)
    worker.channel.send_ticket(ticket)
    batch(worker, ticket)
    worker.channel.request(BatchRequest(size=5))
    message, ids = batch(worker, ticket)
    assert (message.rows, ids) == (5, [2, 3, 4, 5, 6])


def test_requests_are_read_through_the_stream_that_read_the_ticket(worker, drip):
    """Main's frames all arrive before the worker reads its first: the requests sit in the
    buffer that read the ticket, and the worker reads them from there."""
    ticket = drip()
    sent = io.BytesIO()
    write_frame(sent, "ticket", ticket.to_bytes())
    write_frame(sent, "request", BatchRequest(size=3).to_bytes())
    write_frame(sent, "request", BatchRequest(close=True).to_bytes())
    worker.process.stdin.write(sent.getvalue())
    worker.process.stdin.flush()
    out = worker.process.stdout.read()  # to its end: the worker exits after its result
    assert worker.exit_code() == 0
    frames = frames_of(out)
    assert [kind for kind, _ in frames] == ["batch", "batch", "result"]
    messages = [BatchMessage.from_bytes(payload) for _, payload in frames[:2]]
    assert [ids_of(ticket, m) for m in messages] == [[0, 1], [2, 3, 4]]
    result = RuntimeResult.from_bytes(frames[2][1])
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert dict(result.outcome.metrics) == {"rows": 5, "batches": 2, "seconds": ANY}


# -- every way a cursor ends ---------------------------------------------------------------------


@pytest.mark.parametrize("ending", ["runs out", "close", "main goes away"])
def test_however_the_cursor_ends_the_source_is_closed_and_the_effects_come_back(
    worker, ending, drip, keep
):
    ticket = drip(n=4, say="hi", keep="kept")
    worker.channel.send_ticket(ticket)
    first, ids = batch(worker, ticket)
    assert (first.done, ids) == (False, [0, 1])
    if ending == "runs out":
        worker.channel.request(BatchRequest(size=2))
        last, ids = batch(worker, ticket)
        assert (last.done, ids) == (True, [2, 3])
    elif ending == "close":
        worker.channel.request(BatchRequest(close=True))  # answered by the result, no batch
    else:
        worker.process.stdin.close()  # main's end of the worker's stdin closed
    result = final(worker)
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert [e.call for e in result.effects] == [keep]
    assert finished(result) == ["probe.say"]
    rows = 4 if ending == "runs out" else 2
    assert dict(result.outcome.metrics) == {"rows": rows, "batches": rows // 2, "seconds": ANY}
    assert worker.exit_code() == 0
    worker.close()
    assert worker.stderr().count(CLOSED) == 1


# A stand-in for main: it starts a worker, hands it the ticket frame it reads on its stdin,
# reads the first batch, prints the worker's pid and waits to be killed. The worker's stderr
# is main's.
MAIN = """
import subprocess, sys, time
from toft.contracts import BatchMessage, Ticket
from toft.dispatch.channel import WorkerChannel, read_frame, worker_argv
ticket = Ticket.from_bytes(read_frame(sys.stdin.buffer)[1])
pipe = subprocess.PIPE
worker = subprocess.Popen(worker_argv(sys.executable), stdin=pipe, stdout=pipe)
channel = WorkerChannel(worker)
channel.send_ticket(ticket)
assert isinstance(channel.receive(), BatchMessage)
print(worker.pid, flush=True)
time.sleep(600)
"""


def test_when_main_is_killed_the_worker_closes_the_source_and_exits(
    runtime_variables, tmp_path, drip, wait_s
):
    """Both of the worker's pipes break at once. It still closes the source, and exits: its
    stderr, which main shares with it, ends only when it has."""
    ticket = drip(n=10)
    main = subprocess.Popen(
        [sys.executable, "-c", MAIN],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=runtime_variables,
        cwd=tmp_path,
    )
    hung = threading.Timer(wait_s, main.kill)  # a main that never gets its batch fails the test
    hung.start()
    try:
        write_frame(main.stdin, "ticket", ticket.to_bytes())  # communicate() closes stdin
        pid = int(main.stdout.readline())  # the worker is serving its cursor
    finally:
        hung.cancel()
    main.kill()
    try:
        _, err = main.communicate(timeout=wait_s)
    except subprocess.TimeoutExpired:  # the worker is still there: end it, and fail
        with contextlib.suppress(OSError):  # its stderr is still open: it is the worker
            os.kill(pid, signal.SIGTERM)
        raise
    said = err.decode("utf-8", errors="replace")
    assert said.count(CLOSED) == 1, said
    assert "Traceback" not in said and "Exception ignored" not in said


def test_when_main_is_killed_a_worker_whose_source_hangs_is_gone_too(
    runtime_variables, tmp_path, drip, wait_s, process_watch
):
    """Ticket 23's review: a source that hangs never lets the worker see main go. A cursor
    is not a job: its worker started as the executor starts it ends with main all the same.
    Its requests are read on a thread of their own, which sees stdin end, and the worker
    ends itself and its process group once the cursor has not closed within the grace (on
    Windows its job object kills on close too)."""
    ticket = drip(at=0, then="wait")  # the source hangs before its first batch
    main = start_main("cursor", ticket, runtime_variables, tmp_path)
    main_watch = process_watch(main.pid)
    worker = process_watch(int(main.stdout.readline()))
    waiting = Path(ticket.temp) / "waiting"
    deadline = time.monotonic() + wait_s
    while not waiting.exists():  # the source is hanging
        assert time.monotonic() < deadline and main.poll() is None
        time.sleep(0.05)
    main.kill()  # without warning: nothing of main's runs again
    main.wait(timeout=wait_s)
    assert main_watch.gone_within(wait_s)
    assert worker.gone_within(worker_main.STDIN_GRACE_S + wait_s), "the worker outlived main"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX: Windows ends it with its exit")
def test_a_worker_started_by_hand_ends_only_itself(worker, drip, wait_s, process_watch):
    """A worker started by hand shares its starter's process group (here, this test's):
    when its stdin hangs up and its cursor hangs, it ends itself alone, never the group it
    shares. This test going on is the proof."""
    ticket = drip(at=0, then="wait")  # the source hangs before its first batch
    watch = process_watch(worker.process.pid)
    assert os.getpgid(worker.process.pid) == os.getpgid(0)  # this test's group
    worker.channel.send_ticket(ticket)
    waiting = Path(ticket.temp) / "waiting"
    deadline = time.monotonic() + wait_s
    while not waiting.exists():
        assert time.monotonic() < deadline and worker.process.poll() is None
        time.sleep(0.05)
    worker.process.stdin.close()  # main's end goes away
    assert worker.process.wait(timeout=worker_main.STDIN_GRACE_S + wait_s) == -signal.SIGKILL
    assert not worker.timed_out, "the test's timer killed it: it never ended itself"
    assert watch.gone_within(wait_s)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX: Windows ends it with its job object")
def test_the_stdin_watch_sees_main_s_end_close_and_takes_a_request_for_none(wait_s):
    """What the worker watches stdin with (`_pipe_hangup`) says when main's end of the pipe
    is closed, nothing read: a request main sends is no hang-up (a cursor reads it itself),
    and one left unread hides none. macOS's poll() says nothing of a pipe polled for no
    event, so there a cursor's worker outlived main until its source gave up."""
    read, write = os.pipe()
    with os.fdopen(read, "rb") as channel_in:
        with worker_main._pipe_hangup(channel_in.fileno()) as hung_up:
            try:
                os.write(write, b"a request")  # main is still there
                assert not hung_up(0.2)
            finally:
                os.close(write)
            deadline = time.monotonic() + wait_s
            while not hung_up(0.2):
                assert time.monotonic() < deadline, "main's end closed, and the watch never saw it"
        assert channel_in.read() == b"a request"  # the watch read nothing


def test_a_worker_killed_mid_batch_is_runtime_crashed_and_gone(worker, drip, wait_s):
    ticket = drip(at=4, then="wait")  # the second batch's look-ahead waits
    worker.channel.send_ticket(ticket)
    batch(worker, ticket)
    worker.channel.request(BatchRequest(size=2))
    waiting = Path(ticket.temp) / "waiting"
    deadline = time.monotonic() + wait_s
    while not waiting.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert waiting.exists()
    worker.process.kill()
    with pytest.raises(HandlerError) as e:
        worker.channel.receive()
    assert e.value.code == "RUNTIME_CRASHED" and e.value.hint
    assert worker.process.poll() is not None  # reaped: nothing stays behind


# -- a request is a size, and grants nothing -------------------------------------------------------


def test_a_request_with_extra_fields_is_read_as_a_size_only(worker, drip):
    """Whatever else a request says (another source, other params, more grants), the worker
    reads its size: the cursor's params, its source and the ticket's grants stay as they were."""
    ticket = drip()
    worker.channel.send_ticket(ticket)
    batch(worker, ticket)
    sneak = {"module": "probe", "operation": "probe.keep", "params": {"name": "sneak"}}
    request = {
        "size": 2,
        "close": False,
        "run_id": new_id(),
        "operation": "echo.fetch_many",
        "params": {"n": 100, "keep": "sneak", "then": "sneak", "at": 3},
        "children": [sneak],
        "answers": [{"call": sneak, "report": {"secret": "sneak"}, "secret": False}],
        "deferred": [{"call": sneak, "ids": {}}],
    }
    write_frame(worker.process.stdin, "request", json.dumps(request).encode("utf-8"))
    message, ids = batch(worker, ticket)
    assert (message.rows, message.done, ids) == (2, False, [2, 3])
    worker.channel.request(BatchRequest(size=50))
    last, ids = batch(worker, ticket)
    assert (last.done, ids) == (True, [4, 5])  # still 6 rows
    result = final(worker)
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert result.effects == () and result.child_runs == ()
    assert "sneak" not in result.to_bytes().decode("utf-8")
    assert worker.exit_code() == 0


def test_a_later_batch_asking_for_a_call_not_granted_fails_the_cursor_and_keeps_its_effects(
    worker, drip, keep
):
    ticket = drip(keep="kept", at=3, then="sneak")
    worker.channel.send_ticket(ticket)
    first, ids = batch(worker, ticket)
    assert (first.done, ids) == (False, [0, 1])
    worker.channel.request(BatchRequest(size=2))  # its second take defers an ungranted write
    last, ids = batch(worker, ticket)
    assert (last.rows, last.done, ids) == (0, True, [])
    result = final(worker)
    error = failure(result)
    assert error.code == "NOT_GRANTED" and error.hint
    assert [e.call for e in result.effects] == [keep]  # deferred before it: they still go
    assert finished(result) == []  # the refused call left no run
    assert worker.exit_code() == 0


@pytest.mark.parametrize(
    ("sent", "code", "says"),
    [
        (b"not a frame at all", "CHANNEL_CORRUPT", "not a toft frame"),
        ("ticket", "CHANNEL_CORRUPT", "a ticket frame where it expected a request"),
        ('{"size": "two"}', "INVALID_CONTRACT", "size"),
    ],
)
def test_what_is_not_a_request_closes_the_cursor_failed_and_keeps_its_effects(
    start_worker, sent, code, says, drip, keep
):
    w = start_worker(runtime="default")
    ticket = drip({"runtime": "default"}, keep="kept")
    w.channel.send_ticket(ticket)
    batch(w, ticket)
    stdin = w.process.stdin
    if sent == "ticket":
        write_frame(stdin, "ticket", ticket.to_bytes())
    elif isinstance(sent, str):
        write_frame(stdin, "request", sent.encode("utf-8"))
    else:
        stdin.write(sent)
        stdin.flush()
    result = final(w)
    error = failure(result)
    assert error.code == code and says in error.message
    if code == "CHANNEL_CORRUPT":
        assert "toft runtimes reset default" in error.hint
    assert [e.call for e in result.effects] == [keep]
    assert w.exit_code() == 0
    w.close()
    assert w.stderr().count(CLOSED) == 1


# -- calls that open no cursor ---------------------------------------------------------------------


@pytest.mark.parametrize(("verb", "rows"), [("fetch_one", 1), ("fetch_all", 4)])
def test_fetch_one_and_fetch_all_open_no_cursor(worker, make_ticket, verb, rows):
    ticket = make_ticket(f"echo.{verb}", {"n": 4})
    result = worker.run(ticket)  # its first message is its result: no batch
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert ids_in(ticket, result.value_file) == list(range(rows))
    assert worker.exit_code() == 0


class Watched(io.BytesIO):
    """main's end of the worker's stdin, in this process: where the worker was in it when it
    closed it. `then()` runs once the worker has read the first `after` bytes; `on_close()`
    when it closes stdin, which it does before it sends its result."""

    def __init__(self, sent: bytes, ticket_size: int, after: int, then=None, on_close=None):
        super().__init__(sent)
        self.size, self.ticket_size = len(sent), ticket_size
        self.closed_at: int | None = None
        self._after, self._then, self._on_close = after, then, on_close

    def read(self, size: int | None = -1) -> bytes:
        data = super().read(size)
        if self._then is not None and self.tell() >= self._after:
            then, self._then = self._then, None
            then()
        return data

    def close(self) -> None:
        if self.closed_at is None:
            self.closed_at = self.tell()
            if self._on_close is not None:
                self._on_close()
        super().close()


@pytest.fixture
def serve(serve_here) -> Callable[..., tuple[Watched, list[tuple[str, bytes]]]]:
    """`serve(ticket, *requests, after=1, then=None, on_close=None)`: the worker's loop run in
    this process, with `ticket` then `requests` on its stdin; `then()` runs once it has read
    `after` of those frames (the ticket is the first). What it read before it closed stdin,
    and the frames it sent."""

    def run(ticket, *requests: BatchRequest, after: int = 1, then=None, on_close=None):
        sent = io.BytesIO()
        ends = []
        for kind, payload in [("ticket", ticket.to_bytes())] + [
            ("request", r.to_bytes()) for r in requests
        ]:
            write_frame(sent, kind, payload)
            ends.append(sent.tell())
        channel_in = Watched(sent.getvalue(), ends[0], ends[after - 1], then, on_close)
        code, out = serve_here(channel_in)
        assert code == worker_main.EXIT_OK
        return channel_in, frames_of(out)

    return run


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all"])
def test_without_a_cursor_stdin_is_closed_after_the_ticket(make_ticket, verb, serve):
    channel_in, frames = serve(make_ticket(f"echo.{verb}", {"n": 4}), BatchRequest(size=1))
    assert channel_in.closed_at == channel_in.ticket_size  # the request was never read
    assert [kind for kind, _ in frames] == ["result"]


def test_a_cursor_reads_its_requests_from_stdin_and_closes_it_at_the_end(make_ticket, serve):
    channel_in, frames = serve(make_ticket("echo.fetch_many", {"n": 9, "size": 2}), BatchRequest())
    assert channel_in.closed and channel_in.closed_at == channel_in.size  # read to its end
    assert [kind for kind, _ in frames] == ["batch", "batch", "result"]


def test_a_cursor_ticket_refused_gets_its_result_first(worker, make_ticket):
    result = worker.run(make_ticket("echo.fetch_many", {"n": 6}, toft_version="0.0.0+other"))
    assert failure(result).code == "RUNTIME_STALE"
    assert worker.exit_code() == 0


@pytest.mark.parametrize("verb", ["fetch_all", "fetch_many"])
def test_a_ticket_refused_while_its_dispatcher_is_built_says_why(make_ticket, verb, serve):
    """A config main sent that this runtime refuses: the call never ran, and its error, not a
    bug's, comes back, cursor or not."""
    ticket = make_ticket(f"echo.{verb}", {"n": 6}, configs={"echo": {"fetch_size": 0}})
    _, frames = serve(ticket)
    ((kind, payload),) = frames
    error = failure(RuntimeResult.from_bytes(payload))
    assert (kind, error.code) == ("result", "INVALID_CONFIG")
    assert "fetch_size" in error.message and error.hint


def test_a_cursor_whose_call_fails_before_its_source_opens_gets_its_result_first(
    worker, make_ticket
):
    result = worker.run(make_ticket("echo.fetch_many", {"size": 2}))  # no n
    assert failure(result).code == "INVALID_PARAMS"
    assert worker.exit_code() == 0


def test_an_empty_source_sends_one_done_batch_with_its_columns_then_the_result(worker, make_ticket):
    ticket = make_ticket("echo.fetch_many", {"n": 0, "size": 2})
    worker.channel.send_ticket(ticket)
    first, ids = batch(worker, ticket)
    assert (first.rows, first.done, ids) == (0, True, [])
    assert final(worker).outcome.status is Status.SUCCESS
    assert worker.exit_code() == 0


# -- a batch that can't be sent, a source that fails ----------------------------------------------


@pytest.mark.parametrize("later", [False, True])
def test_a_batch_over_the_frame_limit_closes_the_cursor_failed_and_keeps_its_effects(
    drip, keep, serve, monkeypatch, probe_here, later
):
    """The frame limit drops once the worker has read its ticket, and is back when it closes
    stdin, before its result. The first batch (2 rows) fits a limit of its own size; a batch
    of 10 rows is one byte over."""
    real = channel_module.MAX_FRAME
    fits = len(BatchMessage(2, f"value-{new_id().lower()}.arrow", False).to_bytes())
    ticket = drip(n=20, keep="kept")
    _, frames = serve(
        ticket,
        BatchRequest(size=10),
        then=lambda: monkeypatch.setattr(channel_module, "MAX_FRAME", fits if later else 10),
        on_close=lambda: monkeypatch.setattr(channel_module, "MAX_FRAME", real),
    )
    assert [kind for kind, _ in frames] == (["batch", "result"] if later else ["result"])
    result = RuntimeResult.from_bytes(frames[-1][1])
    error = failure(result)
    assert error.code == "FRAME_TOO_LARGE" and error.hint
    assert [e.call for e in result.effects] == [keep]


def test_a_first_batch_whose_file_is_not_written_fails_the_call_and_keeps_its_effects(
    worker, tmp_path, drip, keep
):
    ticket = drip({"temp": str(tmp_path / "gone")}, keep="kept")
    result = worker.run(ticket)  # no batch was sent: its result is the first message
    error = failure(result)
    assert error.code == "VALUE_NOT_WRITTEN" and error.hint
    assert [e.call for e in result.effects] == [keep]
    assert worker.exit_code() == 0


def test_a_later_batch_whose_file_is_not_written_closes_the_cursor_failed_with_its_effects(
    probe_here, drip, keep, serve
):
    """The temp scope goes once the worker has read main's request, before it writes the
    batch. (In this process: on Windows a worker holds its temp scope, which its TEMP names,
    until it exits.)"""
    ticket = drip(keep="kept")
    _, frames = serve(
        ticket, BatchRequest(size=2), after=2, then=lambda: shutil.rmtree(ticket.temp)
    )
    assert [kind for kind, _ in frames] == ["batch", "result"]
    result = RuntimeResult.from_bytes(frames[-1][1])
    error = failure(result)
    assert error.code == "VALUE_NOT_WRITTEN" and error.hint
    assert [e.call for e in result.effects] == [keep]


def test_a_source_failing_in_a_later_batch_closes_the_cursor_failed_with_its_effects(
    worker, drip, keep
):
    ticket = drip(keep="kept", at=3, then="fail")
    worker.channel.send_ticket(ticket)
    batch(worker, ticket)
    worker.channel.request(BatchRequest(size=2))
    last, ids = batch(worker, ticket)
    assert (last.rows, last.done, ids) == (0, True, [])  # an empty batch, with the columns
    result = final(worker)
    error = failure(result)
    assert error.code == "DRIP_FAILED" and error.hint
    assert [e.call for e in result.effects] == [keep]
    assert worker.exit_code() == 0


def test_a_bug_in_a_later_batch_names_its_type_only(worker, make_ticket):
    ticket = make_ticket("echo.fetch_many", {"n": 9, "size": 3, "fault": "bug", "fault_at": 2})
    worker.channel.send_ticket(ticket)
    batch(worker, ticket)
    worker.channel.request(BatchRequest())  # it reads the failing batch ahead: raised next
    message, ids = batch(worker, ticket)
    assert (message.done, ids) == (False, [3, 4, 5])
    worker.channel.request(BatchRequest())
    last, ids = batch(worker, ticket)
    assert (last.done, ids) == (True, [])
    result = final(worker)
    error = failure(result)
    assert error.code == "UNEXPECTED_ERROR" and "RuntimeError" in error.message
    assert "secret-value" not in result.to_bytes().decode("utf-8")
    assert worker.exit_code() == 0
    worker.close()
    assert "secret-value" not in worker.stderr()


def test_an_interrupt_in_a_later_batch_closes_the_cursor_failed_with_its_effects(
    worker, drip, keep
):
    """Not an Exception, so the source does not catch it: the cursor still closes, the call
    fails naming its type only, and what the source deferred still goes back."""
    ticket = drip(keep="kept", at=4, then="interrupt")
    worker.channel.send_ticket(ticket)
    batch(worker, ticket)
    worker.channel.request(BatchRequest(size=2))
    result = final(worker)  # answered by the result
    error = failure(result)
    assert error.code == "UNEXPECTED_ERROR" and "KeyboardInterrupt" in error.message
    assert [e.call for e in result.effects] == [keep]
    assert worker.exit_code() == 0
    worker.close()
    assert worker.stderr().count(CLOSED) == 1


def test_an_interrupt_in_the_sources_cleanup_closes_the_cursor_once_with_its_rows(
    worker, drip, keep
):
    """Main closes the cursor and the source's own cleanup is interrupted: the cursor is
    closed once, the call fails naming the type only, and its rows, batches and effects
    stand."""
    ticket = drip(keep="kept", then="cleanup-interrupt")
    worker.channel.send_ticket(ticket)
    batch(worker, ticket)
    worker.channel.request(BatchRequest(size=2))
    batch(worker, ticket)
    worker.channel.request(BatchRequest(close=True))
    result = final(worker)
    error = failure(result)
    assert error.code == "UNEXPECTED_ERROR" and "KeyboardInterrupt" in error.message
    assert dict(result.outcome.metrics) == {"rows": 4, "batches": 2, "seconds": ANY}
    assert [e.call for e in result.effects] == [keep]
    assert worker.exit_code() == 0
    worker.close()
    assert worker.stderr().count(CLOSED) == 1


def test_a_source_exiting_in_a_later_batch_closes_the_cursor_then_ends_the_worker(worker, drip):
    """sys.exit in a later batch ends the worker, as it does any call (main sees
    RUNTIME_CRASHED), but only once the cursor is closed: its source and its handlers are
    shut down first."""
    ticket = drip(at=3, then="exit")
    worker.channel.send_ticket(ticket)
    batch(worker, ticket)
    worker.channel.request(BatchRequest(size=2))
    with pytest.raises(HandlerError) as e:
        worker.channel.receive()
    assert e.value.code == "RUNTIME_CRASHED"
    assert worker.exit_code() == 3
    worker.close()
    said = worker.stderr()
    assert said.count(CLOSED) == 1 and said.count(SHUT_DOWN) == 1, said


def test_a_source_whose_cleanup_fails_warns_source_not_closed_and_its_rows_stand(
    worker, make_ticket
):
    ticket = make_ticket("echo.fetch_many", {"n": 10, "batch": 2, "size": 2, "fault": "close"})
    worker.channel.send_ticket(ticket)
    batch(worker, ticket)
    worker.channel.request(BatchRequest(close=True))
    result = final(worker)
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    (warning,) = result.outcome.warnings
    assert warning.code == "SOURCE_NOT_CLOSED"
    assert warning.message == "RuntimeError while closing the source"
    assert "on purpose" not in result.to_bytes().decode("utf-8")
    assert dict(result.outcome.metrics) == {"rows": 2, "batches": 1, "seconds": ANY}
    assert worker.exit_code() == 0


# -- the rules that still hold: secrets, a clean channel -------------------------------------------

LATE = "LATE_SECRET_5E2B"  # fits in an error code too


def test_a_secret_the_source_marks_late_leaves_the_worker_in_no_frame(worker, make_ticket):
    """The source says the marker in a child call and a deferred write when it opens, and in
    its report; it marks it secret only in a later batch. Every frame the worker sends is
    scrubbed of it when the cursor ends, what it recorded before the mark included."""
    ticket = make_ticket(
        "probe.fetch_many",
        {"n": 6, "size": 2, "say": LATE, "keep": LATE, "at": 4, "mark": True},
        children=(Call("probe", "probe.say", {"text": LATE}),),
        deferred=(DeferredGrant(Call("probe", "probe.keep", {"name": LATE})),),
    )
    sent = io.BytesIO()
    write_frame(sent, "ticket", ticket.to_bytes())
    for _ in range(4):
        write_frame(sent, "request", BatchRequest(size=2).to_bytes())
    worker.process.stdin.write(sent.getvalue())
    worker.process.stdin.close()
    out = worker.process.stdout.read()
    assert worker.exit_code() == 0
    assert LATE.encode("utf-8") not in out
    frames = frames_of(out)
    assert [kind for kind, _ in frames] == ["batch", "batch", "batch", "result"]
    result = RuntimeResult.from_bytes(frames[-1][1])
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert result.outcome.report["said"] == "<redacted>"
    (child,) = result.child_runs
    assert (child["operation"], child["params"]) == ("probe.say", {"text": "<redacted>"})
    assert [e.call.params for e in result.effects] == [{"name": "<redacted>"}]


def test_a_source_printing_in_a_later_batch_never_touches_the_channel(worker, drip):
    ticket = drip(at=3, then="print")
    worker.channel.send_ticket(ticket)
    batch(worker, ticket)
    worker.channel.request(BatchRequest(size=2))
    message, ids = batch(worker, ticket)
    assert ids == [2, 3]
    worker.channel.request(BatchRequest(size=2))
    batch(worker, ticket)
    assert final(worker).outcome.status is Status.SUCCESS
    assert worker.exit_code() == 0
    worker.close()
    printed = worker.stderr()
    assert "drip print" in printed and "drip fd 1" in printed


def test_an_interrupt_while_the_cursor_opens_sends_its_effects_scrubbed_of_its_secrets(
    worker, make_ticket
):
    """The source marks the marker secret, then is interrupted, all before its first batch:
    the call fails naming the interrupt's type, and its effects and child runs still go back,
    scrubbed of the secret."""
    ticket = make_ticket(
        "probe.fetch_many",
        {"say": LATE, "keep": LATE, "at": 0, "mark": True, "then": "interrupt"},
        children=(Call("probe", "probe.say", {"text": LATE}),),
        deferred=(DeferredGrant(Call("probe", "probe.keep", {"name": LATE})),),
    )
    write_frame(worker.process.stdin, "ticket", ticket.to_bytes())
    out = worker.process.stdout.read()
    assert worker.exit_code() == 0
    assert LATE.encode("utf-8") not in out
    ((kind, payload),) = frames_of(out)
    result = RuntimeResult.from_bytes(payload)
    assert kind == "result"
    error = failure(result)
    assert error.code == "UNEXPECTED_ERROR" and "KeyboardInterrupt" in error.message
    assert [e.call.params for e in result.effects] == [{"name": "<redacted>"}]
    assert [r["params"] for r in result.child_runs] == [{"text": "<redacted>"}]
