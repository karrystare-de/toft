"""The runtimes catalog (`catalogs/runtimes.sqlite`): one row per runtime, what it was made
for and what it holds. The runtime's folder and its `runtime.toml` belong to storage; this row
is the module's own record of it, read back from storage after every runtime operation."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from typing import Any, Literal

from toft.core.catalog import Catalog

RuntimeStatus = Literal["building", "ready", "broken", "expired"]
MadeBy = Literal["auto", "manual", "pipeline"]

MIGRATIONS = (
    """
    CREATE TABLE runtimes (
        name TEXT PRIMARY KEY,
        scope TEXT NOT NULL UNIQUE,
        status TEXT NOT NULL CHECK (status IN ('building', 'ready', 'broken', 'expired')),
        made_by TEXT NOT NULL CHECK (made_by IN ('auto', 'manual', 'pipeline')),
        -- the pipeline's name: a pipeline's own runtime has one, and no other runtime
        made_for TEXT CHECK ((made_by = 'pipeline') = (made_for IS NOT NULL)),
        features TEXT NOT NULL DEFAULT '[]',
        packages TEXT NOT NULL DEFAULT '[]',
        toft_version TEXT,
        built_at TEXT,
        expires_at TEXT,
        created_at TEXT NOT NULL,
        last_used_at TEXT,
        last_error_code TEXT
    )
    """,
    # a pipeline has one runtime of its own (`made_for`: see RuntimeRow). Where two runs made one
    # each, the one that ran last stays its own, and the others are no pipeline's
    """
    UPDATE runtimes SET made_by = 'auto', made_for = NULL
    WHERE made_for IS NOT NULL AND EXISTS (
        SELECT 1 FROM runtimes other
        WHERE other.made_for = runtimes.made_for
        AND (coalesce(other.last_used_at, ''), other.name)
            > (coalesce(runtimes.last_used_at, ''), runtimes.name)
    );
    CREATE UNIQUE INDEX runtimes_made_for ON runtimes (made_for);
    """,
)

_LISTS = ("features", "packages")  # stored as JSON lists


@dataclass(frozen=True, kw_only=True)
class RuntimeRow:
    name: str
    scope: str
    status: RuntimeStatus
    made_by: MadeBy
    # for a pipeline's own runtime its pipeline: `pipeline:ID`, or `draft:NAME` for one that was
    # never saved, only dry run. No two runtimes have the same
    made_for: str | None = None
    features: tuple[str, ...] = ()
    packages: tuple[str, ...] = ()
    toft_version: str | None  # main's, when it last changed the runtime (None: a bare tree)
    built_at: str | None = None
    expires_at: str | None = None
    created_at: str
    last_used_at: str | None = None
    last_error_code: str | None = None

    @classmethod
    def from_db(cls, **row: Any) -> RuntimeRow:
        lists = {k: tuple(json.loads(row[k] or "[]")) for k in _LISTS}
        return cls(**{**row, **lists})

    def to_dict(self) -> dict[str, Any]:
        """Plain values for a report (lists, not tuples)."""
        return {k: list(v) if k in _LISTS else v for k, v in asdict(self).items()}


def _db_value(key: str, value: Any) -> Any:
    return json.dumps(list(value)) if key in _LISTS else value


class RuntimeCatalog(Catalog):
    NAME = "runtimes"
    MIGRATIONS = MIGRATIONS

    def get(self, name: str) -> RuntimeRow | None:
        return self.one("SELECT * FROM runtimes WHERE name = ?", (name,), row=RuntimeRow.from_db)

    def all(self) -> list[RuntimeRow]:
        return self.query("SELECT * FROM runtimes ORDER BY name", row=RuntimeRow.from_db)

    def names(self) -> list[str]:
        return [str(r["name"]) for r in self.query("SELECT name FROM runtimes ORDER BY name")]

    def add(self, row: RuntimeRow) -> None:
        """Add runtime `row`; CATALOG_DUPLICATE when one of that name is there, or one of that
        pipeline."""
        names = [f.name for f in fields(RuntimeRow)]
        self.execute(
            f"INSERT INTO runtimes ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
            [_db_value(n, getattr(row, n)) for n in names],
        )

    def mark_expired(self, name: str, expires_at: str) -> None:
        """Mark ready runtime `name` expired, if its expiry is still `expires_at` (the one the
        caller saw): one being changed, or rebuilt meanwhile, keeps its status."""
        self.execute(
            "UPDATE runtimes SET status = 'expired'"
            " WHERE name = ? AND status = 'ready' AND expires_at = ?",
            (name, expires_at),
        )

    def delete(self, name: str) -> None:
        """Delete runtime `name`'s row (a remove's last step)."""
        self.execute("DELETE FROM runtimes WHERE name = ?", (name,))

    def update(self, name: str, **changes: Any) -> None:
        """Set `changes` (column -> value) on runtime `name`."""
        known = {f.name for f in fields(RuntimeRow)} - {"name"}
        unknown = set(changes) - known
        if unknown:  # a bug in this module, never user input
            raise ValueError(f"no runtimes column {sorted(unknown)[0]!r}")
        sets = ", ".join(f"{k} = ?" for k in changes)
        self.execute(
            f"UPDATE runtimes SET {sets} WHERE name = ?",
            [*(_db_value(k, v) for k, v in changes.items()), name],
        )
