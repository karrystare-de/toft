"""Finding words, and search over a catalog.

One rule says which letters are the same: `folded` gives a text without its marks (`Đối soát` is
`doi soat`), and the console's own `folded` (`console/src/marks.ts`) gives the same, held to one
table of cases by the tests of both. A filter of a list asks `holds_words`; a search index is
filled with `index_text`, whose letters FTS5's tokenizer then folds as `folded` does. Marks that
were typed only order the hits (`Typed`).

The words a person typed are `search_words`, the FTS5 query they make `fts_query`, the mark
around each matched word of a snippet `HIGHLIGHT`, a text cut to a few words around its matches
`snippet_of`, the limit a search or a list takes `check_limit`, and a catalog's search index,
which a doctor checks and makes again, `SearchIndex` and `IndexedCatalog`.

`fts_query` is ported from debox dc3289409f21, `debox.state.sqlite.fts_query`."""

from __future__ import annotations

import functools
import itertools
import json
import re
import sqlite3
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import ClassVar

from toft.core.catalog import Catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sizes import Progress

HIGHLIGHT = "**"  # around each matched word of a snippet: **revenue**
INDEX_STALE = "SEARCH_INDEX_STALE"  # a search index out of step, damaged or gone
# how much a snippet keeps: of each matched word, and of the text before the first match, between
# two, and after the last
MATCH_CHARS = 40
AROUND_CHARS = 60
CUT = "…"
NEAR_CHARS = 120  # `snippet_of` shows the matches this near to the first one it shows
_MOST_MATCHES = 1000  # and looks for the best place among this many
_LONGEST = 200  # a longer word is not looked for
_WORD = re.compile(r"[^\W_]+")  # as unicode61 reads a word: `_` parts two
_SPACES = re.compile(r"\s+")
# letters unicode61 keeps, though a person who types without marks writes them so
_LETTERS = {"đ": "d", "Đ": "D", "ß": "ss", "ẞ": "ss"}
_AS_LETTERS = str.maketrans(_LETTERS)
_MARKS = ("\u0300", "\u036f")  # what a letter's marks lie between
_OTHER_LENGTH = re.compile(
    rf"[{_MARKS[0]}-{_MARKS[1]}{''.join(k for k, v in _LETTERS.items() if len(v) > 1)}]"
)
_TONES = "\u0300\u0301\u0303\u0309\u0323"  # of Vietnamese: grave, acute, tilde, hook, dot below
_TWO_WAYS = ("oa", "oe", "uy")  # where a tone stands on either letter: `hoà` or `hòa`
# what FTS5's tokenizer reads as one word, marks and all: any other mark parts two, as the dots of
# `ガ` do where they are a character of their own
_ONE_WORD = re.compile(
    r"(?:[^\W_]|[\u0300-\u0304\u0306-\u030c\u030f\u0311\u031b\u0323-\u0328\u032d\u032e\u0330\u0331])+"
)
_FTS5_PARTS = ("data", "idx", "content", "docsize", "config")
_FTS5_WORDS_ALONE = ("data", "idx", "config")
_A_TURN = 1000  # rows that go into a search index at once: between two, toft says how far it is
_SETTINGS_VERSION = 4  # of FTS5's config table, as FTS5 itself writes it into a new one


def folded(text: str) -> str:
    """`text` as words are looked for in it: in lower case, each Latin letter without its marks
    (`ố` is `o`), `đ` as `d` and `ß` as `ss`. Any other letter is itself (`й` is no `и`), as FTS5's
    unicode61 has it, and a mark that belongs to no letter is left out."""
    if text.isascii():
        return text.lower()
    return unicodedata.normalize("NFC", text).translate(_FOLDS)


def folded_words(typed: str) -> list[str]:
    """The words a person typed to filter a list by, `folded`; none when nothing was typed."""
    return _asking(folded(typed).split())


def _asking(words: list[str]) -> list[str]:
    """Those of `words` that ask for something: one without a letter or a digit does not (the dash
    of a title that was pasted, an emoji), unless each of them is such a one."""
    return [word for word in words if any(map(str.isalnum, word))] or words


def holds_words(text: str, words: Iterable[str]) -> bool:
    """Whether `text` holds each of `words` (`folded_words`) in any order, also inside a word."""
    plain = folded(text)
    return all(word in plain for word in words)


def index_text(value: str) -> str:
    """The SQL that gives a search index the text of `value` (a column): with the letters its
    tokenizer keeps written as `folded` writes them. The tokenizer does the rest, so the triggers
    need no function of toft's and any SQLite program can write a row."""
    for letter, plain in _LETTERS.items():
        value = f"replace({value}, '{letter}', '{plain}')"
    return value


def _quoted(text: str) -> str:
    return '"' + text.replace('"', '""') + '"'


