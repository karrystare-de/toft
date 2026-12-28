"""`NamesCatalog`: the names of a tenant's profiles' tables and columns, `catalogs/db.sqlite`, for
what an editor offers as you type.

Each profile whose names were loaded has one list: when it was read, and where the profile pointed
then. The list holds its tables and views, each with its schema, its name and its kind; and, for a
table that was asked about, its columns' names and types. Nothing else is kept: no row, no comment,
no default, and no setting of the profile. A profile is named by its id, so one that is renamed
keeps its names, and another one that takes its name gets none of them.

A name may be a secret itself (a customer's, a project's), so what is forgotten or replaced is
overwritten in the file (`SECURE_DELETE`), and no error of this file quotes one.

A list is a copy of what a server said on one day. It is read, and never asked for by itself: the
server is asked again only when somebody loads the names again.

Jobs may end in another order than they began, long after what they read of was edited, forgotten
or read again. So each is looked at once more in the transaction that would keep it, and what came
too late is not kept (`Late`)."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from toft.core.catalog import Catalog

MIGRATIONS = (
    """
    CREATE TABLE lists (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        profile TEXT NOT NULL UNIQUE,
        points_at TEXT NOT NULL,
        loaded_at TEXT NOT NULL,
        more INTEGER NOT NULL CHECK (more IN (0, 1)),
        left_out INTEGER NOT NULL,
        filled INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE tables (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        list INTEGER NOT NULL REFERENCES lists (id) ON DELETE CASCADE,
        schema TEXT,
        own INTEGER NOT NULL CHECK (own IN (0, 1)),
        name TEXT NOT NULL,
        type TEXT NOT NULL,
        columns TEXT,
        left_out INTEGER NOT NULL DEFAULT 0,
        changed INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX tables_of_a_list ON tables (list)
    """,
)
_ALL = "id, schema, own, name, type, columns, left_out, changed"

LARGEST = 2**63 - 1  # the largest number an SQLite column holds

Late = Literal["newer", "forgotten", "elsewhere", "gone"]
"""Why nothing was kept of what a job read: `newer` names or columns came meanwhile, the names were
`forgotten`, or the profile points `elsewhere` or is `gone` (archived) since."""


@dataclass(frozen=True)
class Named:
    """A table or view of a profile as it is kept. `own`: it is in the schema that a name without
    one is looked up in. `schema` is None when that schema is called what the login is."""

    schema: str | None
    own: bool
    name: str
    type: str


@dataclass(frozen=True)
class Whose:
    """The profile whose names they are: its id, and where it points (`toft_db.names.points_at`)."""

    profile: str
    points_at: str


@dataclass(frozen=True)
class Load:
    """What a job read of a profile's tables. `seen`: the list that was kept as it was planned, at
    `loaded_at`; None when there was none. `left_out`: how many names nobody could type."""

    whose: Whose
    loaded_at: str
    seen: int | None
    more: bool
    left_out: int
    batches: Iterable[Sequence[Named]]


@dataclass(frozen=True)
class Columns:
    """What a job read of the columns of one table of a list: each name with its type. `seen`: the
    table's `changed` as it was planned."""

    list: int
    table: int
    seen: int
    columns: Sequence[tuple[str, str]]
    left_out: int


@dataclass(frozen=True, kw_only=True)
class NamesList:
    """One profile's list. `more`: there are more tables than are kept. `left_out`: how many are not
    in it as nobody could type their names. `filled` counts the reads of columns since."""

    id: int
    profile: str
    points_at: str
    loaded_at: str
    more: bool
    left_out: int
    filled: int

    @classmethod
    def from_db(cls, **row: Any) -> NamesList:
        return cls(**{**row, "more": bool(row["more"])})


@dataclass(frozen=True, kw_only=True)
class KeptTable:
    """A table of a list. `id` is never another table's, in no later list either. `columns` is None
    until they were asked for, and `left_out` counts those nobody could type. `changed` is what the
    list had `filled` as they came."""

    id: int
    schema: str | None
    own: bool
    name: str
    type: str
    columns: tuple[tuple[str, str], ...] | None
    left_out: int
    changed: int

    @classmethod
    def from_db(cls, **row: Any) -> KeptTable:
        text = row["columns"]
        columns = None if text is None else tuple((n, t) for n, t in json.loads(text))
        return cls(**{**row, "own": bool(row["own"]), "columns": columns})


class NamesCatalog(Catalog):
    NAME = "db"
    MIGRATIONS = MIGRATIONS
    SECURE_DELETE = True

    def of(self, profile: str) -> NamesList | None:
        """The list of the profile with the id `profile`."""
        return self.one("SELECT * FROM lists WHERE profile = ?", (profile,), row=NamesList.from_db)

    def count(self, list_id: int) -> int:
        found = self.one("SELECT count(*) AS n FROM tables WHERE list = ?", (list_id,))
        return 0 if found is None else int(found["n"])

    def tables(self, list_id: int, since: int | None = None) -> list[KeptTable]:
        """The tables of a list, as they were read; with `since`, those alone whose columns came
        after the list had so many `filled`."""
        after, args = ("", ()) if since is None else (" AND changed > ?", (since,))
        return self.query(
            f"SELECT {_ALL} FROM tables WHERE list = ?{after} ORDER BY id",
            (list_id, *args),
            row=KeptTable.from_db,
        )

    def starting(self, list_id: int, typed: str, most: int) -> list[tuple[str, ...]]:
        """The names of at most `most` tables, its own first: NAME of one of its own, SCHEMA and
        NAME of another. Written with a dot between them they start with `typed`, in any case."""
        schema = "CASE own WHEN 1 THEN NULL ELSE schema END"
        rows = self.query(
            f"SELECT {schema} AS schema, name FROM tables WHERE list = ?1 AND "
            f"lower(substr(coalesce({schema} || '.', '') || name, 1, length(?2))) = lower(?2) "
            "ORDER BY own DESC, schema, name LIMIT ?3",
            (list_id, typed, most),
        )
        return [tuple(part for part in (r["schema"], r["name"]) if part) for r in rows]

    def table(self, list_id: int, number: int) -> KeptTable | None:
        """The table `number` of the list; None for any other number, however large."""
        if not 0 < number <= LARGEST:
            return None
        return self.one(
            f"SELECT {_ALL} FROM tables WHERE list = ? AND id = ?",
            (list_id, number),
            row=KeptTable.from_db,
        )

    def keep(self, load: Load, now: Whose | None) -> Late | None:
        """Put what a job read in the place of the profile's old list: whole, or not at all when its
        batches end in an error. Why it came too late for that, else None. `now`: whose names they
        would be, None when the profile is gone. An edit after that was read does no harm: this list
        is then of another place, and any load that knows of the edit is a newer one."""
        whose = load.whose
        with self.transaction():
            if late := self._late(load, now):
                return late
            self.execute("DELETE FROM lists WHERE profile = ?", (whose.profile,))
            (made,) = self.execute(
                "INSERT INTO lists (profile, points_at, loaded_at, more, left_out) "
                "VALUES (?, ?, ?, ?, ?) RETURNING id",
                (whose.profile, whose.points_at, load.loaded_at, int(load.more), load.left_out),
            )
            for batch in load.batches:  # one statement for them all: a schema may have 20,000
                rows = [[t.schema, int(t.own), t.name, t.type] for t in batch]
                self.execute(
                    "INSERT INTO tables (list, schema, own, name, type) SELECT ?, value ->> 0, "
                    "value ->> 1, value ->> 2, value ->> 3 FROM json_each(?) ORDER BY key",
                    (made["id"], json.dumps(rows)),
                )
        self.empty_log(waits=False)  # the log still has the old ones
        return None

    def _late(self, load: Load, now: Whose | None) -> Late | None:
        if (moved := _moved(load.whose, now)) is not None:
            return moved
        held = self.of(load.whose.profile)
        if held is None:
            return None if load.seen is None else "forgotten"
        # by the clock only when both were on their way at once: it may be set back in between
        return "newer" if held.id != load.seen and load.loaded_at < held.loaded_at else None

    def keep_columns(self, read: Columns, now: Whose | None) -> Late | None:
        """Keep the columns a job read of a table; why it came too late for that, else None."""
        with self.transaction():
            held = self.one("SELECT * FROM lists WHERE id = ?", (read.list,), row=NamesList.from_db)
            table = None if held is None else self.table(held.id, read.table)
            if held is None or table is None or table.changed != read.seen:
                return "newer"
            if (moved := _moved(Whose(held.profile, held.points_at), now)) is not None:
                return moved
            self.execute(
                "UPDATE tables SET columns = ?, left_out = ?, changed = ? WHERE id = ?",
                (json.dumps(read.columns), read.left_out, held.filled + 1, table.id),
            )
            self.execute("UPDATE lists SET filled = filled + 1 WHERE id = ?", (held.id,))
        return None

    def forget(self, profile: str) -> int:
        """Drop the list of a profile, and what the file still has of it; how many tables it had."""
        with self.transaction():
            held = self.of(profile)
            count = 0 if held is None else self.count(held.id)
            self.execute("DELETE FROM lists WHERE profile = ?", (profile,))
        self.empty_log(waits=False)
        return count

    def profiles(self) -> list[str]:
        """The ids of the profiles that have a list."""
        return [row["profile"] for row in self.query("SELECT profile FROM lists ORDER BY id")]


def _moved(whose: Whose, now: Whose | None) -> Late | None:
    if now is None or now.profile != whose.profile:
        return "gone"
    return None if now == whose else "elsewhere"
