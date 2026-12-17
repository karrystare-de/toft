"""Run logs: what a call writes to stderr, kept with its run (the design, "Runs": "A log per
run").

- **Who keeps it.** The outermost recorded run of a call keeps the call's log: what it and
  its children wrote, in the order it was written. A child run keeps none of its own.
- **How it is caught.** While a call keeps a log, `sys.stderr` is a tee: what is written
  still goes where it went (the terminal, the notebook's cell), and a copy goes to the log of
  each call running in the writer's context. The tee is in place only while a call keeps a
  log, and the stream it wraps is put back after the last one ends. A thread a handler starts
  has a context of its own, so what it writes reaches the terminal only; so does what is
  written to the descriptor itself (a child process's own stderr) rather than `sys.stderr`.
- **What is kept.** Its end. Memory holds at most twice the store's `max_log_bytes` and a
  margin, whole lines dropped from the front. When the call ends, the log is redacted
  (`toft.core.params.redact`) with the secrets of every run in the call, and only then cut to
  `max_log_bytes` at a line start: a secret is always replaced whole before anything around
  it is dropped, so no part of one is left at the cut.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, TextIO

from toft.core.params import redact

# Memory keeps this much beyond the cap, so the text a trim leaves at the front (it may start
# inside a secret, before redacting) lies wholly in what the final cut drops.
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
    """One call's log while it runs, and the secrets of the runs in it, which `log()` redacts.
    Holds the end of what was written: at most twice `limit` and `MARGIN` bytes."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.secrets: set[str] = set()
        self._parts: list[str] = []
        self._held = 0  # bytes in _parts
        self._written = 0
        self._trimmed = False  # memory dropped the front of the log
        self._lock = threading.Lock()  # a thread started with the call's context writes too

    def write(self, text: str) -> None:
        size = _size(text)
        with self._lock:
            self._written += size
            self._parts.append(text)
            self._held += size
            if self._held > 2 * (self.limit + MARGIN):
                self._trim()

    def _trim(self) -> None:
        """Keep the last `limit` and `MARGIN` bytes, from a line start when one is there."""
        data = _encoded("".join(self._parts))
        tail = data[-(self.limit + MARGIN) :]
        start = tail.find(b"\n")
        if 0 <= start < len(tail) - 1:
            tail = tail[start + 1 :]
        text = tail.decode("utf-8", "ignore")  # a cut character at the front is dropped
        self._parts, self._held, self._trimmed = [text], len(tail), True

    def log(self) -> RunLog:
        """The log as run history keeps it: redacted, then cut to `limit` from a line start."""
        with self._lock:
            text, written, trimmed = "".join(self._parts), self._written, self._trimmed
        data = _encoded(redact(text, self.secrets))
        if len(data) > self.limit:
            at_line_start = data[-self.limit - 1] == ord("\n")
            data = data[-self.limit :]
            newline = data.find(b"\n")
            if not at_line_start and 0 <= newline < len(data) - 1:
                data = data[newline + 1 :]  # the part of a line the cut left
            trimmed = True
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


class _Tee:
    """`sys.stderr` while a call keeps a log: writes go to the stream it wraps, and a copy to
    each log kept in the writer's context. Anything else is the stream's own."""

    def __init__(self, stream: TextIO) -> None:
        self.stream = stream

    def write(self, text: str) -> int:
        written = self.stream.write(text)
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
    """Puts the tee on `sys.stderr` when the first log starts and the wrapped stream back
    when the last one ends, unless something else replaced `sys.stderr` meanwhile."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._users = 0
        self._tee: _Tee | None = None

    def enter(self) -> None:
        with self._lock:
            self._users += 1
            if self._users == 1 and sys.stderr is not None and not isinstance(sys.stderr, _Tee):
                self._tee = _Tee(sys.stderr)
                sys.stderr = self._tee  # type: ignore[assignment]

    def leave(self) -> None:
        with self._lock:
            self._users -= 1
            if self._users or self._tee is None:
                return
            if sys.stderr is self._tee:
                sys.stderr = self._tee.stream
            self._tee = None


_STDERR = _Stderr()


@contextmanager
def capturing(capture: Capture) -> Iterator[Capture]:
    """Keep what is written to `sys.stderr` in this context in `capture` while the block
    runs (nothing when its limit is 0)."""
    if capture.limit <= 0:
        yield capture
        return
    _STDERR.enter()
    token = _CAPTURES.set((*_CAPTURES.get(), capture))
    try:
        yield capture
    finally:
        _CAPTURES.reset(token)
        _STDERR.leave()
