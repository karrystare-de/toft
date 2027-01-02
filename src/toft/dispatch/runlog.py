"""Run logs: what a call writes to stderr, kept with its run (the design, "Runs": "A log per
run").

- **Who keeps it.** The outermost recorded run of a call keeps the call's log: what it and
  its children wrote, in the order it was written. A child run keeps none of its own.
- **How it is caught.** `sys.stderr` is a tee while a session is open (`hold`, `release`)
  and while a call keeps a log: what is written still goes where it went (the terminal, the
  notebook's cell), and a copy goes to the log of each call running in the writer's context.
  A logging handler made after the session opened binds the tee, and one made before it,
  writing to stderr, is pointed at a tee while it is on: their lines are caught too. The tee
  is found by identity: it is never put on twice, and a wrapper a library puts over it never
  doubles a line. A thread a handler starts has a context of its own: what it writes while
  a child call it made runs is caught (the Dispatcher joins it to the call), anything else
  reaches the terminal only, as does what is written to the descriptor itself (a child
  process's own stderr) rather than `sys.stderr`.
- **What is kept.** Its end, redacted before it is cut. Memory holds the raw end of what was
  written, at most twice the store's `max_log_bytes` and a margin. When the call ends, the
  log is redacted (`toft.core.redact`) with the secrets of every run in the call and what
  handlers marked secret, and only then cut to `max_log_bytes` at a line start. Where memory
  dropped the front, the first `Scrubber.reach` characters held (and the rest of any
  replacement they fall in) are dropped as well: a secret the drop cut through can't be
  recognised there, and so no part of one is kept.
- **Followed while it runs** (`followed`, `running`): another session of the same process, as each
  of the console's pages has one, reads what was written so far (`Capture.live`), as it reads a
  running job's.
- **Code that is not toft's** (a kit of the toolkit, run in main) writes what it likes, also to
  `sys.stdout`, where the caller's `--json` document goes. While `scrubbed` runs it, all it
  writes goes to stderr alone, and so to the call's log, scrubbed of its secrets before it
  reaches either: as a job's output does. Threads it starts are its own. What it writes to a
  descriptor itself, or a program it starts, still reaches the terminal as it is.
"""

from __future__ import annotations

import io
import logging
import sys
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass
from typing import Any, TextIO

from toft.core.interrupts import surrounds
from toft.core.programs import Printed
from toft.core.redact import Scrubber, StreamScrubber

# Memory keeps at least this much beyond the cap, so what is dropped with the front of a
# trimmed log (`Scrubber.reach`) is not taken from the end that is kept.
MARGIN = 64 * 1024


@dataclass(frozen=True)
class RunLog:
    """One call's log as run history keeps it: `text`, redacted, the end of what was written;
    `written`, how many bytes the call wrote to stderr in all; `cut`, how many of them `text`
    leaves out from the start (0 when nothing was cut; redacting changes sizes, so after a cut
    it is `written` less the bytes kept)."""

    text: str
    written: int
    cut: int = 0


