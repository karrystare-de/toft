"""The request body block: the body of an HTTP request given on the command line, as text
or as @file. The utilities that send one carry it (httpbench, openapitry).

A carrier imports nothing more for it.
"""

from __future__ import annotations

from pathlib import Path

from kit_util import EXIT_INPUT, bad_input

# --- request body block: begin (from template/blocks/request_body.py; do not edit) ---
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *REQUEST_BODY_ERRORS).
REQUEST_BODY_ERRORS = (
    ("BAD_INPUT", EXIT_INPUT, "The --data @file cannot be read.",
     "Point --data @ at a file that exists, or give the body as text."),
)  # fmt: skip


def read_body(data: str | None) -> bytes | None:
    """``--data``: None, the text as UTF-8, or the bytes of the file after @."""
    if data is None:
        return None
    if data.startswith("@"):
        try:
            return Path(data[1:]).expanduser().read_bytes()
        except OSError as exc:
            raise bad_input("BAD_INPUT", f"Cannot read {data[1:]}: {type(exc).__name__}.") from None
    return data.encode("utf-8")


# --- request body block: end ---
