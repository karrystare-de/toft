"""`python -m toft.worker`: run one ticket in this runtime and send its result back.

1. Take the protocol's own copies of stdin and stdout, then point file descriptor 0 at the
   null device and descriptor 1 at stderr (`sys.stdout` too). A plugin, a driver or a child
   process that prints or reads cannot touch the channel; what it prints reaches the
   owner's terminal on stderr, which main copies to its own.
2. Read exactly one ticket frame. Close stdin, unless the call opens a cursor (fetch_many):
   then serve it (`_serve_cursor`), a batch frame per request, until the source runs out, a
   close request arrives or stdin ends, and then the final result. A one-shot call is a
   job (`toft.dispatch.jobs`): it runs to its end whatever happens to main, unless main
   started it `--ends-with-main` (a deferred write it asks for holds a secret, the owner's
   call): then it keeps stdin, as a cursor does, and closes with main.
3. Check the ticket's schema version (`TICKET_VERSION`) and that this runtime has main's toft
   and plugin versions (`RUNTIME_STALE`).
4. Register the modules the ticket names (its operation, children, answers and deferred
   writes), and import no other: one of toft's own by `toft.modules.managing`, a plugin by
   importing `toft_<name>` and reading its `MODULE` (a runtime has only the plugins its features
   install). A module that is neither is `PLUGIN_NOT_INSTALLED`; one that does not import, or a
   plugin whose `MODULE` is not its spec, is `PLUGIN_BROKEN`. A call into a module that the
   ticket does not name is `NOT_GRANTED`, as is any call that main did not plan.
5. Run the ticket with `TicketRun`, write its value into the ticket's temp scope as an Arrow
   IPC file (`toft.dispatch.values`), send the result frame and exit 0. A result over the
   frame limit goes back failed with `FRAME_TOO_LARGE`, keeping what main must still do:
   the call's effects (`result_payload`). A cursor's batches are value files the same way,
   each named in its batch frame. A job's result frame is written into its temp scope
   first (`result.json`), so a session can finish the job once main is gone; never one that
   ends with main, whose result may hold a secret.

A ticket that is refused still gets a failed result, so main learns why. Only a stream that
never carries a whole ticket (or a ticket id) ends without one: exit 2, and the reason on
stderr. The ticket is never written anywhere: it lives in this process's memory only.

`serve(channel_in, channel_out)` is steps 2 to 5 over any pair of streams; `main` sets up the
process first, and only the worker process ends itself (`_ENDS_ITSELF`). stderr is UTF-8.
`--debug` prints where a bug happened, file and line only (main passes it when it runs with
TOFT_DEBUG=1: the worker starts with a clean set of variables, with no TOFT_* among them).
`--doctor` reports what imports here instead (`storage.env_doctor` runs it).

A job outlives main (the design, "Sessions": jobs outlive the kernel that started them): it
runs to its end, its result kept in its temp scope as well as sent, and what it prints goes to
its log file there (`storage.procs`). Everything written to descriptors 1 and 2 while it runs
(`print`, `os.write`, a driver's C code, a child process) goes through a pipe to a thread that
scrubs it of the secrets the call met, across writes (`StreamScrubber`), before it reaches the
log: nothing unscrubbed is written to disk, and after a restart this is the only scrub its log
gets. Told to stop (`toft runs cancel` writes the stop file into its temp scope), a thread
interrupts the call (a KeyboardInterrupt, as Ctrl-C would), and the canceller ends the worker
anyway once its wait is over. The answer says whether that stopped it (JOB_STOPPED): an interrupt
that comes once the work is done, a lake write's commit say, leaves the answer as it is.

A cursor is not a job: it closes with its kernel, and its worker exits when its stdin ends; so
does a job started `--ends-with-main`. Between batches a cursor reads stdin's end as main
going away and closes. While a batch (or such a job) runs, a thread watches stdin for its
hang-up without reading it (POSIX: poll, or kqueue where the OS has one, as macOS does);
once it hangs up and the call has not ended within `STDIN_GRACE_S`, the worker ends itself
at once, with its process group when it leads one (`procs.start` makes it the leader of a
session of its own), so a source that hangs never keeps it, and the secrets in its memory,
alive. On Windows their job object ends them with main (`procs`).
"""

from __future__ import annotations

import _thread
import argparse
import contextlib
import dataclasses
import importlib
import io
import json
import os
import platform
import re
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from importlib import metadata
from typing import IO, Any

