"""`QueryCatalog`: a level's saved queries and their revisions (`catalogs/query.sqlite`).

A query is kept under its artifact's id. Its name, its description, its tags and its status are
the artifact's and are not repeated here, so a rename or a tag changes one catalog and the two
never disagree. A revision's SQL is a file (`toft_query.files`); its row has the sha256 and the
size the file was written with, which tell a file changed by hand. Revisions are numbered from
1 and never change, and `latest` is the number of the one saved last: saving an earlier
revision's text makes that one the latest again. `updated_at` is when the latest one became so.

The search index (`query_words`, FTS5) holds the SQL of each query's latest revision, under
the query's `num`: its words as `index_text` writes them, and beside them, not indexed, the SQL
itself, which a search shows. `keep` writes it in the transaction that makes the revision the
latest, so no crash falls between the two. The text is in no row, so the search index is made
again from the files (`make_index`), and the sha256 of each revision tells whether it holds the
right one. A save goes on without a broken one (`toft_query.saving`): the queries are whole.

A revision's row says what it changed in the one before it (`Change`), for lists to show without
reading two files of each query. Nothing is decided by it, and a revision may have none: the first,
one kept before toft wrote it, one after a revision whose file was damaged, and one the doctor
read in.

What was typed and is not saved is a row of `drafts` (`toft_query.drafts`): one for each query, by
its id, one for the query that is not there yet, and one for the console's Scratch page. The row
stays when its text is dropped, so `edit` only goes up and no old text is taken for a newer one. A
text that is dropped, or a draft that began a password, is overwritten in the file too
(`SECURE_DELETE`). `remembered` has the profile, the size and the kinds of value that the query's
runs were last given in the console. No value is there.

The values are in `binds` (`toft_query.given`): the binds of each query's latest revision, in the
order the SQL names them, each with whether it is secret and, unless it is, the value that was
typed for it last. The save that makes a revision the latest writes them, and `bound` says whose
they are, so a list of thousands has every query's without reading its SQL. A bind that was marked
secret keeps its row, with no place, when the SQL loses it: one of that name that comes back is
secret too."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, fields, replace
from typing import Any, NamedTuple, Self

from toft.core import ages
from toft.core.ages import stamp
from toft.core.errors import HandlerError
from toft.core.redact import is_secret_name
from toft.core.search import (
    INDEX_STALE,
    IndexedCatalog,
    SearchIndex,
    index_text,
    phrase,
)
from toft.core.search import Typed as TypedWords
from toft.core.sql_text import SQL_UNREADABLE, bind_key, bind_names
from toft.dispatch.named import RevNumbers, next_rev

SEARCH = "query_words"
# `words` is indexed; `text` is the SQL itself, for a search to show
SEARCH_TABLE = f"""CREATE VIRTUAL TABLE {SEARCH} USING fts5(
        words, text UNINDEXED, tokenize = 'unicode61 remove_diacritics 2'
    )"""
WITHOUT_MARKS = 4  # the migration that made it find a word without its marks
INDEX = SearchIndex(
    name=SEARCH,
    before="query_search",
    since=WITHOUT_MARKS,
    what="the saved queries",
    statements=(SEARCH_TABLE,),
    repair="toft query doctor --repair",
    personal_repair="toft --tenant personal query doctor --repair",
)
# how a statement fails when the search index alone is broken: SQLite has no one code for it
_INDEX_FAILS = frozenset(
    {INDEX_STALE, "CATALOG_CORRUPT", "CATALOG_CONSTRAINT", "CATALOG_STATEMENT_FAILED"}
)

# STRICT: a row put there by hand, with a text where a number goes, would break every listing.
# `num` is the query's row number, which the search index is kept under: SQLite may renumber a rowid
# that has no column of its own.
MIGRATIONS = (
    """
    CREATE TABLE queries (
        num INTEGER PRIMARY KEY,
        id TEXT NOT NULL UNIQUE,
        engine TEXT NOT NULL,
        latest INTEGER NOT NULL CHECK (latest > 0),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE revisions (
        query_id TEXT NOT NULL REFERENCES queries (id),
        rev INTEGER NOT NULL CHECK (rev > 0),
        sha256 TEXT NOT NULL,
        bytes INTEGER NOT NULL CHECK (bytes > 0),
        saved_at TEXT NOT NULL,
        PRIMARY KEY (query_id, rev),
        UNIQUE (query_id, sha256)
    ) STRICT;
    CREATE VIRTUAL TABLE query_search USING fts5(
        sql, tokenize = 'unicode61 remove_diacritics 2'
    )
    """,
    """
    ALTER TABLE revisions ADD COLUMN added INTEGER;
    ALTER TABLE revisions ADD COLUMN removed INTEGER;
    ALTER TABLE revisions ADD COLUMN changed TEXT
    """,
    """
    CREATE TABLE drafts (
        of TEXT PRIMARY KEY,
        edit INTEGER NOT NULL,
        writer TEXT,
        number INTEGER,
        typed_at TEXT,
        sql TEXT,
        after INTEGER,
        rev INTEGER,
        name TEXT,
        engine TEXT,
        description TEXT
    ) STRICT;
    CREATE TABLE remembered (
        of TEXT PRIMARY KEY,
        profile TEXT,
        size INTEGER,
        kinds TEXT NOT NULL
    ) STRICT
    """,
    # 4: a search index that finds a word without its marks (`QueryCatalog.migrated` makes it)
    "",
    # 5: the binds of each latest revision, with what was typed for them last (`migrated` reads
    # them out of the texts that the search index has)
    """
    CREATE TABLE binds (
        query_id TEXT NOT NULL REFERENCES queries (id),
        key TEXT NOT NULL,
        place INTEGER,
        name TEXT NOT NULL,
        never_kept INTEGER NOT NULL CHECK (never_kept IN (0, 1)),
        value TEXT,
        PRIMARY KEY (query_id, key),
        CHECK (never_kept = 0 OR value IS NULL)
    ) STRICT;
    ALTER TABLE queries ADD COLUMN bound INTEGER
    """,
)
WITH_BINDS = 5  # the migration that made `binds`
# where the index that was there before kept its texts, each under its query's `num`: they are read
# there also when its words are damaged
_TEXTS = f"{INDEX.before}_content"
_REVISION = "query_id, rev, sha256, bytes, saved_at, added, removed, changed"
_DRAFT = "of, edit, writer, number, typed_at, sql, after, rev, name, engine, description"
_NUMBERS = (RevNumbers("queries", "id", "latest"), RevNumbers("revisions", "query_id", "rev"))


class QueryRow(NamedTuple):
    """A query: its engine, and the number of the revision saved last. A plain tuple, as
    a list has one for every query."""

    id: str
    engine: str
    latest: int


@dataclass(frozen=True)
class Change:
    """What a revision changed in the one before it: how many lines it added and removed, and the
    first line it added (or, when it only removed some, the first of those), cut."""

    added: int | None = None
    removed: int | None = None
    changed: str | None = None


NO_CHANGE = Change()


class LatestRow(NamedTuple):
    """A query with its latest revision: when that one was saved last, and what it changed."""

    id: str
    engine: str
    latest: int
    updated_at: str
    added: int | None
    removed: int | None
    changed: str | None


@dataclass(frozen=True)
class RevisionRow:
    """A revision: its number, the sha256 and the size of its SQL, when it was saved, and what it
    changed (`Change`)."""

    query_id: str
    rev: int
    sha256: str
    bytes: int
    saved_at: str
    added: int | None = None
    removed: int | None = None
    changed: str | None = None

    @property
    def change(self) -> Change:
        return Change(self.added, self.removed, self.changed)


@dataclass(frozen=True, kw_only=True)
class Typed:
    """What was typed: the SQL, the query's latest revision when that began (`after`) and the
    revision whose text it began as (`rev`); or, of a new query, its name, its engine and its
    description as its form has them."""

    sql: str
    after: int | None = None
    rev: int | None = None
    name: str | None = None
    engine: str | None = None
    description: str | None = None


@dataclass(frozen=True, kw_only=True)
class DraftRow:
    """The draft `of` a query, by its id, or of what is none (`OF_NO_QUERY`). `typed`: None when
    there is none now. `edit` goes up with each change, and `writer` and `number` say who wrote
    last (`toft.dispatch.writing`)."""

    of: str
    edit: int = 0
    writer: str | None = None
    number: int | None = None
    typed_at: str | None = None
    typed: Typed | None = None


@dataclass(frozen=True, kw_only=True)
class Given:
    """What a query's runs were last given: the profile, how many rows at a time, and how the value
    of each bind was typed, never the value."""

    profile: str | None = None
    size: int | None = None
    kinds: Mapping[str, str]


@dataclass(frozen=True, kw_only=True)
class BindRow:
    """A bind of a query's latest revision: its place among them, from 1 (None: the SQL lost it, and
    its mark stays), whether it is secret, and the value that was typed for it last, as JSON (None:
    none is kept)."""

    key: str
    place: int | None
    name: str
    secret: bool
    value: str | None = None


def typed_values(binds: Iterable[BindRow]) -> dict[str, Any]:
    """What was typed for them last, by their names: of those of which a value is kept."""
    return {bind.name: json.loads(bind.value) for bind in binds if bind.value is not None}


def digest(sql: bytes) -> str:
    return hashlib.sha256(sql).hexdigest()


def may_be_the_index(exc: HandlerError) -> bool:
    """Whether a change failed as one does when only the search index is broken: then the same
    change without it goes through, or fails for its own reason."""
    return exc.code in _INDEX_FAILS


class _Unread(Exception):
    """A text of the search index can't be read: it is damaged, or not there."""


