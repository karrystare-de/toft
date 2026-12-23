"""`artifacts.search`: artifacts ranked by the words of their name, description and tags, the
best first, each with a snippet that marks the matched words, narrowed by the filters
`graph` shares. From a tenant it reads personal's too, read-only.

The text is the owner's: run history keeps its length only, and no refusal repeats it."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from toft.artifacts import fields
from toft.artifacts.base import Report
from toft.artifacts.catalog import INDEX_BROKEN, MATCH_END, MATCH_START, SearchHit, Sort
from toft.artifacts.filters import FilterParams, Narrow, known_types
from toft.artifacts.levels import Found, Levels, Where
from toft.artifacts.reads import Read
from toft.contracts import Issue
from toft.core import search
from toft.core.errors import HandlerError
from toft.core.search import HIGHLIGHT
from toft.dispatch import Request

EXAMPLE = 'toft artifacts search "q3 revenue"'
AFTER_ALL = 0.0  # a rank after every match's: bm25 gives a match less than nothing


@dataclass(frozen=True, kw_only=True)
class SearchParams(FilterParams):
    text: str = field(
        metadata={
            "help": "The words to look for in names, descriptions and tags; each must match, "
            "in any case. A word that starts with - goes after --: search -- -draft.",
            "positional": True,
            "unrecorded": True,
        }
    )
    part: bool = field(
        default=False,
        metadata={
            "help": "Match parts too, as while you type: the start of a word, or any part of a "
            "name."
        },
    )
    wide: bool = field(
        default=False,
        metadata={"help": "More columns: kind, stage, tags, when it changed, and read-only."},
    )
    limit: int = field(default=20, metadata={"help": "At most this many (default 20)."})


def fts_query(text: str, *, part: bool = False) -> str:
    """`text` as an FTS5 query that holds no syntax (`toft.core.search.fts_query`), the text
    read in NFC, as artifacts keep theirs.

    A word that casefolds to other letters than its lower case (`Straße` to `strasse`) may
    also match casefolded in the names' `name_key`, so a name matches both ways, as `find`
    compares names; the index folds case letter by letter, so `STRASSE` finds `Straße`'s
    key already. With `part`, a word may be only the start of one."""
    if part:
        return search.fts_query(text, EXAMPLE, term=lambda word: _word(word, "*"))
    return search.fts_query(text, EXAMPLE, term=_word)


def _word(word: str, start: str = "") -> str:
    typed, key = search.phrase(word) + start, fields.name_key(word)
    if key == word.lower():
        return typed
    return f"({typed} OR name_key : {search.phrase(key)}{start})"


def snippet(hit: SearchHit) -> str:
    """The text a hit shows: the part of its description, else of its tags, else its name,
    that holds a matched word, on one line with each match between `HIGHLIGHT`s; its name
    as it is when only the casefolded name matched (STRASSE for Straße)."""
    text = next(
        (t for t in (hit.description, hit.tags, hit.name) if t and MATCH_START in t), hit.row.name
    )
    line = " ".join(text.split())
    return line.replace(MATCH_START, HIGHLIGHT).replace(MATCH_END, HIGHLIGHT)


class Search(Read):
    """Search names, descriptions and tags for words, the best match first, with snippets."""

    name = "artifacts.search"
    params_cls = SearchParams
    tables = {"artifacts": dict.fromkeys(("id", "type", "name", "level", "status", "snippet"), str)}

    def run(self, levels: Levels, p: SearchParams, r: Request) -> Report:
        query = fts_query(p.text, part=p.part)
        search.check_limit(p.limit)
        narrow = Narrow.of(p, known_types(self.context.dispatcher), levels.from_tenant)
        narrow = replace(narrow, filter=replace(narrow.filter, trash=False))
        found: list[tuple[SearchHit, Found]] = []
        for at in levels.readable(narrow.level):
            hits = self.hits(levels, at, query, narrow, p.limit)
            if p.part and len(hits) < p.limit:
                hits += self.by_name(at, p.text, narrow, hits, p.limit - len(hits))
            found += [(hit, Found(hit.row, personal=at.personal)) for hit in hits]
        # each level's index ranks its own artifacts; merged, a tie goes to the newer change
        found.sort(key=lambda pair: (pair[0].row.updated_at, pair[0].row.id), reverse=True)
        found.sort(key=lambda pair: pair[0].rank)
        lines = [
            self.line(levels, hit, at) | (more(at) if p.wide else {})
            for hit, at in found[: p.limit]
        ]
        return {"artifacts": lines}

    @staticmethod
    def by_name(
        at: Where, text: str, narrow: Narrow, had: list[SearchHit], limit: int
    ) -> list[SearchHit]:
        """The artifacts whose name holds each word of `text` inside another word, after every
        match of the index (which knows only how a word starts)."""
        parts = tuple(fields.name_key(word) for word in text.split())
        known = {hit.row.id for hit in had}
        rows = at.catalog.listed(
            replace(narrow.filter, name_parts=parts), Sort(), limit + len(known), rare=True
        )
        fresh = [one.row for one in rows if one.row.id not in known][:limit]
        return [SearchHit(row, AFTER_ALL, row.name, None, None) for row in fresh]

    @staticmethod
    def hits(levels: Levels, at: Where, query: str, narrow: Narrow, limit: int) -> list[SearchHit]:
        """The catalog's matches; none from personal's, read from a tenant, when its index is
        broken: it is left out with a warning, as an outdated one is."""
        try:
            return at.catalog.matching(query, narrow.filter, limit)
        except HandlerError as exc:
            if not at.personal or exc.code != INDEX_BROKEN:
                raise
            what = f"personal's artifacts are left out: {exc.message}"
            levels.warnings.append(Issue(exc.code, what, exc.hint))
            return []

    @staticmethod
    def line(levels: Levels, hit: SearchHit, at: Found) -> Report:
        return {
            "id": at.ref,
            "type": hit.row.type,
            "name": at.name,
            "level": levels.level_of(at),
            "status": hit.row.status,
            "snippet": snippet(hit),
        }


def more(at: Found) -> Report:
    """What a wide search adds to a hit's line."""
    return {
        "kind": at.row.kind,
        "stage": at.row.stage,
        "tags": ", ".join(at.row.tags),
        "updated_at": at.row.updated_at,
        "read_only": at.personal,
    }


HANDLERS = (Search,)
