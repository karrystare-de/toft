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
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, TextIO

from toft.core.redact import Scrubber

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
        self._parts: list[str] = []
        self._held = 0  # characters in _parts
        self._written = 0  # bytes written in all
        self._trimmed = False  # memory dropped the front of the log
        self._margin = MARGIN  # beyond `limit`, what memory holds: at least `Scrubber.reach`
        # a finalizer the collector runs inside `write` may write to stderr itself
        self._lock = threading.RLock()

    @property
    def keeps_log(self) -> bool:
        return self.limit > 0

    @property
    def secrets(self) -> frozenset[str]:
        """Every value the call's log and history are redacted of."""
        with self._lock:
            return frozenset(self._secrets)

    def add_secrets(self, values: Iterable[str]) -> None:
        """Redact these from the call's log and history too (a run's params, a secret a
        handler resolved)."""
        values = [v for v in values if v]
        reach = Scrubber.reach_of(values)
        with self._lock:
            self._secrets.update(values)
            self._margin = max(self._margin, reach)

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
        keep = "".join(parts)[-(self.limit + self._margin) :]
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
            scrubber = Scrubber(self._secrets)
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


def _encoded(text: str) -> bytes:
    """UTF-8, a lone surrogate (an undecodable file name) written as its escape: what a
    catalog can store."""
    return text.encode("utf-8", "backslashreplace")


def _size(text: str) -> int:
    return len(_encoded(text)) if not text.isascii() else len(text)


# -- the tee on sys.stderr --------------------------------------------------------------------

# the logs being kept in this context: each write to the tee goes to all of them
_CAPTURES: ContextVar[tuple[Capture, ...]] = ContextVar("toft-run-logs", default=())
# set while a tee writes through to its stream: a tee further down (under a wrapper a library
# put over the first) only passes the text on, so each line is copied once
_FORWARDING = threading.local()


class _Tee:
    """`sys.stderr` while a session is open or a call keeps a log: writes go to the stream it
    wraps, and a copy to each log kept in the writer's context. Anything else is the
    stream's own."""

    def __init__(self, stream: TextIO) -> None:
        self.stream = stream

    def write(self, text: str) -> int:
        if getattr(_FORWARDING, "on", False):
            return self.stream.write(text)
        _FORWARDING.on = True
        try:
            written = self.stream.write(text)
        finally:
            _FORWARDING.on = False
        if isinstance(text, str):
            for capture in _CAPTURES.get():
                capture.write(text)
        return written

    def writelines(self, lines: Any) -> None:
        for line in lines:
            self.write(line)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.stream, name)


class _Stderr:
    """Puts a tee on `sys.stderr` for its first holder and the wrapped stream back after its
    last one, unless something else replaced `sys.stderr` meanwhile. A holder finding
    `sys.stderr` replaced (a test's capture, a library's wrapper) puts a tee over that.

    A logging handler made before the tee went on holds the stream stderr was then: each
    one writing to that stream, or to the process's own stderr, is pointed at a tee over
    it while the tee is on, and back after the last holder."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._holders = 0
        self._tee: _Tee | None = None
        self._pointed: list[tuple[logging.StreamHandler[Any], Any, _Tee]] = []

    def enter(self) -> None:
        with self._lock:
            self._holders += 1
            current = sys.stderr
            if current is None or current is self._tee:
                return
            if isinstance(current, _Tee):  # one of ours, put back by whoever replaced it
                self._tee = current
                return
            self._tee = _Tee(current)
            sys.stderr = self._tee  # type: ignore[assignment]
            self._point_handlers(current, self._tee)

    def _point_handlers(self, stream: Any, tee: _Tee) -> None:
        tees = {id(stream): tee}
        for handler in _stream_handlers():
            held = handler.stream
            if held is not stream and held is not sys.__stderr__:
                continue
            to = tees.setdefault(id(held), _Tee(held))
            _set_stream(handler, to)
            self._pointed.append((handler, held, to))

    def leave(self) -> None:
        with self._lock:
            self._holders = max(self._holders - 1, 0)
            if self._holders or self._tee is None:
                return
            if sys.stderr is self._tee:
                sys.stderr = self._tee.stream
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


_STDERR = _Stderr()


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
