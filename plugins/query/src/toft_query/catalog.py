"""`QueryCatalog`: a level's saved queries and their revisions (`catalogs/query.sqlite`).

A query is kept under its artifact's id. Its name, its description, its tags and its status are
the artifact's and are not repeated here, so a rename or a tag changes one catalog and the two
never disagree. A revision's SQL is a file (`toft_query.files`); its row has the sha256 and the
size the file was written with, which tell a file changed by hand. Revisions are numbered from
1 and never change, and `latest` is the number of the one saved last: saving an earlier
revision's text makes that one the latest again. `updated_at` is when the latest one became so.

The search index (`query_search`, FTS5) holds the SQL of each query's latest revision, under
the query's `num`. `keep` writes it in the transaction that makes the revision the latest, so no
crash falls between the two. The text is in no row, so the search index is made again from the
files (`make_index`), and the sha256 of each revision tells whether it holds the right one. A
save goes on without a broken one (`toft_query.saving`): the queries are whole.

A revision's row says what it changed in the one before it (`Change`), for lists to show without
reading two files of each query. Nothing is decided by it, and a revision may have none: the first,
one kept before toft wrote it, one after a revision whose file was damaged, and one the doctor
read in."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import HandlerError
from toft.core.search import INDEX_STALE, IndexedCatalog, SearchIndex, phrase, snippet_of

SEARCH = "query_search"
SEARCH_TABLE = f"""CREATE VIRTUAL TABLE {SEARCH} USING fts5(
        sql, tokenize = 'unicode61 remove_diacritics 2'
    )"""
INDEX = SearchIndex(
    name=SEARCH,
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
    f"""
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
    {SEARCH_TABLE}
    """,
    """
    ALTER TABLE revisions ADD COLUMN added INTEGER;
    ALTER TABLE revisions ADD COLUMN removed INTEGER;
    ALTER TABLE revisions ADD COLUMN changed TEXT
    """,
)
_REVISION = "query_id, rev, sha256, bytes, saved_at, added, removed, changed"


@dataclass(frozen=True, kw_only=True)
class QueryRow:
    """A query: its engine, and the number of the revision saved last."""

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


def digest(sql: bytes) -> str:
    return hashlib.sha256(sql).hexdigest()


def may_be_the_index(exc: HandlerError) -> bool:
    """Whether a change failed as one does when only the search index is broken: then the same
    change without it goes through, or fails for its own reason."""
    return exc.code in _INDEX_FAILS


class QueryCatalog(IndexedCatalog):
    NAME = "query"
    MIGRATIONS = MIGRATIONS
    INDEX = INDEX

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
            " LEFT JOIN revisions ON query_id = id AND rev = latest"
        )
        return {
            r["id"]: (
                QueryRow(id=r["id"], engine=r["engine"], latest=r["latest"]),
                r["updated_at"],
                Change(r["added"], r["removed"], r["changed"]),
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

    # -- changes -----------------------------------------------------------------------------

    def next_rev(self, query_id: str) -> int:
        """The number after the highest one a revision of the query has had, as far as its rows
        tell: a number whose row was lost while it was the latest never comes to mean another
        text."""
        found = self.one(
            "SELECT 1 + max("
            "(SELECT coalesce(max(latest), 0) FROM queries WHERE id = ?),"
            "(SELECT coalesce(max(rev), 0) FROM revisions WHERE query_id = ?)) AS rev",
            (query_id, query_id),
        )
        assert found is not None  # an aggregate gives one row
        return found["rev"]

    def keep(
        self,
        query: QueryRow,
        *,
        sha256: str,
        sql: bytes,
        change: Change = NO_CHANGE,
        indexed: bool = True,
    ) -> RevisionRow:
        """Revision `query.latest` of `query`, which holds `sql`: made if it is not there, and
        the latest from now on, the one a search reads (unless not `indexed`: the search index
        is broken). Runs in the caller's transaction, so two saves at once take two numbers."""
        at = stamp(datetime.now(UTC))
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
        self.execute(f"INSERT INTO {SEARCH} (rowid, sql) VALUES (?, ?)", (num, sql))

    # -- the search index --------------------------------------------------------------------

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
            held = self.one(f"SELECT sql FROM {SEARCH} WHERE rowid = ?", (num,))
            if held is None or (held["sql"] and digest(held["sql"].encode()) != row.sha256):
                return False
        return True

    def make_index(self, read: Callable[[RevisionRow], str | None]) -> None:
        """Make the search index again from the texts `read` gives of the latest revisions."""

        def fill() -> None:
            for num, row in self._latest().items():
                self._index(num, read(row) or "")

        self.rebuild_index(fill)

    # -- search ------------------------------------------------------------------------------

    def with_word(self, word: str) -> set[str]:
        """The queries whose SQL holds `word`, any case."""
        rows = self.query(
            f"SELECT q.id FROM {SEARCH} JOIN queries q ON q.num = {SEARCH}.rowid"
            f" WHERE {SEARCH} MATCH ?",
            (phrase(word),),
        )
        return {r["id"] for r in rows}

    def ranked(self, words: Collection[str]) -> dict[str, float]:
        """The queries whose SQL holds any of `words`, each with how well (the lower the
        better), as FTS5's bm25 weighs them."""
        rows = self.query(
            f"SELECT q.id, bm25({SEARCH}) AS rank FROM {SEARCH}"
            f" JOIN queries q ON q.num = {SEARCH}.rowid WHERE {SEARCH} MATCH ?",
            (_any(words),),
        )
        return {r["id"]: r["rank"] for r in rows}

    def snippet(self, query_id: str, words: Collection[str]) -> str | None:
        """A few words of the query's SQL around those of `words` it holds, each marked; None
        when it holds none."""
        found = self.one(
            f"SELECT sql FROM {SEARCH} WHERE rowid = (SELECT num FROM queries WHERE id = ?)",
            (query_id,),
        )
        return None if found is None else snippet_of(found["sql"], words)


def _any(words: Iterable[str]) -> str:
    return " OR ".join(map(phrase, words))


def _without(row: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k != key}
