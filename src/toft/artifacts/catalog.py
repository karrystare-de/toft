"""The artifacts catalog (`catalogs/artifacts.sqlite`): one row per artifact, the typed links
between artifacts (and from an artifact to a run or a personal artifact), the saved views of the
level it belongs to, what is pinned and what was opened last there, things and pages of the console
alike (`toft.artifacts.pages`), the owner's last changes with what they replaced
(`artifacts.undo`), the names an artifact had before (a text may say one still), what was typed
and is not saved (`toft.artifacts.drafts`), how each screen of the console was left
(`toft.artifacts.screens`), and the search index over the artifacts' names, descriptions and tags.
Every statement on its tables is a method here.

A name is kept in NFC, and compared by `name_key` (its NFC form, casefolded): `Report` and
`report` are one name, unique per type among active artifacts, but for a type whose module lets
them share one (`ModuleSpec.shared_names`: a task's title)."""

from __future__ import annotations

import functools
import hashlib
import json
import sqlite3
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields
from datetime import timedelta
from typing import Any, Literal, NamedTuple, Self, get_args

from toft.artifacts.fields import has_tags
from toft.artifacts.nearness import name_near
from toft.core import ages
from toft.core.ages import stamp
from toft.core.catalog import Row
from toft.core.ids import new_id
from toft.core.search import (
    INDEX_STALE,
    IndexedCatalog,
    SearchIndex,
    Typed,
    holds_words,
    index_text,
)
from toft.core.undo_store import marked, parts_of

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
PageList = Literal["pin", "recent"]

STATUSES: tuple[str, ...] = get_args(ArtifactStatus)
STAGES: tuple[str, ...] = get_args(Stage)
LINK_TYPES: tuple[str, ...] = get_args(LinkType)
OWNER = "owner"  # a link's `written_by` when the owner wrote it, not a module
# toft's own link to a run, from what the run wrote (a pipeline makes one each time): it goes with
# the run. One that a person linked stays, also where a module wrote that link (an initiative's)
_BY_TOFT = f"(type = 'produced_by' AND written_by != '{OWNER}')"
MAIN = "main"  # `made_in` for what was made in main, not in a project
CHANGES_KEPT = 100  # the owner's last changes a level keeps, to undo
UNDO_FOR = timedelta(hours=1)  # and for how long: what one replaced may be a secret by mistake

# The search index (migration 2; migration 3 made it quick for the start of a word, and migration 7
# has it find a word without its marks) is an FTS5 table of each artifact's name, description,
# tags (as text: `a, b/c`, JSON's escapes read) and name_key, under the artifact's rowid, kept
# in step by triggers: every write to a row writes the index in the same statement, so no crash
# can fall between the two. It keeps its own copy of the text, as `index_text` writes it (an
# external-content table would read the tags through json_each, which FTS5 may not run); what a
# search shows is the row's. name_key is indexed too, so a name also matches casefolded, as names
# are compared. Only a VACUUM could renumber the rowids, and toft never runs one on a catalog.
_TAGS = "(SELECT group_concat(value, ', ') FROM json_each({0}.tags))"
# How much a match counts in each indexed column (bm25), in the index's order: the name most,
# then a tag, then the description. name_key counts as the name, as each name is in both.
WEIGHTS = {"name": 4.0, "description": 1.0, "tags": 2.0, "name_key": 4.0}
_INDEXED = ", ".join(WEIGHTS)
_VALUES = ("{0}.name", "{0}.description", _TAGS, "{0}.name_key")


def _indexed(row: str) -> str:
    """The indexed values of `row` (`new`, `old`, or a table), in `_INDEXED`'s order."""
    return ", ".join(index_text(value.format(row)) for value in _VALUES)


def _indexed_before(row: str) -> str:
    """The same as migrations 2 and 3 have them."""
    return ", ".join(value.format(row) for value in _VALUES)


SEARCH = "artifacts_words"
_BEFORE = "artifacts_search"  # the index that it took the place of
TRIGGERS = ("artifacts_search_add", "artifacts_search_drop", "artifacts_search_change")


def _index_table(name: str, options: str = "") -> str:
    return f"""CREATE VIRTUAL TABLE {name} USING fts5(
        {_INDEXED}, tokenize = 'unicode61 remove_diacritics 2'{options}
    )"""


def _kept_in_step(name: str, indexed: Callable[[str], str]) -> tuple[str, ...]:
    """The triggers that write what `indexed` has of a row into the search index `name`."""
    return (
        f"""CREATE TRIGGER {TRIGGERS[0]} AFTER INSERT ON artifacts BEGIN
        INSERT INTO {name} (rowid, {_INDEXED}) VALUES (new.rowid, {indexed("new")});
    END""",
        f"""CREATE TRIGGER {TRIGGERS[1]} AFTER DELETE ON artifacts BEGIN
        DELETE FROM {name} WHERE rowid = old.rowid;
    END""",
        f"""CREATE TRIGGER {TRIGGERS[2]}
        AFTER UPDATE OF name, name_key, description, tags ON artifacts BEGIN
        DELETE FROM {name} WHERE rowid = old.rowid;
        INSERT INTO {name} (rowid, {_INDEXED}) VALUES (new.rowid, {indexed("new")});
    END""",
    )


_FILL_BEFORE = f"""INSERT INTO {_BEFORE} (rowid, {_INDEXED})
        SELECT rowid, {_indexed_before("artifacts")} FROM artifacts"""
# with an index of its own for the first one to three letters of each word: search as you type
# asks for words that start so
_QUICK = ", prefix = '1 2 3'"


def _safe_delete(name: str) -> str:
    """A text that was replaced leaves the index at once, not when its parts are merged some day."""
    return f"INSERT INTO {name} ({name}, rank) VALUES ('secure-delete', 1)"


