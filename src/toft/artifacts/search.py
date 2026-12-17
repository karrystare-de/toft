"""`artifacts.search`: artifacts ranked by the words of their name, description and tags, the
best first, each with a snippet that marks the matched words, narrowed by the filters
`graph` shares. From a tenant it reads personal's too, read-only.

The text is the owner's: run history keeps its length only, and no refusal repeats it."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

from toft.artifacts import fields
from toft.artifacts.base import Report
from toft.artifacts.catalog import INDEX_BROKEN, MATCH_END, MATCH_START, SearchHit
from toft.artifacts.filters import FilterParams, Narrow, known_types
from toft.artifacts.levels import Found, Levels, Where
from toft.artifacts.reads import Read
from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.dispatch import Request

HIGHLIGHT = "**"  # around each matched word of a snippet: **revenue**
EXAMPLE = 'toft artifacts search "q3 revenue"'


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
    limit: int = field(default=20, metadata={"help": "At most this many (default 20)."})


def fts_query(text: str) -> str:
    """`text` as an FTS5 query that holds no syntax: each word a quoted phrase with its `"`
    doubled, so `NEAR`, `-x`, `a*`, `name:x` and a lone `"` are plain words, and FTS5 needs
    every word to match. A character that shows nothing (a control character) separates
    words, as the tokenizer would; the text is read in NFC, as artifacts keep theirs.
    INVALID_PARAMS when no word is left.

    A word that casefolds to other letters than its lower case (`Straße` to `strasse`) may
    also match casefolded in the names' `name_key`, so a name matches both ways, as `find`
    compares names; the index folds case letter by letter, so `STRASSE` finds `Straße`'s
    key already.

    Ported from debox dc3289409f21, `debox.state.sqlite.fts_query`."""
    shown = "".join(c if c.isprintable() else " " for c in unicodedata.normalize("NFC", text))
    words = shown.split()
    if not words:
        raise fields.invalid("there is no text to search for", f"Pass the words: {EXAMPLE}")
    return " AND ".join(_word(word) for word in words)


def _word(word: str) -> str:
    typed, key = _phrase(word), fields.name_key(word)
    if key == word.lower():
        return typed
    return f"({typed} OR name_key : {_phrase(key)})"


def _phrase(word: str) -> str:
    return '"' + word.replace('"', '""') + '"'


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
        query = fts_query(p.text)
        fields.check_limit(p.limit)
        narrow = Narrow.of(p, known_types(self.context.dispatcher), levels.from_tenant)
        found: list[tuple[SearchHit, Found]] = []
        for at in levels.readable(narrow.level):
            kept = 0
            for hit in self.hits(levels, at, query, narrow):
                artifact = Found(hit.row, personal=at.personal)
                if narrow.keeps(levels, artifact):
                    found.append((hit, artifact))
                    kept += 1
                    if kept == p.limit:
                        break
        # each level's index ranks its own artifacts; merged, a tie goes to the newer change
        found.sort(key=lambda pair: (pair[0].row.updated_at, pair[0].row.id), reverse=True)
        found.sort(key=lambda pair: pair[0].rank)
        return {"artifacts": [self.line(levels, hit, at) for hit, at in found[: p.limit]]}

    @staticmethod
    def hits(levels: Levels, at: Where, query: str, narrow: Narrow) -> list[SearchHit]:
        """The catalog's matches; none from personal's, read from a tenant, when its index is
        broken: it is left out with a warning, as an outdated one is."""
        try:
            return at.catalog.matching(query, narrow.filter)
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


HANDLERS = (Search,)
