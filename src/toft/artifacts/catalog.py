"""The artifacts catalog (`catalogs/artifacts.sqlite`): one row per artifact, the typed links
between artifacts (and from an artifact to a run or a personal artifact), the saved views,
pins and recent artifacts of the level it belongs to, and the search index over the
artifacts' names, descriptions and tags. Every statement on its tables is a method here.

A name is kept in NFC, and compared by `name_key` (its NFC form, casefolded): `Report` and
`report` are one name, unique per type among active artifacts."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, fields
from datetime import UTC, datetime
from typing import Any, Literal, get_args

from toft.core.ages import stamp
from toft.core.catalog import Catalog, CatalogPaths
from toft.core.errors import ErrorCategory, HandlerError

ArtifactStatus = Literal["active", "archived", "superseded"]
Stage = Literal[
    "captured", "researching", "designed", "building", "validated", "reusable", "in_use",
    "archived",
]  # fmt: skip
# why an artifact is archived: a person or module chose to, or its module's thing went
# (a scope trashed); doctor makes only the second active again, when the thing is back
ArchivedBecause = Literal["chosen", "gone"]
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
MAIN = "main"  # `made_in` for what was made in main, not in a project

# The search index (migration 2) is an FTS5 table of each artifact's name, description, tags
# (as text: `a, b/c`, JSON's escapes read) and name_key, under the artifact's rowid, kept in
# step by triggers: every write to a row writes the index in the same statement, so no crash
# can fall between the two. It keeps its own copy of the text (an external-content table
# would read the tags through json_each, which FTS5 may not run), so a snippet needs nothing
# else. name_key is indexed too, so a name matches casefolded (STRASSE finds Straße), as
# `find` compares names; unicode61 folds a description's or tag's case letter by letter, so
# there ß and ss stay apart. Only a VACUUM could renumber the rowids, and toft never runs one
# on a catalog.
_TAGS = "(SELECT group_concat(value, ', ') FROM json_each({0}.tags))"
# How much a match counts in each indexed column (bm25), in the index's order: the name most,
# then a tag, then the description. name_key counts as the name, as each name is in both.
WEIGHTS = {"name": 4.0, "description": 1.0, "tags": 2.0, "name_key": 4.0}
_INDEXED = ", ".join(WEIGHTS)


def _indexed(row: str) -> str:
    """The indexed values of `row` (`new`, `old`, or a table), in `_INDEXED`'s order."""
    return f"{row}.name, {row}.description, {_TAGS.format(row)}, {row}.name_key"


SEARCH = "artifacts_search"
TRIGGERS = ("artifacts_search_add", "artifacts_search_drop", "artifacts_search_change")
# The search index and what keeps it in step, filled from the rows: migration 2 makes it, and
# `rebuild_index` makes it again.
SEARCH_INDEX = (
    f"""CREATE VIRTUAL TABLE {SEARCH} USING fts5(
        {_INDEXED}, tokenize = 'unicode61 remove_diacritics 2'
    )""",
    f"""CREATE TRIGGER {TRIGGERS[0]} AFTER INSERT ON artifacts BEGIN
        INSERT INTO {SEARCH} (rowid, {_INDEXED}) VALUES (new.rowid, {_indexed("new")});
    END""",
    f"""CREATE TRIGGER {TRIGGERS[1]} AFTER DELETE ON artifacts BEGIN
        DELETE FROM {SEARCH} WHERE rowid = old.rowid;
    END""",
    f"""CREATE TRIGGER {TRIGGERS[2]}
        AFTER UPDATE OF name, name_key, description, tags ON artifacts BEGIN
        DELETE FROM {SEARCH} WHERE rowid = old.rowid;
        INSERT INTO {SEARCH} (rowid, {_INDEXED}) VALUES (new.rowid, {_indexed("new")});
    END""",
    f"""INSERT INTO {SEARCH} (rowid, {_INDEXED})
        SELECT rowid, {_indexed("artifacts")} FROM artifacts""",
)
INDEX_BROKEN = "SEARCH_INDEX_STALE"  # the search index is out of step, damaged or gone
# how a person rebuilds the index of their level, and of personal from a tenant
REPAIR = "toft artifacts doctor --repair"
PERSONAL_REPAIR = "toft --tenant personal artifacts doctor --repair"


