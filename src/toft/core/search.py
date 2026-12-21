"""Search over a catalog: the FTS5 query a person's words make (`fts_query`), the mark around
each matched word of a snippet (`HIGHLIGHT`), a snippet cut to a few words around its matches
(`bounded_snippet`), and the limit a search or a list takes (`check_limit`). The artifacts
module and the lookups plugin search their search indexes with these.

`fts_query` is ported from debox dc3289409f21, `debox.state.sqlite.fts_query`."""

from __future__ import annotations

import unicodedata
from collections.abc import Callable

from toft.core.errors import ErrorCategory, HandlerError

HIGHLIGHT = "**"  # around each matched word of a snippet: **revenue**
# how much of a snippet `bounded_snippet` keeps: of each matched word, and of the text before
# the first match, between two, and after the last
MATCH_CHARS = 40
AROUND_CHARS = 60
CUT = "…"


def phrase(word: str) -> str:
    """`word` as one FTS5 phrase: quoted, its `"` doubled, so it holds no syntax."""
    return '"' + word.replace('"', '""') + '"'


def fts_query(text: str, example: str, term: Callable[[str], str] = phrase) -> str:
    """`text` as an FTS5 query that holds no syntax: each word a quoted phrase (`term`, which
    a catalog may widen: artifacts also match a name casefolded), so `ORA-01031`, `NEAR`,
    `-x`, `a*`, `name:x` and a lone `"` are plain words, and FTS5 needs every word to match.
    A character that shows nothing (a control character) separates words, as the tokenizer
    would; the text is read in NFC. INVALID_PARAMS, whose hint is `example` (a search that
    runs), when no word is left."""
    shown = "".join(c if c.isprintable() else " " for c in unicodedata.normalize("NFC", text))
    words = shown.split()
    if not words:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "there is no text to search for",
            f"Pass the words: {example}",
        )
    return " AND ".join(term(word) for word in words)


def bounded_snippet(text: str) -> str:
    """A snippet with each matched word (between `HIGHLIGHT`s) at most `MATCH_CHARS` long and
    at most `AROUND_CHARS` of text around each, on one line: FTS5's snippet counts words, and
    one word, or what lies between two, may be a whole value."""
    parts = " ".join(text.split()).split(HIGHLIGHT)
    if len(parts) % 2 == 0:  # a mark with no end: the text itself holds one
        parts.append("")
    last = len(parts) - 1
    kept = []
    for i, part in enumerate(parts):
        if i % 2:  # a matched word
            kept.append(_head(part, MATCH_CHARS))
        elif i == 0:
            kept.append(_tail(part, AROUND_CHARS) if last else _head(part, AROUND_CHARS))
        elif i == last:
            kept.append(_head(part, AROUND_CHARS))
        else:
            kept.append(_middle(part, AROUND_CHARS))
    return HIGHLIGHT.join(kept)


def check_limit(limit: int) -> None:
    """INVALID_PARAMS for a `limit` below 1: a list of at most no rows is a mistake."""
    if limit < 1:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "`limit` is below 1",
            "Pass --limit 1 or more.",
        )


def _head(text: str, size: int) -> str:
    return text if len(text) <= size else text[: size - 1] + CUT


def _tail(text: str, size: int) -> str:
    return text if len(text) <= size else CUT + text[-(size - 1) :]


def _middle(text: str, size: int) -> str:
    if len(text) <= size:
        return text
    half = (size - 1) // 2
    return text[:half] + CUT + text[-half:]
