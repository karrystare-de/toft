"""A catalog's search index, which a doctor checks and makes again: `SearchIndex` says what it is,
and `IndexedCatalog` keeps it."""

from __future__ import annotations

import functools
import json
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import ClassVar

from toft.core.catalog import Catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.search import pages
from toft.core.search.words import Typed
from toft.core.sizes import Progress

INDEX_STALE = "SEARCH_INDEX_STALE"  # a search index out of step, damaged or gone
_FTS5_PARTS = ("data", "idx", "content", "docsize", "config")
_FTS5_WORDS_ALONE = ("data", "idx", "config")
_A_TURN = 1000  # rows that go into a search index at once: between two, toft says how far it is
_SETTINGS_VERSION = 4  # of FTS5's config table, as FTS5 itself writes it into a new one


@dataclass(frozen=True, kw_only=True)
class SearchIndex:
    """A catalog's search index: an FTS5 table (`name`) of the rows of `rows`, its columns
    (`columns`) filled with each row's `values(<table>)`, kept in step by `triggers`, so every
    write to a row writes this table in the same statement. `statements` make the table and its
    triggers. `what` names the rows in a message (`the lookups`); `repair` and `personal_repair`
    are the commands that make it again, at the caller's level and at personal's read from a tenant.

    One of text that is in no row (a saved query's SQL is a file) has no `rows`, `columns`,
    `values` or `triggers`: its catalog says what it should hold (`index_in_step`) and fills it
    (`rebuild_index`). One that is not `copied` is FTS5's external content: it keeps the words
    alone, and reads the text where the catalog has it (a document's version).

    Migration `since` made it as it is, with another name than the one there was, `before`: that one
    can stay where it is when it can't be dropped (`replace_index`).

    `marks` names a second table that `statements` make, of the same texts with their marks
    (`Typed.query`), where the texts are too long to be read for each search. It keeps the words
    alone too, and not even how many: `detail = none, columnsize = 0`."""

    name: str
    what: str
    statements: tuple[str, ...]
    repair: str
    personal_repair: str
    rows: str = ""
    columns: tuple[str, ...] = ()
    values: Callable[[str], str] = str
    triggers: tuple[str, ...] = ()
    copied: bool = True
    marks: str = ""
    before: str = ""
    since: int = 0

    @property
    def names(self) -> tuple[str, ...]:
        """The FTS5 tables it is."""
        return (self.name, self.marks) if self.marks else (self.name,)

    @property
    def tables(self) -> frozenset[str]:
        """Those, and the tables FTS5 keeps them in."""
        parts = [part for part in _FTS5_PARTS if self.copied or part != "content"]
        held = {self.name, *(f"{self.name}_{part}" for part in parts)}
        if self.marks:
            held |= {self.marks, *(f"{self.marks}_{part}" for part in _FTS5_WORDS_ALONE)}
        return frozenset(held)


@functools.lru_cache(maxsize=16)
def _typed(asked: str) -> Typed:
    given = json.loads(asked)
    return Typed(given["words"], starts=given["starts"])


def _has_marks(text: str | None, asked: str) -> bool:
    return _typed(asked).in_text(text or "")


