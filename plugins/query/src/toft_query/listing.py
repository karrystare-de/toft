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
from dataclasses import dataclass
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
    catalog = level.catalog
    keys = {folded(word): word for word in words}
    left: list[Listed] | None = None
    in_all: set[str] | None = None
    in_any: set[str] = set()
    for key, word in keys.items():
        in_sql = catalog.with_word(word, starts=starts) if catalog is not None else set()
        in_any |= in_sql
        if sql_alone:
            in_all = in_sql if in_all is None else in_all & in_sql
            if not in_all:
                return []
            continue
        left = [
            q for q in (level.queries if left is None else left)
            if q.artifact.id in in_sql or any(q.has(key, where) for where in OWNER_S)
        ]  # fmt: skip
        if not left:
            return []
    if in_all is not None:
        left = [q for q in level.queries if q.artifact.id in in_all]
    assert left is not None  # a search is for a word at least
    if ids is not None:
        left = [q for q in left if q.artifact.shown_id in ids]
    marked = list(keys.values())[:RANKED_WORDS]
    ranks = catalog.ranked(marked, starts=starts) if catalog is not None else {}
    typed = Typed(words, starts=starts)

    def sql_of(q: Listed) -> str | None:
        return catalog.indexed(q.artifact.id) if catalog and q.artifact.id in ranks else None

    def as_typed(q: Listed) -> bool:
        said = "\n".join((q.artifact.name.name, q.artifact.description or "", *q.artifact.tags))
        return typed.in_text(said) or bool(sql := sql_of(q)) and typed.in_text(f"{said}\n{sql}")

    has_marks = {q.artifact.id: as_typed(q) for q in left}

    def order(q: Listed) -> tuple[bool, int, int, float, str]:
        named = () if sql_alone else keys
        in_name = sum(q.has(key, "name") for key in named)
        said = sum(q.has(key, "description") or q.has(key, "tags") for key in named)
        rank = ranks.get(q.artifact.id, 0.0)  # bm25 is below 0
        return not has_marks[q.artifact.id], -in_name, -said, rank, *q.keys["name"]

    def places(q: Listed) -> tuple[str, ...]:
        owner_s = () if sql_alone else OWNER_S
        said = [where for where in owner_s if any(q.has(key, where) for key in keys)]
        return (*said, IN_SQL) if q.artifact.id in in_any else tuple(said)

    def hit(q: Listed) -> Hit:
        if not (sql := sql_of(q)):
            return Hit(q, has_marks[q.artifact.id], places(q), None)
        shown = shown_lines(sql)
        line = line_of(sql, shown, marked, starts=starts)
        snippet = snippet_of("\n".join(shown), marked, starts=starts)
        if snippet is None and line is not None:  # only what is hidden holds them
            snippet = line[1]
        return Hit(q, has_marks[q.artifact.id], places(q), snippet, *(line or ()))

    return [hit(q) for q in sorted(left, key=order)[:limit]]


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
