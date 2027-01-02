"""`DocsCatalog`: a level's documents (`catalogs/docs.sqlite`), each one's Markdown a row per
version (ADR 0003), readable with any SQLite tool.

A document is kept under its artifact's id. Its title, kind, stage, tags, description and status
are the artifact's and are not repeated here, so the two never disagree. What is here: the text
of each version, the one draft, the fields of its kind that the artifact doesn't keep, and since
when it is in the trash.

A document's *current text* is its draft's, or its last version's when it has no draft. `edit`
counts the times the current text changed: a caller that writes says which edit it made its text
from (`base`), so one that never saw the newest text can't put its own in its place unnoticed.
`writer` and `number` are who wrote the current text and which of its texts that was: one that
arrives after a later one is late, and is dropped (`toft_docs.writing`).

What is searched, and what is linked, is each document's *last version*, never its draft: a page
sends a draft every two seconds, and that stays a change of one row. Both are written with the
version, in its transaction (`left` says what that leaves to be done outside it):

- the search index holds the words of it, under its document's rowid, and reads the text itself
  from `last_texts`, so no text is kept twice. It is two FTS5 tables: `documents_words` has the
  words without their marks, which finds them, and `documents_marks` has them as they are written,
  which only says what comes first. A version is kept also when the index is broken: `docs.doctor`
  makes it again;
- `mentions` has a row for each thing a `[[link]]` or `![[link]]` of it can mean (`names_in`; its
  `target` is the link's, or the whole `![[link]]`): which documents
  say a name is asked there, and what a text links to is known without reading it again.

`renamings` holds, for each document whose text a rename changes, the targets it changes: until that
is done (`edit`: the edit it made), so that one that stops halfway goes on, and for a day after, so
that a page that was typing meanwhile has the names changed in its text too (`toft_docs.renaming`).

`daily_logs` says which document is a day's log: one a day, whatever its title is by now. A
document that is deleted for good takes its day's row with it, and one in the trash keeps it, until
that day's log is made again. `answered` is whether the owner said what to carry over into it.

`carried` says which lines were put into a document, and taken out again (`undoes`, by its run),
each with the edit that made: for Undo, and so that a text which was typed meanwhile gets the same
(`toft_docs.carrying`). It has none of their words: they are in the version, from character `at`
on.

`designs` and `design_lines` hold what the owner agreed on about a design, beside its text: which
template it was made of, which version is its baseline, and its review checklist, a copy of the
template's with the lines added since (`toft_docs.designs`). A design with no row there was made
without them; it has the first template's, none ticked. `design_numbers` has the highest number a
design ever gave a line: none is given twice, so a page or a script that names one never means
another. `design_changes` holds what the last changes of these replaced, for Undo.
`library_files` has the library's files (`toft_docs.library_catalog`): not their bytes, which are
files of the module's own scope. `starts` has the projects that are being started from designs, and
those that can be taken back (`toft_docs.starts_catalog`). The level's own templates, and what the
owner says of an artifact beside its text, are in `toft_docs.templates_catalog`.

`places` has where the cursor of a document was last on its page: a line and a letter of it, and
nothing of what stands there.

Each text is the last column of its table: SQLite keeps a long one apart from its row, and reads
none of it for a statement that names only the columns before it."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Self

from toft.core.errors import HandlerError
from toft.core.mentions import SHOWS, mentions_in, readings, shown_as
from toft.core.names import same_name_key
from toft.core.search import (
    INDEX_STALE,
    IndexedCatalog,
    SearchIndex,
    Typed,
    fts_query,
    index_text,
    search_words,
)
from toft_docs.library_catalog import MIGRATION as LIBRARY_FILES
from toft_docs.library_catalog import LibraryTable
from toft_docs.starts_catalog import MIGRATION as STARTS
from toft_docs.starts_catalog import StartsTable
from toft_docs.templates_catalog import KEPT_IN_ORDER, TemplatesTable, next_of
from toft_docs.templates_catalog import MIGRATION as TEMPLATES

SEARCH = "documents_words"
MARKS = "documents_marks"
_WORDS = {SEARCH: ("words", index_text("?1")), MARKS: ("text", "?1")}  # what each holds of a text
WITHOUT_MARKS = 7  # the migration that made it find a word without its marks
INDEX = SearchIndex(
    name=SEARCH,
    before="documents_search",
    since=WITHOUT_MARKS,
    marks=MARKS,
    what="the documents",
    # Made empty: FTS5's own 'rebuild' stops at the first text it can't read. The column is no
    # longer called `text`: a toft that opened the catalog before migration 7 can't put words
    # with their marks there, and keeps its version without the index.
    statements=(
        f"""CREATE VIRTUAL TABLE {SEARCH} USING fts5(words, content = 'last_words',
            content_rowid = 'num', tokenize = 'unicode61 remove_diacritics 2')""",
        f"""CREATE VIRTUAL TABLE {MARKS} USING fts5(text, content = 'last_texts',
            content_rowid = 'num', detail = none, columnsize = 0,
            tokenize = 'unicode61 remove_diacritics 0')""",
    ),
    repair="toft docs doctor --repair",
    personal_repair="toft --tenant personal docs doctor --repair",
    copied=False,
)
# how reading a text fails when a page of it is damaged, or holds other bytes than text; the first
# when the search index is broken too, or not there yet
UNREADABLE = frozenset({INDEX_STALE, "CATALOG_CORRUPT", "CATALOG_STATEMENT_FAILED"})
# how a statement fails when the search index alone is broken: SQLite has no one code for it
_INDEX_FAILS = UNREADABLE | {"CATALOG_CONSTRAINT"}
type Rank = tuple[bool, float]  # whether it lacks the marks that were typed, and FTS5's own
MOST_NAMES = 5000  # rows of `mentions` a document has: what is linked after them is not

# A row put there by another program, with a list where the fields go, would break what reads it.
# So STRICT and these CHECKs; one that got past them (a damaged file) is read as if it had none,
# and `docs.doctor` finds it (`damaged`).
_FIELDS_OK = "CASE WHEN json_valid(fields) THEN json_type(fields) = 'object' ELSE FALSE END"
_TRASHED_OK = """(trashed_at IS NULL OR (trashed_at LIKE '____-__-__T__:__:__%+00:00'
    AND datetime(trashed_at) IS NOT NULL))"""
_PAST = f"trashed_at <= ? AND {_TRASHED_OK}"
MIGRATIONS = (
    f"""
    CREATE TABLE documents (
        id TEXT NOT NULL PRIMARY KEY,
        fields TEXT NOT NULL DEFAULT '{{}}' CHECK ({_FIELDS_OK}),
        edit INTEGER NOT NULL DEFAULT 1 CHECK (edit > 0),
        writer TEXT,
        number INTEGER,
        trashed_at TEXT CHECK ({_TRASHED_OK}),
        CHECK ((writer IS NULL) = (number IS NULL))
    ) STRICT;
    CREATE INDEX documents_trashed ON documents (trashed_at) WHERE trashed_at IS NOT NULL;
    CREATE TABLE versions (
        document_id TEXT NOT NULL REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        version INTEGER NOT NULL CHECK (version > 0),
        name TEXT,
        saved_at TEXT NOT NULL,
        bytes INTEGER NOT NULL CHECK (bytes >= 0),
        added INTEGER NOT NULL,
        removed INTEGER NOT NULL,
        text TEXT NOT NULL,
        PRIMARY KEY (document_id, version)
    ) STRICT;
    CREATE TABLE drafts (
        document_id TEXT NOT NULL PRIMARY KEY
            REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        saved_at TEXT NOT NULL,
        bytes INTEGER NOT NULL CHECK (bytes >= 0),
        text TEXT NOT NULL
    ) STRICT;
    """,
    # 2: the search index over each last version, the names it mentions, and what a rename changes.
    # `DocsCatalog.migrated` fills the first two.
    ";\n".join(
        (
            """
    CREATE VIEW last_texts AS SELECT d.rowid AS num, v.text AS text FROM documents d
        JOIN versions v ON v.document_id = d.id AND v.version = (
            SELECT max(version) FROM versions WHERE document_id = d.id)""",
            """CREATE VIRTUAL TABLE documents_search USING fts5(text, content = 'last_texts',
            content_rowid = 'num', tokenize = 'unicode61 remove_diacritics 2')""",
            """
    CREATE TABLE mentions (
        document_id TEXT NOT NULL REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        target TEXT NOT NULL,
        name_key TEXT NOT NULL,
        PRIMARY KEY (document_id, target, name_key)
    ) STRICT, WITHOUT ROWID;
    CREATE INDEX mentions_named ON mentions (name_key)""",
            """
    CREATE TABLE renamings (
        document_id TEXT NOT NULL REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        change TEXT NOT NULL,
        renamed TEXT NOT NULL,
        title TEXT NOT NULL,
        targets TEXT NOT NULL CHECK (json_valid(targets)),
        was_edit INTEGER NOT NULL,
        begun_at TEXT NOT NULL,
        stopped INTEGER NOT NULL DEFAULT 0,
        edit INTEGER,
        PRIMARY KEY (document_id, change)
    ) STRICT, WITHOUT ROWID;
    CREATE INDEX renamings_left ON renamings (change) WHERE edit IS NULL""",
        )
    ),
    # 3: the document that is each day's log (`toft_docs.daily`), and the lines carried over into it
    # (`toft_docs.carrying`)
    """
    CREATE TABLE daily_logs (
        day TEXT NOT NULL PRIMARY KEY CHECK (day IS date(day)),
        document_id TEXT NOT NULL UNIQUE
            REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        answered INTEGER NOT NULL DEFAULT 0 CHECK (answered IN (0, 1))
    ) STRICT;
    CREATE TABLE carried (
        document_id TEXT NOT NULL REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        edit INTEGER NOT NULL,
        run_id TEXT NOT NULL,
        undoes TEXT,
        version INTEGER NOT NULL,
        at INTEGER NOT NULL,
        length INTEGER NOT NULL CHECK (length > 0),
        made_at TEXT NOT NULL,
        PRIMARY KEY (document_id, edit)
    ) STRICT, WITHOUT ROWID;
    CREATE UNIQUE INDEX carried_run ON carried (run_id);
    """,
    # 4: a design's template, baseline and review checklist, and what Undo takes back of them
    # (`toft_docs.designs`)
    """
    CREATE TABLE designs (
        document_id TEXT NOT NULL PRIMARY KEY
            REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        template TEXT NOT NULL,
        baseline INTEGER CHECK (baseline > 0),
        baseline_at TEXT,
        CHECK ((baseline IS NULL) = (baseline_at IS NULL))
    ) STRICT;
    CREATE TABLE design_lines (
        document_id TEXT NOT NULL REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        line INTEGER NOT NULL CHECK (line > 0),
        topic TEXT NOT NULL,
        text TEXT NOT NULL,
        own INTEGER NOT NULL DEFAULT 0 CHECK (own IN (0, 1)),
        ticked_at TEXT,
        PRIMARY KEY (document_id, line)
    ) STRICT, WITHOUT ROWID;
    CREATE TABLE design_numbers (
        document_id TEXT NOT NULL PRIMARY KEY
            REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        last INTEGER NOT NULL
    ) STRICT;
    CREATE TABLE design_changes (
        run_id TEXT NOT NULL PRIMARY KEY,
        document_id TEXT NOT NULL REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        operation TEXT NOT NULL,
        line INTEGER,
        was TEXT NOT NULL CHECK (json_valid(was)),
        became TEXT NOT NULL CHECK (json_valid(became)),
        made_at TEXT NOT NULL
    ) STRICT, WITHOUT ROWID;
    """,
    # 5: the files of the library (`toft_docs.library_catalog`)
    LIBRARY_FILES,
    # 6: the projects that are being started from designs (`toft_docs.starts_catalog`)
    STARTS,
    # 7: a search index that finds a word without its marks (`index_text`), and one that has them;
    # both are made from the texts by `IndexedCatalog.migrated`
    f"CREATE VIEW last_words AS SELECT num, {index_text('text')} AS words FROM last_texts",
    # 8: where the cursor of a document was last
    """
    CREATE TABLE places (
        document_id TEXT NOT NULL PRIMARY KEY
            REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        line INTEGER NOT NULL CHECK (line > 0),
        letter INTEGER NOT NULL CHECK (letter >= 0)
    ) STRICT, WITHOUT ROWID;
    """,
    # 9: the level's own templates, and what is still right (`toft_docs.templates_catalog`)
    TEMPLATES,
    # 10: which of the changes that are kept for Undo came after another
    KEPT_IN_ORDER,
)
WORDS_IN = 2  # the migrations that read the documents made before (`DocsCatalog.migrated`)
LIBRARY_IN = MIGRATIONS.index(LIBRARY_FILES) + 1
_ADD_WORDS_BEFORE = (  # migration 2's
    "INSERT INTO documents_search (rowid, text) SELECT rowid, ? FROM documents WHERE id = ?"
)


def _add_words(name: str) -> str:
    """No `INSERT ... SELECT`: before each of those, SQLite has every FTS5 table write what it holds
    in memory, and to index many texts takes three times as long."""
    column, words = _WORDS[name]
    return f"INSERT INTO {name} (rowid, {column}) VALUES (?2, {words})"


_ROW = """d.id, d.fields, d.edit, d.writer, d.number, d.trashed_at,
    (SELECT max(version) FROM versions v WHERE v.document_id = d.id) AS latest,
    r.saved_at AS draft_at"""
_TEXT = """coalesce(r.text, (SELECT v.text FROM versions v WHERE v.document_id = d.id
    ORDER BY v.version DESC LIMIT 1)) AS text"""
_FROM = """FROM documents d LEFT JOIN drafts r ON r.document_id = d.id
    WHERE EXISTS (SELECT 1 FROM versions v WHERE v.document_id = d.id)"""
_DOCUMENT = f"SELECT {_ROW} {_FROM}"
_VERSION = "version, name, saved_at, bytes, added, removed"
_RENAMING = "document_id, change, renamed, title, targets, was_edit, begun_at, stopped, edit"
# another program may have deleted a document and left its day's row: that day has no log
_LOGS = """SELECT l.day, l.document_id, l.answered, d.trashed_at FROM daily_logs l
    JOIN documents d ON d.id = l.document_id
    WHERE EXISTS (SELECT 1 FROM versions v WHERE v.document_id = d.id)"""

_DESIGN = """SELECT g.document_id, g.template, g.template_version,
        v.version AS baseline, v.name AS baseline_name,
        v.saved_at AS baseline_saved_at, g.baseline_at,
        (SELECT count(*) FROM versions a WHERE a.document_id = g.document_id
            AND a.version > v.version) AS since,
        (SELECT count(*) FROM design_lines l WHERE l.document_id = g.document_id) AS lines,
        (SELECT count(ticked_at) FROM design_lines l WHERE l.document_id = g.document_id) AS ticked
    FROM designs g LEFT JOIN versions v
        ON v.document_id = g.document_id AND v.version = g.baseline"""


@dataclass(frozen=True, kw_only=True)
class DocumentRow:
    """A document as the docs catalog keeps it: `latest` is its last version's number, and
    `draft_at` when its draft was written (None: it has none). One without a version has no row
    here: it is a document with no text."""

    id: str
    fields: Mapping[str, str]
    edit: int
    writer: str | None
    number: int | None
    trashed_at: str | None
    latest: int
    draft_at: str | None


@dataclass(frozen=True)
class Current:
    """A document and the text it holds at that moment."""

    row: DocumentRow
    text: str


@dataclass(frozen=True, kw_only=True)
class VersionRow:
    """A version of a document, without its text: `added` and `removed` count the lines that
    changed since the one before it (none for the first)."""

    version: int
    name: str | None
    saved_at: str
    bytes: int
    added: int
    removed: int


@dataclass(frozen=True, kw_only=True)
class WrittenRow:
    """What was kept of a document between two moments: how many versions, the `first` and the
    `last` of them (0 for none), whether its draft was typed then, and when the last of it was."""

    id: str
    versions: int
    first: int
    last: int
    draft: int
    at: str


@dataclass(frozen=True, kw_only=True)
class DayRow:
    """A day's log: its document, whether the owner said what to carry over into it, and since
    when it is in the trash."""

    day: str
    document_id: str
    answered: int
    trashed_at: str | None


@dataclass(frozen=True, kw_only=True)
class CarriedRow:
    """The lines that run `run_id` put into a document, or took out again (`undoes`: the run that
    had put them there), in edit `edit` of it: `length` characters of version `version`, from the
    one at `at` on."""

    document_id: str
    edit: int
    run_id: str
    undoes: str | None
    version: int
    at: int
    length: int
    made_at: str


@dataclass(frozen=True, kw_only=True)
class DesignRow:
    """What is kept of a design beside its text: its template's name (`template_version`: the
    version of the level's own that it was made of; None: the built-in one), the version that is
    its baseline (when it was kept, its name, since when it is that, and how many came `since`),
    and how many lines its checklist has, and how many of them are ticked."""

    document_id: str
    template: str
    template_version: int | None = None
    baseline: int | None = None
    baseline_name: str | None = None
    baseline_saved_at: str | None = None
    baseline_at: str | None = None
    since: int = 0
    lines: int = 0
    ticked: int = 0


@dataclass(frozen=True, kw_only=True)
class LineRow:
    """A line of a design's review checklist: its number, which it keeps, the topic it stands
    under, whether it was added to this design alone, and since when it is ticked."""

    line: int
    topic: str
    text: str
    own: bool = False
    ticked_at: str | None = None


@dataclass(frozen=True, kw_only=True)
class DesignChange:
    """What a run replaced of a design: the line `line` of its checklist, or its baseline (None).
    Each is what the catalog holds of it (`DocsCatalog.held_of`), before the run and after it."""

    run_id: str
    document_id: str
    operation: str
    line: int | None
    was: Any
    became: Any
    made_at: str
    came: int = 0  # the catalog's, as `KeptChange.came`


def _design_line(*, own: int, **columns: Any) -> LineRow:
    return LineRow(own=bool(own), **columns)


def _design_change(*, was: str, became: str, **columns: Any) -> DesignChange:
    return DesignChange(was=json.loads(was), became=json.loads(became), **columns)


@dataclass(frozen=True)
class Damaged:
    """A document whose row holds what toft can't read: its kind's fields, or since when it is in
    the trash."""

    id: str
    fields: bool
    trashed_at: bool


@dataclass
class Left:
    """What the versions kept through an open catalog leave to be done, or said, once it is closed:
    the documents whose text has a link, or had one until then; the titles that documents got or
    gave up (`toft_docs.titles`); whether the search index could not take a version; and whether one
    has more links than are kept."""

    linked: set[str] = field(default_factory=set)
    titles: set[str] = field(default_factory=set)
    index_broken: bool = False
    names_left_out: bool = False


@dataclass(frozen=True, kw_only=True)
class Renaming:
    """What a rename changes in one document's text: each target that named the renamed one, with
    what it says instead, in the edit of the text that was looked at (`was_edit`). `edit` is the
    edit it made (None: it is not done), and `stopped` whether the call that began it said that it
    left it so."""

    document_id: str
    change: str
    renamed: str
    title: str
    targets: Mapping[str, str]
    was_edit: int
    begun_at: str
    stopped: bool
    edit: int | None


def _renaming(*, targets: str, stopped: int, **columns: Any) -> Renaming:
    return Renaming(targets=json.loads(targets), stopped=bool(stopped), **columns)


def _document(*, fields: str, **columns: Any) -> DocumentRow:
    try:
        read = json.loads(fields)
    except ValueError:
        read = None
    return DocumentRow(fields=read if isinstance(read, dict) else {}, **columns)


def _current(*, text: str, **row: Any) -> Current:
    return Current(_document(**row), text)


def size(text: str) -> int:
    """A text's length in UTF-8, as the catalog's `bytes` count it."""
    return len(text.encode("utf-8"))


@dataclass(frozen=True)
class Names:
    """What the links of a text name: each one (`Mention.link`) with the names it can mean, in any
    case, and whether there were more than `MOST_NAMES`."""

    rows: list[tuple[str, str]]
    left_out: bool = False

    @property
    def targets(self) -> list[str]:
        return list(dict(self.rows))


def names_in(text: str) -> Names:
    rows: list[tuple[str, str]] = []
    seen = set()
    for one in mentions_in(text):
        if one.link in seen:
            continue
        seen.add(one.link)
        keys = {same_name_key(reading.name) for reading in readings(one.link)}
        if len(rows) + len(keys) > MOST_NAMES:
            return Names(rows, left_out=True)
        rows += [(one.link, key) for key in sorted(keys)]
    return Names(rows)


def unless_damaged[T](read: Callable[[], T]) -> T | None:
    """What `read` gives, or None when it can't be read: a page of the file is damaged. One text
    that is hides no other, and stops nothing that is done with the others."""
    try:
        return read()
    except HandlerError as exc:
        if exc.code not in UNREADABLE:
            raise
        return None


class DocsCatalog(LibraryTable, StartsTable, TemplatesTable, IndexedCatalog):
    NAME = "docs"
    MIGRATIONS = MIGRATIONS
    INDEX = INDEX
    SECURE_DELETE = True  # a document deleted for good leaves no text in the file's free pages

    def __init__(self, path: Path, *, read_only: bool = False) -> None:
        super().__init__(path, read_only=read_only)
        self.left = Left()

    def migrated(self, version: int) -> None:
        """For the documents made before: their words, and the names they mention; and what they
        show, which was kept as if they named it, also by a rename that is not done yet."""
        super().migrated(version)
        made_before = "SELECT 1 AS one FROM documents LIMIT 1"
        if version not in (WORDS_IN, LIBRARY_IN) or self.one(made_before) is None:
            return
        for one in self.renamings("TRUE") if version == LIBRARY_IN else ():
            shown = {shown_as(old): shown_as(new) for old, new in one.targets.items()}
            self._set_targets(one, one.targets | shown)
        for id_, text in self.last_texts():
            if version == WORDS_IN:
                self.execute(_ADD_WORDS_BEFORE, (text, id_))
            if version == WORDS_IN or SHOWS in text:
                self._put_names(id_, names_in(text))

    # -- reads -------------------------------------------------------------------------------

    def document(self, id_: str) -> DocumentRow | None:
        return self.one(f"{_DOCUMENT} AND d.id = ?", (id_,), row=_document)

    def documents(self, ids: Collection[str]) -> dict[str, DocumentRow]:
        """Those of `ids` there are, by their id."""
        sql = f"{_DOCUMENT} AND d.id IN (SELECT value FROM json_each(?))"
        return {d.id: d for d in self.query(sql, (json.dumps(list(ids)),), row=_document)}

    def trashed(self) -> dict[str, str]:
        """The documents in the trash, each with since when."""
        sql = "SELECT id, trashed_at FROM documents WHERE trashed_at IS NOT NULL"
        return {r["id"]: r["trashed_at"] for r in self.query(sql)}

    def trashed_before(self, at: str) -> list[str]:
        """The documents that were in the trash by `at`; none whose date can't be read."""
        return [r["id"] for r in self.query(f"SELECT id FROM documents WHERE {_PAST}", (at,))]

    def was_trashed_before(self, id_: str, at: str) -> bool:
        """Whether `trashed_before` still says so of one."""
        sql = f"SELECT id FROM documents WHERE {_PAST} AND id = ?"
        return self.one(sql, (at, id_)) is not None

    def damaged(self) -> list[Damaged]:
        sql = f"""SELECT id, {_FIELDS_OK} AS fields, {_TRASHED_OK} AS trashed_at FROM documents
            WHERE NOT ({_FIELDS_OK} AND {_TRASHED_OK})"""
        return [Damaged(r["id"], not r["fields"], not r["trashed_at"]) for r in self.query(sql)]

    def ids(self) -> list[str]:
        """The documents with a text."""
        return [r["id"] for r in self.query("SELECT DISTINCT document_id AS id FROM versions")]

    def text(self, id_: str, version: int) -> str | None:
        """Version `version`'s text, or None when there is none (nor could be: SQLite's
        numbers end)."""
        if not 0 < version < 2**63:
            return None
        sql = "SELECT text FROM versions WHERE document_id = ? AND version = ?"
        row = self.one(sql, (id_, version))
        return None if row is None else row["text"]

    def last_text(self, id_: str) -> str | None:
        """The text of the document's last version: what is searched and linked."""
        row = self.one(
            "SELECT text FROM last_texts WHERE num = (SELECT rowid FROM documents WHERE id = ?)",
            (id_,),
        )
        return None if row is None else row["text"]

    def last(self, id_: str) -> tuple[int, str] | None:
        """The document's last version, its number and its text; None when it can't be read."""
        sql = (
            "SELECT version, text FROM versions WHERE document_id = ? ORDER BY version DESC LIMIT 1"
        )
        row = unless_damaged(lambda: self.one(sql, (id_,)))
        return None if row is None else (row["version"], row["text"])

    def last_texts(self) -> Iterator[tuple[str, str]]:
        """Each document's last version, but for one that can't be read, as they are without the
        transaction that is open here: it goes on when one is damaged."""
        with self.beside() as cat:
            for id_ in unless_damaged(cat.ids) or ():
                if (last := cat.last(id_)) is not None:
                    yield id_, last[1]

    def unreadable(self) -> list[str]:
        """The documents whose last version can't be read: a page of the file is damaged."""
        return sorted(set(self.ids()).difference(id_ for id_, _ in self.last_texts()))

    def matching(self, query: str, typed: Typed) -> list[tuple[str, Rank]]:
        """The documents whose last version an FTS5 `query` matches, but for those in the trash,
        each with its rank (lower is better), the best first: before all, those that have the
        marks that were `typed`. What only orders costs no answer: with nothing to be had from
        its index, which is broken, or knows a letter less, the best alone come first."""
        if typed:
            try:
                return self.sure(self._ranked(query, typed), typed)
            except HandlerError as exc:
                if exc.code not in _INDEX_FAILS:
                    raise
        return self.sure(self._ranked(query), typed)

    def _ranked(self, query: str, typed: Typed | None = None) -> list[tuple[str, Rank]]:
        others, asked = "0", ()
        if typed is not None:
            others = f"d.rowid NOT IN (SELECT rowid FROM {MARKS} WHERE {MARKS} MATCH ?)"
            asked = (typed.query,)
        rows = self.query(
            f"SELECT d.id, {others} AS others, bm25({SEARCH}) AS rank FROM {SEARCH} "
            f"JOIN documents d ON d.rowid = {SEARCH}.rowid "
            f"WHERE {SEARCH} MATCH ? AND d.trashed_at IS NULL ORDER BY others, rank, d.id DESC",
            (*asked, query),
        )
        return [(r["id"], (bool(r["others"]), r["rank"])) for r in rows]

    def may_say(self, words: str) -> list[str]:
        """The documents, but for those in the trash, that may have all of these words in their text
        as it is now, the last changed first: those whose last version has them, and each that has
        a draft, which no index holds."""
        query = fts_query(words, words)
        rows = self.query(
            f"SELECT d.id {_FROM} AND d.trashed_at IS NULL AND (r.document_id IS NOT NULL "
            f"OR d.rowid IN (SELECT rowid FROM {SEARCH} WHERE {SEARCH} MATCH ?)) "
            "ORDER BY coalesce(r.saved_at, (SELECT v.saved_at FROM versions v "
            "WHERE v.document_id = d.id ORDER BY v.version DESC LIMIT 1)) DESC, d.id DESC",
            (query,),
        )
        return self.sure([r["id"] for r in rows], Typed(search_words(words, words)))

    def targets(self, ids: Collection[str]) -> dict[str, list[str]]:
        """What the links of these documents say, for each of them there is."""
        found: dict[str, list[str]] = {}
        for r in self.query(
            "SELECT DISTINCT d.id, m.target FROM documents d "
            "LEFT JOIN mentions m ON m.document_id = d.id "
            "WHERE d.id IN (SELECT value FROM json_each(?)) ORDER BY d.id, m.target",
            (json.dumps(list(ids)),),
        ):
            found.setdefault(r["id"], []).extend([] if r["target"] is None else [r["target"]])
        return found

    def names_kept(self, id_: str) -> set[tuple[str, str]]:
        """What `mentions` holds of a document (`Names.rows`)."""
        sql = "SELECT target, name_key FROM mentions WHERE document_id = ?"
        return {(r["target"], r["name_key"]) for r in self.query(sql, (id_,))}

    def mentioning(self, names: Collection[str]) -> list[str]:
        """The documents that have a link which can mean one of these names, in any case."""
        keys = json.dumps([same_name_key(name) for name in names])
        sql = "SELECT DISTINCT document_id AS id FROM mentions WHERE name_key IN "
        rows = self.query(f"{sql} (SELECT value FROM json_each(?)) ORDER BY id", (keys,))
        return [r["id"] for r in rows]

    def drafts(self) -> list[str]:
        """The documents that have a draft."""
        return [r["id"] for r in self.query("SELECT document_id AS id FROM drafts")]

    def current(self, id_: str) -> Current | None:
        """The document with its current text: its draft's, or its last version's. One statement
        reads both, so they are of one moment: between two, a save elsewhere could make the
        draft a version, and the text before it would pass for the one this `edit` has."""
        sql = f"SELECT {_ROW}, {_TEXT} {_FROM} AND d.id = ?"
        return self.one(sql, (id_,), row=_current)

    def may_ask(self) -> list[tuple[str, str]]:
        """The id and the current text of each document, but for those in the trash, that may have
        an open question: it says the word, and has a box that is not ticked."""
        sql = f"""SELECT id, text FROM (SELECT d.id, {_TEXT} {_FROM} AND d.trashed_at IS NULL)
            WHERE instr(text, '[ ]') > 0 AND text LIKE '%questions%'"""
        return [(r["id"], r["text"]) for r in self.query(sql)]

    def drafts_since(self, after: str) -> set[str]:
        """The documents with a draft that was typed in after that moment."""
        sql = "SELECT document_id AS id FROM drafts WHERE saved_at > ?"
        return {r["id"] for r in self.query(sql, (after,))}

    def logs(self) -> dict[str, str]:
        """The day of every document that is a daily log, by its id; none in the trash."""
        rows = self.query(f"{_LOGS} AND d.trashed_at IS NULL", row=DayRow)
        return {row.document_id: row.day for row in rows}

    def version(self, id_: str, version: int) -> VersionRow | None:
        if not 0 < version < 2**63:
            return None
        sql = f"SELECT {_VERSION} FROM versions WHERE document_id = ? AND version = ?"
        return self.one(sql, (id_, version), row=VersionRow)

    def versions(self, id_: str, limit: int) -> list[VersionRow]:
        """A document's versions, the newest first, up to `limit`."""
        sql = f"SELECT {_VERSION} FROM versions WHERE document_id = ? ORDER BY version DESC LIMIT ?"
        return self.query(sql, (id_, limit), row=VersionRow)

    def count(self, id_: str) -> int:
        row = self.one("SELECT count(*) AS n FROM versions WHERE document_id = ?", (id_,))
        return 0 if row is None else row["n"]

    def log_of(self, day: str) -> DayRow | None:
        """The log of a day, also one in the trash."""
        return self.one(f"{_LOGS} AND l.day = ?", (day,), row=DayRow)

    def day_of(self, id_: str) -> str | None:
        """The day whose log a document is."""
        row = self.one("SELECT day FROM daily_logs WHERE document_id = ?", (id_,))
        return None if row is None else row["day"]

    def logs_between(self, first: str, last: str) -> dict[str, str]:
        """The documents that are the logs of these days, by the day; none in the trash."""
        sql = f"{_LOGS} AND d.trashed_at IS NULL AND l.day BETWEEN ? AND ? ORDER BY l.day"
        return {r.day: r.document_id for r in self.query(sql, (first, last), row=DayRow)}

    def written_between(self, since: str, until: str) -> list[WrittenRow]:
        """The documents that got a version or whose draft was typed from `since` on and before
        `until`, the last one first: none that is in the trash, and none that is a day's log."""
        return self.query(
            """WITH kept AS (
                SELECT document_id, version, 0 AS draft, saved_at FROM versions
                    WHERE saved_at >= ?1 AND saved_at < ?2
                UNION ALL SELECT document_id, NULL, 1, saved_at FROM drafts
                    WHERE saved_at >= ?1 AND saved_at < ?2)
            SELECT d.id, count(k.version) AS versions, ifnull(min(k.version), 0) AS first,
                ifnull(max(k.version), 0) AS last, max(k.draft) AS draft, max(k.saved_at) AS at
            FROM kept k JOIN documents d ON d.id = k.document_id
            WHERE d.trashed_at IS NULL AND d.id NOT IN (SELECT document_id FROM daily_logs)
            GROUP BY d.id ORDER BY at DESC, d.id DESC""",
            (since, until),
            row=WrittenRow,
        )

    def log_beside(self, day: str, *, after: bool) -> DayRow | None:
        """The log of the nearest day after `day`, or before it, that has one; none in the
        trash."""
        beside = "> ? ORDER BY l.day" if after else "< ? ORDER BY l.day DESC"
        sql = f"{_LOGS} AND d.trashed_at IS NULL AND l.day {beside} LIMIT 1"
        return self.one(sql, (day,), row=DayRow)

    def carried_since(self, id_: str, edit: int) -> list[CarriedRow]:
        """What was carried into a document, and out of it, after its edit `edit`, in order."""
        sql = "SELECT * FROM carried WHERE document_id = ? AND edit > ? ORDER BY edit"
        return self.query(sql, (id_, edit), row=CarriedRow)

    def carried_by(self, run_id: str) -> CarriedRow | None:
        """What a run carried over, unless that was undone."""
        return self.one(
            "SELECT * FROM carried WHERE run_id = ? AND undoes IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM carried u WHERE u.undoes = carried.run_id)",
            (run_id,),
            row=CarriedRow,
        )

    def kept_changes(self, after: str) -> list[dict[str, Any]]:
        """What `design_change` and `carried_by` have of the runs after then, the newest first: each
        with its operation (None of lines that were carried over), its document and its time."""
        sql = (
            "SELECT run_id, operation, document_id AS artifact, made_at FROM design_changes"
            " WHERE made_at > ?"
            " UNION ALL SELECT run_id, NULL, document_id, made_at FROM carried WHERE made_at > ?"
            " AND undoes IS NULL"
            " AND NOT EXISTS (SELECT 1 FROM carried u WHERE u.undoes = carried.run_id)"
            " ORDER BY run_id DESC"
        )
        return [dict(row) for row in self.query(sql, (after, after))]

    def carried_run(self, run_id: str) -> CarriedRow | None:
        """What a run carried over, also when that was undone."""
        return self.one("SELECT * FROM carried WHERE run_id = ?", (run_id,), row=CarriedRow)

    def designs(self, ids: Collection[str]) -> dict[str, DesignRow]:
        """What is kept of these designs, by their id; none for one that was made without."""
        sql = f"{_DESIGN} WHERE g.document_id IN (SELECT value FROM json_each(?))"
        rows = self.query(sql, (json.dumps(list(ids)),), row=DesignRow)
        return {row.document_id: row for row in rows}

    def design_lines(self, id_: str) -> list[LineRow]:
        """A design's checklist, by the lines' numbers."""
        sql = "SELECT line, topic, text, own, ticked_at FROM design_lines"
        return self.query(f"{sql} WHERE document_id = ? ORDER BY line", (id_,), row=_design_line)

    def last_number(self, id_: str) -> int:
        """The highest number that a line of this design ever had."""
        row = self.one("SELECT last FROM design_numbers WHERE document_id = ?", (id_,))
        return 0 if row is None else int(row["last"])

    def held_of(self, id_: str, line: int | None) -> Any:
        """What is there now of a design's line, or of its baseline: what Undo compares, and puts
        back (`put_back`). None: no such line, or no baseline."""
        if line is not None and not 0 < line < 2**63:  # where SQLite's numbers end
            return None
        if line is None:
            sql = "SELECT baseline, baseline_at FROM designs WHERE document_id = ?"
            row = self.one(f"{sql} AND baseline IS NOT NULL", (id_,))
        else:
            sql = "SELECT topic, text, own, ticked_at FROM design_lines"
            row = self.one(f"{sql} WHERE document_id = ? AND line = ?", (id_, line))
        return None if row is None else dict(row)

    def design_change(self, run_id: str, after: str) -> DesignChange | None:
        """What a run replaced of a design; None when it was made by then."""
        sql = "SELECT * FROM design_changes WHERE run_id = ? AND made_at > ?"
        return self.one(sql, (run_id, after), row=_design_change)

    def made_again_of_design(self, one: DesignChange) -> bool:
        """Whether a later run that is not undone made the same of that line, or of the baseline:
        see `made_again`, which says it of the other changes that are kept."""
        its = {"document_id": one.document_id, "line": one.line, "became": json.dumps(one.became)}
        return self.is_after("design_changes", one.came, its)

    # -- writes: each a caller's transaction, or one of its own ------------------------------

    def add(
        self, id_: str, text: str, at: str, names: Names, fields: Mapping[str, str] | None = None
    ) -> None:
        """A new document: its row (unless one is left of it), and `text` as its first version.
        Run it in a transaction."""
        self.execute(
            "INSERT INTO documents (id, fields) VALUES (?, ?) ON CONFLICT (id) DO NOTHING",
            (id_, json.dumps(fields or {})),
        )
        self.add_version(id_, 1, text, at, names=names)

    def add_version(
        self, id_: str, version: int, text: str, at: str, name: str | None = None, *,
        changed: tuple[int, int] = (0, 0), names: Names,
    ) -> None:  # fmt: skip
        """Keep `text` as the document's last version. `names` are those in it (`names_in`), which
        a caller reads before it locks the catalog: a long text takes a while."""
        last = self.last_text(id_)
        self.execute(
            "INSERT INTO versions (document_id, version, name, saved_at, bytes, added, removed, "
            "text) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (id_, version, name, at, size(text), *changed, text),
        )
        self._index(id_, last, text)
        if self._put_names(id_, names):
            self.left.linked.add(id_)
        self.left.names_left_out |= names.left_out

    def take_in(
        self, id_: str, versions: Iterable[tuple[VersionRow, str]], *, fields: Mapping[str, str],
        edit: int,
    ) -> None:  # fmt: skip
        """A document that came in a parcel, each version as it was kept there; the last one is what
        is searched and linked. One text at a time is held. Run it in a transaction."""
        sql = "INSERT INTO documents (id, fields, edit) VALUES (?, ?, ?)"
        self.execute(sql, (id_, json.dumps(fields), edit))
        text = None
        for row, text in versions:
            self.execute(
                f"INSERT INTO versions (document_id, {_VERSION}, text) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (id_, row.version, row.name, row.saved_at, row.bytes, row.added, row.removed, text),
            )
        assert text is not None  # its reader refused one without a version
        self._index(id_, None, text)
        names = names_in(text)
        if self._put_names(id_, names):
            self.left.linked.add(id_)
        self.left.names_left_out |= names.left_out

    def keep_names(self, id_: str, version: int, names: Names) -> None:
        """Keep what the links of the document's last version name, as read again; not when another
        than `version` is the last one by now: its own were kept with it."""
        row = self.document(id_)
        if row is not None and row.latest == version:
            self._put_names(id_, names)

    def _put_names(self, id_: str, names: Names) -> bool:
        """Whether the document has any now, or had."""
        had = self.one("SELECT 1 AS one FROM mentions WHERE document_id = ? LIMIT 1", (id_,))
        if had is not None:
            self.execute("DELETE FROM mentions WHERE document_id = ?", (id_,))
        if names.rows:
            self.execute(
                "INSERT INTO mentions SELECT ?, value ->> 0, value ->> 1 FROM json_each(?)",
                (id_, json.dumps(names.rows)),
            )
        return had is not None or bool(names.rows)

    def _index(self, id_: str, last: str | None, text: str | None) -> None:
        """Have the search index hold `text` for the document, in place of `last` (None: none)."""
        row = self.one("SELECT rowid AS num FROM documents WHERE id = ?", (id_,))
        assert row is not None  # its versions refer to it
        for name, (column, words) in _WORDS.items() if last is not None else ():
            drop = f"INSERT INTO {name} ({name}, rowid, {column}) VALUES ('delete', ?2, {words})"
            self._to_index(drop, (last, row["num"]))
        for name in _WORDS if text is not None else ():
            self._to_index(_add_words(name), (text, row["num"]))

    def _to_index(self, sql: str, args: tuple[str | int, ...] = ()) -> None:
        """Write to the search index. One that is broken is left so: what it is made from is kept
        without it.

        FTS5 holds words in memory until the commit, and one that fails then takes the document
        with it. So a second savepoint has it write them at once, and the first takes back what
        failed."""
        if self.left.index_broken:
            return
        self.execute("SAVEPOINT to_index")
        try:
            self.execute(sql, args)
            self.execute("SAVEPOINT written")
        except HandlerError as exc:
            if exc.code not in _INDEX_FAILS:
                raise  # a full disk, say, has ended the whole transaction
            self.left.index_broken = True
            self.execute("ROLLBACK TO to_index")
        self.execute("RELEASE to_index")

    def fill_index(self) -> None:
        """With the last version of each document, but for one that can't be read (`last_texts`)."""
        if not self.path.exists():
            return  # a new catalog, which is not in its place yet
        with self.beside() as cat:
            numbers = "SELECT rowid AS num, id FROM documents"
            rows = unless_damaged(lambda: cat.query(numbers)) or []
            with self.telling(len(rows)) as done:
                for row in rows:
                    if (last := cat.last(row["id"])) is not None:
                        for name in _WORDS:
                            self.execute(_add_words(name), (last[1], row["num"]))
                    done(1)

    def forget_words(self) -> None:
        """Have the search index drop the words of what is gone. It marks them only, as a text is
        replaced, and holds them until its parts are merged."""
        for name in _WORDS:
            self._to_index(f"INSERT INTO {name} ({name}) VALUES ('optimize')")

    def index_in_step(self) -> bool:
        """Whether the search index holds the words of each document's last version, which FTS5
        reads there and compares. Where one can't be read it could not: the others' are there at
        least."""
        if self.read_only:
            return True  # the test is an INSERT
        if unread := self.unreadable():
            held = f"SELECT d.id FROM {SEARCH}_docsize s LEFT JOIN documents d ON d.rowid = s.id"
            indexed = {r["id"] for r in self.query(held)}
            return indexed.difference(unread) == set(self.ids()).difference(unread)
        try:
            for name in _WORDS:
                self.execute(f"INSERT INTO {name} ({name}, rank) VALUES ('integrity-check', 1)")
        except HandlerError as exc:
            if exc.code not in _INDEX_FAILS:
                raise
            return False
        return True

    def name_version(self, id_: str, version: int, name: str) -> None:
        sql = "UPDATE versions SET name = ? WHERE document_id = ? AND version = ?"
        self.execute(sql, (name, id_, version))

    def put_draft(self, id_: str, text: str, at: str) -> None:
        """The document's one draft row, in place."""
        self.execute(
            "INSERT INTO drafts (document_id, saved_at, bytes, text) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (document_id) DO UPDATE SET saved_at = excluded.saved_at, "
            "bytes = excluded.bytes, text = excluded.text",
            (id_, at, size(text), text),
        )

    def drop_draft(self, id_: str) -> None:
        self.execute("DELETE FROM drafts WHERE document_id = ?", (id_,))

    def written(self, id_: str, edit: int, writer: str | None, number: int | None) -> None:
        """Which edit the current text is, and who wrote it."""
        self.execute(
            "UPDATE documents SET edit = ?, writer = ?, number = ? WHERE id = ?",
            (edit, writer, number, id_),
        )

    def place(self, id_: str) -> dict[str, int] | None:
        """Where its cursor was last; None when its page never said."""
        found = self.query("SELECT line, letter FROM places WHERE document_id = ?", (id_,))
        return dict(found[0]) if found else None

    def set_place(self, id_: str, line: int, letter: int) -> bool:
        """False when there is no such document."""
        with self.transaction():
            if self.document(id_) is None:
                return False
            self.execute(
                "INSERT INTO places (document_id, line, letter) VALUES (?, ?, ?) ON CONFLICT "
                "(document_id) DO UPDATE SET line = excluded.line, letter = excluded.letter",
                (id_, line, letter),
            )
        return True

    def set_fields(self, id_: str, fields: Mapping[str, str]) -> None:
        self.execute("UPDATE documents SET fields = ? WHERE id = ?", (json.dumps(fields), id_))

    def set_trashed(self, id_: str, at: str | None) -> None:
        self.execute("UPDATE documents SET trashed_at = ? WHERE id = ?", (at, id_))

    # -- what a rename changes in the texts that name it -------------------------------------

    def renamings(self, where: str, *args: Any) -> list[Renaming]:
        sql = f"SELECT {_RENAMING} FROM renamings WHERE {where} ORDER BY change, document_id"
        return self.query(sql, args, row=_renaming)

    def renamed_since(self, id_: str, edit: int) -> list[Renaming]:
        """What renames changed in the document's text after its `edit`, in turn."""
        return self.renamings("document_id = ? AND edit > ?", id_, edit)

    def begin_renaming(self, one: Renaming) -> None:
        self.execute(
            f"INSERT INTO renamings ({_RENAMING}) VALUES (?, ?, ?, ?, ?, ?, ?, 0, NULL)",
            (one.document_id, one.change, one.renamed, one.title, json.dumps(one.targets),
             one.was_edit, one.begun_at),
        )  # fmt: skip

    def _set_targets(self, one: Renaming, targets: Mapping[str, str]) -> None:
        sql = "UPDATE renamings SET targets = ? WHERE document_id = ? AND change = ?"
        self.execute(sql, (json.dumps(targets), one.document_id, one.change))

    def renaming_is_done(self, one: Renaming, edit: int) -> None:
        """It changed the targets of `one`, all it was begun with or fewer, in the edit `edit`."""
        self.execute(
            "UPDATE renamings SET targets = ?, edit = ? WHERE document_id = ? AND change = ?",
            (json.dumps(one.targets), edit, one.document_id, one.change),
        )

    def renaming_stopped(self, change: str) -> None:
        sql = "UPDATE renamings SET stopped = 1 WHERE change = ? AND edit IS NULL"
        self.execute(sql, (change,))

    def forget_renamings(self, where: str, *args: Any) -> None:
        self.execute(f"DELETE FROM renamings WHERE {where}", args)

    def set_log(self, day: str, id_: str) -> None:
        """Make a document, which is no day's log yet, the one of `day`."""
        self.execute(
            "INSERT INTO daily_logs (day, document_id) VALUES (?, ?) "
            "ON CONFLICT (day) DO UPDATE SET document_id = excluded.document_id, answered = 0",
            (day, id_),
        )

    def set_answered(self, id_: str, answered: bool) -> None:
        sql = "UPDATE daily_logs SET answered = ? WHERE document_id = ?"
        self.execute(sql, (int(answered), id_))

    def keep_carried(self, row: CarriedRow) -> None:
        values = asdict(row)
        marks = ", ".join("?" * len(values))
        self.execute(
            f"INSERT INTO carried ({', '.join(values)}) VALUES ({marks})", tuple(values.values())
        )

    def forget_link(self, run_id: str) -> None:
        """What a run put into a document is taken back, and the text was without it already. So no
        edit did that, and the row says it of itself: nothing offers it, or puts it in, again."""
        self.execute("UPDATE carried SET undoes = run_id WHERE run_id = ?", (run_id,))

    def forget_carried(self, before: str) -> None:
        """Forget those of `before` and earlier: nothing asks for them any more."""
        self.execute("DELETE FROM carried WHERE made_at <= ?", (before,))

    def begin_design(
        self, id_: str, template: str, lines: Collection[LineRow], version: int | None = None
    ) -> None:
        """Keep which template a design is made of (`version`: of the level's own), and its
        checklist, unless it has one."""
        sql = "INSERT INTO designs (document_id, template, template_version) VALUES (?, ?, ?) "
        done = self.execute(
            f"{sql} ON CONFLICT DO NOTHING RETURNING 1 AS one", (id_, template, version)
        )
        for line in lines if done else ():
            self.put_line(id_, line)

    def put_line(self, id_: str, line: LineRow) -> None:
        self.execute(
            "INSERT INTO design_lines (document_id, line, topic, text, own, ticked_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (document_id, line) DO UPDATE SET "
            "topic = excluded.topic, text = excluded.text, own = excluded.own, "
            "ticked_at = excluded.ticked_at",
            (id_, line.line, line.topic, line.text, int(line.own), line.ticked_at),
        )
        self.count_to(id_, line.line)

    def count_to(self, id_: str, line: int) -> None:
        """The design gave a line this number: no other line gets it, or a lower one."""
        self.execute(
            "INSERT INTO design_numbers (document_id, last) SELECT id, ? FROM documents "
            "WHERE id = ? ON CONFLICT (document_id) DO UPDATE SET last = max(last, excluded.last)",
            (line, id_),
        )

    def drop_line(self, id_: str, line: int) -> None:
        self.execute("DELETE FROM design_lines WHERE document_id = ? AND line = ?", (id_, line))

    def set_baseline(self, id_: str, version: int | None, at: str | None) -> None:
        sql = "UPDATE designs SET baseline = ?, baseline_at = ? WHERE document_id = ?"
        self.execute(sql, (version, at, id_))

    def put_back(self, id_: str, line: int | None, held: Any) -> None:
        """Make a design's line, or its baseline, what `held_of` had given."""
        if line is None:
            was = held or {"baseline": None, "baseline_at": None}
            self.set_baseline(id_, was["baseline"], was["baseline_at"])
        elif held is None:
            self.drop_line(id_, line)
        else:
            self.put_line(id_, LineRow(line=line, **held))

    def keep_design_change(self, one: DesignChange) -> None:
        self.execute(
            "INSERT INTO design_changes (run_id, document_id, operation, line, was, became, "
            f"made_at, came) VALUES (?, ?, ?, ?, ?, ?, ?, {next_of('design_changes')})",
            (one.run_id, one.document_id, one.operation, one.line, json.dumps(one.was),
             json.dumps(one.became), one.made_at),
        )  # fmt: skip

    def drop_design_change(self, run_id: str) -> None:
        self.execute("DELETE FROM design_changes WHERE run_id = ?", (run_id,))

    def forget_design_changes(self, before: str) -> bool:
        """Erase those of `before` and earlier, as what they replaced is kept for Undo alone;
        whether there were any."""
        sql = "DELETE FROM design_changes WHERE made_at <= ? RETURNING run_id"
        return bool(self.execute(sql, (before,)))

    def rekey(self, id_: str, to: str) -> None:
        """Keep a document, its versions and its draft under another id."""
        self.execute("UPDATE documents SET id = ? WHERE id = ?", (to, id_))

    def carry_over(self, today: Self | None) -> None:
        """A page or an editor may still have a text of today's: none of them follows the
        restored one, whoever wrote it (`writer`), nor was made from it (`base`).

        A rename that the backup caught halfway is left to `docs.doctor --repair`, at once, as no
        call is at it any more. The text it was to change has another `edit` then, and is no other
        text for that (`was_edit`). A day's log is the one it was then, and nothing that was carried
        over into one can be undone any more, nor is it put into a text (`carried`). A design has
        the baseline and the ticks it had then, and none of them can be undone either; a line that
        was added since is gone, and its number is given to no other. Nor can the start of a
        project, or a change of a template; a start that the backup caught halfway goes on by
        `docs.doctor --repair`. Nor a question that was ticked, and a text from before is refused
        as it is, so no tick is put into one."""
        with self.transaction():
            self.execute("UPDATE documents SET writer = NULL, number = NULL")
            self.execute("DELETE FROM carried")
            self.execute("DELETE FROM design_changes")
            self.execute("DELETE FROM kept_changes")
            self.execute("DELETE FROM question_ticks")
            self.execute("DELETE FROM starts WHERE state = 'made'")
            self.execute("UPDATE renamings SET stopped = 1 WHERE edit IS NULL")
            for row in today.query("SELECT id, edit FROM documents") if today is not None else ():
                self.execute(
                    "UPDATE renamings SET was_edit = max(was_edit, ?) + 1 WHERE document_id = ? "
                    "AND edit IS NULL AND was_edit = (SELECT edit FROM documents WHERE id = ?)",
                    (row["edit"], row["id"], row["id"]),
                )
                self.execute(
                    "UPDATE documents SET edit = max(edit, ?) + 1 WHERE id = ?",
                    (row["edit"], row["id"]),
                )
            for row in today.query("SELECT * FROM design_numbers") if today is not None else ():
                self.count_to(row["document_id"], row["last"])

    def mend(self, id_: str, at: str) -> None:
        """Make a damaged row whole: no fields where there are none to read, and in the trash
        since `at` where no date is."""
        self.execute(
            f"UPDATE documents SET fields = CASE WHEN {_FIELDS_OK} THEN fields ELSE '{{}}' END, "
            f"trashed_at = CASE WHEN {_TRASHED_OK} THEN trashed_at ELSE ? END WHERE id = ?",
            (at, id_),
        )

    def delete_trashed(self, ids: Collection[str], before: str) -> int:
        """Delete for good those of `ids` that were in the trash by `before`, each with its
        versions, its draft and its words in the search index; how many were. All of it is one
        transaction, so no word stays of a document that is gone."""
        gone = 0
        with self.transaction():
            for id_ in ids:
                if not self.was_trashed_before(id_, before):
                    continue
                self._delete(id_)
                gone += 1
            self.forget_words()
        return gone

    def untake(self, id_: str) -> None:
        """Delete a document that was taken in and that nobody had yet, as the call that brought it
        never ended."""
        with self.transaction():
            if self.one("SELECT 1 AS one FROM documents WHERE id = ?", (id_,)) is not None:
                self._delete(id_)
                self.forget_words()

    def _delete(self, id_: str) -> None:
        self._index(id_, self.last_text(id_), None)
        self.execute("DELETE FROM documents WHERE id = ?", (id_,))
        self.forget_renamings("renamed = ?", id_)
