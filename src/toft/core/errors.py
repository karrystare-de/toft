"""The error every expected failure raises, and the close-name hint."""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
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


def with_names(what: str, name: str, names: Iterable[str], kind: str = "Names") -> str:
    """`what`, then the closest of `names` to `name`, then every one of them under `kind`:
    `s has no 'dmeo'. Did you mean `demo`? Command groups: demo, sessions.` With no names there
    is `what` alone."""
    names = sorted(names)
    near = did_you_mean(name, names)
    every = f"{kind}: {', '.join(names)}." if names else ""
    return " ".join(part for part in (what, near, every) if part)