from toft.contracts import (
    BatchMessage,
    BatchRequest,
    ExecutionResult,
    Issue,
    RuntimeResult,
    Status,
    Ticket,
)
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import finishes, lost_a_press, start_thread
from toft.core.packages import normal
from toft.core.processes import kill_group
from toft.core.programs import Printed
from toft.core.redact import StreamScrubber
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import ModuleSpec
from toft.dispatch._ticketrun import TicketRun
from toft.dispatch.channel import (
    channel_corrupt,
    doctor_hint,
    read_frame,
    result_payload,
    runtime_name,
    write_frame,
)
from toft.dispatch.debug import debug_on, where_it_happened
from toft.dispatch.dispatcher import unexpected_error
from toft.dispatch.jobs import begin, stop_asked, write_result
from toft.dispatch.values import read_value, ticket_temp, write_value
from toft.modules import OWN, managing

EXIT_OK = 0
EXIT_NOT_SENT = 1  # no result was sent (main is gone, or something escaped): RUNTIME_CRASHED
EXIT_NO_TICKET = 2  # no whole ticket arrived, so there is nobody to answer
TOFT = "toft"
_REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")  # a requirement's name
_EXTRA = re.compile(r"\bextra\s*==")  # its marker names an extra
NO_MODULE_SPEC = "NO_MODULE_SPEC"  # in --doctor's `failed`: a plugin whose MODULE is no spec
STDIN_GRACE_S = 5.0  # how long a cursor's worker may take to close once stdin has ended
PRESS_AGAIN_S = 2.0  # how long a job that lost its press goes on, until it is told to stop again
STOP_POLL_S = 0.2  # how often a job's worker looks whether it was told to stop
LOG_IDLE_S = 0.2  # how long a job's log waits for more before its whole lines go on
LOG_DRAIN_S = 5.0  # how long the log waits for what a job's child processes still write
_ENDS_ITSELF = False  # the worker process (`main`), never a test's serve, ends itself


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    _utf8_stderr()
    if args.debug:
        debug_on()
    if args.doctor:
        return _doctor(_take_stdout())
    channel_in, channel_out = _take_std_streams()
    global _ENDS_ITSELF
    _ENDS_ITSELF = True
    return serve(channel_in, channel_out, ends_with_main=args.ends_with_main)


def serve(channel_in: IO[bytes], channel_out: IO[bytes], *, ends_with_main: bool = False) -> int:
    """Answer the one ticket that arrives on `channel_in`, and its cursor's requests after
    it, on `channel_out` (the worker loop, without the process set-up); the exit code.
    `ends_with_main`: a one-shot call closes with main, as a cursor does, and keeps no
    result file."""
    try:
        raw = _read_ticket(channel_in)
    except EOFError:
        _say("NO_TICKET", "no whole ticket arrived on stdin", _START_HINT)
        return EXIT_NO_TICKET
    except HandlerError as exc:
        _say(exc.code, exc.message, exc.hint)
        return EXIT_NO_TICKET
    try:
        result = _answer(raw, channel_in, channel_out, ends_with_main)
    finally:
        channel_in.close()  # one ticket per worker, and its cursor's requests: nothing more
    if result is None:
        return EXIT_NO_TICKET
    try:
        write_frame(channel_out, "result", result_payload(result))
        channel_out.close()
    except OSError:  # main is gone: nobody is left to answer
        with contextlib.suppress(OSError):  # what is left unsent is dropped, not flushed at exit
            channel_out.close()
        return EXIT_NOT_SENT
    return EXIT_OK


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m toft.worker",
        description="Run one toft ticket, read from stdin; the result goes to stdout. "
        "Main starts this inside a runtime: run it by hand only with --doctor.",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="import toft, every installed plugin and the packages they need, print their "
        "versions as JSON, and exit 1 if one fails to import",
    )
    parser.add_argument(
        "--ends-with-main",
        action="store_true",
        help="a one-shot call closes with main, as a cursor does, and keeps no result in its "
        "temp scope; main passes it when a deferred write the call asks for holds a secret",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="print where a bug happened (file and line, never its message) on stderr; main "
        "passes it when it runs with TOFT_DEBUG=1",
    )
    return parser


def end_this_worker() -> None:
    """End this worker at once, and what it started: its whole process group when it leads
    one, else (started by hand, in its starter's group) only itself (POSIX: on Windows its
    job object ends it with main)."""
    kill_group(os.getpid())


def _utf8_stderr() -> None:
    """stderr in UTF-8 whatever the console's code page: main decodes what it copies as
    UTF-8 (a character that cannot be encoded is escaped, never an error)."""
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")


# -- the channel ----------------------------------------------------------------------------

_START_HINT = (
    "The worker runs a ticket main sends it; start it through toft (a runtime call), or run "
    "python -m toft.worker --doctor to doctor this runtime."
)


