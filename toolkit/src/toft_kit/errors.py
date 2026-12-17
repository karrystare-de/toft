"""Expected failures, each with a stable code, an exit code and a hint that says how to fix it."""

from __future__ import annotations

import difflib
from collections.abc import Iterable, Sequence


class KitError(Exception):
    """An expected failure. ``message`` and ``hint`` never contain credentials."""

    exit_code: int = 1

    def __init__(self, code: str, message: str, *, hint: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "hint": self.hint}


class InvalidInput(KitError):
    """Bad arguments, an unknown kit or a kit folder that breaks the rules."""

    exit_code = 2


class ExecutionFailed(KitError):
    """Something failed while doing the work, for example a download."""

    exit_code = 1


def did_you_mean(asked: str, known: Iterable[str], otherwise: str) -> str:
    """'Did you mean `x`?' for the names close to ``asked``, else ``otherwise``."""
    close = difflib.get_close_matches(asked, sorted(set(known)), n=3, cutoff=0.6)
    if not close:
        return otherwise
    return f"Did you mean {' or '.join(f'`{name}`' for name in close)}?"


def check_choice(code: str, what: str, value: str, choices: Sequence[str]) -> None:
    """Refuse ``value`` unless it is one of ``choices``, naming a close one if there is."""
    if value not in choices:
        allowed = ", ".join(choices)
        raise InvalidInput(
            code,
            f"{what} must be one of {allowed}",
            hint=did_you_mean(value, choices, f"Use one of: {allowed}."),
        )
