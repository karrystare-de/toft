"""The rows out block: rows (dicts) written as JSON lines or as CSV whose header is every
column any row had. The utilities that turn nested data into a table carry it (jsonflatten,
xmltable).

A carrier imports ``csv`` and ``json``.
"""

from __future__ import annotations

import csv
import json
import os
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

from kit_util import write_atomic

# --- rows out block: begin (from template/blocks/rows_out.py; do not edit) ---


def write_rows(
    out: Path,
    rows: Iterator[dict[str, Any]],
    columns: Sequence[str] = (),
    cell: Callable[[Any], Any] = lambda value: value,
) -> tuple[int, list[str]]:
    """Write ``rows`` to ``out``: JSON lines for .jsonl, else CSV whose header is ``columns``
    and then each other key in the order the rows bring it, every value through ``cell``.
    Returns the row count and the header. The rows pass through a scratch file beside
    ``out``, so a big file never sits in memory; when ``rows`` raises, ``out`` is untouched."""
    header = dict.fromkeys(columns)
    count = 0
    with write_atomic(out) as final:
        scratch = final.with_name(final.name + ".jsonl")
        try:
            with scratch.open("w", encoding="utf-8", newline="\n") as handle:
                for row in rows:
                    header.update(dict.fromkeys(row))
                    handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                    count += 1
            if out.suffix.lower() == ".jsonl":
                os.replace(scratch, final)
            else:
                with (
                    scratch.open(encoding="utf-8") as lines,
                    final.open("w", encoding="utf-8", newline="") as handle,
                ):
                    writer = csv.writer(handle)
                    writer.writerow(header)
                    for line in lines:
                        row = json.loads(line)
                        writer.writerow([cell(row.get(c)) for c in header])
        finally:
            scratch.unlink(missing_ok=True)
    return count, list(header)


# --- rows out block: end ---
