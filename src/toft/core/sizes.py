"""Sizes as people read them (`3.4 GiB`), for reports, hints and prompts of every module, and
a long copy's progress, on a terminal or for whoever watches the call (`watched`)."""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic
from typing import TextIO

UNITS = ("B", "KiB", "MiB", "GiB", "TiB")


def human_size(count: int) -> str:
    """Bytes as people read them: 512 B, 3.0 MiB, 1.2 GiB."""
    size, unit = float(count), 0
    while size >= 1024 and unit < len(UNITS) - 1:
        size, unit = size / 1024, unit + 1
    return f"{count} B" if unit == 0 else f"{size:.1f} {UNITS[unit]}"


type Tell = Callable[[int, int], None]
"""Told how many bytes are done, and of how many."""

_watching: ContextVar[Tell | None] = ContextVar("watching", default=None)


@contextmanager
def watched(tell: Tell) -> Iterator[None]:
    """In this block (and thread) every `Progress` of bytes also tells `tell`: the console shows
    it on the page that started the call."""
    token = _watching.set(tell)
    try:
        yield
    finally:
        _watching.reset(token)


class Progress:
    """`copying 1.2 GiB of 3.4 GiB (35%)` on stderr at most once every `every` seconds, then
    `copied 3.4 GiB`. Silent unless stderr is a terminal: a pipe or a notebook never gets
    these lines. A terminal's also land in the running call's log (`toft runs log`), redacted
    like the rest of it; no report holds them. `verbs` say what is done, and `counted` how much,
    where it is no copy of bytes. Whoever watches the call (`watched`) is told each time of a
    copy, and of nothing else that is counted."""

    def __init__(
        self,
        total: int,
        *,
        every: float = 1.0,
        verbs: tuple[str, str] = ("copying", "copied"),
        counted: Callable[[int], str] = human_size,
        stream: TextIO | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.total, self.done, self.every = total, 0, every
        self._doing, self._did = verbs
        self._counted = counted
        self._stream = sys.stderr if stream is None else stream
        self._clock = monotonic if clock is None else clock
        self._on = self._stream.isatty()
        self._tell = _watching.get() if counted is human_size else None
        self._last = self._clock() if self._on else 0.0
        self.said = False  # whether a line was due so far

    def add(self, count: int) -> None:
        """`count` more are done; say so when a line is due."""
        self.done += count
        if self._tell is not None:
            self._tell(self.done, self.total)
        if self._on and (now := self._clock()) - self._last >= self.every:
            self._last = now
            share = self.done * 100 // self.total if self.total else 100
            many, of = self._counted(self.done), self._counted(self.total)
            self._say(f"{self._doing} {many} of {of} ({share}%)")

    def finish(self) -> None:
        if self._on:
            self._say(f"{self._did} {self._counted(self.done)}")

    def _say(self, line: str) -> None:
        self.said = True
        print(line, file=self._stream, flush=True)