INDEX_BROKEN = INDEX_STALE  # the search index is out of step, damaged or gone
# how a person rebuilds the index of their level, and of personal from a tenant
REPAIR = "toft artifacts doctor --repair"
PERSONAL_REPAIR = "toft --tenant personal artifacts doctor --repair"
WITHOUT_MARKS = 8  # the migration that made it find a word without its marks
INDEX = SearchIndex(
    name=SEARCH,
    before=_BEFORE,
    since=WITHOUT_MARKS,
    rows="artifacts",
    what="the artifacts",
    columns=tuple(WEIGHTS),
    values=_indexed,
    triggers=TRIGGERS,
    statements=(
        _index_table(SEARCH, _QUICK),
        _safe_delete(SEARCH),
        *_kept_in_step(SEARCH, _indexed),
    ),  # fmt: skip
    repair=REPAIR,
    personal_repair=PERSONAL_REPAIR,
)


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
    ";\n".join(
        (
            "ALTER TABLE artifacts ADD COLUMN kind TEXT",
            _index_table(_BEFORE),
            *_kept_in_step(_BEFORE, _indexed_before),
            _FILL_BEFORE,
        )
    ),
    # 3: what the console's Artifacts screen and its search need: a search index that is quick
    # for the start of a word, an index with every column a filter tells artifacts apart by (to
    # count them without their rows) and one in the order a list has (its first page is read
    # alone), a view that can be pinned, and what the owner's last changes replaced, for undo
    f"""
    DROP TABLE {_BEFORE};
    {_index_table(_BEFORE, _QUICK)};
    {_safe_delete(_BEFORE)};
    {_FILL_BEFORE};
    CREATE INDEX artifacts_told_apart ON artifacts (type, kind, stage, status, tags);
    CREATE INDEX artifacts_newest ON artifacts (updated_at, id);
    ALTER TABLE views ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1));
    CREATE TABLE changes (
        run_id TEXT PRIMARY KEY,
        operation TEXT NOT NULL,
        artifact TEXT NOT NULL,
        made_at TEXT NOT NULL,
        what TEXT NOT NULL
    )
    """,
    # 4: an artifact of a type whose module lets its artifacts share a name
    """
    ALTER TABLE artifacts ADD COLUMN shared_name INTEGER NOT NULL DEFAULT 0
        CHECK (shared_name IN (0, 1));
    DROP INDEX artifacts_active_name;
    CREATE UNIQUE INDEX artifacts_active_name ON artifacts (type, name_key)
        WHERE status = 'active' AND shared_name = 0
    """,
    # 5: the names an artifact had: `[[name]]` in a text goes on naming it (`artifacts.mention`)
    """
    CREATE TABLE former_names (
        name_key TEXT NOT NULL,
        artifact_id TEXT NOT NULL,
        left_at TEXT NOT NULL,
        PRIMARY KEY (name_key, artifact_id)
    ) WITHOUT ROWID
    """,
    # 6: which revision of its target a link means, for a copy that was made of it
    "ALTER TABLE links ADD COLUMN revision TEXT NOT NULL DEFAULT ''",
    # 7: what was typed for an artifact, or for one that is not there yet, and is not saved
    """
    CREATE TABLE drafts (
        save TEXT NOT NULL,
        of TEXT NOT NULL,
        edit INTEGER NOT NULL DEFAULT 0,
        writer TEXT,
        number INTEGER,
        typed_at TEXT,
        texts TEXT,
        was TEXT,
        run_id TEXT,
        PRIMARY KEY (save, of)
    ) STRICT
    """,
    # 8: a search index that finds a word without its marks (`index_text`):
    # `IndexedCatalog.migrated` makes it from the rows
    "",
    # 9: how each screen of the console was left: its filters, sort and view, by their names
    """
    CREATE TABLE screens (
        screen TEXT PRIMARY KEY,
        kept TEXT NOT NULL,
        updated_at TEXT NOT NULL
    ) STRICT
    """,
    # 10: which change was the last of an artifact, as two may be made in one millisecond; empty
    # for a change that an older toft made
    """
    ALTER TABLE artifacts ADD COLUMN last_change TEXT NOT NULL DEFAULT '';
    DROP INDEX artifacts_newest;
    CREATE INDEX artifacts_newest ON artifacts (updated_at, id, last_change)
    """,
    # 11: what is pinned and Recent, each a thing (`artifact`) or a page of the console (`page`: its
    # address without the level), and the saved views without them. What is in Recent has a row for
    # each `day` that it was open, in the owner's own time; what there is has one, of the last.
    # The pins that there are stay in the order they were shown in, the newest first; a name of
    # personal's is not known here, and stands in no tenant's catalog
    """
    CREATE TABLE pages (
        id TEXT PRIMARY KEY,
        list TEXT NOT NULL CHECK (list IN ('pin', 'recent')),
        artifact TEXT,
        page TEXT,
        type TEXT NOT NULL,
        title TEXT NOT NULL,
        name TEXT,
        place INTEGER,
        at TEXT NOT NULL,
        day TEXT,
        CHECK ((artifact IS NULL) != (page IS NULL)),
        CHECK ((list = 'pin') = (place IS NOT NULL)),
        CHECK ((list = 'recent') = (day IS NOT NULL)),
        CHECK (name IS NULL OR (list = 'pin' AND page IS NOT NULL))
    ) STRICT;
    CREATE UNIQUE INDEX pages_once ON pages (list, coalesce(artifact, page), coalesce(day, ''));
    INSERT INTO pages (id, list, artifact, type, title, place, at, day)
        SELECT v.id, v.kind, v.artifact, coalesce(a.type, ''), coalesce(a.name, ''),
            CASE v.kind WHEN 'pin' THEN
                row_number() OVER (PARTITION BY v.kind ORDER BY v.rowid DESC) END,
            v.updated_at,
            CASE v.kind WHEN 'recent' THEN
                coalesce(date(v.updated_at, 'localtime'), substr(v.updated_at, 1, 10)) END
        FROM views v LEFT JOIN artifacts a ON a.id = v.artifact
        WHERE v.kind != 'view' ORDER BY v.rowid;
    ALTER TABLE views RENAME TO views_before;
    CREATE TABLE views (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        filter TEXT NOT NULL DEFAULT '{}',
        columns TEXT NOT NULL DEFAULT '[]',
        sort TEXT,
        pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    ) STRICT;
    INSERT INTO views (id, name, filter, columns, sort, pinned, created_at, updated_at)
        SELECT id, name, filter, columns, sort, pinned, created_at, updated_at
        FROM views_before WHERE kind = 'view' ORDER BY rowid;
    DROP TABLE views_before
    """,
)
type Texts = dict[str, str | list[str]]  # what was typed for an operation's params, by their names


def now() -> str:
    """The time a row records now: `find` sorts on it."""
    return stamp(ages.now())