def _take_std_streams() -> tuple[IO[bytes], IO[bytes]]:
    """The channel's own stdin and stdout. Afterwards descriptor 0 reads the null device and
    descriptor 1 writes to stderr, for this process and the processes it starts."""
    channel_in = os.fdopen(_binary(os.dup(0)), "rb")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    return channel_in, _take_stdout()


def _take_stdout() -> IO[bytes]:
    """A copy of stdout that only toft writes to. Afterwards descriptor 1 and `sys.stdout`
    write to stderr, so what a plugin, a driver or a child process prints ends up there."""
    sys.stdout.flush()
    saved = os.fdopen(_binary(os.dup(1)), "wb")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return saved


def _binary(fd: int) -> int:
    if sys.platform == "win32":  # no newline translation on the channel's descriptors
        import msvcrt

        msvcrt.setmode(fd, os.O_BINARY)
    return fd


def _read_ticket(channel_in: IO[bytes]) -> bytes:
    kind, payload = read_frame(channel_in)
    if kind != "ticket":
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "NO_TICKET",
            f"the worker's first frame is a {kind}, not a ticket",
            _START_HINT,
        )
    return payload


def _say(code: str, message: str, hint: str | None) -> None:
    """A reason on stderr, for an exit without a result (never the ticket's contents)."""
    print(f"toft worker: {code}: {message}", file=sys.stderr, flush=True)
    if hint:
        print(f"  hint: {hint}", file=sys.stderr, flush=True)


# -- one ticket ----------------------------------------------------------------------------


def _answer(
    raw: bytes, channel_in: IO[bytes], channel_out: IO[bytes], ends_with_main: bool
) -> RuntimeResult | None:
    """The result for the ticket in `raw`: its run's, or a failed one saying why it was
    refused. None when `raw` names no ticket to answer."""
    try:
        return _run(Ticket.from_bytes(raw), channel_in, channel_out, ends_with_main)
    except HandlerError as exc:
        issue = Issue.from_error(exc)
    except SystemExit:  # a plugin ended the process: main sees RUNTIME_CRASHED (the design)
        raise
    except BaseException as exc:  # a bug, or a BaseException: its type only (no secrets)
        operation = _field(raw, "operation") or "the worker"
        issue = unexpected_error(_field(raw, "run_id"), operation, exc)
    return _refusal(raw, issue)


def _run(
    ticket: Ticket, channel_in: IO[bytes], channel_out: IO[bytes], ends_with_main: bool
) -> RuntimeResult:
    _check_versions(ticket)
    temp = ticket_temp(ticket)
    begin(temp)
    specs = _specs(ticket)
    value_in = None if ticket.value_in is None else read_value(temp, ticket.value_in)
    run = TicketRun(ticket, specs, value_in)
    if run.opens_cursor:
        return _cursor(run, channel_in, channel_out)
    if ends_with_main:  # stdin stays open: its end is main's
        return _tied_job(run, temp, channel_in)
    channel_in.close()  # one ticket per worker: nothing more is read
    return _kept(temp, _job(run, temp))


def _tied_job(run: TicketRun, temp: ScopedPath, channel_in: IO[bytes]) -> RuntimeResult:
    """Run a job that ends with main: in the worker process, watch stdin's hang-up meanwhile
    (`_watch_hangup`); its result goes over the channel only."""
    ended = threading.Event()
    if _ENDS_ITSELF:
        _watch_hangup(channel_in, ended)
    try:
        return _job(run, temp)
    finally:
        ended.set()


def _cursor(run: TicketRun, channel_in: IO[bytes], channel_out: IO[bytes]) -> RuntimeResult:
    """Serve a cursor until it closes; in the worker process (`_ENDS_ITSELF`), watch stdin's
    hang-up meanwhile."""
    served = threading.Event()
    if _ENDS_ITSELF:
        _watch_hangup(channel_in, served)
    try:
        return _serve_cursor(_Cursor(run, channel_in, channel_out))
    except (HandlerError, SystemExit):  # as for a job (`_job`)
        raise
    except BaseException as exc:  # escaped its first batch: no cursor is open yet
        return run.escaped(exc)
    finally:
        served.set()


def _job(run: TicketRun, temp: ScopedPath) -> RuntimeResult:
    """Run a one-shot call to its end, interrupted only if it is told to stop. An interrupt that
    comes too late for the call takes nothing of its answer: main has to know what it did."""
    answer: list[RuntimeResult] = []
    try:
        _answered(run, temp, answer)
    except KeyboardInterrupt:  # it waited until the answer was whole
        if not answer:
            raise
    return answer[0]


