"""What list and search show: each level's queries, joined from their artifacts (name,
description, tags) and the query catalog (engine, latest revision), and those that hold every
word searched for.

A word is looked for as part of a name, a description or a tag, and as whole words of the
latest revision's SQL (or as the start of one, while it is typed), through the catalog's search
index, in any case and with or without its marks. The best first: a query that has the marks as
they were typed, then one whose name holds more of the words, then more of them in its tags or
description, then the SQL as the search index ranks it, then by name. A search of the SQL alone
goes by that rank. A hit says in which of the four its words were found (`found_in`), and the line
of its SQL that holds the most of them (`line_of`).

What a hit shows of the SQL is told without the secrets in it (`shown_lines`), whoever asks: a
password that stands in a query finds it, and shows nowhere."""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import dataclass, replace
from functools import cached_property, partial
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import LevelRead, from_tenant, read_levels
from toft.core.redact import Scrubber
from toft.core.search import (
    AROUND_CHARS,
    CUT,
    HIGHLIGHT,
    Typed,
    folded,
    highlighted,
    snippet_of,
)
from toft.dispatch.named import NamedArtifact
from toft_query.catalog import NO_CHANGE, Change, QueryCatalog, QueryRow
from toft_query.saved import UPGRADE, SavedQueries, unfinished

# a query as list and search give it: its columns and their types
LINE = {
    "name": str,
    "engine": str,
    "rev": int,
    "description": str,
    "tags": list,
    "updated": str,
    "id": str,
}
_LINE_END = re.compile(r"\r\n|\r|\n")
_HIDES = Scrubber()
OWNER_S = ("name", "tags", "description")  # where the owner says something of a query
IN_SQL = "sql"  # and the fourth place that a word is found in
LINE_CHARS = 2 * AROUND_CHARS  # of a line in which nothing is marked
RANKED_WORDS = 32  # the search index ranks and marks this many: more in one FTS5 query is refused


@dataclass(frozen=True)
class Listed:
    """A query as its level has it: its artifact, and its catalog row and when its latest
    revision became so (None: its first save has not finished, or something took them)."""

    artifact: NamedArtifact
    query: QueryRow | None
    updated: str | None
    change: Change = NO_CHANGE

    @property
    def line(self) -> dict[str, Any]:
        one = self.artifact
        return {
            "name": one.name.shown,
            "engine": self.query.engine if self.query is not None else None,
            "rev": self.query.latest if self.query is not None else None,
            "description": one.description,
            "tags": list(one.tags),
            "updated": self.updated,
            "id": one.shown_id,
        }

    def told(self, wide: bool) -> dict[str, Any]:
        """Its line, with what its last change was when the list is a `wide` one."""
        return {**self.line, **vars(self.change)} if wide else self.line

    @cached_property
    def keys(self) -> dict[str, tuple[str, ...]]:
        """What the owner says of it, by where: its name, its tags and its description."""
        one = self.artifact
        said = {"name": (one.name.name,), "tags": one.tags, "description": (one.description or "",)}
        return {where: tuple(folded(text) for text in texts) for where, texts in said.items()}

    def has(self, key: str, where: str) -> bool:
        return any(key in text for text in self.keys[where])


@dataclass(frozen=True)
class Level:
    """A level's queries by name (`read` for whoever asks for them), its catalog, open for the
    level's turn only, and whether it is personal's, read from a tenant."""

    read: Callable[[], list[Listed]]
    catalog: QueryCatalog | None
    personal: bool

    @cached_property
    def queries(self) -> list[Listed]:
        return self.read()