@dataclass(frozen=True)
class ArtifactRow:
    """An artifact, as its row holds it: `tags` read from their JSON, `unsorted` as yes/no.
    `kind` is what its module calls it within its type (a document's `design`), if anything;
    `made_in` is `main` or the id of the project it was made in; `prior_stage` is the stage
    it had before it was archived, where leaving `archived` returns it. `shared_name`: other
    active ones of its type may have its name. `last_change`: the id of the change that was made
    at `updated_at`, its own when that was its making; empty when an older toft made that change."""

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
    shared_name: bool
    created_at: str
    updated_at: str
    last_change: str = ""

    def __post_init__(self) -> None:
        if isinstance(self.tags, str):
            object.__setattr__(self, "tags", read_tags(self.tags))
        for yes_no in ("unsorted", "shared_name"):
            object.__setattr__(self, yes_no, bool(getattr(self, yes_no)))

    @property
    def mark(self) -> str:
        """What is another after each change of it, and what it was again once that is undone: when
        it was changed last, and by which change. So whoever asks "did anybody change it since?"
        compares this and never the time, which two changes may share: a clock goes in steps."""
        return marked(self.updated_at, self.last_change)

    def report(self) -> dict[str, Any]:
        """What a person sees of it: every field but those kept for toft's own use."""
        return {k: list(v) if k == "tags" else v for k, v in self._values().items() if k in SHOWN}

    def _values(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    def stored(self) -> dict[str, Any]:
        """Its columns as the row stores them."""
        values = self._values()
        yes_no = {"unsorted": int(self.unsorted), "shared_name": int(self.shared_name)}
        return values | {"tags": json.dumps(list(self.tags)), **yes_no}


COLUMNS = tuple(f.name for f in fields(ArtifactRow))
KEPT_BACK = ("name_key", "prior_stage", "shared_name", "last_change")
# the columns a person sees, and a saved view shows and sorts on
SHOWN = tuple(c for c in COLUMNS if c not in KEPT_BACK)


class NodeRow(NamedTuple):
    """An artifact as a graph has it: what it shows and no more, as it may read each one of a
    level."""

    id: str
    type: str
    kind: str | None
    name: str
    stage: Stage | None
    status: ArtifactStatus
    tags: tuple[str, ...]
    updated_at: str


@dataclass(frozen=True)
class LinkRow:
    """A link: `source_id` relates to `target` as `type` says. A target is an artifact id,
    `run:<run_id>`, or `personal:<id>` (written from a tenant). `revision`: the one of the target
    that is meant, as its module names it; empty when the link says none."""

    id: str
    source_id: str
    type: str
    target: str
    created_at: str
    written_by: str
    revision: str = ""


@dataclass(frozen=True)
class ViewRow:
    """A saved view: a filter of `artifacts.find`, with the columns and the sort of its list."""

    id: str
    name: str
    filter: str
    columns: str
    sort: str | None
    created_at: str
    updated_at: str
    pinned: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "pinned", bool(self.pinned))


OF_PAGE = "SELECT * FROM pages WHERE coalesce(artifact, page) = ?"


@dataclass(frozen=True)
class PageRow:
    """A pin, or what was opened last: a thing (`artifact`, its id or `personal:<id>`) or a page of
    the console (`page`, its address without the level). `title`: what it was called when it was
    kept last, '' for one of personal's; `name`: a pin's own, which its owner gave it; `place`: of
    a pin among the others; `at`: when it was opened, or pinned; `day`: of what was opened, which
    has a row for each: the one of `at` in the owner's own time."""

    id: str
    list: PageList
    artifact: str | None
    page: str | None
    type: str
    title: str
    at: str
    name: str | None = None
    place: int | None = None
    day: str | None = None

    @property
    def key(self) -> str:
        """What it is of: the id of an artifact, or an address."""
        return str(self.artifact or self.page)


@dataclass
class Journal:
    """What a change replaced: per artifact, each column it set with its value before and after
    (as the row stores them), and the artifact's mark before it and after it (`at`);
    and the links it added and dropped. Of several, one that was removed for good since has no
    column any more."""

    rows: dict[str, dict[str, list[Any]]] = field(default_factory=dict)
    at: dict[str, list[str]] = field(default_factory=dict)
    added: list[dict[str, Any]] = field(default_factory=list)
    dropped: list[dict[str, Any]] = field(default_factory=list)

    def __bool__(self) -> bool:
        """Whether anything is another than it was."""
        moved = any(was != now for row in self.rows.values() for was, now in row.values())
        return moved or bool(self.added or self.dropped)


@dataclass(frozen=True)
class ChangeRow:
    """One of the owner's last changes: the run that made it, and what it replaced (`what`, a
    `Journal`)."""

    run_id: str
    operation: str
    artifact: str
    made_at: str
    what: str

    @property
    def journal(self) -> Journal:
        return Journal(**json.loads(self.what))


@dataclass(frozen=True, kw_only=True)
class DraftRow:
    """What was typed for the operation `save` on the artifact `of` ("" for one it would make), and
    what that said when it was begun (`was`); None for both when there is no draft now. `edit` goes
    up with each change, and `writer` and `number` say who wrote last (`toft.dispatch.writing`).
    `run_id`: the run that was started to save this very text."""

    save: str
    of: str
    edit: int = 0
    writer: str | None = None
    number: int | None = None
    typed_at: str | None = None
    texts: Texts | None = None
    was: Texts | None = None
    run_id: str | None = None


@dataclass(frozen=True)
class Filter:
    """What the catalog narrows artifacts on: a type, a whole name (its `name_key`), a status
    (None: every one), a stage, whether it waits in the inbox, a time it was last changed
    (`date` updated) or made (created) at or `since` and `before` (as `stamp` writes them),
    a kind (casefolded), or every one but `without_kind`, each of these words (`folded_words`) in
    its name (`name_words`), or in its name, its description and its tags (`words`), all of `tags`
    (one nested under it counts), and only these ids. Each None, and each empty one, takes every
    artifact. `trash` False leaves out what is in the trash: archived because its scope or document
    went there."""

    type: str | None = None
    name_key: str | None = None
    status: str | None = "active"
    stage: str | None = None
    kind: str | None = None
    without_kind: str | None = None
    name_words: tuple[str, ...] = ()
    words: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    unsorted: bool | None = None
    since: str | None = None
    before: str | None = None
    date: Literal["updated", "created"] = "updated"
    ids: tuple[str, ...] | None = None
    trash: bool = True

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
            (f"{a}archived_because IS NOT ?", None if self.trash else "gone"),
            (f"folded({a}kind) = ?", self.kind),
            (f"folded({a}kind) IS NOT ?", self.without_kind),  # what has none stays
            (f"holds_words({a}name, NULL, '[]', ?)", _listed(self.name_words or None)),
            (f"holds_tags({a}tags, ?)", _listed(self.tags or None)),
            (f"holds_words({a}name, {a}description, {a}tags, ?)", _listed(self.words or None)),
        )
        kept = [(sql, value) for sql, value in parts if value is not None]
        return " AND ".join(sql for sql, _ in kept) or "1", tuple(v for _, v in kept)

    @property
    def counted(self) -> str:
        """The table to count in: by the index that holds each column this filter asks, when
        one does; else row by row, as they lie."""
        rows = (self.name_key, self.unsorted, self.since, self.before, self.ids)
        words = self.name_words or self.words
        if not self.trash or words or any(value is not None for value in rows):
            return "artifacts NOT INDEXED"
        return "artifacts INDEXED BY artifacts_told_apart"


def _listed(values: tuple[str, ...] | None) -> str | None:
    return None if values is None else json.dumps(list(values))