@finishes
def _answered(run: TicketRun, temp: ScopedPath, answer: list[RuntimeResult]) -> None:
    """The answer of a one-shot call, into `answer`: JOB_STOPPED for one that ended because it was
    told to stop, whatever that made of it, and for one that was told before it began."""
    if stop_asked(temp):  # as it was importing; a short call is over before `_WatchStop` looks
        print("toft worker: told to stop before the call began", file=sys.stderr)
        answer.append(run.stopped())
        return
    ended = threading.Event()
    watch = _watch_stop(temp, ended)
    try:
        result = _result(run, temp, ended)
    except (HandlerError, SystemExit):  # refused before the call ran (`_answer` says why), or
        raise  # a plugin ended the process: main sees RUNTIME_CRASHED (the design)
    except BaseException as exc:  # not an Exception, so nothing caught it: effects still go
        result = run.escaped(exc)
    finally:
        ended.set()
        watch.join()  # no interrupt comes after this
    if watch.told and result.outcome.status is Status.FAILED:
        result = run.stopped()
    answer.append(result)


def _result(run: TicketRun, temp: ScopedPath, ended: threading.Event) -> RuntimeResult:
    """Run the call, and say when it `ended`. What it writes to descriptors 1 and 2 (its run log) is
    scrubbed of the secrets it met (`_scrubbed_log`)."""
    with _scrubbed_log(lambda: run.marked):
        try:
            result = run.result()
        finally:
            ended.set()  # before the log drains: nothing is left that a press could stop
    if run.value is None:
        return result
    try:
        name = write_value(run.value, temp)
    except HandlerError as exc:  # the call ran: its effects and child runs still go back
        return _failed(result, Issue.from_error(exc))
    return dataclasses.replace(result, value_file=name)


@contextlib.contextmanager
def _scrubbed_log(secrets: Callable[[], Iterable[str]]) -> Iterator[None]:
    """While the call runs, descriptors 1 and 2 (this process's, and so its child processes')
    write into a pipe, which a thread reads, scrubs of `secrets()` across writes and writes
    on to stderr (the job's log): nothing unscrubbed reaches it. Afterwards both point where
    they did; what a child process still writes is scrubbed too, `LOG_DRAIN_S` at most."""
    for stream in (sys.stdout, sys.stderr):
        stream.flush()
    log, before = os.dup(2), os.dup(1)
    source, sink = os.pipe()
    os.dup2(sink, 1)
    os.dup2(sink, 2)
    os.close(sink)
    scrubbing = _LogScrubber(source, log, secrets)
    start_thread(scrubbing)
    try:
        yield
    finally:
        for stream in (sys.stdout, sys.stderr):
            with contextlib.suppress(OSError, ValueError):
                stream.flush()
        os.dup2(log, 2)
        os.dup2(before, 1)
        os.close(before)
        scrubbing.drain(LOG_DRAIN_S)


class _LogScrubber(threading.Thread):
    """Reads what the job writes (`source`, a pipe), scrubs it as it comes (`Printed`, for the
    page that a program wrote a secret in, then `StreamScrubber`)
    and writes it to `sink`, the job's log: all but what a secret could still run across at
    once, whole lines after `LOG_IDLE_S` with nothing new, and the rest at the pipe's end."""

    def __init__(self, source: int, sink: int, secrets: Callable[[], Iterable[str]]) -> None:
        super().__init__(name="toft-log-scrub", daemon=True)
        self._source, self._sink = source, sink
        self._stream = StreamScrubber(secrets)
        self._printed = Printed(secrets)
        self._lock = threading.Lock()
        self._ended = threading.Event()

    def run(self) -> None:
        idle = threading.Thread(target=self._idle, name="toft-log-idle", daemon=True)
        idle.start()
        try:
            while chunk := os.read(self._source, 65536):
                with self._lock:
                    self._write(self._stream.feed(self._printed.feed(chunk)))
        finally:
            self._ended.set()
            with self._lock:
                self._finish()
            os.close(self._source)

    def drain(self, seconds: float) -> None:
        """Wait for the pipe's end (`seconds` at most: a child process may still hold it);
        then write what is held, and close the log once nothing more can come."""
        self.join(seconds)
        if self.is_alive():  # a child still writes: what it writes later is scrubbed alone
            with self._lock:
                self._finish()
            return
        os.close(self._sink)

    def _finish(self) -> None:
        self._write(self._stream.feed(self._printed.finish()) + self._stream.finish())

    def _idle(self) -> None:
        while not self._ended.wait(LOG_IDLE_S):
            with self._lock:
                self._write(self._stream.idle())

    def _write(self, text: str) -> None:
        data = text.encode("utf-8", errors="backslashreplace")
        while data:
            try:
                data = data[os.write(self._sink, data) :]
            except OSError:  # the log is gone (its disk full, say): what is left is dropped
                return


