"""The storage catalog (`catalogs/storage.sqlite`): every scope, and what is in the trash.
Every statement on its tables is a method here."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal, Self

from toft.core.catalog import Catalog, CatalogPaths
from toft.core.classification import Classification

Kind = Literal["folder", "project", "lake", "runtime", "store", "temp"]
Status = Literal["open", "done", "archived"]
# a scope's kind -> the type of the artifact it is (registration.py); toft's own kinds
# (runtime, store, temp) are none
ARTIFACT_TYPES: dict[str, str] = {"folder": "scope", "project": "project", "lake": "lake"}
SCOPE_COLUMNS = (
    "id, name, kind, status, alias, classification, purpose, owner, created_at, updated_at"
)


def now() -> str:
    """The time a row records, to the second, in UTC."""
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True)
class ScopeRow:
    """A scope, as its row holds it. `owner` is the module that owns it (`dataset` for a
    lake), or None for the user's own."""

    id: str
    name: str
    kind: Kind
    status: Status
    alias: str | None
    classification: Classification | None
    purpose: str | None
    owner: str | None
    created_at: str
    updated_at: str

    @property
    def is_lake(self) -> bool:
        return self.kind == "lake"

    @property
    def artifact_type(self) -> str | None:
        """The type of the artifact the scope is, or None for toft's own kinds."""
        return ARTIFACT_TYPES.get(self.kind)

    def report(self) -> dict[str, Any]:
        return asdict(self)


class TrashKind(StrEnum):
    """What went to the trash: a whole scope, or a folder, a file or a link in one."""

    SCOPE = "scope"
    FOLDER = "folder"
    FILE = "file"
    LINK = "link"


@dataclass(frozen=True)
class TrashRow:
    """Something in the trash: a whole scope (`relative_path` None, its row kept in
    `snapshot`) or a path in one."""

    id: str
    scope: str
    relative_path: str | None
    kind: TrashKind
    lake_table: int
    deleted_at: str
    bytes: int
    snapshot: str | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", TrashKind(self.kind))  # as its row holds it: text


class StorageCatalog(Catalog):
    """Every statement on the scopes and trash tables."""

    NAME = "storage"
    MIGRATIONS = (
        """CREATE TABLE scopes (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL
                CHECK (kind IN ('folder', 'project', 'lake', 'runtime', 'store', 'temp')),
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'archived')),
            alias TEXT UNIQUE,
            classification TEXT
                CHECK (classification IN ('public', 'internal', 'confidential', 'restricted')),
            purpose TEXT,
            owner TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        """CREATE TABLE trash (
            id TEXT PRIMARY KEY,
            scope TEXT NOT NULL,
            relative_path TEXT,
            kind TEXT NOT NULL,
            lake_table INTEGER NOT NULL DEFAULT 0,
            deleted_at TEXT NOT NULL,
            bytes INTEGER NOT NULL DEFAULT 0,
            snapshot TEXT
        )""",
    )

    @classmethod
    def existing(cls, tenant: CatalogPaths) -> Self | None:
        """The tenant's storage catalog, or None when it has none yet: reading makes nothing,
        so a read of personal from a tenant session leaves personal as it was."""
        catalog = cls.for_tenant(tenant)
        return catalog if catalog.path.exists() else None

    def scope(self, name: str) -> ScopeRow | None:
        return self.one(f"SELECT {SCOPE_COLUMNS} FROM scopes WHERE name = ?", (name,), row=ScopeRow)

    def scope_with_id(self, scope_id: str) -> ScopeRow | None:
        return self.one(
            f"SELECT {SCOPE_COLUMNS} FROM scopes WHERE id = ?", (scope_id,), row=ScopeRow
        )

    def scopes(
        self, kind: str | None = None, status: str | None = None, under: str | None = None
    ) -> list[ScopeRow]:
        """The scopes of `kind` and `status`, under the group `under` (its own name too), by
        name."""
        where, args = ["1 = 1"], []
        for column, value in (("kind", kind), ("status", status)):
            if value is not None:
                where.append(f"{column} = ?")
                args.append(value)
        if under:
            where.append("(name = ? OR substr(name, 1, ?) = ?)")
            args += [under, len(under) + 1, under + "/"]
        sql = f"SELECT {SCOPE_COLUMNS} FROM scopes WHERE {' AND '.join(where)} ORDER BY name"
        return self.query(sql, args, row=ScopeRow)

    def names(self) -> list[str]:
        """Every scope's name, by name: what a hint suggests from."""
        return [r["name"] for r in self.query("SELECT name FROM scopes ORDER BY name")]

    def nested(self, name: str, other_than: str | None = None) -> str | None:
        """A scope that `name` would sit inside (a proper prefix of it) or above (one under
        `name/`), `other_than` left out, or None: no scope sits inside another."""
        parts = name.split("/")
        prefixes = ["/".join(parts[:depth]) for depth in range(1, len(parts))]
        marks = ", ".join("?" * len(prefixes)) or "NULL"
        found = self.one(
            f"SELECT name FROM scopes WHERE (name IN ({marks}) OR substr(name, 1, ?) = ?) "
            "AND name IS NOT ? ORDER BY length(name) LIMIT 1",
            (*prefixes, len(name) + 1, name + "/", other_than),
        )
        return None if found is None else found["name"]

    def alias_user(self, alias: str) -> str | None:
        """The scope that uses lake alias `alias`, or None."""
        found = self.one("SELECT name FROM scopes WHERE alias = ?", (alias,))
        return None if found is None else found["name"]

    def add(self, row: ScopeRow) -> None:
        columns = SCOPE_COLUMNS
        marks = ", ".join("?" * len(columns.split(", ")))
        self.execute(
            f"INSERT INTO scopes ({columns}) VALUES ({marks})", tuple(asdict(row).values())
        )

    def changed(self, name: str, changes: Mapping[str, Any]) -> None:
        """Set `changes` (column: value) on scope `name`, and its updated_at."""
        sets = ", ".join(f"{column} = ?" for column in changes)
        self.execute(
            f"UPDATE scopes SET {sets}, updated_at = ? WHERE name = ?",
            (*changes.values(), now(), name),
        )

    def removed(self, name: str) -> None:
        self.execute("DELETE FROM scopes WHERE name = ?", (name,))

    def trashed(self, row: TrashRow) -> None:
        columns = ", ".join(TrashRow.__dataclass_fields__)
        marks = ", ".join("?" * len(TrashRow.__dataclass_fields__))
        self.execute(f"INSERT INTO trash ({columns}) VALUES ({marks})", tuple(asdict(row).values()))

    def trash_item(self, trash_id: str) -> TrashRow | None:
        columns = ", ".join(TrashRow.__dataclass_fields__)
        return self.one(f"SELECT {columns} FROM trash WHERE id = ?", (trash_id,), row=TrashRow)


@contextmanager
def read_catalog(tenant: CatalogPaths) -> Iterator[StorageCatalog | None]:
    """The tenant's storage catalog, open to read, or None when it has none yet: a read makes
    nothing (`StorageCatalog.existing`)."""
    catalog = StorageCatalog.existing(tenant)
    if catalog is None:
        yield None
        return
    with catalog:
        yield catalog
