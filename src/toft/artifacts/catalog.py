"""The artifacts catalog (`catalogs/artifacts.sqlite`): one row per artifact, the typed links
between artifacts (and from an artifact to a run or a personal artifact), and the saved views,
pins and recent artifacts of the level it belongs to. Every statement on its tables is a
method here."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, get_args

from toft.core.catalog import Catalog, CatalogPaths

ArtifactStatus = Literal["active", "archived", "superseded"]
Stage = Literal[
    "captured", "researching", "designed", "building", "validated", "reusable", "in_use",
    "archived",
]  # fmt: skip
# the one fixed list of link types (the design, "Artifacts"): a new one needs a design change
LinkType = Literal[
    "explains", "supports", "references", "derived_from", "produced_by", "depends_on",
    "part_of", "supersedes", "related_to", "implements", "used_by", "alternative_to",
    "solves", "validates", "mentions",
]  # fmt: skip
ViewKind = Literal["view", "pin", "recent"]

STATUSES: tuple[str, ...] = get_args(ArtifactStatus)
STAGES: tuple[str, ...] = get_args(Stage)
LINK_TYPES: tuple[str, ...] = get_args(LinkType)
OWNER = "owner"  # a link's `written_by` when the owner wrote it, not a module

# Names are unique per type among *active* artifacts only: a trashed (archived) scope keeps
# its name while a new scope of that name is made.
MIGRATIONS = (
    f"""
    CREATE TABLE artifacts (
        id TEXT PRIMARY KEY,
        type TEXT NOT NULL,
        module TEXT NOT NULL,
        name TEXT NOT NULL,
        made_in TEXT NOT NULL DEFAULT 'main',
        description TEXT,
        tags TEXT NOT NULL DEFAULT '[]',
        classification TEXT
            CHECK (classification IN ('public', 'internal', 'confidential', 'restricted')),
        status TEXT NOT NULL DEFAULT 'active' CHECK (status IN {STATUSES}),
        superseded_by TEXT,
        stage TEXT CHECK (stage IN {STAGES}),
        unsorted INTEGER NOT NULL DEFAULT 0 CHECK (unsorted IN (0, 1)),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE UNIQUE INDEX artifacts_active_name ON artifacts (type, name) WHERE status = 'active';
    CREATE TABLE links (
        id TEXT PRIMARY KEY,
        source_id TEXT NOT NULL,
        type TEXT NOT NULL CHECK (type IN {LINK_TYPES}),
        target TEXT NOT NULL,
        created_at TEXT NOT NULL,
        written_by TEXT NOT NULL,
        UNIQUE (source_id, type, target)
    );
    CREATE INDEX links_target ON links (target);
    CREATE TABLE views (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL CHECK (kind IN ('view', 'pin', 'recent')),
        name TEXT,
        artifact TEXT,
        filter TEXT NOT NULL DEFAULT '{{}}',
        columns TEXT NOT NULL DEFAULT '[]',
        sort TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        CHECK ((kind = 'view') = (name IS NOT NULL)),
        CHECK ((kind = 'view') = (artifact IS NULL))
    );
    CREATE UNIQUE INDEX views_name ON views (name) WHERE kind = 'view';
    CREATE UNIQUE INDEX views_artifact ON views (kind, artifact) WHERE kind != 'view'
    """,
)


def now() -> str:
    """The time a row records, in UTC, to the millisecond: `find` sorts on it."""
    return datetime.now(UTC).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class ArtifactRow:
    """An artifact, as its row holds it: `tags` read from their JSON, `unsorted` as yes/no."""

    id: str
    type: str
    module: str
    name: str
    made_in: str
    description: str | None
    tags: tuple[str, ...]
    classification: str | None
    status: ArtifactStatus
    superseded_by: str | None
    stage: Stage | None
    unsorted: bool
    created_at: str
    updated_at: str

    def __post_init__(self) -> None:
        if isinstance(self.tags, str):
            object.__setattr__(self, "tags", tuple(json.loads(self.tags)))
        object.__setattr__(self, "unsorted", bool(self.unsorted))

    def report(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "module": self.module,
            "name": self.name,
            "made_in": self.made_in,
            "description": self.description,
            "tags": list(self.tags),
            "classification": self.classification,
            "status": self.status,
            "superseded_by": self.superseded_by,
            "stage": self.stage,
            "unsorted": self.unsorted,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


ARTIFACT_COLUMNS = tuple(ArtifactRow.__dataclass_fields__)


@dataclass(frozen=True)
class LinkRow:
    """A link: `source_id` relates to `target` as `type` says. A target is an artifact id,
    `run:<run_id>`, or `personal:<id>` (written from a tenant)."""

    id: str
    source_id: str
    type: str
    target: str
    created_at: str
    written_by: str


@dataclass(frozen=True)
class ViewRow:
    """A saved view (`name`, `filter`, `columns`, `sort`), or a pin or a recent artifact
    (`artifact`)."""

    id: str
    kind: ViewKind
    name: str | None
    artifact: str | None
    filter: str
    columns: str
    sort: str | None
    created_at: str
    updated_at: str


class ArtifactCatalog(Catalog):
    NAME = "artifacts"
    MIGRATIONS = MIGRATIONS

    @classmethod
    def existing(cls, tenant: CatalogPaths) -> ArtifactCatalog | None:
        """The tenant's artifacts catalog, or None when it has none yet: a read makes
        nothing, so a read of personal from a tenant session leaves personal as it was."""
        catalog = cls.for_tenant(tenant)
        return catalog if catalog.path.exists() else None

    # -- artifacts ----------------------------------------------------------------------------

    def artifact(self, artifact_id: str) -> ArtifactRow | None:
        return self.one(
            f"SELECT {', '.join(ARTIFACT_COLUMNS)} FROM artifacts WHERE id = ?",
            (artifact_id,),
            row=ArtifactRow,
        )

    def artifacts(self, where: str = "1 = 1", args: tuple[Any, ...] = ()) -> list[ArtifactRow]:
        """The artifacts `where` picks, the newest change first."""
        return self.query(
            f"SELECT {', '.join(ARTIFACT_COLUMNS)} FROM artifacts WHERE {where} "
            "ORDER BY updated_at DESC, id DESC",
            args,
            row=ArtifactRow,
        )

    def active_named(self, type_: str, name: str) -> ArtifactRow | None:
        found = self.artifacts("type = ? AND name = ? AND status = 'active'", (type_, name))
        return found[0] if found else None

    def add(self, row: ArtifactRow) -> None:
        values = {**row.report(), "tags": json.dumps(list(row.tags)), "unsorted": int(row.unsorted)}
        marks = ", ".join("?" * len(values))
        self.execute(
            f"INSERT INTO artifacts ({', '.join(values)}) VALUES ({marks})", tuple(values.values())
        )

    def change(self, artifact_id: str, **changes: Any) -> None:
        """Set `changes` (column: value) on the artifact, and its updated_at."""
        if "tags" in changes:
            changes["tags"] = json.dumps(list(changes["tags"]))
        if "unsorted" in changes:
            changes["unsorted"] = int(changes["unsorted"])
        sets = ", ".join(f"{column} = ?" for column in changes)
        self.execute(
            f"UPDATE artifacts SET {sets}, updated_at = ? WHERE id = ?",
            (*changes.values(), now(), artifact_id),
        )

    def delete(self, artifact_id: str) -> None:
        self.execute("DELETE FROM artifacts WHERE id = ?", (artifact_id,))

    def names(self) -> list[str]:
        """Every artifact's name: what a hint suggests from."""
        return [r["name"] for r in self.query("SELECT DISTINCT name FROM artifacts")]

    def count(self) -> int:
        return int(self.query("SELECT count(*) AS n FROM artifacts")[0]["n"])

    # -- links --------------------------------------------------------------------------------

    def link(self, link_id: str) -> LinkRow | None:
        return self.one("SELECT * FROM links WHERE id = ?", (link_id,), row=LinkRow)

    def links(self, where: str, args: tuple[Any, ...] = ()) -> list[LinkRow]:
        return self.query(f"SELECT * FROM links WHERE {where} ORDER BY id", args, row=LinkRow)

    def add_link(self, row: LinkRow) -> None:
        self.execute(
            "INSERT INTO links (id, source_id, type, target, created_at, written_by) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (row.id, row.source_id, row.type, row.target, row.created_at, row.written_by),
        )

    def drop_link(self, link_id: str) -> None:
        self.execute("DELETE FROM links WHERE id = ?", (link_id,))

    # -- views, pins and recent artifacts -----------------------------------------------------

    def views(self, kind: ViewKind) -> list[ViewRow]:
        order = "name" if kind == "view" else "id DESC"  # ids sort in the order made
        return self.query(
            f"SELECT * FROM views WHERE kind = ? ORDER BY {order}", (kind,), row=ViewRow
        )

    def view(self, kind: ViewKind, key: str) -> ViewRow | None:
        column = "name" if kind == "view" else "artifact"
        return self.one(
            f"SELECT * FROM views WHERE kind = ? AND {column} = ?", (kind, key), row=ViewRow
        )

    def add_view(self, row: ViewRow) -> None:
        columns = ", ".join(ViewRow.__dataclass_fields__)
        marks = ", ".join("?" * len(ViewRow.__dataclass_fields__))
        values = tuple(getattr(row, f) for f in ViewRow.__dataclass_fields__)
        self.execute(f"INSERT INTO views ({columns}) VALUES ({marks})", values)

    def change_view(self, view_id: str, **changes: Any) -> None:
        sets = ", ".join(f"{column} = ?" for column in changes)
        self.execute(
            f"UPDATE views SET {sets}, updated_at = ? WHERE id = ?",
            (*changes.values(), now(), view_id),
        )

    def drop_view(self, view_id: str) -> None:
        self.execute("DELETE FROM views WHERE id = ?", (view_id,))

    def trim(self, kind: ViewKind, keep: int) -> None:
        """Keep only the newest `keep` rows of `kind`."""
        self.execute(
            "DELETE FROM views WHERE kind = ? AND id NOT IN (SELECT id FROM views WHERE kind = ? "
            "ORDER BY id DESC LIMIT ?)",
            (kind, kind, keep),
        )