MIGRATIONS = (
    f"""
    CREATE TABLE artifacts (
        id TEXT PRIMARY KEY,
        type TEXT NOT NULL,
        module TEXT NOT NULL,
        name TEXT NOT NULL,
        name_key TEXT NOT NULL,
        made_in TEXT NOT NULL DEFAULT 'main',
        description TEXT,
        tags TEXT NOT NULL DEFAULT '[]',
        classification TEXT
            CHECK (classification IN ('public', 'internal', 'confidential', 'restricted')),
        status TEXT NOT NULL DEFAULT 'active' CHECK (status IN {STATUSES}),
        superseded_by TEXT,
        archived_because TEXT CHECK (archived_because IN ('chosen', 'gone')),
        stage TEXT CHECK (stage IN {STAGES}),
        prior_stage TEXT CHECK (prior_stage IN {STAGES} AND prior_stage != 'archived'),
        unsorted INTEGER NOT NULL DEFAULT 0 CHECK (unsorted IN (0, 1)),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        CHECK ((status = 'superseded') = (superseded_by IS NOT NULL)),
        CHECK ((status = 'archived') = (archived_because IS NOT NULL)),
        CHECK (stage IS NULL OR (stage = 'archived') = (status = 'archived'))
    );
    CREATE UNIQUE INDEX artifacts_active_name ON artifacts (type, name_key)
        WHERE status = 'active';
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
    # 2: an artifact's kind (a document's note or design), and the search index
    ";\n".join(("ALTER TABLE artifacts ADD COLUMN kind TEXT", *SEARCH_INDEX)),
)


def now() -> str:
    """The time a row records now: `find` sorts on it."""
    return stamp(datetime.now(UTC))


@dataclass(frozen=True)
class ArtifactRow:
    """An artifact, as its row holds it: `tags` read from their JSON, `unsorted` as yes/no.
    `kind` is what its module calls it within its type (a document's `design`), if anything;
    `made_in` is `main` or the id of the project it was made in; `prior_stage` is the stage
    it had before it was archived, where leaving `archived` returns it."""

    id: str
    type: str
    kind: str | None
    module: str
    name: str
    name_key: str
    made_in: str
    description: str | None
    tags: tuple[str, ...]
    classification: str | None
    status: ArtifactStatus
    superseded_by: str | None
    archived_because: ArchivedBecause | None
    stage: Stage | None
    prior_stage: Stage | None
    unsorted: bool
    created_at: str
    updated_at: str

    def __post_init__(self) -> None:
        if isinstance(self.tags, str):
            object.__setattr__(self, "tags", tuple(json.loads(self.tags)))
        object.__setattr__(self, "unsorted", bool(self.unsorted))

    def report(self) -> dict[str, Any]:
        """What a person sees of it: every field but the two kept for toft's own use."""
        return {k: list(v) if k == "tags" else v for k, v in self._values().items() if k in SHOWN}

    def _values(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    def stored(self) -> dict[str, Any]:
        """Its columns as the row stores them."""
        values = self._values()
        return values | {"tags": json.dumps(list(self.tags)), "unsorted": int(self.unsorted)}


COLUMNS = tuple(f.name for f in fields(ArtifactRow))
# the columns a person sees, and a saved view shows and sorts on
SHOWN = tuple(c for c in COLUMNS if c not in ("name_key", "prior_stage"))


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


@dataclass(frozen=True)
class Filter:
    """What the catalog narrows artifacts on: a type, a whole name (its `name_key`), a status
    (None: every one), a stage, whether it waits in the inbox, a time it was last changed
    (`date` updated) or made (created) at or `since` and `before` (as `stamp` writes them),
    and only these ids. Each None takes every artifact."""

    type: str | None = None
    name_key: str | None = None
    status: str | None = "active"
    stage: str | None = None
    unsorted: bool | None = None
    since: str | None = None
    before: str | None = None
    date: Literal["updated", "created"] = "updated"
    ids: tuple[str, ...] | None = None

    def where(self, alias: str = "") -> tuple[str, tuple[Any, ...]]:
        """The SQL condition on the artifacts' columns (`alias.` before each), and its
        values: each part is fixed text, each value bound."""
        a = f"{alias}." if alias else ""
        at = {"updated": f"{a}updated_at", "created": f"{a}created_at"}[self.date]
        parts = (
            (f"{a}type = ?", self.type),
            (f"{a}name_key = ?", self.name_key),
            (f"{a}status = ?", self.status),
            (f"{a}stage = ?", self.stage),
            (f"{a}unsorted = ?", None if self.unsorted is None else int(self.unsorted)),
            (f"{at} >= ?", self.since),
            (f"{at} < ?", self.before),
            (f"{a}id IN (SELECT value FROM json_each(?))", _listed(self.ids)),
        )
        kept = [(sql, value) for sql, value in parts if value is not None]
        return " AND ".join(sql for sql, _ in kept) or "1", tuple(v for _, v in kept)


def _listed(ids: tuple[str, ...] | None) -> str | None:
    return None if ids is None else json.dumps(list(ids))


_SELECT = f"SELECT {', '.join(COLUMNS)} FROM artifacts"
_NEWEST = "ORDER BY updated_at DESC, id DESC"

# What a search hit's text marks: the start and the end of a matched word, and text cut out.
# The marks are control characters, which no name or tag holds, so a caller tells a match
# from the text (a description given them shows them as marks).
MATCH_START, MATCH_END, CUT = "\x02", "\x03", "\u2026"
SNIPPET_WORDS = 12  # a snippet holds about this many words around the match


@dataclass(frozen=True)
class SearchHit:
    """An artifact a search matched: its row, its rank (lower is better), and its name,
    description and tags with each matched word marked (`MATCH_START`, `MATCH_END`); the
    description and the tags cut to about `SNIPPET_WORDS` words around the match (`CUT`)."""

    row: ArtifactRow
    rank: float
    name: str
    description: str | None
    tags: str | None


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

    def _rows(self, where: str, args: tuple[Any, ...] = ()) -> list[ArtifactRow]:
        return self.query(f"{_SELECT} WHERE {where} {_NEWEST}", args, row=ArtifactRow)

    def artifact(self, artifact_id: str) -> ArtifactRow | None:
        return self.one(f"{_SELECT} WHERE id = ?", (artifact_id,), row=ArtifactRow)

    def named(self, name_key: str, type_: str | None = None) -> list[ArtifactRow]:
        """The artifacts with this name (any type, or `type_`), an active one first."""
        rows = self._rows("name_key = ? AND (? IS NULL OR type = ?)", (name_key, type_, type_))
        return sorted(rows, key=lambda r: r.status != "active")

    def active_named(self, type_: str, name_key: str) -> ArtifactRow | None:
        found = self._rows("type = ? AND name_key = ? AND status = 'active'", (type_, name_key))
        return found[0] if found else None

    def starting(self, prefix: str) -> list[ArtifactRow]:
        """The artifacts whose id starts with `prefix` (upper case)."""
        return self._rows("substr(id, 1, ?) = ?", (len(prefix), prefix))

    def found(self, f: Filter) -> list[ArtifactRow]:
        """The artifacts `f` narrows to, the newest change first."""
        return self._rows(*f.where())

    def matching(self, query: str, f: Filter) -> list[SearchHit]:
        """The artifacts an FTS5 `query` matches that `f` narrows to, the best first (then
        the newest change)."""
        weights = ", ".join(str(w) for w in WEIGHTS.values())
        marks = (MATCH_START, MATCH_END)
        cut = (*marks, CUT, SNIPPET_WORDS)
        narrowed, values = f.where("a")
        rows = self.query(
            f"SELECT {', '.join(f'a.{c}' for c in COLUMNS)}, "
            f"bm25(artifacts_search, {weights}) AS search_rank, "
            "highlight(artifacts_search, 0, ?, ?) AS search_name, "
            "snippet(artifacts_search, 1, ?, ?, ?, ?) AS search_description, "
            "snippet(artifacts_search, 2, ?, ?, ?, ?) AS search_tags "
            "FROM artifacts_search JOIN artifacts AS a ON a.rowid = artifacts_search.rowid "
            f"WHERE artifacts_search MATCH ? AND {narrowed} "
            "ORDER BY search_rank, a.updated_at DESC, a.id DESC",
            (*marks, *cut, *cut, query, *values),
        )
        return [
            SearchHit(
                ArtifactRow(**{c: r[c] for c in COLUMNS}),
                r["search_rank"],
                r["search_name"],
                r["search_description"],
                r["search_tags"],
            )
            for r in rows
        ]

    # -- the search index -----------------------------------------------------------------

    def index_problem(self) -> str | None:
        """What is wrong with the search index, or None when it is whole and in step: it is
        missing, a trigger that keeps it in step is gone, FTS5's integrity check fails (a
        damaged block), or it holds other text than the rows (a VACUUM renumbered them)."""
        held = self.query("SELECT name FROM sqlite_master WHERE type IN ('table', 'trigger')")
        missing = {SEARCH, *TRIGGERS} - {r["name"] for r in held}
        if SEARCH in missing:
            return "the search index is missing"
        if missing:
            return "changes no longer reach the search index: a trigger is missing"
        try:
            self.execute(f"INSERT INTO {SEARCH} ({SEARCH}) VALUES ('integrity-check')")
        except HandlerError as exc:
            if exc.code != INDEX_BROKEN:
                raise
            return "the search index is damaged"
        text = self.query(f"SELECT rowid, {_INDEXED} FROM {SEARCH} ORDER BY rowid")
        rows = self.query(f"SELECT rowid, {_indexed('artifacts')} FROM artifacts ORDER BY rowid")
        if [tuple(r.values()) for r in text] != [tuple(r.values()) for r in rows]:
            return "the search index holds other text than the artifacts"
        return None

    def rebuild_index(self) -> None:
        """Make the search index and its triggers again, from the rows: dropping it reads
        none of it, so a damaged one goes too."""
        with self.transaction():
            for trigger in TRIGGERS:
                self.execute(f"DROP TRIGGER IF EXISTS {trigger}")
            self.execute(f"DROP TABLE IF EXISTS {SEARCH}")
            for statement in SEARCH_INDEX:
                self.execute(statement)

    def _damaged(self, name: str) -> HandlerError:
        """A damaged virtual table is the search index (the catalog's only one): the rows are
        whole, so it is rebuilt from them, never restored from a backup."""
        if name != "SQLITE_CORRUPT_VTAB":
            return super()._damaged(name)
        return self._index_broken("is damaged")

    def _statement_failed(self, code: int, name: str) -> HandlerError:
        """A statement that failed while the search index is gone (a trigger writes to it)
        failed for that."""
        if code == sqlite3.SQLITE_ERROR and self._index_gone():
            return self._index_broken("is missing")
        return super()._statement_failed(code, name)

    def _index_gone(self) -> bool:
        """Whether the search index's table is gone, asked of the open connection itself:
        a refusal is being chosen, so nothing here may fail into another."""
        con = self._con
        if con is None:
            return False
        try:
            found = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (SEARCH,)
            ).fetchone()
        except sqlite3.Error:
            return False
        return found is None

    def _index_broken(self, what: str) -> HandlerError:
        repair = PERSONAL_REPAIR if self.read_only else REPAIR
        return HandlerError(
            ErrorCategory.RESOURCE,
            INDEX_BROKEN,
            f"the search index in {self.path.name} {what}; the artifacts are whole",
            f"Make it again from the artifacts: {repair}",
        )

    def of_module(self, module: str) -> list[ArtifactRow]:
        return self._rows("module = ?", (module,))

    def active(self) -> list[ArtifactRow]:
        return self._rows("status = 'active'")

    def superseded_by_nothing(self) -> list[ArtifactRow]:
        """The superseded artifacts whose `superseded_by` names no artifact here."""
        return self._rows(
            "status = 'superseded' AND superseded_by NOT IN (SELECT id FROM artifacts)"
        )

    def add(self, row: ArtifactRow) -> None:
        values = row.stored()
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
        """Remove the artifact, the links it makes, and its pin and recent rows."""
        self.execute("DELETE FROM links WHERE source_id = ?", (artifact_id,))
        self.execute("DELETE FROM views WHERE artifact = ?", (artifact_id,))
        self.execute("DELETE FROM artifacts WHERE id = ?", (artifact_id,))

    def names(self) -> list[str]:
        """Every artifact's name: what a hint suggests from."""
        return [r["name"] for r in self.query("SELECT DISTINCT name FROM artifacts")]

    # -- links --------------------------------------------------------------------------------

    def _links(self, where: str, args: tuple[Any, ...] = ()) -> list[LinkRow]:
        return self.query(f"SELECT * FROM links WHERE {where} ORDER BY id", args, row=LinkRow)

    def links_from(self, source_id: str) -> list[LinkRow]:
        return self._links("source_id = ?", (source_id,))

    def links_to(self, target: str) -> list[LinkRow]:
        return self._links("target = ?", (target,))

    def every_link(self) -> list[LinkRow]:
        return self._links("1 = 1")

    def link_between(self, source_id: str, type_: str, target: str) -> LinkRow | None:
        found = self._links("source_id = ? AND type = ? AND target = ?", (source_id, type_, target))
        return found[0] if found else None

    def links_starting(self, prefix: str) -> list[LinkRow]:
        """The links whose id starts with `prefix` (upper case)."""
        return self._links("substr(id, 1, ?) = ?", (len(prefix), prefix))

    def add_link(self, row: LinkRow) -> None:
        self.execute(
            "INSERT INTO links (id, source_id, type, target, created_at, written_by) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (row.id, row.source_id, row.type, row.target, row.created_at, row.written_by),
        )

    def drop_link(self, link_id: str) -> None:
        self.execute("DELETE FROM links WHERE id = ?", (link_id,))

    def drop_supersedes_to(self, target: str) -> None:
        """Drop the `supersedes` links to `target`: it is superseded by none of them now."""
        self.execute("DELETE FROM links WHERE type = 'supersedes' AND target = ?", (target,))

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
        names = [f.name for f in fields(ViewRow)]
        values = tuple(getattr(row, n) for n in names)
        marks = ", ".join("?" * len(names))
        self.execute(f"INSERT INTO views ({', '.join(names)}) VALUES ({marks})", values)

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
