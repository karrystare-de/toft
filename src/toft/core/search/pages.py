"""The pages FTS5 keeps a search index in, read without FTS5.

FTS5 says nothing of a page that was overwritten with bytes it can read: it takes it for one that
lacks the word, and a search finds nothing. Its own check would tell, but it reads the whole index
and every row (2 s for 100,000 artifacts). So a search that found nothing asks `misleads`, which
reads the few pages its words are looked up in, and `unreached` tells a doctor what that check
leaves out.

FTS5 keeps an index in parts, each a run of leaves with the terms in order (its source,
`fts5_index.c`, describes them; SQLite's file format promises that they stay so). `<index>_data`
has the leaves, and the list of the parts in row 10. `<index>_idx` has for each leaf the least that
tells its first term from the last one of the leaf before."""

from __future__ import annotations

from collections.abc import Iterable
from typing import NamedTuple

from toft.core.catalog import Catalog

_PARTS_LIST = 10
_PART_BITS = 37  # a leaf's row number is its part's number, shifted so far, and its own
_LEAF_MASK = (1 << 31) - 1
_LEAF_HEAD = 4  # bytes: where its first row starts, and where its text ends


class _Overwritten(Exception):
    """A page is not as FTS5 writes it."""


class _Part(NamedTuple):
    """A part of an index, and the leaves it has."""

    number: int
    first: int
    last: int


def misleads(catalog: Catalog, name: str, terms: Iterable[bytes]) -> bool:
    """Whether the FTS5 table `name` may lack one of `terms` only because its pages were
    overwritten. `catalog` reads it at one moment. A page that another took the place of is not
    told where its terms fit there, and no list of the rows that have a term is read."""
    try:
        parts = _parts(catalog, name)
        for term in terms:
            for part in parts:
                _look_up(catalog, name, part, term)
    except _Overwritten:
        return True
    return False


def unreached(catalog: Catalog, name: str) -> bool:
    """Whether the FTS5 table `name` has a leaf with terms that no search comes to: FTS5's own check
    follows `<index>_idx`, and doesn't miss the leaves that are not in it."""
    rows = catalog.query(
        f"SELECT length(block) AS bytes, substr(block, 3, 2) AS ends FROM {name}_data"
        f" WHERE id >= 1 << {_PART_BITS} AND (id >> 31) & 63 = 0"
        f" AND (id >> {_PART_BITS}, id & {_LEAF_MASK})"
        f" NOT IN (SELECT segid, pgno >> 1 FROM {name}_idx)"
    )
    return any(row["bytes"] > int.from_bytes(row["ends"]) for row in rows)


def _parts(catalog: Catalog, name: str) -> list[_Part]:
    block = _block(catalog, name, _PARTS_LIST)
    levels, at = _number(block, 4)
    count, at = _number(block, at)
    _, at = _number(block, at)  # how often it was written
    parts = []
    for _ in range(levels):
        _, at = _number(block, at)  # how many of the level are being merged
        here, at = _number(block, at)
        for _ in range(here):
            number, at = _number(block, at)
            first, at = _number(block, at)
            last, at = _number(block, at)
            parts.append(_Part(number, first, last))
    if len(parts) != count or not _with_leaves(catalog, name) <= {part.number for part in parts}:
        raise _Overwritten
    return [part for part in parts if part.first]  # one that was merged into another has none


def _with_leaves(catalog: Catalog, name: str) -> set[int]:
    """The parts that have a leaf, whatever the list says."""
    found: set[int] = set()
    next_part = f"SELECT id >> {_PART_BITS} AS part FROM {name}_data WHERE id >= ? ORDER BY id"
    after = 1 << _PART_BITS
    while (row := catalog.one(f"{next_part} LIMIT 1", (after,))) is not None:
        found.add(row["part"])
        after = (row["part"] + 1) << _PART_BITS
    return found


def _look_up(catalog: Catalog, name: str, part: _Part, term: bytes) -> None:
    """Go to the leaf of `part` where `term` stands or would stand, as FTS5 does."""
    idx = f"SELECT term, pgno >> 1 AS leaf FROM {name}_idx WHERE segid = ? AND term"
    before = catalog.one(f"{idx} <= ? ORDER BY term DESC LIMIT 1", (part.number, term))
    after = catalog.one(f"{idx} > ? ORDER BY term LIMIT 1", (part.number, term))
    leaf, starts = part.first, b""
    if before is not None and before["leaf"] >= part.first:  # else the leaf is gone, merged
        leaf, starts = before["leaf"], _bytes(before["term"])
    terms = _terms(catalog, name, part, leaf)
    if terms and terms[0] < starts:
        raise _Overwritten
    if terms and after is not None and after["leaf"] > leaf and terms[-1] >= _bytes(after["term"]):
        raise _Overwritten
    while leaf < part.last and not (terms and terms[-1] >= term):
        leaf += 1
        if later := _terms(catalog, name, part, leaf):
            if later[0] <= term:  # `idx` leads to a leaf before it
                raise _Overwritten
            return


def _terms(catalog: Catalog, name: str, part: _Part, leaf: int) -> list[bytes]:
    """The terms of a leaf: none when it only goes on with the rows of the one before."""
    block = _block(catalog, name, (part.number << _PART_BITS) + leaf)
    ends = int.from_bytes(block[2:_LEAF_HEAD])
    if not _LEAF_HEAD <= ends <= len(block):
        raise _Overwritten
    terms: list[bytes] = []
    term, starts, at = b"", 0, ends
    while at < len(block):  # after its text a leaf has how far each term is from the last
        further, at = _number(block, at)
        starts += further
        same, text = _number(block, starts) if terms else (0, starts)
        more, text = _number(block, text)
        term = term[:same] + block[text : text + more]
        if len(term) != same + more or text + more > ends or (terms and term <= terms[-1]):
            raise _Overwritten
        terms.append(term)
    return terms


def _block(catalog: Catalog, name: str, number: int) -> bytes:
    row = catalog.one(f"SELECT block FROM {name}_data WHERE id = ?", (number,))
    return _bytes(row["block"] if row is not None else None)


def _bytes(value: object) -> bytes:
    if not isinstance(value, bytes):
        raise _Overwritten
    return value


def _number(block: bytes, at: int) -> tuple[int, int]:
    """The number that starts at `at`, as SQLite writes one (seven bits to a byte, the last of nine
    whole), and where it ends."""
    value = 0
    for byte in block[at : at + 8]:
        at += 1
        value = value << 7 | byte & 0x7F
        if byte < 0x80:
            return value, at
    if at >= len(block):
        raise _Overwritten
    return value << 8 | block[at], at + 1
