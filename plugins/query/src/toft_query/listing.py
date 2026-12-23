"""What list and search show: each level's queries, joined from their artifacts (name,
description, tags) and the query catalog (engine, latest revision), and those that hold every
word searched for.

A word is looked for as part of a name, a description or a tag, and as whole words of the
latest revision's SQL, through the catalog's search index, in any case and without accents. The
best first: a query whose name holds more of the words, then more of them in its tags or
description, then the SQL as the search index ranks it, then by name."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from toft.contracts import Issue
from toft.core.personal import read_levels
from toft.core.search import without_accents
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
    def name_key(self) -> str:
        return without_accents(self.artifact.name.name)

    @cached_property
    def said_keys(self) -> tuple[str, ...]:
        """What the owner says of it: its description and its tags."""
        said = (self.artifact.description or "", *self.artifact.tags)
        return tuple(without_accents(text) for text in said)


@dataclass(frozen=True)
class Level:
    """A level's queries by name, and its catalog, open for the level's turn only."""

    queries: list[Listed]
    catalog: QueryCatalog | None


@dataclass(frozen=True)
class Hit:
    """A query that holds every word, and its SQL around those it holds (None: none of them)."""

    query: Listed
    snippet: str | None


def levels(saved: SavedQueries, warnings: list[Issue]) -> Iterator[Level]:
    """Each level a list or a search reads: the call's own, then, from a tenant, personal's.
    One that can't be read is left out, with a warning in `warnings`; so is a query whose
    first save has not finished told there. It is listed: it has the name."""
    for level in read_levels(QueryCatalog, saved.tenant, UPGRADE, "queries"):
        if why := level.left_out:
            warnings.append(Issue.from_error(why))
            continue
        artifacts, left_out = saved.named.every(personal=level.personal)
        warnings.extend(left_out)
        rows = level.catalog.every() if level.catalog is not None else {}
        queries = [Listed(one, *rows.get(one.id, (None, None, NO_CHANGE))) for one in artifacts]
        queries.sort(key=lambda q: q.artifact.name.name)
        warnings.extend(unfinished(q.artifact) for q in queries if q.query is None)
        yield Level(queries, level.catalog)


def found(level: Level, words: Sequence[str], limit: int) -> list[Hit]:
    """The level's queries that hold every one of `words`, the best first, up to `limit`."""
    catalog, left = level.catalog, level.queries
    if limit < 1:
        return []
    keys = {without_accents(word): word for word in words}
    for key, word in keys.items():
        if not left:
            return []
        in_sql = catalog.with_word(word) if catalog is not None else set()
        left = [q for q in left if q.artifact.id in in_sql or key in q.name_key or _said(q, key)]
    marked = list(keys.values())[:RANKED_WORDS]
    ranks = catalog.ranked(marked) if catalog is not None else {}

    def order(q: Listed) -> tuple[int, int, float, str]:
        in_name = sum(key in q.name_key for key in keys)
        said = sum(_said(q, key) for key in keys)
        return -in_name, -said, ranks.get(q.artifact.id, 0.0), q.name_key  # bm25 is below 0

    best = sorted(left, key=order)[:limit]
    return [Hit(q, _snippet(catalog, q, marked) if q.artifact.id in ranks else None) for q in best]


def _said(query: Listed, key: str) -> bool:
    return any(key in said for said in query.said_keys)


def _snippet(catalog: QueryCatalog | None, query: Listed, words: Sequence[str]) -> str | None:
    return None if catalog is None else catalog.snippet(query.artifact.id, words)