class Capture:
    """One call's log while it runs, and the secrets of the call, which `log()` redacts.
    Holds the raw end of what was written: at most twice `limit` and the margin. A limit of 0
    keeps no log and catches nothing; the secrets still serve the call's history."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._secrets: set[str] = set()
        self._planned: set[str] = set()  # of the calls planned in this one (`add_planned`)
        self._known: frozenset[str] | None = frozenset()  # of both, until one is added
        self._scrubber: Scrubber | None = None  # of them, once it is asked for
        self._open: set[str] = set()  # what is no secret as a param of a call made in this one
        self._parts: list[str] = []
        self._held = 0  # characters in _parts
        self._written = 0  # bytes written in all
        self._trimmed = False  # memory dropped the front of the log
        self._dropped = 0  # characters of it
        self._live: _Live | None = None  # for who follows the log while the call runs
        self._margin = MARGIN  # beyond `limit`, what memory holds: at least `Scrubber.reach`
        # a finalizer the collector runs inside `write` may write to stderr itself
        self._lock = threading.RLock()

    @property
    def keeps_log(self) -> bool:
        return self.limit > 0

    @property
    def secrets(self) -> frozenset[str]:
        """Every value the call's log and history are redacted of: the same object until there is
        another."""
        with self._lock:
            if self._known is None:
                self._known = frozenset(self._secrets | (self._planned - self._open))
            return self._known

    @property
    def scrubber(self) -> Scrubber:
        """The scrubber of `secrets`, made once until there is another: it serves every run and
        every issue of the call, and making it takes long when a list of many ids was given."""
        with self._lock:
            if self._scrubber is None:
                self._scrubber = Scrubber(self.secrets)
            return self._scrubber

    def add_secrets(self, values: Iterable[str]) -> None:
        """Redact these from the call's log and history too (a run's params, a secret a
        handler resolved)."""
        self._add(self._secrets, values)

    def add_planned(self, values: Iterable[str]) -> None:
        """`add_secrets`, of the params of a call that is planned in this one, before it runs, if
        it ever does: `mark_open` takes these back."""
        self._add(self._planned, values)

    def _add(self, to: set[str], values: Iterable[str]) -> None:
        given = {v for v in values if v}
        with self._lock:
            new = {v for v in given if not self._keeps(v)}
        reach = Scrubber.reach_of(new)
        with self._lock:
            to |= given
            if new:
                self._known = self._scrubber = None
                self._margin = max(self._margin, reach)

    def _keeps(self, value: str) -> bool:
        return value in self._secrets or (value in self._planned and value not in self._open)

    def add_params(self, values: Iterable[str]) -> None:
        """`add_secrets`, of a run's params: but for those that are open (`mark_open`)."""
        with self._lock:
            closed = [v for v in values if v not in self._open]
        self.add_secrets(closed)

    def mark_open(self, values: Iterable[str]) -> None:
        """These are no secrets as params of the calls made from now on, nor of those planned."""
        with self._lock:
            self._open.update(values)
            if not self._open.isdisjoint(self._planned):
                self._known = self._scrubber = None

    def write(self, text: str) -> None:
        size = _size(text)
        with self._lock:
            self._written += size
            self._parts.append(text)
            self._held += len(text)
            if self._held > 2 * (self.limit + self._margin):
                self._trim()

    def _trim(self) -> None:
        """Keep the last `limit` and margin characters. The parts are taken out first: a
        finalizer writing meanwhile appends to a list no join is reading."""
        parts, self._parts = self._parts, []
        whole = "".join(parts)
        keep = whole[-(self.limit + self._margin) :]
        self._dropped += len(whole) - len(keep)
        self._parts = [keep, *self._parts]
        self._held = sum(map(len, self._parts))
        self._trimmed = True

    def log(self) -> RunLog | None:
        """The log as run history keeps it: redacted, then cut to `limit` from a line start;
        None when it keeps none."""
        if not self.keeps_log:
            return None
        with self._lock:
            text, written, trimmed = "".join(self._parts), self._written, self._trimmed
            scrubber = self.scrubber
        # a trimmed front may have cut a secret: drop what could hold a piece of one
        data = _encoded(scrubber.scrub_after(text, scrubber.reach if trimmed else 0))
        if len(data) > self.limit:
            at_line_start = data[-self.limit - 1] == ord("\n")
            data, trimmed = data[-self.limit :], True
        else:
            at_line_start = not trimmed
        if not at_line_start:
            newline = data.find(b"\n")
            if 0 <= newline < len(data) - 1:
                data = data[newline + 1 :]  # the part of a line the cut left
        kept = data.decode("utf-8", "ignore")
        cut = max(written - len(_encoded(kept)), 0) if trimmed else 0
        return RunLog(kept, written, cut)

    def live(self) -> tuple[int, bytes]:
        """The end of what the call wrote so far, for one that follows it while it runs, and where
        that begins: scrubbed as a job's log is (`StreamScrubber`), so what was given stays as it
        is. A line shows once it has its end."""
        with self._lock:
            text = "".join(self._parts)
            if self._live is None:
                self._live = _Live(lambda: self._secrets)
            return self._live.after(text, self._dropped, self.limit)


class _Live:
    """What was scrubbed of a call's log for those that follow it: at most twice the limit."""

    def __init__(self, secrets: Callable[[], Iterable[str]]) -> None:
        self._secrets = secrets
        self._stream = StreamScrubber(secrets)
        self._fed = 0  # characters of the log that the stream had
        self._start = 0
        self._data = b""

    def after(self, text: str, dropped: int, limit: int) -> tuple[int, bytes]:
        """The same once it had `text` too: what memory holds of the log, whose first `dropped`
        characters it no longer does."""
        if self._fed < dropped:  # more was written since than memory holds: begin again there
            at = _clean_start(text, Scrubber(self._secrets()))
            self._start += len(self._data) + max(1, dropped + at - self._fed)
            self._data, self._stream = b"", StreamScrubber(self._secrets)
            self._fed = dropped + at
        new, self._fed = text[self._fed - dropped :], dropped + len(text)
        self._data += _encoded(self._stream.feed(new) + self._stream.idle())
        if len(self._data) > 2 * limit:
            at = self._data.find(b"\n", len(self._data) - limit) + 1 or len(self._data) - limit
            self._start, self._data = self._start + at, self._data[at:]
        return self._start, self._data


