"""The error every expected failure raises, and the close-name hint."""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterable
from enum import StrEnum

# A code is stable and upper case (`NOT_FOUND`, `INVALID_PARAMS`): callers and tests match on it.
CODE = re.compile(r"^[A-Z][A-Z0-9_]*$")


class ErrorCategory(StrEnum):
    INVALID_INPUT = "INVALID_INPUT"
    NOT_FOUND = "NOT_FOUND"
    PERMISSION = "PERMISSION"
    CONFLICT = "CONFLICT"
    UNSUPPORTED = "UNSUPPORTED"
    RESOURCE = "RESOURCE"
    EXTERNAL = "EXTERNAL"
    INTERNAL = "INTERNAL"


class HandlerError(Exception):
    """An expected failure: a category, a stable upper-case code, a message that never holds a
    given value, and a `hint` that says how to fix it."""

    def __init__(
        self,
        category: ErrorCategory | str,
        code: str,
        message: str,
        hint: str | None = None,
    ) -> None:
        try:
            category = ErrorCategory(category)
        except ValueError:
            known = ", ".join(ErrorCategory)
            raise ValueError(f"unknown error category; use one of {known}") from None
        if not CODE.fullmatch(code):
            raise ValueError(f"an error code is upper case and matches {CODE.pattern}")
        super().__init__(message)
        self.category = category
        self.code = code
        self.message = message
        self.hint = hint

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"

    def __repr__(self) -> str:
        return f"HandlerError({self.category.value}, {self.code!r}, {self.message!r})"

    def __reduce__(self) -> tuple[type[HandlerError], tuple[ErrorCategory, str, str, str | None]]:
        return (type(self), (self.category, self.code, self.message, self.hint))


def did_you_mean(name: str, names: Iterable[str]) -> str:
    """`Did you mean `table`?` for the name closest to `name`, or "" when none is close."""
    near = difflib.get_close_matches(name, list(names), n=1)
    return f"Did you mean `{near[0]}`?" if near else ""
