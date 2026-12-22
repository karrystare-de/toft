"""Search over a catalog: the words a person typed (`search_words`), the FTS5 query they make
(`fts_query`), the mark around each matched word of a snippet (`HIGHLIGHT`), a snippet cut to
a few words around its matches (`bounded_snippet`; `snippet_of` for a long text), the limit a
search or a list takes (`check_limit`), and a catalog's search index, which a doctor checks and
makes again (`SearchIndex`, `IndexedCatalog`). The artifacts module and the lookups and query
plugins search with these.

`fts_query` is ported from debox dc3289409f21, `debox.state.sqlite.fts_query`."""

from __future__ import annotations

import itertools
import re
import sqlite3
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import ClassVar

from toft.core.catalog import Catalog
from toft.core.errors import ErrorCategory, HandlerError

HIGHLIGHT = "**"  # around each matched word of a snippet: **revenue**
INDEX_STALE = "SEARCH_INDEX_STALE"  # a search index out of step, damaged or gone
# how much of a snippet `bounded_snippet` keeps: of each matched word, and of the text before
# the first match, between two, and after the last
MATCH_CHARS = 40
AROUND_CHARS = 60
CUT = "…"
NEAR_CHARS = 120  # `snippet_of` shows the matches this near to the first one it shows
_MOST_MATCHES = 1000  # and looks for the best place among this many
_LONGEST = 200  # a longer word is not looked for
_WORD = re.compile(r"[^\W_]+")  # as unicode61 reads a word: `_` parts two
_SPACES = re.compile(r"\s+")


def phrase(word: str) -> str:
    """`word` as one FTS5 phrase: quoted, its `"` doubled, so it holds no syntax."""
    return '"' + word.replace('"', '""') + '"'


def search_words(text: str, example: str) -> list[str]:
    """The words of what a person typed to search for, read in NFC. A character that shows
    nothing (a control character) separates words, as FTS5's tokenizer would. INVALID_PARAMS,
    whose hint is `example` (a search that runs), when there is none."""
    shown = "".join(c if c.isprintable() else " " for c in unicodedata.normalize("NFC", text))
    words = shown.split()
    if not words:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "there is no text to search for",
            f"Pass the words: {example}",
        )
    return words


def fts_query(text: str, example: str, term: Callable[[str], str] = phrase) -> str:
    """`text` as an FTS5 query that holds no syntax: each of its words (`search_words`) a quoted
    phrase (`term`, which a catalog may widen: artifacts also match a name casefolded), so
    `ORA-01031`, `NEAR`, `-x`, `a*`, `name:x` and a lone `"` are plain words, and FTS5 needs
    every word to match."""
    return " AND ".join(term(word) for word in search_words(text, example))


def bounded_snippet(text: str) -> str:
    """A snippet with each matched word (between `HIGHLIGHT`s) at most `MATCH_CHARS` long and
    at most `AROUND_CHARS` of text around each, on one line: FTS5's snippet counts words, and
    one word, or what lies between two, may be a whole value."""
    parts = " ".join(text.split()).split(HIGHLIGHT)
    if len(parts) % 2 == 0:  # a mark with no end: the text itself holds one
        parts.append("")
    return _bounded(parts)


def snippet_of(text: str, words: Iterable[str]) -> str | None:
    """`text` around those of `words` it holds, each marked, cut as `bounded_snippet` cuts: from
    the first match that has the most other words near it. None when it holds none. A word is
    read as FTS5's unicode61 tokenizer reads it, in any case and with any accent, and matches
    whole words only (`orders_daily` is two in a row).

    For a text of any length: FTS5's own `snippet()` takes a time that grows with the square of
    the matches in one row (40,000 of them: 7 s)."""
    wanted = [_WORD.findall(_folded(word)) for word in words if len(word) <= _LONGEST]
    terms = [r"[\W_]++".join(word) for word in wanted if word]  # words hold no syntax
    if not terms:
        return None
    pattern = re.compile(rf"(?<![^\W_])(?:{'|'.join(f'({term})' for term in terms)})(?![^\W_])")
    found = [
        (m.start(), m.end(), m.lastindex)
        for m in itertools.islice(pattern.finditer(_folded(text)), _MOST_MATCHES)
    ]
    if not found:
        return None

    def near(i: int) -> list[tuple[int, int, int | None]]:
        end = found[i][0] + NEAR_CHARS
        return list(itertools.takewhile(lambda m: m[1] <= end or m == found[i], found[i:]))

    best = max(range(len(found)), key=lambda i: len({term for *_, term in near(i)}))
    at = max(found[best][0] - 2 * AROUND_CHARS, 0)
    parts: list[str] = []
    for start, stop, _ in near(best):
        parts += [text[at:start], text[start:stop]]
        at = stop
    parts.append(text[at : at + 2 * AROUND_CHARS])
    return _bounded([_one_line(part) for part in parts])


