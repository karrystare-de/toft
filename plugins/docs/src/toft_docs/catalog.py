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

`daily_logs` says which document is a day's log: one a day, whatever its title is by now. A
document that is deleted for good takes its day's row with it, and one in the trash keeps it, until
that day's log is made again.

Each text is the last column of its table: SQLite keeps a long one apart from its row, and reads
none of it for a statement that names only the columns before it."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.catalog import Catalog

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
    # the document that is each day's log (`toft_docs.daily`)
    """
    CREATE TABLE daily_logs (
        day TEXT NOT NULL PRIMARY KEY CHECK (day IS date(day)),
        document_id TEXT NOT NULL UNIQUE
            REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE
    ) STRICT;
    """,
)
_ROW = """d.id, d.fields, d.edit, d.writer, d.number, d.trashed_at,
    (SELECT max(version) FROM versions v WHERE v.document_id = d.id) AS latest,
    r.saved_at AS draft_at"""
_TEXT = """coalesce(r.text, (SELECT v.text FROM versions v WHERE v.document_id = d.id
    ORDER BY v.version DESC LIMIT 1)) AS text"""
_FROM = """FROM documents d LEFT JOIN drafts r ON r.document_id = d.id
    WHERE EXISTS (SELECT 1 FROM versions v WHERE v.document_id = d.id)"""
_DOCUMENT = f"SELECT {_ROW} {_FROM}"
_VERSION = "version, name, saved_at, bytes, added, removed"
# another program may have deleted a document and left its day's row: that day has no log
_LOGS = """SELECT l.day, l.document_id, d.trashed_at FROM daily_logs l
    JOIN documents d ON d.id = l.document_id
    WHERE EXISTS (SELECT 1 FROM versions v WHERE v.document_id = d.id)"""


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
class DayRow:
    """A day's log: its document, and since when that is in the trash."""

    day: str
    document_id: str
    trashed_at: str | None


@dataclass(frozen=True)
class Damaged:
    """A document whose row holds what toft can't read: its kind's fields, or since when it is in
    the trash."""

    id: str
    fields: bool
    trashed_at: bool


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


class DocsCatalog(Catalog):
    NAME = "docs"
    MIGRATIONS = MIGRATIONS
    SECURE_DELETE = True  # a document deleted for good leaves no text in the file's free pages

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

    def current(self, id_: str) -> Current | None:
        """The document with its current text: its draft's, or its last version's. One statement
        reads both, so they are of one moment: between two, a save elsewhere could make the
        draft a version, and the text before it would pass for the one this `edit` has."""
        sql = f"SELECT {_ROW}, {_TEXT} {_FROM} AND d.id = ?"
        return self.one(sql, (id_,), row=_current)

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

    def log_beside(self, day: str, *, after: bool) -> DayRow | None:
        """The log of the nearest day after `day`, or before it, that has one; none in the
        trash."""
        beside = "> ? ORDER BY l.day" if after else "< ? ORDER BY l.day DESC"
        sql = f"{_LOGS} AND d.trashed_at IS NULL AND l.day {beside} LIMIT 1"
        return self.one(sql, (day,), row=DayRow)

    # -- writes: each a caller's transaction, or one of its own ------------------------------

    def add(self, id_: str, text: str, at: str, fields: Mapping[str, str] | None = None) -> None:
        """A new document: its row (unless one is left of it), and `text` as its first version.
        Run it in a transaction."""
        self.execute(
            "INSERT INTO documents (id, fields) VALUES (?, ?) ON CONFLICT (id) DO NOTHING",
            (id_, json.dumps(fields or {})),
        )
        self.add_version(id_, 1, text, at)

    def add_version(
        self, id_: str, version: int, text: str, at: str, name: str | None = None,
        changed: tuple[int, int] = (0, 0),
    ) -> None:  # fmt: skip
        self.execute(
            "INSERT INTO versions (document_id, version, name, saved_at, bytes, added, removed, "
            "text) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (id_, version, name, at, size(text), *changed, text),
        )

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

    def set_fields(self, id_: str, fields: Mapping[str, str]) -> None:
        self.execute("UPDATE documents SET fields = ? WHERE id = ?", (json.dumps(fields), id_))

    def set_trashed(self, id_: str, at: str | None) -> None:
        self.execute("UPDATE documents SET trashed_at = ? WHERE id = ?", (at, id_))

    def set_log(self, day: str, id_: str) -> None:
        """Make a document, which is no day's log yet, the one of `day`."""
        self.execute(
            "INSERT INTO daily_logs (day, document_id) VALUES (?, ?) "
            "ON CONFLICT (day) DO UPDATE SET document_id = excluded.document_id",
            (day, id_),
        )

    def rekey(self, id_: str, to: str) -> None:
        """Keep a document, its versions and its draft under another id."""
        self.execute("UPDATE documents SET id = ? WHERE id = ?", (to, id_))

    def mend(self, id_: str, at: str) -> None:
        """Make a damaged row whole: no fields where there are none to read, and in the trash
        since `at` where no date is."""
        self.execute(
            f"UPDATE documents SET fields = CASE WHEN {_FIELDS_OK} THEN fields ELSE '{{}}' END, "
            f"trashed_at = CASE WHEN {_TRASHED_OK} THEN trashed_at ELSE ? END WHERE id = ?",
            (at, id_),
        )

    def delete_trashed(self, id_: str, before: str) -> bool:
        """Delete a document for good, its versions and its draft with it, if it was in the
        trash by `before`; whether it was."""
        self.execute(f"DELETE FROM documents WHERE {_PAST} AND id = ?", (before, id_))
        done = self.one("SELECT changes() AS documents")
        return done is not None and done["documents"] > 0