def phrase(word: str) -> str:
    """`word` as one FTS5 phrase, with the letters `index_text` gives an index: quoted, its `"`
    doubled, so it holds no syntax."""
    return _quoted(word.translate(_AS_LETTERS))


def search_words(text: str, example: str) -> list[str]:
    """The words of what a person typed to search for, read in NFC. A character that shows
    nothing (a control character) separates words, as FTS5's tokenizer would, and a word without a
    letter or a digit asks for nothing, as in a filter. INVALID_PARAMS, whose hint is `example` (a
    search that runs), when there is none."""
    shown = "".join(c if c.isprintable() else " " for c in unicodedata.normalize("NFC", text))
    words = [word for word in shown.split() if folded(word)]
    if not words:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "there is no text to search for",
            f"Pass the words: {example}",
        )
    return _asking(words)


def fts_query(text: str, example: str, term: Callable[[str], str] = phrase) -> str:
    """`text` as an FTS5 query that holds no syntax: each of its words (`search_words`) a quoted
    phrase (`term`, which a catalog may widen: artifacts also match a name casefolded), so
    `ORA-01031`, `NEAR`, `-x`, `a*`, `name:x` and a lone `"` are plain words, and FTS5 needs
    every word to match."""
    return " AND ".join(term(word) for word in search_words(text, example))


def snippet_of(text: str, words: Iterable[str], *, starts: bool = False) -> str | None:
    """`text` around those of `words` it holds, each marked and at most `MATCH_CHARS` long, with at
    most `AROUND_CHARS` of text around each, on one line: from the first match that has the most
    other words near it. None when it holds none. A word is read as the search index reads it
    (`folded`), and matches whole words only (`orders_daily` is two in a row); with `starts`, also
    a word that starts so. What is marked is the text's own word, with the marks its letters have,
    in NFC. A `**` the text has itself (`**bold**`) is left out: it would read as a match.

    For a text of any length: FTS5's own `snippet()` takes a time that grows with the square of
    the matches in one row (40,000 of them: 7 s)."""
    text = unicodedata.normalize("NFC", text)
    found = _matches(text, words, starts)
    if not found:
        return None

    def near(i: int) -> list[_Match]:
        end = found[i][0] + NEAR_CHARS
        return list(itertools.takewhile(lambda m: m[1] <= end or m == found[i], found[i:]))

    best = max(range(len(found)), key=lambda i: len({term for *_, term in near(i)}))
    at = max(found[best][0] - 2 * AROUND_CHARS, 0)
    parts = _parted(text, near(best), at, 2 * AROUND_CHARS)
    return _bounded([_one_line(part) for part in parts])


def highlighted(text: str, words: Iterable[str], *, starts: bool = False) -> str | None:
    """`text` whole, on one line, with what `snippet_of` marks marked: for a name. None when it
    holds none of `words`."""
    text = unicodedata.normalize("NFC", text)
    found = _matches(text, words, starts)
    if not found:
        return None
    return HIGHLIGHT.join(_one_line(part) for part in _parted(text, found, 0, len(text))).strip()


type _Match = tuple[int, int, int | None]  # where it starts and ends, and which of the words it is


def _parted(text: str, found: Iterable[_Match], at: int, after: int) -> list[str]:
    """`text` from `at`, in turn what is between the matches and each match, up to `after`
    characters behind the last."""
    parts: list[str] = []
    for start, stop, _ in found:
        parts += [text[at:start], text[start:stop]]
        at = stop
    return [*parts, text[at : at + after]]


def _matches(text: str, words: Iterable[str], starts: bool) -> list[_Match]:
    """Where `text`, in NFC, holds one of `words`; the first `_MOST_MATCHES`."""
    wanted = [_WORD.findall(folded(word)) for word in words if len(word) <= _LONGEST]
    terms = [r"[\W_]++".join(word) for word in wanted if word]  # words hold no syntax
    if not terms:
        return []
    end = r"[^\W_]*+" if starts else r"(?![^\W_])"
    pattern = re.compile(rf"(?<![^\W_])(?:{'|'.join(f'({term}{end})' for term in terms)})")
    plain = folded(text)
    # a long text is looked through for the first of them as text, ten times as fast
    first = min((at for word in wanted if word and (at := plain.find(word[0])) >= 0), default=-1)
    if first < 0:
        return []
    matches = list(itertools.islice(pattern.finditer(plain, first), _MOST_MATCHES))
    places = _places(text) if matches else ()
    return [(places[m.start()], places[m.end()], m.lastindex) for m in matches]


