"""The error every expected failure raises, and the close-name hint."""

from __future__ import annotations

import difflib
import re
import sys
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import FrameType, TracebackType
from typing import Any

# A code is stable and upper case (`NOT_FOUND`, `INVALID_PARAMS`): callers and tests match on it.
CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*$")


class ErrorCategory(StrEnum):
    INVALID_INPUT = "INVALID_INPUT"
    NOT_FOUND = "NOT_FOUND"
    PERMISSION = "PERMISSION"
    CONFLICT = "CONFLICT"
    UNSUPPORTED = "UNSUPPORTED"
    RESOURCE = "RESOURCE"
    EXTERNAL = "EXTERNAL"
    INTERNAL = "INTERNAL"


@dataclass(frozen=True)
class Place:
    """Where in the text that a call was given (its SQL) an error is: the line and the column of
    the words it is about, both from 1, and how many letters those are, line ends too. Where the
    text is over too early they are its last word."""

    line: int
    column: int
    length: int


class HandlerError(Exception):
    """An expected failure: a category, a stable upper-case code, a message that never holds a
    given value, and a `hint` that says how to fix it. `at` is the place in the text it is
    about, and `param` the param of the call, for a page to mark; the message says both too."""

    def __init__(
        self,
        category: ErrorCategory,
        code: str,
        message: str,
        hint: str | None = None,
        *,
        at: Place | None = None,
        param: str | None = None,
    ) -> None:
        if not isinstance(category, ErrorCategory):
            raise TypeError(f"category is an ErrorCategory: one of {', '.join(ErrorCategory)}")
        if not CODE_PATTERN.fullmatch(code):
            raise ValueError(f"an error code is upper case and matches {CODE_PATTERN.pattern}")
        super().__init__(message)
        self.category = category
        self.code = code
        self.message = message
        self.hint = hint
        self.at = at
        self.param = param

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"

    def __repr__(self) -> str:
        return f"HandlerError({self.category.value}, {self.code!r}, {self.message!r})"

    def __reduce__(self) -> tuple[Any, ...]:
        parts = (self.category, self.code, self.message, self.hint)
        return (type(self), parts, {"at": self.at, "param": self.param})

    def _render_traceback_(self) -> list[str]:
        """What a notebook's cell shows of it (IPython's own way asks for this; whoever put another
        in its place is not asked): the person's own lines, the message and the hint, with no line
        of toft's between them, which say nothing of what to mend. A bug's has them all, and so
        has any after `%xmode Verbose`."""
        shell = sys.modules["IPython"].get_ipython()
        if shell is None:  # one that is not the program's own
            import traceback  # here alone: every command imports this module

            return traceback.format_exception(self)
        shows, lines = shell.InteractiveTB, None
        if shows.mode != "Verbose" and self.category is not ErrorCategory.INTERNAL:
            lines = _persons_lines(self.__traceback__)
        said: list[str] = (
            shows.structured_traceback(type(self), self, lines, tb_offset=0)
            if lines
            else shows.structured_traceback(type(self), self, self.__traceback__)
        )
        if self.hint and "hint: " not in "\n".join(said):
            said.append(f"hint: {self.hint}")
        return said


def _persons_lines(at: TracebackType | None) -> TracebackType | None:
    """The traceback `at` without IPython's lines, toft's, and those of a library that toft called:
    what is left is the person's, also a function of theirs that toft called."""
    theirs, met = [], False
    while at is not None:
        if is_toft(at.tb_frame):
            met = True
        elif _package(at.tb_frame) != "IPython" and not (met and _is_library(at.tb_frame)):
            theirs.append(at)
        at = at.tb_next
    lines = None
    for one in reversed(theirs):
        lines = TracebackType(lines, one.tb_frame, one.tb_lasti, one.tb_lineno)
    return lines


def _package(frame: FrameType) -> str:
    return str(frame.f_globals.get("__name__", "")).partition(".")[0]


def _is_library(frame: FrameType) -> bool:
    """Whether its code is Python's own or an installed package's."""
    file = frame.f_code.co_filename
    if file.startswith("<frozen"):
        return True
    import sysconfig  # here alone, as above

    within = {sysconfig.get_path(name) for name in ("stdlib", "platstdlib", "purelib", "platlib")}
    return any(Path(file).is_relative_to(folder) for folder in within)


def is_toft(frame: FrameType) -> bool:
    """Whether its code is toft's, or a plugin's: a package `toft_...` with a `MODULE`, which a
    person's own `toft_report` has none of."""
    package = _package(frame)
    plugin = package.startswith("toft_") and hasattr(sys.modules.get(package), "MODULE")
    return package == "toft" or plugin


@contextmanager
def about(param: str) -> Iterator[None]:
    """What is refused within is about this param of the call, for a form to say it there."""
    try:
        yield
    except HandlerError as error:
        error.param = error.param or param
        raise


def add_hint(exc: BaseException, more: str) -> None:
    """Add to the hint of the error being raised, such as what an undo left behind. Only a
    HandlerError has one: Ctrl-C goes on as it is."""
    if isinstance(exc, HandlerError):
        exc.hint = f"{exc.hint or ''} {more}".strip()


def close_names(name: str, names: Iterable[str], most: int = 3) -> list[str]:
    """Those of `names` that are close to `name` in any case, the closest first, `most` of them."""
    by_lower: dict[str, list[str]] = {}
    for one in names:
        by_lower.setdefault(one.lower(), []).append(one)
    near = difflib.get_close_matches(name.lower(), by_lower, n=most)
    return [one for lower in near for one in by_lower[lower]][:most]


def did_you_mean(name: str, names: Iterable[str]) -> str:
    """`Did you mean `table`?` for the name closest to `name`, or "" when none is close."""
    near = close_names(name, names, most=1)
    return f"Did you mean `{near[0]}`?" if near else ""


def with_names(
    what: str, name: str | Sequence[str], names: Iterable[str], kind: str = "Names"
) -> str:
    """`what`, then the closest of `names` to `name` (or to each of several), then every one of
    them under `kind`: `s has no 'dmeo'. Did you mean `demo`? Command groups: demo, sessions.` With
    no names there is `what` alone."""
    names = sorted(names)
    wrong = (name,) if isinstance(name, str) else name
    near = " ".join(dict.fromkeys(filter(None, (did_you_mean(one, names) for one in wrong))))
    every = f"{kind}: {', '.join(names)}." if names else ""
    return " ".join(part for part in (what, near, every) if part)
