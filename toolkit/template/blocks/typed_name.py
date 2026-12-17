"""The typed name block: a table name as a person types it (table, schema.table, or a part
in double quotes to keep its case), made ready for SQL. The utilities that take a table name
on the command line carry it with the database block (loadtable, masker).

A carrier imports nothing more for it; it passes the database block's quote_ident.
"""

from __future__ import annotations

from collections.abc import Callable

from kit_util import EXIT_INPUT, bad_input, re

# --- typed name block: begin (from template/blocks/typed_name.py; do not edit) ---
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *TYPED_NAME_ERRORS).
TYPED_NAME_ERRORS = (
    ("BAD_INPUT", EXIT_INPUT, "A table name cannot be read.",
     'Use table, schema.table, or "Mixed Case" in quotes.'),
)  # fmt: skip
_PART = r'("[^"]+"|[A-Za-z_][\w$#]*)'
TYPED_NAME = re.compile(rf"^{_PART}(\.{_PART})?$")


def typed_name(name: str, quote: Callable[[str], str]) -> str:
    """A name the person typed: plain parts left to the database, which folds their case;
    quoted parts passed through ``quote`` (the database block's quote_ident for the engine)."""
    if not TYPED_NAME.match(name):
        raise bad_input("BAD_INPUT", f"Cannot read table name {name!r}.",
                        'Use table, schema.table, or "Mixed Case" in quotes.')  # fmt: skip
    parts = re.findall(_PART, name)
    return ".".join(quote(p[1:-1]) if p.startswith('"') else p for p in parts)


# --- typed name block: end ---