def _folded(text: str) -> str:
    """`text` in lower case with no accents, each character still in its own place."""
    return text.translate(_Folded())


class _Folded(dict[int, int]):
    """A character's code -> that of its lower-case letter without its accents."""

    def __missing__(self, code: int) -> int:
        plain = unicodedata.normalize("NFD", chr(code))[0].lower()
        self[code] = folded = ord(plain) if len(plain) == 1 else code
        return folded


def _one_line(part: str) -> str:
    """Its white space as single spaces, those at its ends too: they part it from a match."""
    return _SPACES.sub(" ", part)


def _bounded(parts: Sequence[str]) -> str:
    """The text between the matches and each match, in turn, every one cut to its bound."""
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


@dataclass(frozen=True, kw_only=True)
class SearchIndex:
    """A catalog's search index: an FTS5 table (`name`, the catalog's only virtual table) of
    the rows of `rows`, its columns (`columns`) filled with each row's `values(<table>)`, kept
    in step by `triggers`, so every write to a row writes the index in the same statement.
    `statements` make the table, its triggers and its rows. `what` names the rows in a
    message (`the lookups`); `repair` and `personal_repair` are the commands that make it
    again, at the caller's level and at personal's read from a tenant."""

    name: str
    rows: str
    what: str
    columns: tuple[str, ...]
    values: Callable[[str], str]
    triggers: tuple[str, ...]
    statements: tuple[str, ...]
    repair: str
    personal_repair: str


class IndexedCatalog(Catalog):
    """A catalog with a search index (`INDEX`). A damaged index, or a write that fails
    because the index is gone (a trigger writes to it), is SEARCH_INDEX_STALE, whose hint
    rebuilds it from the rows: they are whole, so it is never restored from a backup.
    `index_problem` tells a doctor what is wrong with it; `rebuild_index` makes it again."""

    INDEX: ClassVar[SearchIndex]

    def index_problem(self) -> str | None:
        """What is wrong with the index, or None when it is whole and in step: it is missing,
        a trigger that keeps it in step is gone, FTS5's integrity check fails (a damaged
        block), or it holds other text than the rows (a VACUUM renumbered them). The
        integrity check is an INSERT, so a read-only catalog (personal's, read from a
        tenant) leaves it out; a damaged block there still fails a search, saying so."""
        index = self.INDEX
        held = self.query("SELECT name FROM sqlite_master WHERE type IN ('table', 'trigger')")
        missing = {index.name, *index.triggers} - {r["name"] for r in held}
        if index.name in missing:
            return "the search index is missing"
        if missing:
            return "changes no longer reach the search index: a trigger is missing"
        try:
            if not self.read_only:
                self.execute(f"INSERT INTO {index.name} ({index.name}) VALUES ('integrity-check')")
        except HandlerError as exc:
            if exc.code != INDEX_STALE:
                raise
            return "the search index is damaged"
        columns = ", ".join(index.columns)
        text = self.query(f"SELECT rowid, {columns} FROM {index.name} ORDER BY rowid")
        rows = self.query(
            f"SELECT rowid, {index.values(index.rows)} FROM {index.rows} ORDER BY rowid"
        )
        if [tuple(r.values()) for r in text] != [tuple(r.values()) for r in rows]:
            return f"the search index holds other text than {index.what}"
        return None

    def rebuild_index(self) -> None:
        """Make the index and its triggers again, from the rows: dropping it reads none of
        it, so a damaged one goes too."""
        index = self.INDEX
        with self.transaction():
            for trigger in index.triggers:
                self.execute(f"DROP TRIGGER IF EXISTS {trigger}")
            self.execute(f"DROP TABLE IF EXISTS {index.name}")
            for statement in index.statements:
                self.execute(statement)

    def _damaged(self, name: str) -> HandlerError:
        """A damaged virtual table is the search index (the catalog's only one)."""
        if name != "SQLITE_CORRUPT_VTAB":
            return super()._damaged(name)
        return self._index_broken("is damaged")

    def _statement_failed(self, code: int, name: str) -> HandlerError:
        """A statement that failed while the search index is gone (a trigger writes to it)
        failed for that."""
        if code == sqlite3.SQLITE_ERROR and self._index_gone():
            return self._index_broken("is missing")
        return super()._statement_failed(code, name)

    def _index_gone(self) -> bool:
        """Whether the index's table is gone, asked of the open connection itself: a refusal
        is being chosen, so nothing here may fail into another."""
        con = self._con
        if con is None:
            return False
        try:
            found = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (self.INDEX.name,),
            ).fetchone()
        except sqlite3.Error:
            return False
        return found is None

    def _index_broken(self, what: str) -> HandlerError:
        index = self.INDEX
        repair = index.personal_repair if self.read_only else index.repair
        return HandlerError(
            ErrorCategory.RESOURCE,
            INDEX_STALE,
            f"the search index in {self.path.name} {what}; {index.what} are whole",
            f"Make it again from {index.what}: {repair}",
        )