class _WatchStop(threading.Thread):
    """Watches whether the job was told to stop (its temp scope's stop file, `toft runs cancel`),
    until the call `ended`; once it is `told`, interrupts the call, as Ctrl-C would. Code in C can
    lose such a press and tell nobody: a call that goes on after it is interrupted again. One that
    is still in C is not: it hears the first press, or none, and a second one would come in the
    clean-up after it."""

    def __init__(self, temp: ScopedPath, ended: threading.Event) -> None:
        super().__init__(name="toft-stop-watch", daemon=True)
        self.told = False
        self._temp, self._ended = temp, ended

    def run(self) -> None:
        while not stop_asked(self._temp):
            if self._ended.wait(STOP_POLL_S):
                return
        if self._ended.is_set():
            return
        print("toft worker: told to stop: the call is interrupted", file=sys.stderr)
        self.told = True
        while not self._ended.is_set():
            pressed = goes_on = time.perf_counter()  # since when: for as long as it is lost
            _thread.interrupt_main()
            while time.perf_counter() - goes_on < PRESS_AGAIN_S:
                if self._ended.wait(STOP_POLL_S):
                    return
                if not lost_a_press(pressed):
                    goes_on = time.perf_counter()


def _watch_stop(temp: ScopedPath, ended: threading.Event) -> _WatchStop:
    watch = _WatchStop(temp, ended)
    start_thread(watch)
    return watch


def _kept(temp: ScopedPath, result: RuntimeResult) -> RuntimeResult:
    """`result`, its frame's payload kept in the job's temp scope (`result.json`) first, so a
    session finishes the job if main is gone. A file that can't be written is said on stderr:
    the channel still carries the result to a main that lives."""
    try:
        write_result(temp, result_payload(result))
    except (OSError, HandlerError) as exc:
        why = f"the result was not kept in the temp scope ({type(exc).__name__})"
        hint = (
            "Main applies it as it arrives. If main is gone, the run ends JOB_LOST: see it "
            f"with toft runs show {result.outcome.run_id}, then run the call again."
        )
        _say("RESULT_NOT_KEPT", why, hint)
    return result


def _failed(result: RuntimeResult, issue: Issue) -> RuntimeResult:
    """The result with its call failed by `issue` (its value, or a cursor's batch, could not
    be sent back); its report, effects and child runs still go back, so main applies and
    records them."""
    outcome = result.outcome
    failed = dataclasses.replace(outcome, status=Status.FAILED, errors=(*outcome.errors, issue))
    return dataclasses.replace(result, outcome=failed)


# -- a cursor ------------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class _Cursor:
    """A cursor being served: the ticket's run, and both ends of the channel."""

    run: TicketRun
    channel_in: IO[bytes]
    channel_out: IO[bytes]

    @property
    def temp(self) -> ScopedPath:
        """Where its batches' value files go: the ticket's temp scope."""
        return ticket_temp(self.run.ticket)


def _serve_cursor(cursor: _Cursor) -> RuntimeResult:
    """Run the cursor's call up to its first batch, then send a batch per request until the
    source runs out, a close request arrives or stdin ends (main went away); then close the
    cursor, once whatever happened, and return its final result, effects and child runs
    included. A call that failed before its source opened sends no batch: its result says
    why. What escapes the first batch is `_run`'s to answer: no cursor is open yet."""
    run = cursor.run
    message = run.batch()
    if run.value is None:  # no source to serve: the call failed while opening it
        return _close(run)
    issue: Issue | None = None
    try:
        issue = _serve_batches(cursor, message)
    except SystemExit:  # a plugin ended the process: it ends once the cursor is closed
        raise
    except BaseException as exc:  # a batch's KeyboardInterrupt, a plugin's own, a bug here
        issue = unexpected_error(run.ticket.run_id, run.ticket.operation, exc)
    finally:
        result = _close(run)
    return result if issue is None else _failed(result, issue)


def _close(run: TicketRun) -> RuntimeResult:
    """Close the cursor; its final result. What escapes the source's cleanup or a handler's
    shutdown is named in that result (`TicketRun.close`), which a second close returns; a
    sys.exit still ends the worker."""
    try:
        return run.close()
    except SystemExit:
        raise
    except BaseException:  # the cursor is closed all the same: its result names it
        return run.close()


