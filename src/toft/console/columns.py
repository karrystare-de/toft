"""The columns of every level's lake tables, so that a table is found by one of them while somebody
types. A table's columns are in its log, and reading it takes some milliseconds: too long to do for
hundreds of tables at each letter, and any program may write a table, so toft's own catalog can't
know them. They are kept here, in this process and nowhere else, each with the mark that the
table's log had.

A question brings that up to date by itself: when the last look is over and `AGAIN_S` old, it lists
the tables, and asks what is new of them for a moment (`dataset.columns`). That costs some 0.3 ms
for a table that nobody wrote, so a new one is found at once among hundreds. Where it costs more
(thousands of tables, a slow disk) the looks take no more than one part in `SHARE` of the time that
somebody asks, and none waits longer than `OLDEST_S`. So an answer says how
many tables are still to be looked into (`left`; None before the first look has listed them) and
when the look began that it is of (`at`). Only the one that looks knows whether that is all: a
page asks again until `left` is 0.

At most `NAMES` columns are kept, of all levels. When there are more, the levels that nobody asks
of now are forgotten first; then a table's columns are not kept at all, and it is counted (`over`),
so that whoever looks for one is told that it was not looked for in all of them."""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from toft.core.ages import stamp
from toft.core.search import folded

AGAIN_S = 2  # how long there is no look after one, at least
SHARE = 10  # and as many times what it took: ten seconds after one that took a second
OLDEST_S = 30  # but no longer than this
ASKED = 500  # tables one call asks of
IDLE_S = 60  # a level that nobody asked of for so long gives its room to another
NAMES = 500_000  # columns kept: about 80 MB when no two are called alike

type Read = Callable[..., Mapping[str, Any]]


@dataclass(frozen=True)
class Table:
    """What is known of a table: its columns, each name with its type, as `mark` had them. `lost`:
    it could not be looked into. `over`: how many it has, when there was no room for them."""

    name: str
    artifact_id: str | None = None
    mark: str = ""
    columns: tuple[tuple[str, str], ...] = ()
    lost: bool = False
    over: int = 0
    plain: str = ""  # the columns' names as words are looked for in them, each on a line


@dataclass(frozen=True)
class Found:
    """A table that holds every word: the columns that do, the best first; none when its name alone
    does, which finds a table that no artifact names."""

    table: Table
    columns: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Known:
    """How much is known: how many tables are still to be looked into (None: nobody knows yet how
    many there are), how many could not be, when the last whole look began (None before the first is
    over), and how many tables there is no room for."""

    left: int | None = 0
    lost: int = 0
    at: str | None = None
    over: int = 0


