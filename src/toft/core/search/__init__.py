"""Finding words, and search over a catalog: which words a text holds, by one rule for all of toft
(`words`), what a hit shows (`snippets`), and a catalog's search index (`index`)."""

from toft.core.search.index import INDEX_STALE, IndexedCatalog, SearchIndex
from toft.core.search.snippets import (
    AROUND_CHARS,
    CUT,
    HIGHLIGHT,
    MATCH_CHARS,
    NEAR_CHARS,
    highlighted,
    narrowed,
    snippet_of,
)
from toft.core.search.words import (
    Typed,
    bare,
    check_limit,
    folded,
    folded_words,
    fts_query,
    holds_words,
    index_text,
    phrase,
    search_words,
)

__all__ = [
    "AROUND_CHARS",
    "CUT",
    "HIGHLIGHT",
    "INDEX_STALE",
    "IndexedCatalog",
    "MATCH_CHARS",
    "NEAR_CHARS",
    "SearchIndex",
    "Typed",
    "bare",
    "check_limit",
    "folded",
    "folded_words",
    "fts_query",
    "highlighted",
    "holds_words",
    "index_text",
    "narrowed",
    "phrase",
    "search_words",
    "snippet_of",
]