@dataclass(frozen=True)
class Hit:
    """A query that holds every word, whether it has the marks that were typed, where it holds
    them (`OWNER_S`, `IN_SQL`), its SQL around the words it holds (None: none of them), and the
    number and the text of the line that holds the most of them (`line_of`)."""

    query: Listed
    as_typed: bool
    found_in: tuple[str, ...]
    snippet: str | None
    line: int | None = None
    in_line: str | None = None

    def told(self, wide: bool) -> dict[str, Any]:
        """It as search gives it, with the words of its line when that is a `wide` one."""
        said = {
            **self.query.told(wide),
            "found_in": list(self.found_in),
            "line": self.line,
            "snippet": self.snippet,
        }
        return {**said, "in_line": self.in_line} if wide else said


def levels(saved: SavedQueries, warnings: list[Issue], only: str | None = None) -> Iterator[Level]:
    """Each level a list or a search reads: the call's own, then, from a tenant, personal's; or
    `only` the tenant's or personal's, INVALID_PARAMS for a tenant's in a personal session.
    One that can't be read is left out, with a warning in `warnings`; so is a query whose
    first save has not finished told there. It is listed: it has the name."""
    tenant = from_tenant(saved.tenant)
    if only == "tenant" and not tenant:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "a personal session has no tenant level: it reads only personal's queries",
            "Leave out `level`; a tenant's queries are read in its own session "
            "(toft --tenant NAME query search).",
        )
    for level in read_levels(QueryCatalog, saved.tenant, UPGRADE, "queries"):
        if only is not None and (only == "personal") != (level.personal or not tenant):
            continue
        if why := level.left_out:
            warnings.append(Issue.from_error(why))
            continue
        read = partial(_queries, saved, level, warnings)
        yield Level(read, level.catalog, level.personal)


def _queries(
    saved: SavedQueries, level: LevelRead[QueryCatalog], warnings: list[Issue]
) -> list[Listed]:
    artifacts, left_out = saved.named.every(personal=level.personal)
    warnings.extend(left_out)
    rows = level.catalog.every() if level.catalog is not None else {}
    queries = [Listed(one, *rows.get(one.id, (None, None, NO_CHANGE))) for one in artifacts]
    queries.sort(key=lambda q: q.artifact.name.name)
    warnings.extend(unfinished(q.artifact) for q in queries if q.query is None)
    return queries


def found(
    level: Level,
    words: Sequence[str],
    limit: int,
    *,
    starts: bool = False,
    sql_alone: bool = False,
    ids: Collection[str] | None = None,
) -> list[Hit]:
    """The level's queries that hold every one of `words`, the best first, up to `limit`. With
    `starts`, a word of the SQL may only start so; with `sql_alone`, the SQL holds them all, and
    the queries are not even read when none does; with `ids`, as the call's level names them, it is
    one of those."""
    asked = _Asked(level.catalog, words, starts, sql_alone)
    left = [q for q in asked.holding(level) if ids is None or q.artifact.shown_id in ids]
    return [asked.hit(q) for q in sorted(left, key=asked.order)[:limit]] if left else []


