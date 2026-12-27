"""A window without a screen: a `Screen` that keeps what it is told and has a clock that a test
moves, and a `Toft` that a test answers for."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import pytest

from toft.capture.levels import INKS, Level, why
from toft.capture.thoughts import Captured, Kept, Line, Thought
from toft.capture.window import View, Window
from toft.core.errors import ErrorCategory, HandlerError
from toft.session import TenantCommands

PERSONAL = Level("personal", 1, INKS["personal"])
ACME = Level("acme", 2, INKS["blue"])
NORTHWIND = Level("northwind", 3, INKS["brown"])
OLDCO = Level("oldco", 4, INKS["teal"], archived=True)


def tenant(operation: str, name: str) -> None:
    commands = TenantCommands()
    try:
        commands.dispatch(f"tenant.{operation}", name=name).raise_for_error()
    finally:
        commands.close()


def refused(code: str, message: str = "it is refused") -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, "Do it another way.")


@dataclass
class Shown:
    """What the screen was told."""

    now: datetime = datetime(2026, 12, 24, 14, 5)
    view: View | None = None
    text: str = ""
    before: str = ""  # what Ctrl+Z has again
    visible: bool = True
    appeared: int = 0
    ended: bool = False
    chooses: int = 0
    window: Window | None = None
    timers: dict[int, tuple[datetime, Callable[[], None]]] = field(default_factory=dict)
    count: int = 0

    def draw(self, view: View) -> None:
        self.view = view

    def write(self, text: str) -> None:
        self.text = text

    def clear(self) -> None:
        self.before, self.text = self.text, ""
        assert self.window is not None
        self.window.typed("")

    def choose_file(self) -> None:
        self.chooses += 1

    def hide(self) -> None:
        self.visible = False

    def appear(self) -> None:
        self.visible, self.appeared = True, self.appeared + 1

    def end(self) -> None:
        self.ended = True

    def after(self, ms: int, work: Callable[[], None]) -> object:
        self.count += 1
        self.timers[self.count] = (self.now + timedelta(milliseconds=ms), work)
        return self.count

    def cancel(self, timer: Any) -> None:
        self.timers.pop(timer, None)


@dataclass
class FakeToft:
    """Each level's drafts and captures. `refuses`: what a call raises, by its name, until a test
    takes it out."""

    drafts: dict[str, dict[str, Thought]] = field(default_factory=dict)
    captured: list[tuple[str, Thought]] = field(default_factory=list)
    did: list[tuple[str, str]] = field(default_factory=list)
    refuses: dict[str, HandlerError] = field(default_factory=dict)
    line: Line = Line()
    kept: Kept = Kept()
    report: dict[str, Any] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    asks_above: int = 1 << 30
    undone: list[tuple[str, str]] = field(default_factory=list)

    def _call(self, name: str, level: str) -> None:
        self.did.append((name, level))
        if (exc := self.refuses.get(name)) is not None:
            raise exc

    def levels(self) -> list[Level]:
        return [PERSONAL, ACME, NORTHWIND, OLDCO]

    def read(self, level: str, text: str, kind: str, keep: Sequence[str]) -> Line:
        self._call("read", level)
        return self.line

    def keep(self, level: str, thought: Thought) -> Kept:
        self._call("keep", level)
        held = self.drafts.setdefault(level, {})
        if thought.text.strip():
            held[thought.id] = thought
        else:
            held.pop(thought.id, None)
        return self.kept

    def drop(self, level: str, thought: Thought) -> None:
        self._call("drop", level)
        self.drafts.setdefault(level, {}).pop(thought.id, None)

    def left(self, level: str) -> list[Thought]:
        self._call("left", level)
        return list(self.drafts.get(level, {}).values())

    def capture(self, level: str, thought: Thought, *, confirm: bool = False) -> Captured:
        if thought.file is not None and thought.file.size > self.asks_above and not confirm:
            raise refused("COPY_NOT_CONFIRMED")
        self._call("capture", level)
        self.captured.append((level, thought))
        self.drafts.setdefault(level, {}).pop(thought.id, None)
        name = thought.file.name if thought.file else thought.text
        report = {"kind": thought.kind, "name": name, "added": True, "id": "1"} | self.report
        return Captured(report, "run1" if report["added"] else None, self.warnings)

    def undo(self, level: str, captured: Captured) -> None:
        self._call("undo", level)
        self.undone.append((level, captured.report["name"]))

    def texts(self, level: str) -> list[str]:
        """What the drafts of a level say."""
        return [one.text for one in self.drafts.get(level, {}).values()]


class Desk:
    """A window as a test uses it: it types, lets time go by, and lets toft answer."""

    def __init__(self, toft: FakeToft, level: Level = ACME) -> None:
        self.toft, self.screen = toft, Shown()
        self.asked: deque[tuple[Any, Any, Any]] = deque()
        self.window = Window(
            self.screen,
            lambda *asked: self.asked.append(asked),
            toft,
            level,
            toft.levels(),
            now=lambda: self.screen.now,
        )
        self.screen.window = self.window
        self.window.begin()

    @property
    def view(self) -> View:
        assert self.screen.view is not None
        return self.screen.view

    def answer(self, most: int = 1000) -> None:
        """toft does what it was asked, one after the other, and what that asks for."""
        while self.asked and most:
            work, then, failed = self.asked.popleft()
            most -= 1
            try:
                got = work()
            except HandlerError as exc:
                failed(why(exc))
            else:
                then(got)

    def wait(self, ms: int, *, answers: bool = True) -> None:
        """Let so much time go by; `answers`: toft does what it is asked meanwhile."""
        until = self.screen.now + timedelta(milliseconds=ms)
        if answers:
            self.answer()
        while due := [(at, n) for n, (at, _) in self.screen.timers.items() if at <= until]:
            at, number = min(due)
            self.screen.now = max(self.screen.now, at)
            _, work = self.screen.timers.pop(number)
            work()
            if answers:
                self.answer()
        self.screen.now = until

    def type(self, text: str, **more: bool) -> None:
        """The box says `text`, as its reader types it."""
        self.screen.text = text
        self.window.typed(text, **more)


@pytest.fixture
def toft() -> FakeToft:
    return FakeToft()


@pytest.fixture
def desk(toft: FakeToft) -> Desk:
    desk = Desk(toft)
    desk.answer()
    return desk