class _Folds(dict[int, int | str | None]):
    """A character's code -> what `folded` makes of it; None is nothing."""

    def __missing__(self, code: int) -> int | str | None:
        char = chr(code)
        first = unicodedata.normalize("NFD", char)[0].lower()
        fold: int | str | None
        if _MARKS[0] <= char <= _MARKS[1]:
            fold = None
        elif char in _LETTERS:
            fold = _LETTERS[char].lower()
        elif "a" <= first <= "z":
            fold = ord(first)
        else:
            low = char.lower()
            fold = ord("σ") if char == "ς" else ord(low) if len(low) == 1 else code
        self[code] = fold
        return fold


_FOLDS = _Folds()


def _places(text: str) -> Sequence[int]:
    """Where in `text` (in NFC) each character of `folded(text)` comes from, and its end."""
    if not _OTHER_LENGTH.search(text):
        return range(len(text) + 1)
    places = [at for at, char in enumerate(text) for _ in folded(char)]
    return [*places, len(text)]


class Typed:
    """The marks a person typed, which only order the hits: a text that has them comes before one
    that has not, and one with others (`đồi` for `đối`) is still found. A word typed without marks
    asks for none (`doi`), so this is false when no word has one.

    `words` are those of `search_words`. A tone in its old or its new place (`hoà`, `hòa`) is the
    same mark. With `starts`, the start of a word is enough, as `snippet_of` has it."""

    def __init__(self, words: Iterable[str], *, starts: bool = False) -> None:
        words = tuple(words)
        self.asked = json.dumps({"words": words, "starts": starts})  # as `has_marks` takes it
        self._starts = starts
        self._words = [
            _spellings(word)
            for typed in words
            for word in _WORD.findall(unicodedata.normalize("NFC", typed))
            if _is_marked(word)
        ]
        end = "" if starts else r"(?![^\W_])"
        self._patterns = [
            re.compile(rf"(?<![^\W_])(?:{'|'.join(ways)}){end}") for ways in self._words
        ]

    def __bool__(self) -> bool:
        return bool(self._words)

    def in_text(self, text: str) -> bool:
        """Whether `text` has each word that was typed with marks, with those marks."""
        low = unicodedata.normalize("NFC", text).lower()
        return all(pattern.search(low) for pattern in self._patterns)

    @property
    def query(self) -> str:
        """The FTS5 query for the same, of an index that keeps the marks (`remove_diacritics 0`):
        there a text with loose marks holds other words than one without, and a word may be
        several. To FTS5 a letter that is newer than it is a sign, which parts two words."""
        end = "*" if self._starts else ""

        def held(way: str) -> str:
            return " AND ".join(map(_quoted, _ONE_WORD.findall(way))) + end

        either = [
            {held(unicodedata.normalize(form, way)) for way in ways for form in ("NFC", "NFD")}
            for ways in self._words
        ]
        return " AND ".join(
            f"({' OR '.join(f'({way})' for way in sorted(ways))})" for ways in either
        )


def _is_marked(word: str) -> bool:
    low = word.lower()
    return folded(low) != low.replace("ς", "σ")


def _spellings(word: str) -> tuple[str, ...]:
    """`word` in lower case, and with its tone on the other letter where Vietnamese writes it in two
    ways."""
    low = word.lower()
    letters = unicodedata.normalize("NFD", low[-2:])
    tones = [mark for mark in letters if mark in _TONES]
    bare = "".join(letter for letter in letters if letter not in _TONES)
    if len(tones) != 1 or bare not in _TWO_WAYS:
        return (low,)
    ways = (bare[0] + tones[0] + bare[1], bare + tones[0])
    return tuple(low[:-2] + unicodedata.normalize("NFC", way) for way in ways)


def _one_line(part: str) -> str:
    """Its white space as single spaces, those at its ends too: they part it from a match."""
    return _SPACES.sub(" ", part).replace(HIGHLIGHT, "")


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
    `index_problem` tells a doctor what is wrong with it; `rebuild_index` makes it again, and
    `replace_index` makes it in a migration that changes how it is made.

    Its connection knows `has_marks(text, asked)`: whether a text has the marks that were typed
    (`Typed.asked`), to order the hits by."""

    INDEX: ClassVar[SearchIndex]

    def _set_up(self, con: sqlite3.Connection, synchronous: str | None) -> None:
        super()._set_up(con, synchronous)
        con.create_function("has_marks", 2, _has_marks, deterministic=True)

    def index_problem(self) -> str | None:
        """What is wrong with the search index, or None when it is whole and in step: it is missing,
        a trigger that keeps it in step is gone, FTS5's integrity check fails (a damaged
        block), or it holds other text than the rows (a VACUUM renumbered them). The
        integrity check is an INSERT, so a read-only catalog (personal's, read from a
        tenant) leaves it out; a damaged block there still fails a search, saying so."""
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
        except HandlerError as exc:
            if exc.code != INDEX_STALE:
                raise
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
        failed for that."""
        broken = self._index_lack() if code == sqlite3.SQLITE_ERROR else None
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