# What SQLite can't compare by itself: any case (its own knows ASCII's only), and a tag nested
# under the one asked for. `ArtifactCatalog` gives them to its connection, by these names.


@functools.lru_cache(maxsize=4096)
def read_tags(tags: str) -> tuple[str, ...]:
    return tuple(json.loads(tags))


def _folded(text: str | None) -> str | None:
    return None if text is None else text.casefold()


def _holds_tags(tags: str, wanted: str) -> bool:
    return has_tags(read_tags(tags), read_tags(wanted))


def _holds_words(name: str, description: str | None, tags: str, words: str) -> bool:
    return holds_words("\n".join((name, description or "", *read_tags(tags))), read_tags(words))


MAY_BE_NONE = (
    "kind", "description", "classification", "superseded_by", "archived_because", "stage",
)  # fmt: skip
FUNCTIONS = (
    ("folded", 1, _folded), ("holds_tags", 2, _holds_tags), ("holds_words", 4, _holds_words),
    ("name_near", 2, name_near),
)  # fmt: skip


@dataclass(frozen=True)
class Sort:
    """What a list is sorted by: a column a person sees, or, for `stage`, a stage's place in
    `STAGES`. What has no value goes last, both ways, and a tie is settled by the id."""

    column: str = "updated_at"
    down: bool = True

    @classmethod
    def of(cls, text: str) -> Sort:
        """`name`, or `-updated_at` for the last first."""
        return cls(text.removeprefix("-"), text.startswith("-"))

    @property
    def sql(self) -> str:
        """What a row is sorted by, as an expression on its columns."""
        if self.column == "name":
            return "name_key"
        if self.column == "stage":
            places = " ".join(f"WHEN '{stage}' THEN {at}" for at, stage in enumerate(STAGES))
            return f"CASE stage {places} END"
        if self.column not in SHOWN:
            raise ValueError("no such column")  # its caller refuses it before
        return self.column

    @property
    def order(self) -> str:
        way = " DESC" if self.down else ""
        # said only where a value may be missing: an index gives the order of the others
        last = f"({self.sql}) IS NULL, " if self.column in MAY_BE_NONE else ""
        return f"ORDER BY {last}{self.sql}{way}, id{way}"

    def merged[T](self, rows: list[T], key: Callable[[T], tuple[Any, str]]) -> list[T]:
        """The rows of two levels, each in this order, as one list: `key` gives what a row is
        sorted by, and its id."""
        none = [r for r in rows if key(r)[0] is None]
        some = [r for r in rows if key(r)[0] is not None]
        return [
            *sorted(some, key=key, reverse=self.down),
            *sorted(none, key=lambda r: key(r)[1], reverse=self.down),
        ]


_SELECT = f"SELECT {', '.join(COLUMNS)} FROM artifacts"
_NEWEST = "ORDER BY updated_at DESC, id DESC"


@dataclass(frozen=True)
class SearchHit:
    """An artifact a search matched: its row, whether it has the marks that were typed (they come
    first), and its rank (lower is better)."""

    row: ArtifactRow
    as_typed: bool
    rank: float


@dataclass(frozen=True)
class Listed:
    """An artifact of a sorted list, and what it is sorted by."""

    row: ArtifactRow
    by: Any


class Line(NamedTuple):
    """What a list shows of an artifact, and what it is sorted by: no more of its columns, in a
    plain tuple, as a list has thousands. `tags` is the JSON of its row."""

    id: str
    type: str
    name: str
    status: str
    stage: str | None
    tags: str
    description: str | None
    updated_at: str
    sorted_by: Any


@dataclass(frozen=True)
class Called:
    """An artifact that has a name, or `had` it before it was renamed."""

    row: ArtifactRow
    had: bool


@dataclass(frozen=True)
class NearRow:
    """An artifact whose name holds what is typed of one, and how near it is to that."""

    row: ArtifactRow
    near: int


def _node(*, tags: str, **columns: Any) -> NodeRow:
    return NodeRow(tags=read_tags(tags), **columns)


def _row(found: Mapping[str, Any]) -> ArtifactRow:
    return ArtifactRow(**{c: found[c] for c in COLUMNS})