def _clean_start(text: str, scrubber: Scrubber) -> int:
    """Where to go on in a text whose front was cut off: at a line's start, past what could hold a
    piece of a secret, and in none."""
    line = text.find("\n", scrubber.reach) + 1
    at = line or min(scrubber.reach, len(text))
    return next((end for start, end in scrubber.spans(text) if start < at < end), at)


# -- the logs of now -----------------------------------------------------------------------------

_LOGS: dict[str, Capture] = {}  # by the run that keeps it, while this process runs its call


@contextmanager
def followed(run_id: str, capture: Capture) -> Iterator[None]:
    """While the block runs run `run_id`, any session of this process may follow its log."""
    if not capture.keeps_log:
        yield
        return
    _LOGS[run_id] = capture
    try:
        yield
    finally:
        del _LOGS[run_id]


def running(run_id: str) -> Capture | None:
    """The log of a run whose call this process makes now; None for any other."""
    return _LOGS.get(run_id)


def _encoded(text: str) -> bytes:
    """UTF-8, a lone surrogate (an undecodable file name) written as its escape: what a
    catalog can store."""
    return text.encode("utf-8", "backslashreplace")


def _size(text: str) -> int:
    return len(_encoded(text)) if not text.isascii() else len(text)


# -- the output of code that is not toft's -----------------------------------------------------


class _Output:
    """What one piece of such code writes, from every thread it starts, on its way to stderr
    (`sink`) and to the logs its call keeps."""

    def __init__(self, secrets: Callable[[], Iterable[str]], sink: TextIO | None) -> None:
        self._printed = Printed(secrets)
        self._stream = StreamScrubber(secrets)
        self._sink = sink
        self._lock = threading.RLock()
        self._context = copy_context()  # the call's: a thread of the code's has none
        self._before = set(threading.enumerate())

    def started(self, thread: threading.Thread) -> bool:
        return thread not in self._before

    def write(self, text: str) -> None:
        with self._lock:
            self._give(self._stream.feed(self._printed.finish() + text))

    def write_bytes(self, data: bytes) -> None:
        """What a program printed, for all that is known: it may have passed that on."""
        with self._lock:
            self._give(self._stream.feed(self._printed.feed(data)))

    def finish(self) -> None:
        with self._lock:
            self._give(self._stream.feed(self._printed.finish()) + self._stream.finish())

    def _give(self, text: str) -> None:
        if not text or self._sink is None:
            return
        _GIVING.on = True
        try:
            self._context.copy().run(self._sink.write, text)
        finally:
            _GIVING.on = False


_OUTPUT: ContextVar[_Output | None] = ContextVar("toft-other-output", default=None)
_RUNNING: list[_Output] = []  # each one of now, for a thread that has no context of its call's
_GIVING = threading.local()  # set while an `_Output` writes on what it scrubbed


def _output_of_writer() -> _Output | None:
    """The `_Output` that what this thread writes now belongs to."""
    if getattr(_GIVING, "on", False):
        return None
    own = _OUTPUT.get()
    if own is not None or not _RUNNING or _CAPTURES.get():
        return own
    me = threading.current_thread()
    return next((o for o in reversed(_RUNNING) if o.started(me)), None)


class _Bytes(io.RawIOBase):
    """The `buffer` of a stream while such code writes to it: its bytes, read as a program's."""

    def __init__(self, output: _Output) -> None:
        self._output = output

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:
        given = bytes(data)
        self._output.write_bytes(given)
        return len(given)


@surrounds
def scrubbed(secrets: Callable[[], Iterable[str]] = tuple) -> Iterator[None]:
    """While the block runs code that is not toft's, what it writes to `sys.stdout` and
    `sys.stderr` goes to stderr, and to the call's log, scrubbed of `secrets()` (read again for
    each write) and of what looks like a secret."""
    _STDERR.enter()
    _STDOUT.enter()
    output = _Output(secrets, sys.stderr)
    _RUNNING.append(output)
    token = _OUTPUT.set(output)
    try:
        yield
    finally:
        _OUTPUT.reset(token)
        _RUNNING.remove(output)
        try:
            output.finish()
        finally:
            _STDOUT.leave()
            _STDERR.leave()


# -- the tee on sys.stderr --------------------------------------------------------------------

# the logs being kept in this context: each write to the tee goes to all of them
_CAPTURES: ContextVar[tuple[Capture, ...]] = ContextVar("toft-run-logs", default=())
# set while a tee writes through to its stream: a tee further down (under a wrapper a library
# put over the first) only passes the text on, so each line is copied once
_FORWARDING = threading.local()


