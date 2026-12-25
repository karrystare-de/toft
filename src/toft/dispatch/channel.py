"""The channel between main and a worker (`python -m toft.worker`): frames on its stdin and
stdout.

A frame is an 8-byte header, then the payload:
- `TFT`, the magic, so a stream that is not a toft channel is refused (CHANNEL_CORRUPT);
- one byte for the kind: `T` ticket and `Q` request (main to worker), `B` batch and `R`
  result (worker to main);
- the payload's length, 4 bytes, big-endian, at most `MAX_FRAME`;
- the payload: the kind's contract as JSON bytes (`Ticket`, `BatchRequest`, `BatchMessage`,
  `RuntimeResult`). Values never travel here: they are Arrow IPC files in the call's temp
  scope (`toft.dispatch.values`).

Main sends one ticket, then (for a cursor) requests; the worker answers with batches, then
one final result and exits. A cursor ticket's first message may be its result: the worker
refused the ticket, or the call failed before its source opened (an empty source still sends
one batch, with its columns). After a batch that says `done` the result follows unasked
(`request` is then CURSOR_DONE), and a close request is answered with the result; so is a
request in which the source is interrupted, or one the worker could not read.
`WorkerChannel` is main's end: it refuses a result for another ticket or a second one
(TICKET_MISMATCH), and a worker that exits or dies before its result is RUNTIME_CRASHED.
Frames are never logged: a ticket carries secrets.

Main never waits on a worker without a bound. After its result, the worker has `EXIT_WAIT_S`
to end its output and exit; one that does not is killed, and its result still counts: it is
complete and checked, and what the runtime did for it is done (a WORKER_NOT_EXITED warning in
`warnings`). A worker whose output ended without a result gets as long to exit before it is
killed. When `receive` fails (a corrupt frame, a mismatch) the worker is killed and reaped too:
it may still be running. Main's ends of the pipes close once nothing reads them
(`close_pipes`): closing a stream another thread reads waits for that read.

A payload over `MAX_FRAME` is refused both ways, when it is written and when it is read
(FRAME_TOO_LARGE; a read one is a corrupt length). The worker checks its result first
(`result_payload`): one over the limit goes back as a failed result carrying that error
instead, with its effects unless even they are over it.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
import struct
import subprocess
import threading
import time
from typing import IO, Literal, Protocol

from toft.contracts import (
    BatchMessage,
    BatchRequest,
    Effect,
    ExecutionResult,
    Issue,
    RuntimeResult,
    Ticket,
)
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.debug import debugging

FrameKind = Literal["ticket", "request", "batch", "result"]
MAX_FRAME = 64 * 1024 * 1024  # a report this large belongs in a value file
EXIT_WAIT_S = 30.0  # how long a worker may take to end its output and exit, once it should
WORKER_MODULE = "toft.worker"  # what main runs in a runtime: `python -m toft.worker`
ENDS_WITH_MAIN = "--ends-with-main"  # and what a worker is told that has no job to go on with
_DRAIN_CHUNK = 64 * 1024
_RESULT_HINT = "Return large data as the call's value (an Arrow table), not in its report."
_TICKET_HINT = (
    "A call's ticket carries its params, configs and answers: pass big inputs as a file "
    "(a scope and a name) or as the call's input value, not as params."
)
_MAGIC = b"TFT"
_HEADER = struct.Struct(">3scI")  # magic, kind, payload length
_CODES: dict[FrameKind, bytes] = {"ticket": b"T", "request": b"Q", "batch": b"B", "result": b"R"}
_KINDS: dict[bytes, FrameKind] = {code: kind for kind, code in _CODES.items()}


def worker_argv(
    python: str | os.PathLike[str] | None = None, *, ends_with_main: bool = False
) -> list[str]:
    """The command that starts a worker with a runtime's `python`; without one, what follows
    the interpreter (`storage.env_spawn` puts the runtime's own first). With TOFT_DEBUG=1 in
    main it gets `--debug`: it starts with a clean set of variables, with no TOFT_* to read.
    `ends_with_main`: a one-shot call closes with main (`--ends-with-main`)."""
    flags = [*(["--debug"] if debugging() else []), *([ENDS_WITH_MAIN] * ends_with_main)]
    return [*([] if python is None else [os.fspath(python)]), "-m", WORKER_MODULE, *flags]


def write_frame(stream: IO[bytes], kind: FrameKind, payload: bytes) -> None:
    """Write one frame and flush it."""
    code = _CODES.get(kind)
    if code is None:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "UNKNOWN_FRAME_KIND",
            f"{kind!r} is not a frame kind",
            f"Frames are one of: {', '.join(_CODES)}.",
        )
    _check_frame_size(len(payload), kind)
    stream.write(_HEADER.pack(_MAGIC, code, len(payload)) + payload)
    stream.flush()


def read_frame(stream: IO[bytes], *, runtime: str | None = None) -> tuple[FrameKind, bytes]:
    """The next frame's kind and payload. EOFError when the stream ends before a whole frame
    (the writer exited or died); CHANNEL_CORRUPT for bytes that are not a toft frame (its hint
    names `runtime`, the runtime the stream comes from)."""
    magic, code, size = _HEADER.unpack(_read_exactly(stream, _HEADER.size))
    kind = _KINDS.get(code)
    if magic != _MAGIC or kind is None:
        raise channel_corrupt("bytes that are not a toft frame", runtime)
    if size > MAX_FRAME:  # no toft end writes one: the length field is not a length
        raise _too_large(size, "a length no toft end sends", _read_hint(runtime))
    return kind, _read_exactly(stream, size)


class WorkerProcess(Protocol):
    """What the channel needs of a worker process (`subprocess.Popen` has it). `wait` raises
    `subprocess.TimeoutExpired` when `timeout` passes first; `kill` is harmless once the
    process has exited."""

    stdin: IO[bytes] | None
    stdout: IO[bytes] | None

    def wait(self, timeout: float | None = None) -> int: ...

    def poll(self) -> int | None: ...

    def kill(self) -> None: ...


class WorkerChannel:
    """Main's end of one worker's channel, for one ticket. `runtime` names the runtime the
    worker runs in, for the hint when it crashes. `exit_wait_s` bounds each wait for the
    worker to end (default `EXIT_WAIT_S`, read when the wait starts)."""

    def __init__(
        self,
        process: WorkerProcess,
        *,
        runtime: str | None = None,
        exit_wait_s: float | None = None,
    ) -> None:
        self._process = process
        self._runtime = runtime
        self._exit_wait_s = exit_wait_s
        self._ticket_id: str | None = None
        self._done = False  # the final result arrived: the channel serves nothing more
        self._cursor_done = False  # the cursor's last batch arrived: only its result is left
        self._pending: BatchMessage | RuntimeResult | None = None  # read after a broken pipe
        self._drain: _Drain | None = None  # reads what follows the result, on its own thread
        self._warnings: list[Issue] = []

    @property
    def warnings(self) -> tuple[Issue, ...]:
        """What went wrong around a result that still counts (WORKER_NOT_EXITED)."""
        return tuple(self._warnings)

    def __repr__(self) -> str:  # the ticket's id only: a ticket carries secrets
        return f"WorkerChannel(ticket_id={self._ticket_id!r}, runtime={self._runtime!r})"

    def send_ticket(self, ticket: Ticket) -> None:
        """Send the one ticket this channel carries."""
        if self._ticket_id is not None:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "TICKET_USED",
                f"this worker already has ticket {self._ticket_id}",
                "A worker runs one ticket: start a new worker for the next call.",
            )
        self._ticket_id = ticket.ticket_id
        self._send("ticket", ticket.to_bytes())

    def request(self, req: BatchRequest) -> None:
        """Ask an open cursor for its next batch, or to close (then `receive` the answer).
        Refused after the cursor's last batch (CURSOR_DONE). If the worker is already gone
        the answer may still be in the pipe: it is kept for `receive`; a crash is raised only
        when nothing complete is there."""
        self._check_open()
        if self._cursor_done:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "CURSOR_DONE",
                f"the cursor of ticket {self._ticket_id} already sent its last batch",
                "Nothing more can be asked of it: receive() its final result.",
            )
        stdin = self._process.stdin
        if stdin is None:
            raise _no_pipe("stdin")
        try:
            write_frame(stdin, "request", req.to_bytes())
        except OSError:  # a broken pipe: the worker is gone, maybe after a whole result
            self._pending = self._read()

    def receive(self) -> BatchMessage | RuntimeResult:
        """The worker's next message: a cursor's batch, or the final result. Once the result
        is in, the worker must exit with nothing more on stdout (TICKET_MISMATCH)."""
        if self._pending is not None:
            message, self._pending = self._pending, None
            return message
        self._check_open()
        return self._read()

    def _read(self) -> BatchMessage | RuntimeResult:
        """The next message; on any failure the worker is killed and reaped (it may be
        running still: a corrupt frame, a mismatch)."""
        try:
            return self._next()
        except HandlerError:
            self.stop()
            raise

    def _next(self) -> BatchMessage | RuntimeResult:
        try:
            kind, payload = read_frame(self._stdout(), runtime=self._runtime)
        except EOFError:
            raise self._crashed() from None
        if kind == "batch":
            batch = BatchMessage.from_bytes(payload)
            self._cursor_done = batch.done
            return batch
        if kind != "result":
            raise channel_corrupt(f"a {kind} frame, which only main sends", self._runtime)
        self._done = True  # the worker's one result is in, readable or not
        try:
            result = RuntimeResult.from_bytes(payload)
        finally:  # reap the worker even when its result is unreadable
            ended = self._finish()
        if result.ticket_id != self._ticket_id:
            raise _mismatch(
                f"the worker sent a result for ticket {result.ticket_id}, but it was given "
                f"ticket {self._ticket_id}",
                self._runtime,
            )
        if ended == "more":
            raise _mismatch(
                f"the worker sent more after its result for ticket {self._ticket_id}; main "
                "accepts one result per ticket",
                self._runtime,
            )
        if ended == "stuck":  # complete and checked: what it reports was done, so it counts
            self._warnings.append(_not_exited(self._ticket_id, self._runtime, self._wait_s()))
        return result

    def _send(self, kind: FrameKind, payload: bytes) -> None:
        stdin = self._process.stdin
        if stdin is None:
            raise _no_pipe("stdin")
        try:
            write_frame(stdin, kind, payload)
        except OSError:  # a broken pipe: the worker is gone (Windows says EINVAL)
            raise self._crashed() from None

    def _stdout(self) -> IO[bytes]:
        stdout = self._process.stdout
        if stdout is None:
            raise _no_pipe("stdout")
        return stdout

    def _finish(self) -> Literal["more", "stuck"] | None:
        """After the result: end the worker. "more" when anything followed the result,
        "stuck" when it did not end its output and exit within the wait (it was killed)."""
        stdin = self._process.stdin
        if stdin is not None:  # first: a worker may wait for it to close before it exits
            with contextlib.suppress(OSError):  # already broken: the worker is gone
                stdin.close()
        wait_s = self._wait_s()
        deadline = time.monotonic() + wait_s
        drain = self._drain = _Drain(self._stdout())
        drain.start()
        drain.join(wait_s)
        exited = not drain.is_alive()
        if exited:
            try:
                self._process.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                exited = False
        if not exited:
            self.stop()  # its output ends with it
            drain.join(wait_s)
        if not drain.is_alive():  # never close a stream another thread still reads
            with contextlib.suppress(OSError):
                drain.stream.close()
        if drain.more:
            return "more"
        return None if exited else "stuck"

    def _crashed(self) -> HandlerError:
        """Its output ended without a result: it gets the exit wait, then it is killed."""
        try:
            code: int | None = self._process.wait(timeout=self._wait_s())
        except subprocess.TimeoutExpired:
            code = self.stop()
        return HandlerError(
            ErrorCategory.EXTERNAL,
            "RUNTIME_CRASHED",
            f"the runtime's worker exited with code {code} before it sent a result",
            doctor_hint(self._runtime),
        )

    def close_pipes(self) -> bool:
        """Close main's ends of the worker's pipes: stdin, and stdout unless the channel's
        drain still reads it (closing a stream another thread reads waits for that read).
        Whether stdout is closed. Call it once the worker is stopped and the caller's own
        threads no longer read stdout."""
        close_quietly(self._process.stdin)
        if self._drain is not None and self._drain.is_alive():
            return False  # something outside the worker holds its stdout open: left open
        close_quietly(self._process.stdout)
        return True

    def stop(self) -> int | None:
        """Kill the worker (harmless once it exited) and reap it within the exit wait; its
        exit code, or None if even that did not end it."""
        self._process.kill()
        try:
            return self._process.wait(timeout=self._wait_s())
        except subprocess.TimeoutExpired:
            return None

    def _wait_s(self) -> float:
        return EXIT_WAIT_S if self._exit_wait_s is None else self._exit_wait_s

    def _check_open(self) -> None:
        if self._done:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "CHANNEL_CLOSED",
                f"the worker for ticket {self._ticket_id} already sent its final result",
                "A worker serves one ticket and exits after its result: start a new one.",
            )


class _Drain(threading.Thread):
    """Reads a worker's output to its end in chunks, discarded, never held in memory (on a
    thread, so main waits for it with a bound). `more` when there was any."""

    def __init__(self, stream: IO[bytes]) -> None:
        super().__init__(name="toft-worker-drain", daemon=True)
        self.stream = stream
        self.more = False

    def run(self) -> None:
        with contextlib.suppress(OSError, ValueError):  # closed under it: the worker is gone
            while self.stream.read(_DRAIN_CHUNK):
                self.more = True


def _not_exited(ticket_id: str | None, runtime: str | None, wait_s: float) -> Issue:
    return Issue(
        "WORKER_NOT_EXITED",
        f"the worker for ticket {ticket_id} sent its result but did not exit within "
        f"{wait_s:g} s, so main stopped it",
        "Its result was applied: do not run the call again for this. If it repeats, "
        "something the call starts keeps running after it; fix the runtime: "
        + doctor_hint(runtime),
        ErrorCategory.EXTERNAL,
    )


def close_quietly(stream: IO[bytes] | None) -> None:
    """Close one end of a worker's pipe; a broken pipe (the worker is gone) is no error."""
    if stream is not None:
        with contextlib.suppress(OSError):  # a broken pipe: the worker is gone
            stream.close()