class ArtifactCatalog(IndexedCatalog):
    NAME = "artifacts"
    MIGRATIONS = MIGRATIONS
    INDEX = INDEX
    SECURE_DELETE = True  # a description that was replaced is gone from the file too
    # what the call replaces, while one keeps it (`artifacts.undo`): every write below adds to it
    journal: Journal | None = None

    def _prepare(self, con: sqlite3.Connection) -> None:
        for name, takes, function in FUNCTIONS:
            con.create_function(name, takes, function, deterministic=True)
        super()._prepare(con)

    # -- artifacts ----------------------------------------------------------------------------

    def _rows(self, where: str, args: tuple[Any, ...] = ()) -> list[ArtifactRow]:
        return self.query(f"{_SELECT} WHERE {where} {_NEWEST}", args, row=ArtifactRow)

    def artifact(self, artifact_id: str) -> ArtifactRow | None:
        return self.one(f"{_SELECT} WHERE id = ?", (artifact_id,), row=ArtifactRow)

    def named(self, name_key: str, type_: str | None = None) -> list[ArtifactRow]:
        """The artifacts with this name (any type, or `type_`), an active one first."""
        rows = self._rows("name_key = ? AND (? IS NULL OR type = ?)", (name_key, type_, type_))
        return sorted(rows, key=lambda r: r.status != "active")

    def called(self, name_keys: Collection[str]) -> dict[str, list[Called]]:
        """The artifacts that have each of these names, the first made first, and then those that
        had it, the last to give it up first."""
        columns = ", ".join(f"a.{c}" for c in COLUMNS)
        wanted = "IN (SELECT value FROM json_each(?))"
        rows = self.query(
            f"SELECT {columns}, a.name_key AS called, NULL AS left_at FROM artifacts a "
            f"WHERE a.name_key {wanted} UNION ALL "
            f"SELECT {columns}, f.name_key, f.left_at FROM former_names f "
            f"JOIN artifacts a ON a.id = f.artifact_id WHERE f.name_key {wanted} "
            "ORDER BY left_at DESC, created_at, id",
            (json.dumps(list(name_keys)),) * 2,
        )
        found: dict[str, list[Called]] = {}
        for r in sorted(rows, key=lambda r: r["left_at"] is not None):
            found.setdefault(r["called"], []).append(Called(_row(r), r["left_at"] is not None))
        return found

    def active_named(self, type_: str, name_key: str) -> ArtifactRow | None:
        found = self._rows("type = ? AND name_key = ? AND status = 'active'", (type_, name_key))
        return found[0] if found else None

    def starting(self, prefix: str) -> list[ArtifactRow]:
        """The artifacts whose id starts with `prefix` (upper case)."""
        return self._rows("substr(id, 1, ?) = ?", (len(prefix), prefix))

    def found(self, f: Filter) -> list[ArtifactRow]:
        """The artifacts `f` narrows to, the newest change first."""
        return self._rows(*f.where())

    def listed(self, f: Filter, sort: Sort, limit: int, *, rare: bool = False) -> list[Listed]:
        """At most `limit` of the artifacts `f` narrows to, sorted, each with what it is
        sorted by. `rare`: few are expected, so the rows are read as they lie, not in the
        list's order until there are enough."""
        rows = self._sorted(COLUMNS, f, sort, limit, rare=rare)
        return [Listed(_row(r), r["sorted_by"]) for r in rows]

    def lines(self, f: Filter, sort: Sort, limit: int) -> list[Line]:
        """At most `limit` of the artifacts `f` narrows to, sorted, as a list shows them."""
        return self._sorted(Line._fields[:-1], f, sort, limit, row=Line)

    def _sorted(
        self,
        columns: Sequence[str],
        f: Filter,
        sort: Sort,
        limit: int,
        *,
        rare: bool = False,
        row: Callable[..., Any] | None = None,
    ) -> list[Any]:
        where, values = f.where()
        scan = " NOT INDEXED" if rare else ""
        return self.query(
            f"SELECT {', '.join(columns)}, {sort.sql} AS sorted_by FROM artifacts{scan} "
            f"WHERE {where} {sort.order} LIMIT ?",
            (*values, limit),
            row=row,
        )

    def count(self, f: Filter) -> int:
        """How many artifacts `f` narrows to."""
        where, values = f.where()
        found = self.one(f"SELECT count(*) AS n FROM {f.counted} WHERE {where}", values)
        return 0 if found is None else int(found["n"])

    def told_apart(self, f: Filter) -> list[dict[str, Any]]:
        """How many artifacts `f` narrows to have each type, kind, stage and status."""
        where, values = f.where()
        return self.query(
            f"SELECT type, kind, stage, status, count(*) AS artifacts FROM {f.counted} "
            f"WHERE {where} GROUP BY type, kind, stage, status",
            values,
        )

    def tagged(self, f: Filter) -> list[tuple[tuple[str, ...], int]]:
        """How many artifacts `f` narrows to have each set of tags."""
        where, values = f.where()
        rows = self.query(
            f"SELECT tags, count(*) AS n FROM {f.counted} WHERE {where} AND tags != '[]' "
            "GROUP BY tags",
            values,
        )
        return [(read_tags(r["tags"]), int(r["n"])) for r in rows]

    def matching(self, query: str, typed: Typed, f: Filter, limit: int) -> list[SearchHit]:
        """At most `limit` of the artifacts an FTS5 `query` matches that `f` narrows to: those with
        the marks that were `typed` first, then the best (then the newest change)."""
        narrowed, values = f.where("a")
        weights = ", ".join(str(w) for w in WEIGHTS.values())
        said = " || char(10) || ".join(f"coalesce({v.format('a')}, '')" for v in _VALUES[:3])
        marks, asked = (f"has_marks({said}, ?)", (typed.asked,)) if typed else ("1", ())
        rows = self.query(
            f"SELECT {', '.join(f'a.{c}' for c in COLUMNS)}, {marks} AS as_typed, "
            f"bm25({SEARCH}, {weights}) AS search_rank "
            f"FROM {SEARCH} JOIN artifacts AS a ON a.rowid = {SEARCH}.rowid "
            f"WHERE {SEARCH} MATCH ? AND {narrowed} "
            "ORDER BY as_typed DESC, search_rank, a.updated_at DESC, a.id DESC LIMIT ?",
            (*asked, query, *values, limit),
        )
        found = [SearchHit(_row(r), bool(r["as_typed"]), r["search_rank"]) for r in rows]
        return self.sure(found, typed)

    def near(self, typed: str, f: Filter, limit: int) -> list[NearRow]:
        """At most `limit` of the artifacts `f` narrows to whose name holds the words that are
        `typed` of one, the nearest first (`toft.artifacts.nearness`), a document before another
        type, then the newest change. It looks at each name there is."""
        where, values = f.where()
        order = "near, a.type != 'document', a.updated_at DESC, a.id DESC"
        rows = self.query(  # most names are near when one letter is typed: few are read whole
            "WITH named AS MATERIALIZED (SELECT id, type, updated_at, name_near(name, ?) AS near "
            f"FROM artifacts WHERE {where}), "
            f"first AS (SELECT * FROM named AS a WHERE near IS NOT NULL ORDER BY {order} LIMIT ?) "
            f"SELECT {', '.join(f'a.{c}' for c in COLUMNS)}, near FROM first "
            f"JOIN artifacts AS a ON a.id = first.id ORDER BY {order}",
            (json.dumps(typed), *values, limit),
        )
        return [NearRow(_row(r), r["near"]) for r in rows]

    def active_names(self, type_: str | None) -> list[tuple[str, str]]:
        """The id and the name of each active artifact, or of each of `type_`."""
        rows = self.query(
            "SELECT id, name FROM artifacts WHERE status = 'active' AND (? IS NULL OR type = ?) "
            "ORDER BY id",
            (type_, type_),
        )
        return [(row["id"], row["name"]) for row in rows]

    def with_ids(self, ids: Collection[str]) -> list[ArtifactRow]:
        return self._rows("id IN (SELECT value FROM json_each(?))", (json.dumps(list(ids)),))

    def of_module(self, module: str) -> list[ArtifactRow]:
        return self._rows("module = ?", (module,))

    def active(self) -> list[ArtifactRow]:
        return self._rows("status = 'active'")

    def nodes(self, f: Filter) -> list[NodeRow]:
        """The artifacts `f` narrows to, as a graph has them, the newest change first."""
        where, values = f.where()
        columns = ", ".join(NodeRow._fields)
        return self.query(
            f"SELECT {columns} FROM artifacts WHERE {where} {_NEWEST}", values, row=_node
        )

    def ends(self, ids: Collection[str]) -> dict[str, dict[str, Any]]:
        """What a link's end shows of each of `ids` there is, by its id: a status of `trashed` is
        that of one in the trash."""
        rows = self.query(
            "SELECT id, type, kind, name, stage, CASE archived_because WHEN 'gone' THEN 'trashed' "
            "ELSE status END AS status FROM artifacts "
            "WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(list(ids)),),
        )
        return {row["id"]: row for row in rows}

    def kinds(self) -> list[str]:
        """What a graph calls the artifacts: each one's kind, or its type when it has none; without
        those in the trash."""
        return [
            r["called"]
            for r in self.query(
                "SELECT DISTINCT coalesce(kind, type) AS called FROM artifacts "
                "WHERE archived_because IS NOT 'gone'"
            )
        ]

    def superseded_by_nothing(self) -> list[ArtifactRow]:
        """The superseded artifacts whose `superseded_by` names no artifact here."""
        return self._rows(
            "status = 'superseded' AND superseded_by NOT IN (SELECT id FROM artifacts)"
        )

    def add(self, row: ArtifactRow) -> None:
        """Add a new one. Its making is its first change and goes by its own id, so that it has a
        mark that no change of the same moment has too."""
        values = row.stored() | {"last_change": row.id}
        marks = ", ".join("?" * len(values))
        self.execute(
            f"INSERT INTO artifacts ({', '.join(values)}) VALUES ({marks})", tuple(values.values())
        )

    def change(self, artifact_id: str, **changes: Any) -> None:
        """Set `changes` (column: value) on the artifact, and when it was changed and by what: no
        caller has to remember it."""
        at, change = now(), new_id()
        if "tags" in changes:
            changes["tags"] = json.dumps(list(changes["tags"]))
        if "unsorted" in changes:
            changes["unsorted"] = int(changes["unsorted"])
        if self.journal is not None and (row := self.artifact(artifact_id)) is not None:
            before = row.stored()
            kept = self.journal.rows.setdefault(artifact_id, {})
            for column, value in changes.items():
                kept[column] = [kept[column][0] if column in kept else before[column], value]
            self.journal.at[artifact_id] = [
                self.journal.at.get(artifact_id, [row.mark])[0], marked(at, change),
            ]  # fmt: skip
        sets = ", ".join(f"{column} = ?" for column in changes)
        self.execute(
            f"UPDATE artifacts SET {sets}, updated_at = ?, last_change = ? WHERE id = ?",
            (*changes.values(), at, change, artifact_id),
        )

    def set_mark(self, artifact_id: str, mark: str) -> None:
        """Its last change was taken back, and nothing changed it since: it has the `mark` of before
        that change again, and its time, so an earlier change finds what it left as it left it."""
        at, change = parts_of(mark)
        sql = "UPDATE artifacts SET updated_at = ?, last_change = ? WHERE id = ?"
        self.execute(sql, (at, change, artifact_id))

    def delete(self, artifact_id: str) -> None:
        """Remove the artifact, the links it makes, the names it had, its rows in Recent, its drafts
        and what its last changes replaced. A pin of it stays, by the name it had: whoever opens it
        is told that it is gone."""
        self._forget_replaced(artifact_id)
        self.execute("DELETE FROM links WHERE source_id = ?", (artifact_id,))
        self.execute("DELETE FROM former_names WHERE artifact_id = ?", (artifact_id,))
        self.execute("DELETE FROM pages WHERE list = 'recent' AND artifact = ?", (artifact_id,))
        self.execute(
            "UPDATE pages SET type = a.type, title = a.name FROM artifacts a "
            "WHERE a.id = pages.artifact AND a.id = ?",
            (artifact_id,),
        )
        self.execute("DELETE FROM drafts WHERE of = ?", (artifact_id,))
        self.execute("DELETE FROM artifacts WHERE id = ?", (artifact_id,))

    def _forget_replaced(self, artifact_id: str) -> None:
        """Erase what the last changes replaced of it. One that changed several keeps the rest,
        which can still be undone; any other is gone with it."""
        named = "SELECT * FROM changes WHERE instr(what, ?)"
        for kept in self.query(named, (json.dumps(artifact_id),), row=ChangeRow):
            what = kept.journal
            rows = {id_: {} if id_ == artifact_id else row for id_, row in what.rows.items()}
            left = [id_ for id_, columns in rows.items() if columns]
            if artifact_id not in what.rows or not left:
                self.drop_change(kept.run_id)
                continue
            at = {id_: times for id_, times in what.at.items() if id_ != artifact_id}
            added, dropped = (
                [link for link in links if artifact_id not in (link["source_id"], link["target"])]
                for links in (what.added, what.dropped)
            )
            self.execute(
                "UPDATE changes SET artifact = ?, what = ? WHERE run_id = ?",
                (
                    left[0] if kept.artifact == artifact_id else kept.artifact,
                    json.dumps(asdict(Journal(rows, at, added, dropped))),
                    kept.run_id,
                ),
            )

    def had_name(self, artifact_id: str, name_key: str) -> None:
        """Note that the artifact had this name until now."""
        self.execute(
            "REPLACE INTO former_names (name_key, artifact_id, left_at) VALUES (?, ?, ?)",
            (name_key, artifact_id, now()),
        )

    def take_name(self, row: ArtifactRow, name_key: str) -> None:
        """Have the name be this artifact's alone, of its type, wherever it has been: another that
        had it once had it never, and one that has it (it is put away) gave it up, which is a
        former name that is still its own (`gave_up`)."""
        others = "SELECT id FROM artifacts WHERE type = ? AND (id = ? OR name_key <> ?)"
        self.execute(
            f"DELETE FROM former_names WHERE name_key = ? AND artifact_id IN ({others})",
            (name_key, row.type, row.id, name_key),
        )
        self.execute(
            "REPLACE INTO former_names (name_key, artifact_id, left_at) "
            "SELECT name_key, id, ? FROM artifacts WHERE type = ? AND name_key = ? AND id <> ?",
            (now(), row.type, name_key, row.id),
        )

    def gave_up(self, row: ArtifactRow) -> bool:
        """Whether another has taken its name (`take_name`)."""
        sql = "SELECT 1 FROM former_names WHERE artifact_id = ? AND name_key = ?"
        return self.one(sql, (row.id, row.name_key)) is not None

    def never_had_name(self, row: ArtifactRow) -> None:
        """Forget that it had its name, before it gets another."""
        self.execute(
            "DELETE FROM former_names WHERE artifact_id = ? AND name_key = ?",
            (row.id, row.name_key),
        )

    def names(self) -> list[str]:
        """Every artifact's name: what a hint suggests from."""
        return [r["name"] for r in self.query("SELECT DISTINCT name FROM artifacts")]

    # -- links --------------------------------------------------------------------------------

    def _links(self, where: str, args: tuple[Any, ...] = ()) -> list[LinkRow]:
        return self.query(f"SELECT * FROM links WHERE {where} ORDER BY id", args, row=LinkRow)

    def link(self, link_id: str) -> LinkRow | None:
        found = self._links("id = ?", (link_id,))
        return found[0] if found else None

    def links_from(self, source_id: str) -> list[LinkRow]:
        return self._links("source_id = ?", (source_id,))

    def links_to(self, target: str) -> list[LinkRow]:
        return self._links("target = ?", (target,))

    def link_count(self, artifact_id: str) -> int:
        """How many links there are from the artifact, or to what this id says."""
        ends = ("source_id", "target")
        each = " + ".join(f"(SELECT count(*) FROM links WHERE {end} = ?)" for end in ends)
        found = self.one(f"SELECT {each} AS n", (artifact_id, artifact_id))
        assert found is not None  # it counts
        return int(found["n"])

    def links_of_type(self, type_: str, source_ids: Collection[str]) -> list[LinkRow]:
        """The links of one type from any of these artifacts."""
        where = "type = ? AND source_id IN (SELECT value FROM json_each(?))"
        return self._links(where, (type_, json.dumps(list(source_ids))))

    def links_at(self, sources: Collection[str], targets: Collection[str] = ()) -> list[LinkRow]:
        """The links from any of `sources`, then those to any of `targets`: one that is both is
        there twice."""
        each = (("source_id", sources), ("target", targets))
        return [
            link
            for end, ids in each
            if ids
            for link in self._links(
                f"{end} IN (SELECT value FROM json_each(?))", (json.dumps(list(ids)),)
            )
        ]

    def every_link(self) -> list[LinkRow]:
        return self._links("1 = 1")

    def every_end(self) -> list[list[str]]:
        """The source, the type and the target of every link. They come as one value: a row for
        each of 100,000 takes twice as long."""
        found = self.one(
            "SELECT json_group_array(json_array(source_id, type, target)) AS ends FROM links"
        )
        assert found is not None  # it is an empty list when there is none
        return json.loads(found["ends"])

    def version(self) -> str:
        """Another text after each change to an artifact or a link, and else the same, at the cost
        of two indexes: the last change of each artifact by its id, which no other change has (the
        newest time alone would miss a second one in the same millisecond), and how many links
        there are with the last ones, as a link comes or goes and is never changed."""
        found = self.one(
            "SELECT (SELECT group_concat(iif(last_change = '', id || updated_at, last_change)) "
            "FROM (SELECT id, updated_at, last_change FROM artifacts ORDER BY updated_at, id)) "
            "AS artifacts, "
            "(SELECT count(*) FROM links) AS links, (SELECT max(id) FROM links) AS newest, "
            "(SELECT id || ' ' || rowid FROM links ORDER BY rowid DESC LIMIT 1) AS last"
        )
        assert found is not None  # it counts
        return hashlib.sha256(json.dumps(list(found.values())).encode()).hexdigest()

    def links_away(self, source_id: str | None = None) -> list[LinkRow]:
        """The links whose target is no artifact of this catalog: a run, one of personal's, or
        one that is gone. Those of one artifact, when it is given."""
        away = "target NOT IN (SELECT id FROM artifacts)"
        if source_id is None:
            return self._links(away)
        return self._links(f"source_id = ? AND {away}", (source_id,))

    def links_away_of(self, type_: str) -> list[LinkRow]:
        """Those of one type, the first made first."""
        return self._links("type = ? AND target NOT IN (SELECT id FROM artifacts)", (type_,))

    def link_between(self, source_id: str, type_: str, target: str) -> LinkRow | None:
        found = self._links("source_id = ? AND type = ? AND target = ?", (source_id, type_, target))
        return found[0] if found else None

    def runs_named(self) -> list[str]:
        """The runs that a link leads to, but for toft's own, or that save what was typed (a
        draft), by their ids."""
        rows = self.query(
            "SELECT substr(target, 5) AS run_id FROM links "
            f"WHERE target >= 'run:' AND target < 'run;' AND NOT {_BY_TOFT} "
            "UNION SELECT run_id FROM drafts WHERE run_id IS NOT NULL"
        )
        return [row["run_id"] for row in rows]

    def forget_runs(self, ids: Collection[str]) -> int:
        """Drop toft's own links to these runs; how many there were."""
        dropped = self.execute(
            f"DELETE FROM links WHERE {_BY_TOFT} "
            "AND target IN (SELECT 'run:' || value FROM json_each(?)) RETURNING id",
            (json.dumps(list(ids)),),
        )
        return len(dropped)

    def links_starting(self, prefix: str) -> list[LinkRow]:
        """The links whose id starts with `prefix` (upper case)."""
        return self._links("substr(id, 1, ?) = ?", (len(prefix), prefix))

    def add_link(self, row: LinkRow) -> None:
        if self.journal is not None:
            self.journal.added.append(asdict(row))
        self.execute(
            "INSERT INTO links (id, source_id, type, target, created_at, written_by, revision) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            tuple(asdict(row).values()),
        )

    def drop_link(self, link_id: str) -> None:
        self._drop_links("id = ?", (link_id,))

    def _drop_links(self, where: str, args: tuple[Any, ...]) -> None:
        if self.journal is not None:
            self.journal.dropped += [asdict(link) for link in self._links(where, args)]
        self.execute(f"DELETE FROM links WHERE {where}", args)

    def drop_supersedes_to(self, target: str) -> None:
        """Drop the `supersedes` links to `target`: it is superseded by none of them now."""
        self._drop_links("type = 'supersedes' AND target = ?", (target,))

    # -- saved views, pins and Recent -----------------------------------------------------------

    def views(self) -> list[ViewRow]:
        """The saved views by name, the pinned ones first."""
        return self.query("SELECT * FROM views ORDER BY pinned DESC, name", row=ViewRow)

    def view(self, name: str) -> ViewRow | None:
        return self.one("SELECT * FROM views WHERE name = ?", (name,), row=ViewRow)

    def add_view(self, row: ViewRow) -> None:
        self._add("views", asdict(row))

    def change_view(self, view_id: str, **changes: Any) -> None:
        sets = ", ".join(f"{column} = ?" for column in changes)
        self.execute(
            f"UPDATE views SET {sets}, updated_at = ? WHERE id = ?",
            (*changes.values(), now(), view_id),
        )

    def drop_view(self, view_id: str) -> None:
        self.execute("DELETE FROM views WHERE id = ?", (view_id,))

    def pages(self, of: PageList) -> list[PageRow]:
        """The pins in their order; Recent the newest first: not by its time, nor by its id,
        which has the time in front, as the clock may have been put back."""
        order = "place" if of == "pin" else "rowid DESC"
        return self.query(
            f"SELECT * FROM pages WHERE list = ? ORDER BY {order}", (of,), row=PageRow
        )

    def pin(self, key: str) -> PageRow | None:
        """The pin of `key`: an artifact's id, or an address."""
        return self.one(f"{OF_PAGE} AND list = 'pin'", (key,), row=PageRow)

    def visits(self, key: str) -> list[PageRow]:
        """`key` in Recent, once for each day."""
        return self.query(f"{OF_PAGE} AND list = 'recent'", (key,), row=PageRow)

    def add_page(self, row: PageRow) -> None:
        self._add("pages", asdict(row))

    def change_page(self, page_id: str, **changes: Any) -> None:
        sets = ", ".join(f"{column} = ?" for column in changes)
        self.execute(f"UPDATE pages SET {sets} WHERE id = ?", (*changes.values(), page_id))

    def drop_page(self, page_id: str) -> None:
        self.execute("DELETE FROM pages WHERE id = ?", (page_id,))

    def keep_recent(self, most: int) -> None:
        """Keep only the newest `most` of Recent."""
        self.execute(
            "DELETE FROM pages WHERE list = 'recent' AND id NOT IN "
            "(SELECT id FROM pages WHERE list = 'recent' ORDER BY rowid DESC LIMIT ?)",
            (most,),
        )

    def _add(self, table: str, values: dict[str, Any]) -> None:
        marks = ", ".join("?" * len(values))
        self.execute(
            f"INSERT INTO {table} ({', '.join(values)}) VALUES ({marks})", tuple(values.values())
        )

    # -- what was typed and is not saved --------------------------------------------------------

    def draft(self, save: str, of: str) -> DraftRow:
        """The draft for `save` of an artifact, or of none yet; one that was never typed is as one
        that was dropped."""
        found = self.one("SELECT * FROM drafts WHERE save = ? AND of = ?", (save, of))
        return DraftRow(save=save, of=of) if found is None else self._draft(found)

    def draft_named(self, save: str, name: str) -> DraftRow | None:
        """The last draft for `save` whose `was` says `name`: what its thing was called then."""
        found = self.one(
            "SELECT * FROM drafts WHERE save = ? AND texts IS NOT NULL "
            "AND EXISTS (SELECT 1 FROM json_each(was) WHERE value = ?) ORDER BY typed_at DESC",
            (save, name),
        )
        return None if found is None else self._draft(found)

    def drafts(self, save: str) -> list[DraftRow]:
        """Every draft there is for `save`, the first typed first."""
        rows = self.query(
            "SELECT * FROM drafts WHERE save = ? AND texts IS NOT NULL ORDER BY typed_at, rowid",
            (save,),
        )
        return [self._draft(row) for row in rows]

    def _draft(self, found: Row) -> DraftRow:
        texts, was = (None if found[k] is None else json.loads(found[k]) for k in ("texts", "was"))
        return DraftRow(**{**found, "texts": texts, "was": was})

    def put_draft(
        self,
        row: DraftRow,
        texts: Texts | None,
        was: Texts | None,
        writer: str | None,
        number: int | None,
        run_id: str | None = None,
    ) -> None:
        """Make `texts` the draft in the place of `row`, or drop it (None); `run_id` is saving
        them. Run it in the transaction that read `row`. When one who names no writer drops it, the
        last one stays known: an older text of its may still come."""
        if texts is None and writer is None:
            writer, number = row.writer, row.number
        changed = texts != row.texts
        at = row.typed_at if not changed else None if texts is None else now()
        told = [None if one is None else json.dumps(one) for one in (texts, was)]
        self.execute(
            "INSERT OR REPLACE INTO drafts "
            "(save, of, edit, writer, number, typed_at, texts, was, run_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row.save, row.of, row.edit + changed, writer, number, at, *told, run_id),
        )

    def has_draft(self, artifact_id: str) -> bool:
        sql = "SELECT 1 FROM drafts WHERE of = ? AND texts IS NOT NULL"
        return self.one(sql, (artifact_id,)) is not None

    # -- how the console's screens were left ----------------------------------------------------

    def screen(self, name: str) -> dict[str, str]:
        """What a screen was left with, by the names of its filters; nothing: at its default."""
        found = self.one("SELECT kept FROM screens WHERE screen = ?", (name,))
        return {} if found is None else json.loads(found["kept"])

    def screens(self) -> int:
        """How many screens are kept."""
        return int(self.query("SELECT count(*) AS n FROM screens")[0]["n"])

    def put_screen(self, name: str, kept: Mapping[str, str]) -> None:
        if not kept:
            self.execute("DELETE FROM screens WHERE screen = ?", (name,))
            return
        self.execute(
            "INSERT OR REPLACE INTO screens (screen, kept, updated_at) VALUES (?, ?, ?)",
            (name, json.dumps(kept, ensure_ascii=False), now()),
        )

    # -- the owner's last changes, for undo -----------------------------------------------------

    def carry_over(self, today: Self | None) -> None:
        """No change made before a restore can be undone after it: what one replaced is kept for
        an hour, and not for as long as a backup. The drafts are the backup's: a page may still
        have a text of today's, and none of them follows the restored one, whoever typed it
        (`writer`), nor was made from it (`edit` counts on from the higher one)."""
        with self.transaction():
            self.execute("DELETE FROM changes")
            self.execute("UPDATE drafts SET writer = NULL, number = NULL")
            theirs = today.query("SELECT save, of, edit FROM drafts") if today is not None else ()
            for row in theirs:
                self.execute(
                    "INSERT INTO drafts (save, of, edit) VALUES (?, ?, ?) ON CONFLICT (save, of) "
                    "DO UPDATE SET edit = max(edit, excluded.edit)",
                    (row["save"], row["of"], row["edit"]),
                )
            self.execute("UPDATE drafts SET edit = edit + 1")

    def keep_change(self, run_id: str, operation: str, artifact: str, what: Journal) -> None:
        """Keep what a change replaced, and drop the oldest past `CHANGES_KEPT`."""
        self.execute(
            "INSERT INTO changes (run_id, operation, artifact, made_at, what) "
            "VALUES (?, ?, ?, ?, ?)",
            (run_id, operation, artifact, now(), json.dumps(asdict(what))),
        )
        self.execute(
            "DELETE FROM changes WHERE run_id NOT IN "
            "(SELECT run_id FROM changes ORDER BY rowid DESC LIMIT ?)",  # as `pages` are
            (CHANGES_KEPT,),
        )

    def forget_changes(self) -> None:
        """Erase the changes that can't be undone any more, as what they replaced is kept for
        nothing else. Each call that may write does it: a read writes nothing, and so waits for
        no writer."""
        old = stamp(ages.now() - UNDO_FOR)
        self.execute("DELETE FROM changes WHERE made_at <= ?", (old,))

    def kept_change(self, run_id: str) -> ChangeRow | None:
        return self.one("SELECT * FROM changes WHERE run_id = ?", (run_id,), row=ChangeRow)

    def kept_changes(self) -> list[ChangeRow]:
        """Those that can be undone, the newest first: older ones stay until the next call that
        may write (`forget_changes`), so their hour is looked at too."""
        sql = "SELECT * FROM changes WHERE made_at > ? ORDER BY rowid DESC"
        return self.query(sql, (stamp(ages.now() - UNDO_FOR),), row=ChangeRow)

    def drop_change(self, run_id: str) -> None:
        self.execute("DELETE FROM changes WHERE run_id = ?", (run_id,))
