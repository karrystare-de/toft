"""Which words a text holds, by one rule: with no case and no marks.

`folded` gives a text so (`Đối soát` is `doi soat`), and the console's own `folded`
(`console/src/marks.ts`) gives the same, held to one table of cases by the tests of both. A filter
of a list asks `holds_words`; a search index is filled with `index_text`, whose letters FTS5's
tokenizer then folds as `folded` does. Marks that were typed only order the hits (`Typed`). The
words a person typed are `search_words`, and the FTS5 query they make `fts_query`.

`fts_query` is ported from debox dc3289409f21, `debox.state.sqlite.fts_query`."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence

from toft.core.errors import ErrorCategory, HandlerError

WORD = re.compile(r"[^\W_]+")  # as unicode61 reads a word: `_` parts two
# letters unicode61 keeps, though a person who types without marks writes them so
_LETTERS = {"đ": "d", "Đ": "D", "ß": "ss", "ẞ": "ss"}
_AS_LETTERS = str.maketrans(_LETTERS)
_MARKS = ("\u0300", "\u036f")  # what a letter's marks lie between
_OTHER_LENGTH = re.compile(
    rf"[{_MARKS[0]}-{_MARKS[1]}{''.join(k for k, v in _LETTERS.items() if len(v) > 1)}]"
)
_AROUND = "\"'`“”‘’«»()[]{}<>.,;:=*?!…"  # signs that stand beside a word and are no part of it
_TONES = "\u0300\u0301\u0303\u0309\u0323"  # of Vietnamese: grave, acute, tilde, hook, dot below
_TWO_WAYS = ("oa", "oe", "uy")  # where a tone stands on either letter: `hoà` or `hòa`
# what FTS5's tokenizer reads as one word, marks and all: any other mark parts two, as the dots of
# `ガ` do where they are a character of their own
_ONE_WORD = re.compile(
    r"(?:[^\W_]|[\u0300-\u0304\u0306-\u030c\u030f\u0311\u031b\u0323-\u0328\u032d\u032e\u0330\u0331])+"
)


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


def bare(word: str) -> str:
    """`word` without the signs of a sentence or of SQL around it, as it is when it is copied out of
    one (`"customer_id",`). A search index reads past them; whoever looks for a word in a text as it
    is does so with this. A sign that belongs to a word stays (`C#`, `50%`), and so does a word of
    nothing else."""
    return word.strip(_AROUND) or word


def _asking(words: list[str]) -> list[str]:
    """Those of `words` that ask for something: one without a letter or a digit does not (the dash
    of a title that was pasted, an emoji), unless each of them is such a one. A tag may be typed as
    it is written everywhere, `#lake`: a filter of a list finds it so as a search does."""
    return [word.lstrip("#") for word in words if any(map(str.isalnum, word))] or words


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


def places(text: str) -> Sequence[int]:
    """Where in `text` (in NFC) each character of `folded(text)` comes from, and its end."""
    if not _OTHER_LENGTH.search(text):
        return range(len(text) + 1)
    return [*(at for at, char in enumerate(text) for _ in folded(char)), len(text)]


class Typed:
    """The marks a person typed, which only order the hits: a text that has them comes before one
    that has not, and one with others (`đồi` for `đối`) is still found. A word typed without marks
    asks for none (`doi`), so this is false when no word has one.

    `words` are those of `search_words`. A tone in its old or its new place (`hoà`, `hòa`) is the
    same mark. With `starts`, the start of a word is enough, as `snippet_of` has it."""

    def __init__(self, words: Iterable[str], *, starts: bool = False) -> None:
        words = tuple(words)
        self.words = words
        self.asked = json.dumps({"words": words, "starts": starts})  # as `has_marks` takes it
        self._starts = starts
        self._words = [
            _spellings(word)
            for typed in words
            for word in WORD.findall(unicodedata.normalize("NFC", typed))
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
    def terms(self) -> list[bytes]:
        """What a search for the words, marks or none, looks up in the pages of an index
        (`pages.misleads`): FTS5 writes `0` before a word; and, in an index of the starts of words
        (`prefix = '1 2 3'`), a start's own length."""
        words = [word for typed in self.words for word in WORD.findall(folded(typed))]
        short = [word for word in words if len(word) <= 3] if self._starts else []
        return [f"0{word}".encode() for word in words] + [f"{len(w)}{w}".encode() for w in short]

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


def check_limit(limit: int) -> None:
    """INVALID_PARAMS for a `limit` below 1: a list of at most no rows is a mistake."""
    if limit < 1:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "`limit` is below 1",
            "Pass --limit 1 or more.",
        )