def runtime_name(runtime: str | None) -> str:
    """The runtime's name for a hint: NAME when it is not known here (the person fills it in)."""
    return runtime or "NAME"


def doctor_hint(runtime: str | None) -> str:
    """The fix for a runtime that may be broken, for every hint that names one: test it in
    place, then rebuild it (`toft runtimes doctor NAME, then toft runtimes reset NAME`).
    Where main does not know the runtime, the commands name none: the doctor then looks
    over every runtime, and the reset asks for the name."""
    if runtime is None:
        return (
            "toft runtimes doctor, then toft runtimes reset, naming the runtime the call ran "
            "in (toft runtimes list)"
        )
    return f"toft runtimes doctor {runtime}, then toft runtimes reset {runtime}"


def _check_frame_size(size: int, kind: FrameKind = "result") -> None:
    """Refuse a frame payload of `size` bytes if it is over `MAX_FRAME` (FRAME_TOO_LARGE),
    with a hint that fits what `kind` of frame is being written."""
    if size > MAX_FRAME:
        hint = _TICKET_HINT if kind == "ticket" else _RESULT_HINT
        raise _too_large(size, f"a {kind} frame", hint)


def result_payload(result: RuntimeResult) -> bytes:
    """The payload of the worker's result frame. A result over the frame limit goes back
    failed with FRAME_TOO_LARGE instead: without its report, value and child runs, and with
    its effects (what main must still apply for the call) unless even they are over the
    limit, which the error then says."""
    payload = result.to_bytes()
    try:
        _check_frame_size(len(payload))
    except HandlerError as exc:
        issue = Issue.from_error(exc)
    else:
        return payload
    kept = _failed_payload(result, issue, result.effects)
    if len(kept) <= MAX_FRAME:
        return kept
    lost = f"; the call's {len(result.effects)} effect(s) are over it too and were dropped"
    return _failed_payload(result, dataclasses.replace(issue, message=issue.message + lost))