def _serve_batches(cursor: _Cursor, message: BatchMessage) -> Issue | None:
    """Send `message` (the first batch), then answer each request with the next one, until
    the source runs out, a close request arrives or main goes away. What failed the cursor
    on the way (a batch that could not be sent, a request that could not be read), or None;
    the caller closes it."""
    while True:
        try:
            _send_batch(cursor, message)
        except HandlerError as exc:  # over the frame limit, or its file not written
            return Issue.from_error(exc)
        except OSError:  # main is gone: the source is closed; its result reaches nobody
            return None
        if message.done:  # the source ran out with this batch: the result follows it
            return None
        try:
            request = _next_request(cursor.channel_in, cursor.run.ticket.runtime)
        except HandlerError as exc:  # bytes that are not a request: nothing more is served
            return Issue.from_error(exc)
        if request is None or request.close:
            return None
        message = cursor.run.batch(request.size)  # a request grants nothing: it is a size only


def _send_batch(cursor: _Cursor, message: BatchMessage) -> None:
    """The batch as a frame: its rows are an Arrow IPC file in the temp scope, named in it."""
    value = cursor.run.value
    name = None if value is None else write_value(value, cursor.temp)
    write_frame(
        cursor.channel_out, "batch", dataclasses.replace(message, value_file=name).to_bytes()
    )


def _next_request(channel_in: IO[bytes], runtime: str | None) -> BatchRequest | None:
    """Main's next request, read as a size or `close` only, through the buffered stream that
    read the ticket (it may hold bytes read ahead with it). None when main's end is closed."""
    try:
        kind, payload = read_frame(channel_in, runtime=runtime)
    except (EOFError, OSError):  # main went away
        return None
    if kind != "request":
        raise channel_corrupt(f"a {kind} frame where it expected a request", runtime)
    return BatchRequest.from_bytes(payload)


def _watch_hangup(channel_in: IO[bytes], served: threading.Event) -> None:
    """Watch, on a thread of its own, for the end of stdin while a cursor is served (or a job
    that ends with main runs), without reading it (a cursor reads its requests itself,
    between batches): once main's end is closed (main closed it, or is gone, even killed
    without warning) and the call has not been `served` `STDIN_GRACE_S` later (its source
    hangs), end this worker. POSIX only (`_pipe_hangup`); on Windows their job object ends
    them with main."""
    if os.name == "nt":
        return
    try:
        fd = channel_in.fileno()
    except (OSError, ValueError):  # not a stream of the process's own (a test's serve)
        return

    def watch() -> None:
        with _pipe_hangup(fd) as hung_up:
            while not served.is_set():
                if hung_up(STOP_POLL_S):
                    if not served.wait(STDIN_GRACE_S):
                        end_this_worker()
                    return

    threading.Thread(target=watch, name="toft-stdin-watch", daemon=True).start()


@contextlib.contextmanager
def _pipe_hangup(fd: int) -> Iterator[Callable[[float], bool]]:
    """`hung_up(seconds)`: whether the pipe `fd` reads from has hung up (its writer closed)
    within `seconds`, nothing read; data that comes is no hang-up, and data left unread hides
    none. POSIX. kqueue where the OS has one (macOS, the BSDs), which says it as `EV_EOF`:
    macOS's poll() says nothing of a pipe polled for no event. Elsewhere (Linux) poll, which
    says a hang-up whatever it was asked for."""
    import select

    if not hasattr(select, "kqueue"):
        hangup = select.poll()
        hangup.register(fd, 0)  # no event asked for: data never wakes it, a hang-up does
        yield lambda seconds: bool(hangup.poll(int(seconds * 1000)))
        return
    queue = select.kqueue()
    try:  # EV_CLEAR: data left unread wakes it once, not on every wait
        flags = select.KQ_EV_ADD | select.KQ_EV_CLEAR
        queue.control([select.kevent(fd, select.KQ_FILTER_READ, flags)], 0)
        yield lambda seconds: any(
            event.flags & select.KQ_EV_EOF for event in queue.control(None, 1, seconds)
        )
    finally:
        queue.close()


def _check_versions(ticket: Ticket) -> None:
    mine = metadata.version(TOFT)
    if ticket.toft_version != mine:
        raise _stale(ticket, f"this runtime has toft {mine}, and main runs {ticket.toft_version}")
    for name, wanted in sorted(ticket.plugin_versions.items()):
        try:
            have = metadata.version(f"toft-{name}")
        except metadata.PackageNotFoundError:
            continue  # not here at all: `_spec` says PLUGIN_NOT_INSTALLED, fixed by an install
        if have != wanted:
            raise _stale(ticket, f"this runtime has toft-{name} {have}, and main runs {wanted}")


def _stale(ticket: Ticket, message: str) -> HandlerError:
    name = runtime_name(ticket.runtime)
    return HandlerError(
        ErrorCategory.CONFLICT,
        "RUNTIME_STALE",
        message,
        "Main syncs a stale runtime before it uses it. If this repeats, rebuild it: "
        f"toft runtimes reset {name}",
    )