@dataclass(eq=False)
class _Level:
    tables: dict[str, Table] = field(default_factory=dict)
    todo: list[str] = field(default_factory=list)
    at: str | None = None
    began: str = ""
    again: float = 0.0  # when to list the tables again
    spent: float = 0.0  # by the look that goes on, in seconds
    seen: float = 0.0  # when somebody last asked
    turn: threading.Lock = field(default_factory=threading.Lock)  # over a look, not an answer

    @property
    def names(self) -> int:
        return sum(len(table.columns) for table in [*self.tables.values()])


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
            mine.seen = time.monotonic()
        if mine.turn.acquire(blocking=False):
            try:
                self._go_on(mine, read)
            finally:
                mine.turn.release()
        tables = [*mine.tables.values()]
        lost, over = sum(table.lost for table in tables), sum(table.over > 0 for table in tables)
        left = len(mine.todo)
        # another page's look, the first, still lists the tables or is about to say that it is over
        return Known(left if left or mine.at is not None else None, lost, mine.at, over)

    def _go_on(self, mine: _Level, read: Read) -> None:
        turn = time.monotonic()
        if not mine.todo:
            if turn < mine.again:
                return
            mine.began, mine.spent = stamp(datetime.now(UTC)), 0.0
            listed = {row["table"]: row["artifact_id"] for row in read("dataset.tables")["tables"]}
            mine.tables = {
                name: _with_id(mine.tables.get(name) or Table(name), id_)
                for name, id_ in listed.items()
            }
            self._try_again(mine)
            mine.todo = [*listed]
        if mine.todo:
            some = mine.todo[:ASKED]
            said = read(
                "dataset.columns",
                tables=some,
                marks=[mine.tables[name].mark for name in some],
            )
            room = self._room(mine)
            for row in said["tables"]:
                if row.get("same"):
                    continue
                before = mine.tables[row["table"]]
                more = len(row["columns"]) - len(before.columns)
                if more > room:
                    room = self._room(mine, wanted=more)
                now = _told(before, row, keeps=more <= max(room, 0))  # two looks may fill it
                room -= len(now.columns) - len(before.columns)
                mine.tables[now.name] = now
            mine.todo = [*said["left"], *mine.todo[ASKED:]]
        over = time.monotonic()
        mine.spent += over - turn
        if not mine.todo:
            # the first one read every table, which says nothing of what the next one costs
            rest = AGAIN_S if mine.at is None else max(AGAIN_S, SHARE * mine.spent)
            mine.at, mine.again = mine.began, over + min(rest, OLDEST_S)

    def _room(self, mine: _Level, *, wanted: int = 0) -> int:
        """How many columns more there is room for. When that is less than `wanted`, the levels that
        nobody asks of now are forgotten, the one that was asked of longest ago first."""
        with self._lock:
            others = {name: one for name, one in self._levels.items() if one is not mine}
            room = NAMES - mine.names - sum(one.names for one in others.values())
            for name, one in sorted(others.items(), key=lambda other: other[1].seen):
                if room >= wanted or one.seen > time.monotonic() - IDLE_S:
                    break
                del self._levels[name]
                room += one.names
            return room

    def _try_again(self, mine: _Level) -> None:
        """Ask anew of the tables there was no room for, as far as there is some now."""
        if not (over := [table for table in mine.tables.values() if table.over]):
            return
        room = self._room(mine, wanted=sum(table.over for table in over))
        for table in over:
            if table.over <= room:
                room -= table.over
                mine.tables[table.name] = replace(table, mark="")

    def forget(self, level: str) -> None:
        """Something is about to replace what is in `level`."""
        with self._lock:
            self._levels.pop(level, None)

    def find(self, level: str, words: Sequence[str]) -> list[Found]:
        """The tables of `level` that hold every one of `words` (`folded`), in their own name or a
        column's; the best first. One that an artifact names is found by its name among those, so
        here only when one of the words at least is in a column's; any other (toft did not write
        it) is found by its name too, and that comes before a column."""
        mine = self._levels.get(level)
        if mine is None or not words:
            return []
        whole = "_".join(words)
        ranked = []
        for table in [*mine.tables.values()]:
            in_name = {word for word in words if word in folded(table.name)}
            in_columns = {word for word in words if word in table.plain}
            is_called = table.artifact_id is None and in_name.issuperset(words)
            if is_called or (in_columns and in_name.union(in_columns).issuperset(words)):
                rank, columns = _best(table, words, whole)
                ranked.append(((not is_called, *rank), table.name, Found(table, columns)))
        ranked.sort(key=lambda one: one[:2])
        return [found for _, _, found in ranked]


def _with_id(table: Table, id_: str | None) -> Table:
    if table.artifact_id == id_:
        return table
    return replace(table, artifact_id=id_)


def _told(table: Table, row: Mapping[str, Any], *, keeps: bool) -> Table:
    """The table with what `dataset.columns` says of it now, or with how much that is alone unless
    it `keeps` that. The same names and types come again in thousands of tables: each is kept
    once."""
    mark, lost = row["mark"], row["problem"] is not None
    if not keeps:
        return Table(table.name, table.artifact_id, mark, over=len(row["columns"]))
    columns = tuple((sys.intern(name), sys.intern(type_)) for name, type_ in row["columns"])
    plain = "\n".join(folded(name) for name, _ in columns)
    return Table(table.name, table.artifact_id, mark, columns, lost, plain=plain)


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
    return rank(held[0]) if held else (0, True), tuple(held)