def _failed_payload(result: RuntimeResult, issue: Issue, effects: tuple[Effect, ...] = ()) -> bytes:
    """`result` failed with only `issue`: no report, value or child runs."""
    failed = ExecutionResult.failed(result.outcome.run_id, result.outcome.operation, issue)
    return RuntimeResult(ticket_id=result.ticket_id, outcome=failed, effects=effects).to_bytes()


def _too_large(size: int, what: str, hint: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "FRAME_TOO_LARGE",
        f"{what} of {size} bytes is over the {MAX_FRAME} byte limit",
        hint,
    )


def _read_hint(runtime: str | None) -> str:
    return (
        f"Something wrote into the channel. Fix the runtime: {doctor_hint(runtime)}; if "
        "it repeats, report it as a toft bug."
    )


def _read_exactly(stream: IO[bytes], size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            raise EOFError(f"the channel ended {len(data)} of {size} bytes into a frame part")
        data += chunk
    return bytes(data)


def channel_corrupt(what: str, runtime: str | None) -> HandlerError:
    """CHANNEL_CORRUPT: the channel carried `what`; its hint names `runtime` when known."""
    return HandlerError(
        ErrorCategory.INTERNAL,
        "CHANNEL_CORRUPT",
        f"the worker's channel carried {what}",
        _read_hint(runtime),
    )


def _mismatch(message: str, runtime: str | None) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "TICKET_MISMATCH",
        message,
        "Main accepts one result per ticket, from the worker it started for it. Run the call "
        f"again; if it repeats, fix the runtime: {doctor_hint(runtime)}.",
    )


def _no_pipe(which: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INTERNAL,
        "NO_WORKER_PIPE",
        f"the worker process has no {which} pipe",
        f"Start the worker with {which}=subprocess.PIPE: the channel runs over its stdin "
        "and stdout.",
    )