def _specs(ticket: Ticket) -> tuple[ModuleSpec, ...]:
    """The specs of every module the ticket names, each once."""
    operations = [
        ticket.operation,
        *(c.operation for c in ticket.children),
        *(a.call.operation for a in ticket.answers),
        *(d.call.operation for d in ticket.deferred),
    ]
    names = dict.fromkeys(op.split(".")[0] for op in operations)
    return tuple(_spec(name, ticket) for name in names)


def _spec(name: str, ticket: Ticket) -> ModuleSpec:
    """A managing module's spec, or a plugin's `MODULE` from `toft_<name>`."""
    try:
        own = managing(name)
    except BaseException as exc:  # a damaged install: named, as a plugin that does not load is
        raise _broken(f"toft's own module {name}", ticket, _failure(exc)) from None
    if own is not None:
        return own
    package, plugin = f"toft_{name}", f"the plugin toft-{name}"
    if not name.isidentifier():
        raise _not_installed(name, ticket)
    try:
        module = importlib.import_module(package)
    except ModuleNotFoundError as exc:
        if exc.name != package:  # the plugin is there, but something it imports is not
            raise _broken(plugin, ticket, _failure(exc)) from None
        raise _not_installed(name, ticket) from None
    except BaseException as exc:  # its import failed, exited or was interrupted: the type only
        raise _broken(plugin, ticket, _failure(exc)) from None
    spec = getattr(module, "MODULE", None)
    if not isinstance(spec, ModuleSpec) or spec.name != name:
        raise _broken(plugin, ticket, f"its MODULE is not the {name!r} module")
    return spec


def _not_installed(name: str, ticket: Ticket) -> HandlerError:
    runtime = runtime_name(ticket.runtime)
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "PLUGIN_NOT_INSTALLED",
        f"the module {name!r} is not in this runtime: no toft module and no plugin toft-{name}",
        f"Install the plugin into the runtime: toft runtimes install {runtime} {name}. "
        f"If it is installed, rebuild the runtime: toft runtimes reset {runtime}",
    )


def _broken(what: str, ticket: Ticket, why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INTERNAL,
        "PLUGIN_BROKEN",
        f"{what} does not load in this runtime ({why})",
        doctor_hint(ticket.runtime),
    )


def _refusal(raw: bytes, issue: Issue) -> RuntimeResult | None:
    """A failed result for a ticket that did not run; None if `raw` names no ticket."""
    ticket_id = _field(raw, "ticket_id")
    if not ticket_id:
        _say(issue.code, issue.message, issue.hint)
        return None
    refused = ExecutionResult.failed(_field(raw, "run_id"), _field(raw, "operation"), issue)
    return RuntimeResult(ticket_id=ticket_id, outcome=refused)


def _field(raw: bytes, key: str) -> str:
    """A text field of the ticket's JSON, read without trusting the rest ("" if missing)."""
    try:
        value = json.loads(raw.decode("utf-8")).get(key)
    except (UnicodeDecodeError, ValueError, AttributeError, RecursionError):
        return ""
    return value if isinstance(value, str) else ""


# -- --doctor ------------------------------------------------------------------------------


def _doctor(out: IO[bytes]) -> int:
    """Write the doctor's report (`_doctor_report`) as one JSON object to `out`, the saved
    stdout (what an import prints goes to stderr). Exit 1 if anything fails to import."""
    report = _doctor_report()
    out.write(json.dumps(report, indent=2, sort_keys=True).encode("utf-8") + b"\n")
    out.close()
    return 1 if report["failed"] else 0


def _doctor_report() -> dict[str, Any]:
    """toft's and Python's versions, then `_imports_here`."""
    packages, failed = _imports_here()
    return {
        "toft": metadata.version(TOFT),
        "python": platform.python_version(),
        "packages": packages,
        "failed": failed,
    }


def _imports_here() -> tuple[dict[str, str], dict[str, str]]:
    """Import toft's own modules, every plugin, and the installed packages they need (a
    plugin's extras: the features installed here; toft's base only: a runtime installs it
    without extras). The versions of all of them, and what failed to import: its name to the
    error's type."""
    packages: dict[str, str] = {}
    failed: dict[str, str] = {}
    imports = _import_names()
    for package in OWN.values():
        if (failure := _import_failure(f"{TOFT}.{package}")) is not None:
            failed[f"{TOFT}.{package}"] = failure
    for dist in _toft_distributions():
        name = normal(dist.metadata["Name"])
        packages[name] = dist.version
        if name != TOFT and (failure := _plugin_failure(name)) is not None:
            failed[name] = failure
        for needed, have in _installed_requirements(dist, name):
            packages[needed] = have
            tops = imports.get(needed, [needed.replace("-", "_")])
            for top in tops:
                if (failure := _import_failure(top)) is None or _never_installed(needed, top, tops):
                    continue
                failed[needed] = failure
    return packages, failed


