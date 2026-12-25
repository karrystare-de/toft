"""The vault catalog (`catalogs/vault.sqlite`): one row per profile, never a secret.

A name is unique among active profiles only: an archived profile keeps its row (its secret
entry, keyed by its id, is deleted), and the name can be added again as a new profile with a
new id.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from toft.core.catalog import Catalog
from toft.core.classification import Classification

MIGRATIONS = (
    """
    CREATE TABLE profiles (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        platform TEXT NOT NULL,
        environment TEXT,
        settings TEXT NOT NULL DEFAULT '{}',
        connector TEXT NOT NULL DEFAULT '{}',
        classification TEXT NOT NULL
            CHECK (classification IN ('public', 'internal', 'confidential', 'restricted')),
        has_secret INTEGER NOT NULL DEFAULT 0 CHECK (has_secret IN (0, 1)),
        artifact_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        archived_at TEXT
    );
    CREATE UNIQUE INDEX profiles_active_name ON profiles (lower(name)) WHERE archived_at IS NULL
    """,
)

_JSON = ("settings", "connector")  # stored as JSON objects


@dataclass(frozen=True, kw_only=True)
class Profile:
    """What a profile is, wherever it comes from (`vault.add`'s params, an export's entry, a
    catalog row): never its secret. `environment` is the one session environment it resolves
    in (None: every one; the CLI's `--tag`); `classification` None takes the default by
    environment when it is added."""

    name: str
    platform: str
    environment: str | None = None
    settings: Mapping[str, Any] = field(default_factory=dict)
    connector: Mapping[str, Any] = field(default_factory=dict)
    classification: Classification | None = None

    def profile(self) -> Profile:
        """Only the profile's own fields, without what a subclass adds (a row's id, an
        entry's secret)."""
        return Profile(**{f.name: getattr(self, f.name) for f in fields(Profile)})


@dataclass(frozen=True, kw_only=True)
class ProfileRow(Profile):
    id: str
    settings: dict[str, Any]
    connector: dict[str, Any]
    classification: Classification  # a row always has one
    has_secret: bool = False
    artifact_id: str | None = None
    created_at: str
    updated_at: str
    archived_at: str | None = None

    @classmethod
    def from_db(cls, **row: Any) -> ProfileRow:
        decoded = {k: json.loads(row[k]) for k in _JSON}
        level = Classification(row["classification"])  # the table's CHECK holds it to one
        return cls(
            **{**row, **decoded, "has_secret": bool(row["has_secret"]), "classification": level}
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _db_value(key: str, value: Any) -> Any:
    if key in _JSON:
        return json.dumps(dict(value), sort_keys=True)
    if key == "classification":
        return Classification(value).value
    return int(value) if key == "has_secret" else value


class VaultCatalog(Catalog):
    NAME = "vault"
    MIGRATIONS = MIGRATIONS

    # Names are compared without case, as artifacts compare theirs: `Erp` is `erp`. A profile's
    # name is ASCII (`profiles.PROFILE_NAME`), so SQLite's lower() is enough.

    def active(self, name: str) -> ProfileRow | None:
        """The active profile whose name is `name` in any case."""
        return self.one(
            "SELECT * FROM profiles WHERE lower(name) = lower(?) AND archived_at IS NULL",
            (name,),
            row=ProfileRow.from_db,
        )

    def archived(self, name: str) -> ProfileRow | None:
        """The newest archived profile named `name`, in any case."""
        return self.one(
            "SELECT * FROM profiles WHERE lower(name) = lower(?) AND archived_at IS NOT NULL"
            " ORDER BY archived_at DESC, id DESC LIMIT 1",
            (name,),
            row=ProfileRow.from_db,
        )

    def all(self, environment: str | None = None) -> list[ProfileRow]:
        """Active profiles by name; with `environment`, only those of it."""
        return self.query(
            "SELECT * FROM profiles WHERE archived_at IS NULL"
            " AND (? IS NULL OR environment = ?) ORDER BY name",
            (environment, environment),
            row=ProfileRow.from_db,
        )

    def every(self) -> list[ProfileRow]:
        """Every profile there is or was, by name; of those one name had, the active one first,
        then the one archived last."""
        return self.query(
            "SELECT * FROM profiles ORDER BY lower(name), archived_at IS NOT NULL,"
            " archived_at DESC, id DESC",
            row=ProfileRow.from_db,
        )

    def names(self) -> list[str]:
        return [r.name for r in self.all()]

    def add(self, row: ProfileRow) -> None:
        """Insert a new profile; a name an active profile has is CATALOG_DUPLICATE."""
        names = [f.name for f in fields(ProfileRow)]
        self.execute(
            f"INSERT INTO profiles ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
            [_db_value(n, getattr(row, n)) for n in names],
        )

    def update(self, profile_id: str, **changes: Any) -> None:
        """Set `changes` (column -> value) on profile `profile_id`."""
        known = {f.name for f in fields(ProfileRow)} - {"id"}
        unknown = set(changes) - known
        if unknown:  # a bug in this module, never user input
            raise ValueError(f"no profiles column {sorted(unknown)[0]!r}")
        sets = ", ".join(f"{k} = ?" for k in changes)
        self.execute(
            f"UPDATE profiles SET {sets} WHERE id = ?",
            [*(_db_value(k, v) for k, v in changes.items()), profile_id],
        )

    def delete(self, profile_id: str) -> None:
        """Forget a profile (a failed `vault.add` undoing its row)."""
        self.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
