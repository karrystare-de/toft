"""A tool's own error table: each code, its exit, what it means and the hint that says how to
fix it.

A tool lists its codes in ``RULES`` rows, ``(pattern, code, exit, message, hint)``; oracle lists
them in ``KNOWN_ERRORS``, ``code -> (exit, message, hint)``. The README generator, the kit
contract and the tools' tests read both through ``error_rows``, so none of them can miss one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, kw_only=True)
class ErrorRow:
    code: str
    exit_code: int
    message: str
    hint: str


def error_rows(module: Any) -> list[ErrorRow]:
    """Every row of a loaded tool's table in order, ``KNOWN_ERRORS`` first. A code repeats when
    several patterns lead to it. The shared ``COMMON_RULES`` are not part of it."""
    rows = [
        ErrorRow(code=code, exit_code=exit_code, message=message, hint=hint)
        for code, (exit_code, message, hint) in getattr(module, "KNOWN_ERRORS", {}).items()
    ]
    rows += [
        ErrorRow(code=code, exit_code=exit_code, message=message, hint=hint)
        for _, code, exit_code, message, hint in getattr(module, "RULES", ())
    ]
    return rows
