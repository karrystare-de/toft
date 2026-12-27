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
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, NamedTuple

from toft.core.ages import stamp
from toft.core.search import folded

AGAIN_S = 2  # how long there is no look after one, at least
SHARE = 10  # and as many times what it took: ten seconds after one that took a second
OLDEST_S = 30  # but no longer than this
ASKED = 500  # tables one call asks of
IDLE_S = 60  # a level that nobody asked of for so long gives its room to another
ALIAS_CHARS = 2  # an alias may be so short that its letters are in the names of many tables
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
class Sought:
    """A word that is looked for (`folded`), in the names of tables and of columns. `of`: what stood
    before its last dot, as in `orders.customer_id`: the table's name, or an alias of it."""

    name: str
    of: str = ""

    @property
    def whole(self) -> str:
        return f"{self.of}.{self.name}" if self.of else self.name


@dataclass(frozen=True)
class Found:
    """A table that holds every word: the columns that do, the best first; none when its name alone
    does, which finds a table that no artifact names. `in_name` and `in_columns` are what it was
    found by, there and there: an alias is in neither, as its letters say nothing."""

    level: str
    table: Table
    columns: tuple[tuple[str, str], ...]
    in_name: tuple[str, ...]
    in_columns: tuple[str, ...]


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

    def tables(self, level: str) -> list[Table]:
        """What is known of each table of `level`, in the order of their names."""
        mine = self._levels.get(level)
        return sorted(mine.tables.values() if mine else (), key=lambda table: table.name)

    def forget(self, level: str) -> None:
        """Something is about to replace what is in `level`."""
        with self._lock:
            self._levels.pop(level, None)

    def find(
        self, levels: Iterable[str], words: Sequence[Sought], *, is_condition: bool = False
    ) -> list[Found]:
        """The tables that hold every one of `words`, in their own name or a column's, level by
        level and in each the best first. One that an artifact names is found by its name among
        those, so here only when one of the words at least is in a column's; any other (toft did not
        write it) is found by its name too, and that comes before a column.

        What stands before a dot is the table's name when some table is called so that has the
        column: the others are left out then. Else it is taken for an alias.

        The names of a condition may be of more tables than one, and what looks like a name may be a
        word of a value: so it finds the tables that hold the most of them, for those of each alias
        apart."""
        if not words:
            return []
        tables = [
            (at, level, table)
            for at, level in enumerate(levels)
            if (its := self._levels.get(level)) is not None
            for table in [*its.tables.values()]
        ]
        if not is_condition:
            hits = _best_of([_hit(*one, words) for one in tables], len(words))
        else:
            meant: dict[int, list[Sought]] = {}
            for of in dict.fromkeys(word.of for word in words):
                its_words = [word for word in words if word.of == of]
                for hit in _best_of([_hit(*one, its_words) for one in tables]):
                    meant.setdefault(id(hit.found.table), []).extend(its_words)
            hits = [_hit(*one, meant[id(one[2])]) for one in tables if id(one[2]) in meant]
        return [hit.found for hit in sorted(hits, key=lambda hit: hit.rank)]


class _Hit(NamedTuple):
    found: Found
    holds: int  # so many of the words
    is_meant: bool  # what stood before a dot is its name
    rank: tuple[int, bool, int, int, bool, str]  # the lower the better


def _best_of(hits: Iterable[_Hit], least: int = 1) -> list[_Hit]:
    """Those of `hits` that hold the most words, `least` or more; only those that are meant by what
    stood before a dot, if any is."""
    best = [hit for hit in hits if hit.holds >= least]
    best = [hit for hit in best if hit.is_meant] or best
    most = max((hit.holds for hit in best), default=0)
    return [hit for hit in best if hit.holds == most]


def _hit(at: int, level: str, table: Table, words: Sequence[Sought]) -> _Hit:
    """How well `table`, of the level that comes as number `at`, holds `words`."""
    name = folded(table.name)
    own = name.rpartition(".")[2]
    in_name: dict[str, None] = {}
    in_columns: dict[str, bool] = {}  # whether the column starts with it
    holds, is_meant = 0, False
    for word in words:
        is_its = word.of == own or (len(word.of) > ALIAS_CHARS and word.of in name)
        is_meant = is_meant or is_its
        if word.whole in name:
            in_name[word.whole] = None
        elif is_its:
            in_name[word.of] = None
        # of an alias the column was copied whole, or is still typed: it starts with the word
        is_alias = bool(word.of) and not is_its
        if ("." not in word.of or is_its) and _in_columns(table, word.name, is_alias):
            in_columns[word.name] = is_alias
            holds += 1
        elif word.whole in name:
            holds += 1
    is_called = table.artifact_id is None and all(word.whole in name for word in words)
    best, columns = _best(table, in_columns)
    found = Found(level, table, columns, tuple(in_name), tuple(in_columns))
    rank = (at, not is_called, -holds, *best, table.name)
    return _Hit(found, holds if in_columns or is_called else 0, is_meant, rank)


def _in_columns(table: Table, word: str, starts: bool) -> bool:
    return f"\n{word}" in f"\n{table.plain}" if starts else word in table.plain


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
    table: Table, words: Mapping[str, bool]
) -> tuple[tuple[int, bool], tuple[tuple[str, str], ...]]:
    """The columns that hold any of `words` (or start with it, where that is asked), and how good
    the best is: the lower the better. One that is called just so comes first, then one that holds
    more of the words, then one that starts so, then the table's own order."""
    if not words:
        return (0, True), ()
    whole, first = "_".join(words), next(iter(words))
    ranked = []
    for column in table.columns:
        name = folded(column[0])
        if n := sum(name.startswith(w) if starts else w in name for w, starts in words.items()):
            ranked.append(((-n - (name == whole), not name.startswith(first)), column))
    ranked.sort(key=lambda one: one[0])
    return ranked[0][0], tuple(column for _, column in ranked)
