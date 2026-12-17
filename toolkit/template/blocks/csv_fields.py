"""The CSV fields block: lets one CSV field be as long as the file holds. Python's csv module
stops at a 128 KiB field ("field larger than field limit"), so one long text or JSON cell
failed the whole file. The utilities that read CSV with the csv module carry it and call
wide_csv_fields() before they read; the kit contract checks that they do.

A carrier imports csv for it.
"""

from __future__ import annotations

import csv

# --- csv fields block: begin (from template/blocks/csv_fields.py; do not edit) ---

# The largest limit every platform takes: the csv module keeps it in a C long, 32 bits on
# Windows.
CSV_FIELD_LIMIT = 2**31 - 1


def wide_csv_fields() -> None:
    """Let a CSV field be as long as the file holds (up to 2 GiB)."""
    csv.field_size_limit(CSV_FIELD_LIMIT)


# --- csv fields block: end ---
