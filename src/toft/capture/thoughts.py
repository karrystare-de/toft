"""What is typed in the window, and what toft makes of it (`Toft`): plain data, which the window
(`toft.capture.window`) and the thread that works for it (`toft.capture.work`) hand each other."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from toft.capture.levels import Level
from toft.capture.words import Kind, Why, is_address


@dataclass(frozen=True)
class File:
    """A file that is captured: one of the disk by its `path`, or a picture by its bytes."""

    name: str
    size: int
    is_picture: bool = False
    path: Path | None = None
    data: bytes | None = field(default=None, repr=False)


def new_id() -> str:
    return uuid.uuid4().hex


@dataclass(frozen=True)
class Thought:
    """One thing that is typed, from its first letter until it is captured. `picked`: the kind that
    its writer chose. `keep`: the words at its line's end that they put back into the title.

    It has an id of its own, by which its draft is found (`of`), and each change of it a `number`.
    `once` is the word that its capture is found by: the console says the same one when it captures
    that draft (`console/src/screens/inbox/underway.ts`), so it is there once, whoever sends it, and
    however often. One that is changed after it may be captured gets another id (`window.py`)."""

    id: str = field(default_factory=new_id)
    text: str = ""
    picked: Kind | None = None
    keep: tuple[str, ...] = ()
    read_on: str | None = None  # the day its line was read on
    file: File | None = None
    number: int = 0
    typed_at: datetime | None = None  # when it was left, of one from an earlier window
    undoes: str | None = None  # the run that captured it before, and is to be undone first

    @property
    def is_empty(self) -> bool:
        return not self.text.strip() and self.file is None

    @property
    def kind(self) -> Kind:
        if self.file is not None:
            return "file"
        return self.picked or ("link" if is_address(self.text) else "note")

    @property
    def once(self) -> str:
        return f"window-{self.id}"

    def changed(self, **now: Any) -> Thought:
        return replace(self, number=self.number + 1, **now)


@dataclass(frozen=True)
class Kept:
    """What became of a draft. `whole`: all of its text is in it, and no line was left out for the
    password that it seems to hold. `ours`: nobody else captured or discarded what this window had
    written before."""

    whole: bool = True
    ours: bool = True


@dataclass(frozen=True)
class Line:
    """What the first line says (`inbox.read`)."""

    title: str = ""
    read: Sequence[Mapping[str, str]] = ()
    left: Sequence[Mapping[str, str]] = ()
    read_on: str | None = None


@dataclass(frozen=True)
class Captured:
    """`report` is that of `inbox.capture`. `run_id`: the run that its undo takes back, if any."""

    report: Mapping[str, Any]
    run_id: str | None = None
    warnings: tuple[str, ...] = ()

    @property
    def was_there(self) -> bool:
        """A file that the Library had already: nothing was captured."""
        return self.report.get("kind") == "file" and not (
            self.report.get("added") or self.report.get("already")
        )


class Toft(Protocol):
    """What the window has toft do. Each call may take a while, so it is made on the thread of
    `Asks`; each raises a HandlerError that says why it did nothing."""

    def levels(self) -> list[Level]: ...

    def read(self, level: str, text: str, kind: Kind, keep: Sequence[str]) -> Line: ...

    def keep(self, level: str, thought: Thought) -> Kept:
        """Make it the draft that it is in `level`; one with no text has none."""
        ...

    def drop(self, level: str, thought: Thought) -> None: ...

    def left(self, level: str) -> list[Thought]:
        """What was typed in windows before, and is not captured; the last first."""
        ...

    def capture(self, level: str, thought: Thought, *, confirm: bool = False) -> Captured:
        """Capture it, and drop its draft. One that is captured already, by its word, is found."""
        ...

    def undo(self, level: str, captured: Captured) -> None: ...


class Asks(Protocol):
    """Runs `work` beside the window, one after the other, and gives the window what came of it:
    `then` its answer, or `failed` why there is none."""

    def __call__[T](
        self, work: Callable[[], T], then: Callable[[T], None], failed: Callable[[Why], None]
    ) -> None: ...


def is_whole(text: str) -> bool:
    """Whether a draft of `text` has all of it: no line of it looks as if it holds a password."""
    from toft.core.descriptions import without_credentials  # not while the window is to show

    return without_credentials(text) == (text, ())


def why_not_kept(thought: Thought, whole: bool, unkept: Why | None) -> Why | None:
    """What is lost of a thought when the window closes, which its reader has to know first.
    `unkept`: why its draft was not written."""
    again = "Capture it, or press Esc again to let it go."
    if unkept is not None and thought.text.strip():
        return Why(unkept.code, f"this text is kept nowhere: {unkept.message}", again)
    if thought.file is not None:
        what = "picture" if thought.file.is_picture else "file"
        return Why("NOT_KEPT", f"the {what} is not kept when this closes, only the text is", again)
    if not whole:
        return Why(
            "SECRET_IN_TEXT",
            "a line looks as if it holds a password or a token, and is not kept when this closes",
            f"Take it out, and keep it in the vault (toft vault). {again}",
        )
    return None
