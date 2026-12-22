"""What every reader of rows shares, whatever the format: how deep data may nest, the whole
numbers a column holds, and a close name for a hint. The files plugin's readers and
`toft.dispatch.jsonrows` take them from here.
"""

from __future__ import annotations

from collections.abc import Iterable

from toft.core.errors import did_you_mean

INT64 = (-(2**63), 2**63 - 1)  # the whole numbers int64 holds
MAX_DEPTH = 256  # no data nests deeper; a document that does would cost time and stack per level


def near_name(name: str, names: Iterable[str]) -> str:
    """The hint's "Did you mean `amount`? " (`did_you_mean`, with the space before the hint's
    next sentence), else "". Only a close name is ever given: a file with no header row read
    with one takes its first row for the column names, so they could be values (card
    numbers)."""
    near = did_you_mean(name, names)
    return f"{near} " if near else ""
