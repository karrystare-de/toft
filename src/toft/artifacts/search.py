"""`artifacts.search`: artifacts ranked by the words of their name, description and tags, the
best first, each with a snippet that marks the matched words, narrowed by the filters
`graph` shares. From a tenant it reads personal's too, read-only.

The text is the owner's: run history keeps its length only, and no refusal repeats it."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

from toft.artifacts import fields
from toft.artifacts.base import WARNINGS, Report
from toft.artifacts.catalog import MATCH_END, MATCH_START, SearchHit
from toft.artifacts.filters import FilterParams, Narrow, known_types
from toft.artifacts.levels import Found, Levels
from toft.artifacts.reads import Read
from toft.dispatch import Request

HIGHLIGHT = "**"  # around each matched word of a snippet: **revenue**
EXAMPLE = 'toft artifacts search "q3 revenue"'


@dataclass(frozen=True, kw_only=True)
class SearchParams(FilterParams):
    text: str = field(
        metadata={
            "help": "The words to look for in names, descriptions and tags; each must match, "
            "in any case.",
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

    Ported from debox dc3289409f21, `debox.state.sqlite.fts_query`."""
    shown = "".join(c if c.isprintable() else " " for c in unicodedata.normalize("NFC", text))
    words = shown.split()
    if not words:
        raise fields.invalid("there is no text to search for", f"Pass the words: {EXAMPLE}")
    return " ".join('"' + word.replace('"', '""') + '"' for word in words)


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
    """Search artifacts by the words of their name, description or tags, the best match first,
    each with a snippet; from a tenant, personal's too."""

    name = "artifacts.search"
    params_cls = SearchParams

    def run(self, levels: Levels, p: SearchParams, r: Request) -> Report:
        query = fts_query(p.text)
        if p.limit < 1:
            raise fields.invalid("`limit` is below 1", "Pass --limit 1 or more.")
        narrow = Narrow.of(p, known_types(self.context.dispatcher))
        found: list[tuple[SearchHit, Found]] = []
        for cat, personal in levels.readable(narrow.level):
            kept = 0
            for hit in cat.matching(query):
                at = Found(hit.row, personal=personal)
                if narrow.keeps(levels, at):
                    found.append((hit, at))
                    kept += 1
                    if kept == p.limit:
                        break
        # each level's index ranks its own artifacts; merged, a tie goes to the newer change
        found.sort(key=lambda pair: (pair[0].row.updated_at, pair[0].row.id), reverse=True)
        found.sort(key=lambda pair: pair[0].rank)
        report: Report = {"artifacts": [self.line(levels, hit, at) for hit, at in found[: p.limit]]}
        return report | ({WARNINGS: levels.warnings} if levels.warnings else {})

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