class IndexedCatalog(Catalog):
    """A catalog with a search index (`INDEX`). A damaged one, or a write that fails because
    it, or a part of it, is gone (a trigger writes to it), is SEARCH_INDEX_STALE,
    whose hint rebuilds it: what it is made from is whole, so it is never restored from a backup.
    Each search gives what it found through `sure`: a damaged index may find nothing and say nothing
    of it. `index_problem` tells a doctor what is wrong with it; `rebuild_index` makes it again,
    and `replace_index` makes it in a migration that changes how it is made.

    Its connection knows `has_marks(text, asked)`: whether a text has the marks that were typed
    (`Typed.asked`), to order the hits by."""

    INDEX: ClassVar[SearchIndex]

    def _set_up(self, con: sqlite3.Connection, synchronous: str | None) -> None:
        super()._set_up(con, synchronous)
        con.create_function("has_marks", 2, _has_marks, deterministic=True)

    def sure[T](self, found: T, typed: Typed) -> T:
        """`found`, what the search index gave for the words that were `typed`. When that is
        nothing, the pages the words are looked up in are read first, and SEARCH_INDEX_STALE says
        that they were overwritten: FTS5 takes many such a page for one without the word."""
        if not found and self._misleads(typed.terms):
            raise self._index_broken("is damaged")
        return found

    def _misleads(self, terms: list[bytes]) -> bool:
        with self.beside() as cat:
            try:
                cat.execute("BEGIN")  # one moment: a merge replaces the pages it was led to
                return pages.misleads(cat, self.INDEX.name, terms)
            except HandlerError as exc:
                if exc.code != INDEX_STALE:
                    raise
                return True

    def index_problem(self) -> str | None:
        """What is wrong with the search index, or None when it is whole and in step: it is missing,
        a trigger that keeps it in step is gone, FTS5's integrity check fails (a damaged
        block), no search comes to a page of it, or it holds other text than the rows (a VACUUM
        renumbered them). The integrity check is an INSERT, so a read-only catalog (personal's,
        read from a tenant) leaves it out; a damaged block there still fails a search, saying
        so."""
        index = self.INDEX
        held = self.query("SELECT name FROM sqlite_master WHERE type IN ('table', 'trigger')")
        missing = {*index.names, *index.triggers} - {r["name"] for r in held}
        if not missing.isdisjoint(index.names):
            return "the search index is missing"
        if missing:
            return "changes no longer reach the search index: a trigger is missing"
        try:
            for name in index.names if not self.read_only else ():
                self.execute(f"INSERT INTO {name} ({name}) VALUES ('integrity-check')")
            unreached = any(pages.unreached(self, name) for name in index.names)
        except HandlerError as exc:
            if exc.code != INDEX_STALE:
                raise
            unreached = True
        if unreached:
            return "the search index is damaged"
        if not self.index_in_step():
            return f"the search index holds other text than {index.what}"
        return None

    def index_in_step(self) -> bool:
        """Whether the search index, whole, holds the text of the rows. A catalog whose text is
        in no row asks its own question here."""
        index = self.INDEX
        columns = ", ".join(index.columns)
        text = self.query(f"SELECT rowid, {columns} FROM {index.name} ORDER BY rowid")
        rows = self.query(
            f"SELECT rowid, {index.values(index.rows)} FROM {index.rows} ORDER BY rowid"
        )
        return [tuple(r.values()) for r in text] == [tuple(r.values()) for r in rows]

    def rebuild_index(self, fill: Callable[[], None] | None = None) -> None:
        """Make the search index and its triggers again, in a transaction of its own, filled by
        `fill`, or as the catalog itself fills it (`fill_index`)."""
        with self._making(), self.transaction():
            self._make_index(fill)

    def migrated(self, version: int) -> None:
        if version == self.INDEX.since:
            self.replace_index()

    def replace_index(self, fill: Callable[[], None] | None = None) -> None:
        """In a migration: make the search index, and drop the one there was. That one stays, and is
        read and written by nobody from then on, when a page of it is damaged: SQLite reads each
        page of a table to drop it. With a damaged page in the rows there is no index afterwards,
        and what a search then says leads to the damage; the rest of the catalog goes on."""
        index = self.INDEX
        with self._making():
            if self._is_whole(f"{index.before}_{part}" for part in _FTS5_PARTS):
                self._drop_index(index.before)
            if index.rows and not self._is_whole([index.rows]):
                self._drop_triggers()
            else:
                self._make_index(fill)

    def _is_whole(self, tables: Iterable[str]) -> bool:
        """Whether SQLite can read every page of those of `tables` that there are. It is asked
        beside the open transaction, which could write nothing more after a damaged one."""
        if not self.path.exists():
            return True  # a new catalog, which is not in its place yet
        with self.beside() as cat:
            try:
                held = {r["name"] for r in cat.query("SELECT name FROM sqlite_master")}
                there = held.intersection(tables)
                said = [cat.one(f"PRAGMA quick_check({name})") for name in there]
            except HandlerError as exc:
                if exc.code not in ("CATALOG_CORRUPT", INDEX_STALE):
                    raise
                return False
        return all(row == {"quick_check": "ok"} for row in said)

    def _drop_triggers(self) -> None:
        for trigger in self.INDEX.triggers:
            self.execute(f"DROP TRIGGER IF EXISTS {trigger}")

    def _make_index(self, fill: Callable[[], None] | None = None) -> None:
        """Make it in the transaction that is open, in the place of the one of its name. That one
        may lack a part, or hold what is not its own, but no page of it may be damaged."""
        index = self.INDEX
        self._drop_triggers()
        for name in index.names:
            self._drop_index(name)
        for statement in index.statements:
            self.execute(statement)
        (fill or self.fill_index)()

    @contextmanager
    def _making(self) -> Iterator[None]:
        """While the index is made, a failure that says to make it again says that the file is
        damaged: its list of empty pages, for one, without which it takes no new page."""
        try:
            yield
        except HandlerError as exc:
            if exc.code != INDEX_STALE:
                raise
            raise super()._damaged("SQLITE_CORRUPT") from exc

    def fill_index(self) -> None:
        """Fill the empty search index from the rows, some at a time, and say how far that is
        (`telling`). A catalog whose index is not made of rows fills it here in its own way."""
        index = self.INDEX
        columns = ", ".join(index.columns)
        ((count,),) = (r.values() for r in self.query(f"SELECT count(*) AS n FROM {index.rows}"))
        with self.telling(count) as done:
            last = -(2**63)
            while True:
                turn = f"SELECT rowid FROM {index.rows} WHERE rowid > ? ORDER BY rowid LIMIT ?"
                found = self.one(
                    f"SELECT count(*) AS n, max(rowid) AS last FROM ({turn})", (last, _A_TURN)
                )
                if found is None or not found["n"]:
                    return
                self.execute(
                    f"INSERT INTO {index.name} (rowid, {columns}) SELECT rowid,"
                    f" {index.values(index.rows)} FROM {index.rows} WHERE rowid > ? AND rowid <= ?",
                    (last, found["last"]),
                )
                last = found["last"]
                done(found["n"])

    @contextmanager
    def telling(self, count: int) -> Iterator[Callable[[int], None]]:
        """How far the filling is, on a terminal: told how many more of `count` texts are in. One
        that takes less than a second says nothing."""
        what = f"the search index of {self.path.name} again:"
        progress = Progress(count, verbs=(f"making {what}", f"made {what}"), counted="{:,}".format)
        yield progress.add
        if progress.said:
            progress.finish()

    def _drop_index(self, name: str) -> None:
        drop = f"DROP TABLE IF EXISTS {name}"
        try:
            self.execute(drop)
        except HandlerError as exc:
            if exc.code != INDEX_STALE:  # a full disk has ended the transaction
                raise
            # FTS5 opens a table to drop it, and its settings are gone: make some
            settings = f"{name}_config"
            self.execute(f"CREATE TABLE IF NOT EXISTS {settings} (k PRIMARY KEY, v) WITHOUT ROWID")
            self.execute(f"REPLACE INTO {settings} VALUES ('version', {_SETTINGS_VERSION})")
            self.execute(drop)

    def _damaged(self, name: str) -> HandlerError:
        """A damaged virtual table is the search index (the catalog has no other). With a part of
        it gone, SQLite says the file is damaged, and it is not."""
        broken = "is damaged" if name == "SQLITE_CORRUPT_VTAB" else self._index_lack()
        return super()._damaged(name) if broken is None else self._index_broken(broken)

    def _statement_failed(self, code: int, name: str) -> HandlerError:
        """A statement that failed while the search index is gone (a trigger writes to it)
        failed for that. So did one that broke a rule of no name: that of a table has a code of its
        own (SQLITE_CONSTRAINT_CHECK), and FTS5's is this one, when its list of parts was
        overwritten and it gives a new part the number of one that is there."""
        broken = self._index_lack() if code == sqlite3.SQLITE_ERROR else None
        if code == sqlite3.SQLITE_CONSTRAINT:
            broken = "is damaged"
        return (
            super()._statement_failed(code, name) if broken is None else self._index_broken(broken)
        )

    def _index_lack(self) -> str | None:
        """What the search index lacks to be read at all, or None: asked of the open connection
        itself, since a refusal is being chosen, so nothing here may fail into another."""
        con, index = self._con, self.INDEX
        if con is None:
            return None
        try:
            held = {
                r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
        except sqlite3.Error:
            return None
        if not held.issuperset(index.names):
            return "is missing"
        if not index.tables <= held:
            return "is damaged"
        try:
            for name in index.names:
                con.execute(f"SELECT 1 FROM {name} LIMIT 1").fetchone()
        except sqlite3.Error as exc:
            return "is damaged" if exc.sqlite_errorcode == sqlite3.SQLITE_ERROR else None
        return None

    def _index_broken(self, what: str) -> HandlerError:
        index = self.INDEX
        repair = index.personal_repair if self.read_only else index.repair
        return HandlerError(
            ErrorCategory.RESOURCE,
            INDEX_STALE,
            f"the search index in {self.path.name} {what}; {index.what} are whole",
            f"Make it again from {index.what}: {repair}",
        )
