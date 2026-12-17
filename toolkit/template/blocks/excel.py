"""The excel block: open and save .xlsx workbooks the same way in every Excel utility
(excelcompare, excelmerge). A missing or unreadable workbook is BAD_INPUT with a hint, and a
save never leaves half a file behind.

A carrier needs nothing beyond the kit util.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from kit_util import EXIT_INPUT, bad_input, need, write_atomic

# --- excel block: begin (from template/blocks/excel.py; do not edit) ---
# Opens and saves .xlsx workbooks the same way in every Excel utility.
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *EXCEL_ERRORS).
EXCEL_ERRORS = (
    ("BAD_INPUT", EXIT_INPUT, "A workbook is missing or unreadable, or the output exists.",
     "Give .xlsx files; add --force to overwrite the output."),
)  # fmt: skip


def open_workbook(path: Path, *, read_only: bool = False, data_only: bool = False) -> Any:
    """``path`` opened with openpyxl; ``data_only`` reads cached results, not formulas."""
    openpyxl = need("openpyxl")
    if not path.is_file():
        raise bad_input("BAD_INPUT", f"{path} not found.")
    try:
        return openpyxl.load_workbook(path, read_only=read_only, data_only=data_only)
    except Exception as exc:  # openpyxl raises many types for a bad file; report and stop
        raise bad_input(
            "BAD_INPUT",
            f"{path.name} is not a readable workbook ({type(exc).__name__}).",
            "Save it as .xlsx and try again.",
        ) from None


def save_workbook(book: Any, path: Path, force: bool) -> None:
    """Save ``book`` to ``path`` in one move; replacing a file needs ``force``."""
    if path.exists() and not force:
        raise bad_input("BAD_INPUT", f"{path} exists.", "Add --force to overwrite.")
    with write_atomic(path) as staged:
        book.save(staged)


# --- excel block: end ---