class _Asked:
    """What one search asks of one level's queries: which of them hold its words, which comes
    first, and what is shown of each."""

    def __init__(
        self, catalog: QueryCatalog | None, words: Sequence[str], starts: bool, sql_alone: bool
    ) -> None:
        self.catalog = catalog
        self.starts = starts
        self.keys = {folded(word): word for word in words}
        self.owner_s = () if sql_alone else OWNER_S
        self.typed = Typed(words, starts=starts)
        self.marked = list(self.keys.values())[:RANKED_WORDS]
        self.in_any: set[str] = set()  # the queries whose SQL holds a word
        self._typed_so: dict[str, bool] = {}  # by query: it may be 1 MB that is looked through

    def holding(self, level: Level) -> list[Listed]:
        """Those that hold every word. Each word leaves fewer to look at, and the queries are read
        once one of them may be found."""
        left: list[Listed] | None = None
        in_all: set[str] | None = None
        for key, word in self.keys.items():
            in_sql = self.catalog.with_word(word, starts=self.starts) if self.catalog else set()
            self.in_any |= in_sql
            if self.owner_s:
                every = level.queries if left is None else left
                left = [q for q in every if q.artifact.id in in_sql or self._said(q, key)]
            else:
                in_all = in_sql if in_all is None else in_all & in_sql
            if not (left or in_all):
                return []
        if in_all is not None:
            return [q for q in level.queries if q.artifact.id in in_all]
        return left or []

    def _said(self, q: Listed, key: str) -> bool:
        return any(q.has(key, where) for where in self.owner_s)

    @cached_property
    def ranks(self) -> dict[str, float]:
        """How well the SQL of each that holds a word holds them: the best is the lowest."""
        return self.catalog.ranked(self.marked, starts=self.starts) if self.catalog else {}

    def _sql(self, q: Listed) -> str | None:
        if self.catalog is None or q.artifact.id not in self.ranks:
            return None
        return self.catalog.indexed(q.artifact.id)

    def _as_typed(self, q: Listed) -> bool:
        """Whether it has the words with the marks they were typed with."""
        one = q.artifact
        if one.id not in self._typed_so:
            said = "\n".join((one.name.name, one.description or "", *one.tags))
            self._typed_so[one.id] = self.typed.in_text(said) or (
                bool(sql := self._sql(q)) and self.typed.in_text(f"{said}\n{sql}")
            )
        return self._typed_so[one.id]

    def order(self, q: Listed) -> tuple[bool, int, int, float, str]:
        named = self.keys if self.owner_s else ()
        in_name = sum(q.has(key, "name") for key in named)
        said = sum(q.has(key, "description") or q.has(key, "tags") for key in named)
        rank = self.ranks.get(q.artifact.id, 0.0)  # bm25 is below 0
        return not self._as_typed(q), -in_name, -said, rank, *q.keys["name"]

    def hit(self, q: Listed) -> Hit:
        places = [where for where in self.owner_s if any(q.has(key, where) for key in self.keys)]
        if q.artifact.id in self.in_any:
            places.append(IN_SQL)
        one = Hit(q, self._as_typed(q), tuple(places), None)
        if not (sql := self._sql(q)):
            return one
        shown = shown_lines(sql)
        line = line_of(sql, shown, self.marked, starts=self.starts)
        snippet = snippet_of("\n".join(shown), self.marked, starts=self.starts)
        if snippet is None and line is not None:  # only what is hidden holds them
            snippet = line[1]
        number, text = line or (None, None)
        return replace(one, snippet=snippet, line=number, in_line=text)


def shown_lines(sql: str) -> list[str]:
    """The lines of `sql` as they may be shown, with every secret in them replaced, before anything
    is cut or marked: a piece of one looks like none. Each keeps its number, as an editor counts
    them: of a secret of several lines the first has what stands for it, the others are empty."""
    ends = [end.end() for end in _LINE_END.finditer(sql)]
    return [line.rstrip("\r\n") for line in _HIDES.scrub_parts(sql, [0, *ends, len(sql)])]


def line_of(
    sql: str, shown: Sequence[str], words: Sequence[str], *, starts: bool = False
) -> tuple[int, str] | None:
    """The first line of `sql` that holds the most of `words`: its number from 1, and its text
    around them as it is `shown`, each marked (`snippet_of`); its beginning, when only a secret in
    it holds them. None when no line does: a word such as `customer_id` may stand on two lines."""
    held = [
        (number, line)
        for number, line in enumerate(_LINE_END.split(sql), 1)
        if highlighted(line, words, starts=starts) is not None
    ]
    if not held:
        return None

    def has(line: str) -> int:
        return sum(highlighted(line, [word], starts=starts) is not None for word in words)

    number, _ = max(held, key=lambda one: has(one[1])) if len(words) > 1 else held[0]
    line = shown[number - 1]
    said = snippet_of(line, words, starts=starts)
    return number, (said if said is not None else _beginning(line)).strip()


def _beginning(line: str) -> str:
    said = " ".join(line.replace(HIGHLIGHT, "").split())
    return said if len(said) <= LINE_CHARS else said[: LINE_CHARS - 1] + CUT