def _never_installed(dist: str, top: str, tops: list[str]) -> bool:
    """Whether `dist` only says it has `top`: it recorded no file of it as it was installed, but
    did of another of its `tops`. azure-identity 1.27.1 names `images` in its `top_level.txt` and
    has no such package, so a runtime with it is whole."""
    # its own record, as `metadata.files` leaves out the files that are gone
    record = metadata.distribution(dist).read_text("RECORD") or ""
    recorded = {line.partition("/")[0].partition(".")[0] for line in record.splitlines()}
    return top not in recorded and not recorded.isdisjoint(tops)


def _installed_requirements(dist: metadata.Distribution, name: str) -> Iterator[tuple[str, str]]:
    """The packages `dist` needs that are installed here, with their versions (toft's own
    extras left out)."""
    for requirement in dist.requires or ():
        needed, for_extra = _requirement(requirement)
        if needed == TOFT or (name == TOFT and for_extra):
            continue
        try:
            yield needed, metadata.version(needed)
        except metadata.PackageNotFoundError:
            continue  # a feature not installed in this runtime


def _toft_distributions() -> Iterator[metadata.Distribution]:
    """toft, and every installed plugin: a `toft-<name>` distribution that needs toft."""
    seen: set[str] = set()
    for dist in metadata.distributions():
        name = normal(dist.metadata["Name"] or "")
        if name in seen:
            continue
        needs_toft = any(_requirement(r)[0] == TOFT for r in dist.requires or ())
        if name == TOFT or (name.startswith(f"{TOFT}-") and needs_toft):
            seen.add(name)
            yield dist


def _plugin_failure(name: str) -> str | None:
    """What fails when the plugin `name` is imported (`_failure`), or `NO_MODULE_SPEC` when
    it gives no `ModuleSpec` as its `MODULE`; None when it loads."""
    package = "toft_" + name.removeprefix(f"{TOFT}-").replace("-", "_")
    failure = _import_failure(package)
    if failure is None and not isinstance(
        getattr(sys.modules[package], "MODULE", None), ModuleSpec
    ):
        return NO_MODULE_SPEC
    return failure


def _import_failure(top: str) -> str | None:
    """What fails when `top` is imported (`_failure`), or None. Whatever the import raises,
    a `sys.exit` or a KeyboardInterrupt included, is reported, never raised: the doctor
    checks them all."""
    try:
        importlib.import_module(top)
    except BaseException as exc:
        return _failure(exc)
    return None


def _failure(exc: BaseException) -> str:
    """How a failed import is named: the error's type, never its message. A missing module
    adds the name of what to install (`ModuleNotFoundError: duckdb`)."""
    if isinstance(exc, ModuleNotFoundError) and exc.name:
        return f"{type(exc).__name__}: {exc.name}"
    return type(exc).__name__


def _import_names() -> dict[str, list[str]]:
    """Normalized distribution name -> the top-level names to import for it: the one that
    matches the distribution's name when there is one (duckdb's wheel also ships
    `adbc_driver_duckdb`, which needs a package duckdb does not require), else all it installs."""
    found: dict[str, list[str]] = {}
    for top, dists in metadata.packages_distributions().items():
        for dist in dists:
            found.setdefault(normal(dist), []).append(top)
    return {
        dist: [top for top in tops if normal(top) == dist] or tops for dist, tops in found.items()
    }


def _requirement(text: str) -> tuple[str, bool]:
    """A requirement's normalized name, and whether it belongs to an extra."""
    match = _REQUIREMENT.match(text)
    return (normal(match.group(1)) if match else "", _EXTRA.search(text) is not None)


def _guarded() -> int:
    """`main`, with nothing escaping it but an exit code. A `sys.exit` with a number keeps
    it. Anything else that escapes (a `sys.exit` with a message, an error setting up the
    channel) prints its type and where it happened, never its message (it can hold a
    secret), and exits 1: main sees RUNTIME_CRASHED."""
    try:
        return main()
    except SystemExit as exc:
        if exc.code is None or isinstance(exc.code, int):
            raise
        print(where_it_happened(exc, "the worker"), file=sys.stderr, flush=True)
    except BaseException as exc:
        print(where_it_happened(exc, "the worker"), file=sys.stderr, flush=True)
    return EXIT_NOT_SENT


if __name__ == "__main__":
    sys.exit(_guarded())
