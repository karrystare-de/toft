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
server is asked again only when somebody loads the names again."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from toft.core.catalog import Catalog

MIGRATIONS = (
    """
    CREATE TABLE lists (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        profile TEXT NOT NULL UNIQUE,
        points_at TEXT NOT NULL,
        loaded_at TEXT NOT NULL,
        more INTEGER NOT NULL CHECK (more IN (0, 1)),
        changes INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE tables (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        list INTEGER NOT NULL REFERENCES lists (id) ON DELETE CASCADE,
        schema TEXT,
        own INTEGER NOT NULL CHECK (own IN (0, 1)),
        name TEXT NOT NULL,
        type TEXT NOT NULL,
        columns TEXT,
        changed INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX tables_of_a_list ON tables (list)
    """,
)
_ALL = "id, schema, own, name, type, columns"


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


@dataclass(frozen=True, kw_only=True)
class NamesList:
    """One profile's list. `more`: some tables were left out. `changes` counts the tables whose
    columns came since."""

    id: int
    profile: str
    points_at: str
    loaded_at: str
    more: bool
    changes: int

    @classmethod
    def from_db(cls, **row: Any) -> NamesList:
        return cls(**{**row, "more": bool(row["more"])})


@dataclass(frozen=True, kw_only=True)
class KeptTable:
    """A table of a list. `id` is never another table's, in no later list either. `columns` is None
    until they were asked for."""

    id: int
    schema: str | None
    own: bool
    name: str
    type: str
    columns: tuple[tuple[str, str], ...] | None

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
        after the list had so many `changes`."""
        after, args = ("", ()) if since is None else (" AND changed > ?", (since,))
        return self.query(
            f"SELECT {_ALL} FROM tables WHERE list = ?{after} ORDER BY id",
            (list_id, *args),
            row=KeptTable.from_db,
        )

    def table(self, list_id: int, number: int) -> KeptTable | None:
        return self.one(
            f"SELECT {_ALL} FROM tables WHERE list = ? AND id = ?",
            (list_id, number),
            row=KeptTable.from_db,
        )

    def keep(
        self, whose: Whose, loaded_at: str, more: bool, batches: Iterable[Sequence[Named]]
    ) -> int:
        """Put a new list in the place of the profile's old one: whole, or not at all when
        `batches` ends in an error. How many tables it has."""
        with self.transaction():
            self.execute("DELETE FROM lists WHERE profile = ?", (whose.profile,))
            (made,) = self.execute(
                "INSERT INTO lists (profile, points_at, loaded_at, more) VALUES (?, ?, ?, ?) "
                "RETURNING id",
                (whose.profile, whose.points_at, loaded_at, int(more)),
            )
            for batch in batches:  # one statement for them all: a schema may have 20,000
                rows = [[t.schema, int(t.own), t.name, t.type] for t in batch]
                self.execute(
                    "INSERT INTO tables (list, schema, own, name, type) SELECT ?, value ->> 0, "
                    "value ->> 1, value ->> 2, value ->> 3 FROM json_each(?) ORDER BY key",
                    (made["id"], json.dumps(rows)),
                )
            count = self.count(made["id"])
        self.empty_log(waits=False)  # the log still has the old ones
        return count

    def keep_columns(self, list_id: int, number: int, columns: Sequence[tuple[str, str]]) -> bool:
        """Keep the columns of table `number`; whether the list still has that table."""
        with self.transaction():
            changed = self.execute(
                "UPDATE lists SET changes = changes + 1 WHERE id = ? AND EXISTS "
                "(SELECT 1 FROM tables WHERE list = lists.id AND id = ?) RETURNING changes",
                (list_id, number),
            )
            if changed:
                self.execute(
                    "UPDATE tables SET columns = ?, changed = ? WHERE id = ?",
                    (json.dumps(columns), changed[0]["changes"], number),
                )
        return bool(changed)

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
