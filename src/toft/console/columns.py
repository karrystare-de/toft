"""The columns of every level's lake tables, so that a table is found by one of them while somebody
types. A table's columns are in its log, and reading it takes some milliseconds: too long to do for
hundreds of tables at each letter, and any program may write a table, so toft's own catalog can't
know them. They are kept here, in this process and nowhere else, each with the mark that the
table's log had.

A question brings that up to date by itself: when the last look is over (`AGAIN_S` old), it lists
the tables, and asks what is new of them for a moment (`dataset.columns`). So an answer says how
many tables are still to be looked into (`left`; None before the first look has listed them) and
when the look began that it is of (`at`). Only the one that looks knows whether that is all: a
page asks again until `left` is 0."""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from toft.core.ages import stamp
from toft.core.search import folded

AGAIN_S = 30  # how old a look may be
ASKED = 500  # tables one call asks of

type Read = Callable[..., Mapping[str, Any]]


@dataclass(frozen=True)
class Table:
    """What is known of a table: its columns, each name with its type, as `mark` had them. `lost`:
    it could not be looked into."""

    name: str
    artifact_id: str | None = None
    mark: str = ""
    columns: tuple[tuple[str, str], ...] = ()
    lost: bool = False
    plain: str = ""  # the columns' names as words are looked for in them, each on a line


@dataclass(frozen=True)
class Found:
    """A table that holds every word, one at least in a column: those columns, the best first."""

    table: Table
    columns: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Known:
    """How much is known: how many tables are still to be looked into (None: nobody knows yet how
    many there are), how many could not be, and when the last whole look began; None before the
    first is over."""

    left: int | None = 0
    lost: int = 0
    at: str | None = None


@dataclass(eq=False)
class _Level:
    tables: dict[str, Table] = field(default_factory=dict)
    todo: list[str] = field(default_factory=list)
    at: str | None = None
    began: str = ""
    again: float = 0.0  # when to list the tables again
    turn: threading.Lock = field(default_factory=threading.Lock)  # over a look, not an answer


class Columns:
    """What the console knows of the columns of each level's tables."""

    def __init__(self) -> None:
        self._levels: dict[str, _Level] = {}
        self._lock = threading.Lock()

    def look(self, level: str, read: Read) -> Known:
        """Look a moment at what may have changed in `level`, which `read` reads, unless another
        page does so now; what is known then."""
        with self._lock:
            mine = self._levels.setdefault(level, _Level())
        if mine.turn.acquire(blocking=False):
            try:
                self._go_on(mine, read)
            finally:
                mine.turn.release()
        lost = sum(table.lost for table in [*mine.tables.values()])
        left = len(mine.todo)
        # another page's look, the first, still lists the tables or is about to say that it is over
        return Known(left if left or mine.at is not None else None, lost, mine.at)

    def _go_on(self, mine: _Level, read: Read) -> None:
        if not mine.todo:
            if time.monotonic() < mine.again:
                return
            mine.began = stamp(datetime.now(UTC))
            listed = {row["table"]: row["artifact_id"] for row in read("dataset.tables")["tables"]}
            mine.tables = {
                name: _with_id(mine.tables.get(name) or Table(name), id_)
                for name, id_ in listed.items()
            }
            mine.todo = [*listed]
        if mine.todo:
            some = mine.todo[:ASKED]
            said = read(
                "dataset.columns",
                tables=some,
                marks=[mine.tables[name].mark for name in some],
            )
            for row in said["tables"]:
                if not row.get("same"):
                    mine.tables[row["table"]] = _told(mine.tables[row["table"]], row)
            mine.todo = [*said["left"], *mine.todo[ASKED:]]
        if not mine.todo:
            mine.at, mine.again = mine.began, time.monotonic() + AGAIN_S

    def forget(self, level: str) -> None:
        """Something is about to replace what is in `level`."""
        with self._lock:
            self._levels.pop(level, None)

    def find(self, level: str, words: Sequence[str]) -> list[Found]:
        """The tables of `level` that hold every one of `words` (`folded`), in their own name or a
        column's, one of them at least in a column's; the best first."""
        mine = self._levels.get(level)
        if mine is None or not words:
            return []
        whole = "_".join(words)
        ranked = []
        for table in [*mine.tables.values()]:
            in_name = {word for word in words if word in folded(table.name)}
            if all(word in in_name or word in table.plain for word in words) and any(
                word in table.plain for word in words
            ):
                rank, columns = _best(table, words, whole)
                ranked.append((rank, table.name, Found(table, columns)))
        ranked.sort(key=lambda one: one[:2])
        return [found for _, _, found in ranked]


def _with_id(table: Table, id_: str | None) -> Table:
    if table.artifact_id == id_:
        return table
    return Table(table.name, id_, table.mark, table.columns, table.lost, table.plain)


def _told(table: Table, row: Mapping[str, Any]) -> Table:
    """The table with what `dataset.columns` says of it now. The same names and types come again
    in thousands of tables: each is kept once."""
    columns = tuple((sys.intern(name), sys.intern(type_)) for name, type_ in row["columns"])
    plain = "\n".join(folded(name) for name, _ in columns)
    lost = row["problem"] is not None
    return Table(table.name, table.artifact_id, row["mark"], columns, lost, plain)


def _best(
    table: Table, words: Sequence[str], whole: str
) -> tuple[tuple[int, int], tuple[tuple[str, str], ...]]:
    """The columns that hold any of `words`, and how good the best is: the lower the better. One
    that is called just so comes first, then one that holds more of the words, then one that starts
    so, then the table's own order."""

    def rank(column: tuple[str, str]) -> tuple[int, int]:
        name = folded(column[0])
        held = sum(word in name for word in words)
        return (-held - (name == whole), not name.startswith(words[0]))

    held = [one for one in table.columns if any(word in folded(one[0]) for word in words)]
    held.sort(key=rank)
    return rank(held[0]), tuple(held)