class QueryCatalog(IndexedCatalog):
    NAME = "query"
    MIGRATIONS = MIGRATIONS
    INDEX = INDEX
    SECURE_DELETE = True  # a draft or a value that was dropped is gone from the file too
    a_value_went = False  # with a change made through this one: the log has it until it is emptied

    def carry_over(self, today: Self | None) -> None:
        """The drafts are the backup's. A page may still have a text of today's: none of them
        follows the restored one, whoever typed it (`writer`), nor was made from it (`edit` counts
        on from the higher one, also where the backup has no draft)."""
        with self.transaction():
            self.execute("UPDATE drafts SET writer = NULL, number = NULL")
            for row in today.query("SELECT of, edit FROM drafts") if today is not None else ():
                self.execute(
                    "INSERT INTO drafts (of, edit) VALUES (?, ?) ON CONFLICT (of) DO UPDATE"
                    " SET edit = max(edit, excluded.edit)",
                    (row["of"], row["edit"]),
                )
            self.execute("UPDATE drafts SET edit = edit + 1")

    # -- reads -------------------------------------------------------------------------------

    def entry(self, query_id: str) -> QueryRow | None:
        return self.one(
            "SELECT id, engine, latest FROM queries WHERE id = ?", (query_id,), row=QueryRow
        )

    def every(self) -> dict[str, tuple[QueryRow, str, Change]]:
        """Every query by its id, with when its latest revision became the latest, and what that
        one changed."""
        rows = self.query(
            "SELECT id, engine, latest, updated_at, added, removed, changed FROM queries"
            " LEFT JOIN revisions ON query_id = id AND rev = latest",
            row=LatestRow,
        )
        return {
            r.id: (
                QueryRow(r.id, r.engine, r.latest),
                r.updated_at,
                Change(r.added, r.removed, r.changed),
            )
            for r in rows
        }

    def revision(self, query_id: str, rev: int) -> RevisionRow | None:
        """Revision `rev`, or None when there is none (nor could be: SQLite's numbers end)."""
        if not 0 < rev < 2**63:
            return None
        return self.one(
            f"SELECT {_REVISION} FROM revisions WHERE query_id = ? AND rev = ?",
            (query_id, rev),
            row=RevisionRow,
        )

    def holding(self, query_id: str, sha256: str) -> RevisionRow | None:
        """The revision that was saved with the text of `sha256`."""
        return self.one(
            f"SELECT {_REVISION} FROM revisions WHERE query_id = ? AND sha256 = ?",
            (query_id, sha256),
            row=RevisionRow,
        )

    def any_with(self, sha256: str) -> RevisionRow | None:
        """A revision with the text of `sha256`, of any query: whose it is does not matter."""
        return self.one(
            f"SELECT {_REVISION} FROM revisions WHERE sha256 = ? LIMIT 1",
            (sha256,),
            row=RevisionRow,
        )

    def saved_with(self, sha256: str, engine: str | None) -> set[str]:
        """The ids of the queries, for `engine` when it is given, that hold the text of `sha256`."""
        rows = self.query(
            "SELECT query_id FROM revisions JOIN queries ON id = query_id"
            " WHERE sha256 = ? AND engine = coalesce(?, engine)",
            (sha256, engine),
        )
        return {row["query_id"] for row in rows}

    def holding_any(self, texts: Collection[str]) -> dict[str, set[str]]:
        """The ids of the queries that hold each of these texts, by its sha256."""
        rows = self.query(
            "SELECT DISTINCT r.sha256, r.query_id FROM json_each(?) text"
            " CROSS JOIN revisions r ON r.sha256 = text.value",
            (json.dumps(sorted(texts)),),
        )
        found: dict[str, set[str]] = {}
        for row in rows:
            found.setdefault(row["sha256"], set()).add(row["query_id"])
        return found

    def digests_of(self, ids: Collection[str]) -> list[str]:
        """The sha256 of every text that these queries ever were saved with."""
        rows = self.query(
            "SELECT DISTINCT r.sha256 FROM json_each(?) wanted"
            " CROSS JOIN revisions r ON r.query_id = wanted.value",
            (json.dumps(sorted(ids)),),
        )
        return [row["sha256"] for row in rows]

    def revisions(self, query_id: str, limit: int) -> list[RevisionRow]:
        """A query's revisions, the newest first, up to `limit`."""
        return self.query(
            f"SELECT {_REVISION} FROM revisions WHERE query_id = ? ORDER BY rev DESC LIMIT ?",
            (query_id, min(limit, 2**63 - 1)),
            row=RevisionRow,
        )

    def numbers(self, query_id: str) -> list[int]:
        """The numbers of a query's revisions, the first first."""
        rows = self.query("SELECT rev FROM revisions WHERE query_id = ? ORDER BY rev", (query_id,))
        return [r["rev"] for r in rows]

    def draft(self, of: str) -> DraftRow:
        """The draft of a query, by its id, or of the new one; one that was never typed is as one
        that was dropped, at edit 0."""
        found = self.query(f"SELECT {_DRAFT} FROM drafts WHERE of = ?", (of,))
        return _draft_in(found[0]) if found else DraftRow(of=of)

    def drafts(self) -> list[DraftRow]:
        """Those that hold a text, the one typed last first."""
        rows = self.query(
            f"SELECT {_DRAFT} FROM drafts WHERE sql IS NOT NULL ORDER BY typed_at DESC, of"
        )
        return [_draft_in(row) for row in rows]

    def remembered(self, of: str) -> Given | None:
        row = self.one("SELECT profile, size, kinds FROM remembered WHERE of = ?", (of,))
        return None if row is None else Given(**{**row, "kinds": json.loads(row["kinds"])})

    def profiles_given(self) -> dict[str, str]:
        """The profile that each query's runs were last given in the console, by its id."""
        rows = self.query("SELECT of, profile FROM remembered WHERE profile IS NOT NULL")
        return {row["of"]: row["profile"] for row in rows}

    def every_remembered(self, only: str | None = None) -> dict[str, Given]:
        """What the runs of each query, or of the one that is asked for, were last given, by its
        id."""
        rows = self.query(
            "SELECT of, profile, size, kinds FROM remembered WHERE of = coalesce(?, of)", (only,)
        )
        return {row.pop("of"): Given(**{**row, "kinds": json.loads(row["kinds"])}) for row in rows}

    def every_bind(self, only: str | None = None) -> dict[str, list[BindRow]]:
        """The binds of each query's latest revision, or of the one that is asked for, as `binds`
        has them; of none whose rows are another revision's."""
        rows = self.query(
            "SELECT query_id, key, place, name, never_kept AS secret, value FROM binds"
            " JOIN queries ON id = query_id AND bound = latest AND id = coalesce(?, id)"
            " ORDER BY query_id, place IS NULL, place, name",
            (only,),
        )
        found: dict[str, list[BindRow]] = {
            row["id"]: []
            for row in self.query(
                "SELECT id FROM queries WHERE bound = latest AND id = coalesce(?, id)", (only,)
            )
        }
        for row in rows:
            id_ = row.pop("query_id")
            found[id_].append(BindRow(**{**row, "secret": bool(row["secret"])}))
        return found

    def texts(self, most: int, only: str | None = None) -> dict[str, str]:
        """The SQL of each query, or of the one that is asked for, as the search index has it: of
        those that have one of at most `most` characters there."""
        rows = self.query(
            f"SELECT id, text FROM {SEARCH} JOIN queries ON num = {SEARCH}.rowid"
            " WHERE length(text) BETWEEN 1 AND ? AND id = coalesce(?, id)",
            (most, only),
        )
        return {row["id"]: row["text"] for row in rows}

    def binds(self, query: QueryRow) -> list[BindRow] | None:
        """The binds of the query's latest revision and those that only a mark is left of; None when
        the rows are another revision's, as after something outside toft changed it."""
        return self.every_bind(query.id).get(query.id)

    def _binds(self, query_id: str) -> list[BindRow]:
        rows = self.query(
            "SELECT key, place, name, never_kept AS secret, value FROM binds WHERE query_id = ?"
            " ORDER BY place IS NULL, place, name",
            (query_id,),
        )
        return [BindRow(**{**row, "secret": bool(row["secret"])}) for row in rows]

    # -- changes -----------------------------------------------------------------------------

    def bind(self, query: QueryRow, sql: str, marked: Collection[str] | None = None) -> None:
        """Make the binds of `sql`, the text of revision `query.latest`, the query's: each keeps the
        value that was typed for it, unless it is secret: named like a secret, or `marked` so
        (None: those that were). Runs in the caller's transaction, and `a_value_went` says whether
        the caller has to empty the log after it."""
        held = {row.key: row for row in self._binds(query.id)}
        marks = {key for key, row in held.items() if row.secret}
        if marked is not None:
            marks = {bind_key(name, query.engine) for name in marked}
        rows = []
        for place, name in enumerate(_binds_in(sql, query.engine), start=1):
            key = bind_key(name, query.engine)
            secret = key in marks or is_secret_name(name)
            value = held[key].value if key in held and not secret else None
            rows.append(BindRow(key=key, place=place, name=name, secret=secret, value=value))
        there = {row.key for row in rows}
        rows += [
            replace(row, place=None) for row in held.values() if row.secret and row.key not in there
        ]
        self.execute("DELETE FROM binds WHERE query_id = ?", (query.id,))
        for row in rows:
            self.execute(
                "INSERT INTO binds (query_id, key, place, name, never_kept, value)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (query.id, row.key, row.place, row.name, int(row.secret), row.value),
            )
        self.execute("UPDATE queries SET bound = ? WHERE id = ?", (query.latest, query.id))
        kept = {row.key for row in rows if row.value is not None}
        self.a_value_went |= any(
            row.value is not None and key not in kept for key, row in held.items()
        )

    def mark(self, query: QueryRow, names: Collection[str]) -> None:
        """Mark these binds as secret too, whether the latest revision has them or not. Runs in the
        caller's transaction."""
        for name in names:
            self.execute(
                "INSERT INTO binds (query_id, key, name, never_kept) VALUES (?, ?, ?, 1)"
                " ON CONFLICT (query_id, key) DO UPDATE SET never_kept = 1, value = NULL",
                (query.id, bind_key(name, query.engine), name),
            )
            self.a_value_went = True

    def type_values(self, query_id: str, values: Mapping[str, str]) -> int:
        """Keep these values, each as JSON by its bind's key, as the ones that were typed last, and
        none for any other bind: how many went (`a_value_went`, as in `bind`). Runs in the caller's
        transaction."""
        before = {row.key: row.value for row in self._binds(query_id) if row.value is not None}
        for key in before.keys() | values.keys():
            if before.get(key) != values.get(key):
                self.execute(
                    "UPDATE binds SET value = ? WHERE query_id = ? AND key = ? AND never_kept = 0",
                    (values.get(key), query_id, key),
                )
        went = sum(before[key] != values.get(key) for key in before)
        self.a_value_went |= went > 0
        return went

    def typed_of(self) -> set[str]:
        """The queries that have a value that was typed last."""
        rows = self.execute("SELECT DISTINCT query_id FROM binds WHERE value IS NOT NULL")
        return {row["query_id"] for row in rows}

    def remember(self, of: str, given: Given) -> None:
        self.execute(
            "INSERT OR REPLACE INTO remembered (of, profile, size, kinds) VALUES (?, ?, ?, ?)",
            (of, given.profile, given.size, json.dumps(dict(given.kinds))),
        )

    def put_draft(self, row: DraftRow) -> None:
        """Make `row` the draft of its query. Run it in the transaction that read the one before."""
        typed = vars(row.typed) if row.typed is not None else {}
        given = {**vars(row), **typed}
        columns = _DRAFT.split(", ")
        self.execute(
            f"INSERT OR REPLACE INTO drafts ({_DRAFT}) VALUES ({', '.join('?' * len(columns))})",
            tuple(given.get(column) for column in columns),
        )

    def next_rev(self, query_id: str) -> int:
        """The number a new revision of the query takes, as far as its rows tell: its files may
        tell of more (`toft_query.saving`)."""
        return next_rev(self, query_id, _NUMBERS)

    def keep(
        self,
        query: QueryRow,
        *,
        sha256: str,
        sql: bytes,
        change: Change = NO_CHANGE,
        indexed: bool = True,
        marked: Collection[str] | None = None,
    ) -> RevisionRow:
        """Revision `query.latest` of `query`, which holds `sql`: made if it is not there, and the
        latest from now on, the one a search reads (unless not `indexed`: the search index is
        broken) and whose binds are the query's (`bind`, which takes `marked`). Runs in the
        caller's transaction, so two saves at once take two numbers."""
        at = stamp(ages.now())
        ((num,),) = (
            tuple(row.values())
            for row in self.execute(
                "INSERT INTO queries (id, engine, latest, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET latest = excluded.latest,"
                " updated_at = CASE latest WHEN excluded.latest THEN updated_at"
                " ELSE excluded.updated_at END RETURNING num",
                (query.id, query.engine, query.latest, at, at),
            )
        )
        row = RevisionRow(query.id, query.latest, sha256, len(sql), at, **vars(change))
        self.add(row)
        if indexed:
            self.execute(f"DELETE FROM {SEARCH} WHERE rowid = ?", (num,))
            self._index(num, sql.decode("utf-8"))
        self.bind(query, sql.decode("utf-8"), marked)
        kept = self.revision(query.id, query.latest)
        assert kept is not None  # it was just made, or found
        return kept

    def add(self, row: RevisionRow) -> None:
        """A revision's row, unless the query has one with that text."""
        self.execute(
            f"INSERT INTO revisions ({_REVISION}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (query_id, sha256) DO NOTHING",
            (
                row.query_id,
                row.rev,
                row.sha256,
                row.bytes,
                row.saved_at,
                *vars(row.change).values(),
            ),
        )

    def _index(self, num: int, sql: str) -> None:
        self.execute(
            f"INSERT INTO {SEARCH} (rowid, words, text) VALUES (?1, {index_text('?2')}, ?2)",
            (num, sql),
        )

    # -- the search index --------------------------------------------------------------------

    def migrated(self, version: int) -> None:
        """Make the search index of the texts that the one before had: the files are not the
        catalog's to read. When one of them can't be read there is none afterwards, rather than one
        that lacks some: a search then says how to make it from the files."""
        if version == WITH_BINDS:
            self._bind_every()
        if version != WITHOUT_MARKS or not self.path.exists():
            return super().migrated(version)  # one that is not in its place yet is new, and empty
        with self.beside() as before:
            try:
                self.replace_index(lambda: self._fill_from(before))
            except _Unread:
                self._drop_index(SEARCH)

    def _bind_every(self) -> None:
        """The binds of every query, out of the texts that the search index has. A query whose text
        is not there, or is another than was saved, has none until its page asks or it is saved."""
        rows = self.query("SELECT num, id, engine, latest FROM queries")
        for row in rows:  # one at a time: each may be 1 MB
            query = QueryRow(**_without(row, "num"))
            try:
                sql = self.indexed(query.id)
            except HandlerError as exc:
                if may_be_the_index(exc):
                    return  # none of them can be read
                raise
            saved = self.revision(query.id, query.latest)
            if sql and saved is not None and digest(sql.encode()) == saved.sha256:
                self.bind(query, sql)

    def _fill_from(self, before: Self) -> None:
        """Fill the search index with the texts of the one there was, which `before` still has."""

        def read(sql: str, *args: Any) -> list[dict[str, Any]]:
            try:
                return before.query(sql, args)
            except HandlerError as exc:
                if not may_be_the_index(exc):
                    raise
                raise _Unread from None

        numbers = [r["num"] for r in read(f"SELECT id AS num FROM {_TEXTS}")]
        with self.telling(len(numbers)) as done:
            for num in numbers:  # one at a time: each may be 1 MB
                ((sql,),) = (r.values() for r in read(f"SELECT c0 FROM {_TEXTS} WHERE id = ?", num))
                self._index(num, sql)
                done(1)

    def fill_index(self) -> None:
        """Nothing: its texts are files, which `make_index` is given."""

    def _latest(self) -> dict[int, RevisionRow]:
        """Each query's latest revision, by the query's `num`."""
        columns = ", ".join(f"r.{c}" for c in _REVISION.split(", "))
        rows = self.query(
            f"SELECT q.num, {columns} FROM queries q"
            " JOIN revisions r ON r.query_id = q.id AND r.rev = q.latest"
        )
        return {r["num"]: RevisionRow(**_without(r, "num")) for r in rows}

    def index_in_step(self) -> bool:
        """Whether it holds the text of each query's latest revision and nothing else, as the
        revisions' sha256s tell. An empty text is a revision whose file could not be read when
        the search index was made."""
        latest = self._latest()
        if {r["rowid"] for r in self.query(f"SELECT rowid FROM {SEARCH}")} != set(latest):
            return False
        for num, row in latest.items():  # one at a time: each may be 1 MB
            held = self.one(
                f"SELECT text, words IS {index_text('text')} AS same FROM {SEARCH} WHERE rowid = ?",
                (num,),
            )
            if held is None or not held["same"]:
                return False
            if held["text"] and digest(held["text"].encode()) != row.sha256:
                return False
        return True

    def make_index(self, read: Callable[[RevisionRow], str | None]) -> None:
        """Make the search index again from the texts `read` gives of the latest revisions."""

        def fill() -> None:
            for num, row in self._latest().items():
                self._index(num, read(row) or "")

        self.rebuild_index(fill)

    # -- search ------------------------------------------------------------------------------

    def with_word(self, word: str, *, starts: bool = False) -> set[str]:
        """The queries whose SQL holds `word`, any case; with `starts`, a word that starts so."""
        rows = self.query(
            f"SELECT q.id FROM {SEARCH} JOIN queries q ON q.num = {SEARCH}.rowid"
            f" WHERE {SEARCH} MATCH ?",
            (_term(word, starts),),
        )
        return self.sure({r["id"] for r in rows}, TypedWords([word], starts=starts))

    def ranked(self, words: Collection[str], *, starts: bool = False) -> dict[str, float]:
        """The queries whose SQL holds any of `words` (with `starts`, a word that starts so), each
        with how well (the lower the better), as FTS5's bm25 weighs them."""
        rows = self.query(
            f"SELECT q.id, bm25({SEARCH}) AS rank FROM {SEARCH}"
            f" JOIN queries q ON q.num = {SEARCH}.rowid WHERE {SEARCH} MATCH ?",
            (_any(words, starts),),
        )
        return {r["id"]: r["rank"] for r in rows}

    def indexed(self, query_id: str) -> str | None:
        """The query's SQL as the search index has it; None when it has none."""
        found = self.one(
            f"SELECT text FROM {SEARCH} WHERE rowid = (SELECT num FROM queries WHERE id = ?)",
            (query_id,),
        )
        return None if found is None else found["text"]


def _draft_in(row: dict[str, Any]) -> DraftRow:
    typed = {field.name: row[field.name] for field in fields(Typed)}
    its = {name: value for name, value in row.items() if name not in typed}
    return DraftRow(**its, typed=None if row["sql"] is None else Typed(**typed))


def _binds_in(sql: str, engine: str) -> tuple[str, ...]:
    """The binds of a text, none of one that can't be read: no save takes one, and it runs not."""
    try:
        return bind_names(sql, engine)
    except HandlerError as exc:
        if exc.code != SQL_UNREADABLE:
            raise
        return ()


def _term(word: str, starts: bool) -> str:
    return phrase(word) + "*" * starts


def _any(words: Iterable[str], starts: bool) -> str:
    return " OR ".join(_term(word, starts) for word in words)


def _without(row: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k != key}