class _Tee:
    """`sys.stderr` while a session is open or a call keeps a log: writes go to the stream it
    wraps, and a copy to each log kept in the writer's context (`logs`; `sys.stdout`'s, there
    while `scrubbed` runs, keeps no copy). What code that is not toft's writes goes to its
    `_Output` instead. Anything else is the stream's own."""

    def __init__(self, stream: TextIO, *, logs: bool = True) -> None:
        self.stream = stream
        self.logs = logs

    @property
    def buffer(self) -> Any:
        output = _output_of_writer()
        return self.stream.buffer if output is None else _Bytes(output)

    def write(self, text: str) -> int:
        if getattr(_FORWARDING, "on", False):
            return self.stream.write(text)
        if isinstance(text, str) and (output := _output_of_writer()) is not None:
            output.write(text)
            return len(text)
        _FORWARDING.on = True
        try:
            written = self.stream.write(text)
        finally:
            _FORWARDING.on = False
        if self.logs and isinstance(text, str):
            for capture in _CAPTURES.get():
                capture.write(text)
        return written

    def writelines(self, lines: Any) -> None:
        for line in lines:
            self.write(line)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.stream, name)


class _Stream:
    """Puts a tee on `sys.stderr` (or `sys.stdout`: `name`) for its first holder and the wrapped
    stream back after its last one, unless something else replaced it meanwhile. A holder
    finding it replaced (a test's capture, a library's wrapper) puts a tee over that.

    A logging handler made before the tee went on holds the stream that was there then: each
    one writing to that stream, or to the process's own, is pointed at a tee over it while the
    tee is on, and back after the last holder."""

    def __init__(self, name: str) -> None:
        self._name = name
        self._lock = threading.RLock()
        self._holders = 0
        self._tee: _Tee | None = None
        self._pointed: list[tuple[logging.StreamHandler[Any], Any, _Tee]] = []

    def enter(self) -> None:
        with self._lock:
            self._holders += 1
            current = getattr(sys, self._name)
            if current is None or current is self._tee:
                return
            if isinstance(current, _Tee):  # one of ours, put back by whoever replaced it
                self._tee = current
                return
            self._tee = _Tee(current, logs=self._name == "stderr")
            setattr(sys, self._name, self._tee)
            self._point_handlers(current, self._tee)

    def _point_handlers(self, stream: Any, tee: _Tee) -> None:
        tees = {id(stream): tee}
        for handler in _stream_handlers():
            held = handler.stream
            if held is not stream and held is not getattr(sys, f"__{self._name}__"):
                continue
            to = tees.setdefault(id(held), _Tee(held, logs=tee.logs))
            _set_stream(handler, to)
            self._pointed.append((handler, held, to))

    def leave(self) -> None:
        with self._lock:
            self._holders = max(self._holders - 1, 0)
            if self._holders or self._tee is None:
                return
            if getattr(sys, self._name) is self._tee:
                setattr(sys, self._name, self._tee.stream)
            self._tee = None
            pointed, self._pointed = self._pointed, []
            for handler, held, to in pointed:
                if handler.stream is to:  # unless its owner pointed it elsewhere meanwhile
                    _set_stream(handler, held)


def _set_stream(handler: logging.StreamHandler[Any], stream: Any) -> None:
    """Point `handler` at `stream`. Not `setStream`, which flushes the old stream first:
    that stream may be closed by now (a test's capture), and closing a session must not
    fail on it."""
    handler.acquire()
    try:
        handler.stream = stream
    finally:
        handler.release()


def _stream_handlers() -> list[logging.StreamHandler[Any]]:
    """Every logging handler, on any logger, that writes to a stream (not a file)."""
    loggers = [logging.getLogger(), *logging.Logger.manager.loggerDict.values()]
    found: dict[int, logging.StreamHandler[Any]] = {}
    for logger in loggers:
        for handler in getattr(logger, "handlers", ()):  # a PlaceHolder has none
            if isinstance(handler, logging.StreamHandler) and not isinstance(
                handler, logging.FileHandler
            ):
                found[id(handler)] = handler
    return list(found.values())


_STDERR = _Stream("stderr")
_STDOUT = _Stream("stdout")


def hold() -> None:
    """Keep the tee on `sys.stderr` until `release`: a session holds it while it is open, so
    a stream bound before its first call (a logging handler) is the tee."""
    _STDERR.enter()


def release() -> None:
    _STDERR.leave()


@contextmanager
def capturing(capture: Capture) -> Iterator[Capture]:
    """Keep what is written to `sys.stderr` in this context in `capture` while the block
    runs (nothing when it keeps no log)."""
    if not capture.keeps_log:
        yield capture
        return
    _STDERR.enter()
    token = _CAPTURES.set((*_CAPTURES.get(), capture))
    try:
        yield capture
    finally:
        _CAPTURES.reset(token)
        _STDERR.leave()
