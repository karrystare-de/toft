"""What a hit shows: a text cut to a few words around its matches (`snippet_of`), or a name whole
(`highlighted`), each matched word between `HIGHLIGHT`s."""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Iterable, Sequence

from toft.core.search.words import WORD, folded, places

HIGHLIGHT = "**"  # around each matched word of a snippet: **revenue**
# how much a snippet keeps: of each matched word, and of the text before the first match, between
# two, and after the last
MATCH_CHARS = 40
AROUND_CHARS = 60
CUT = "…"
NEAR_CHARS = 120  # `snippet_of` shows the matches this near to the first one it shows
_MOST_MATCHES = 1000  # and looks for the best place among this many
_LONGEST = 200  # a longer word is not looked for
_SPACES = re.compile(r"\s+")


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
    wanted = [WORD.findall(folded(word)) for word in words if len(word) <= _LONGEST]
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
    place = places(text) if matches else ()
    return [(place[m.start()], place[m.end()], m.lastindex) for m in matches]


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


def _head(text: str, size: int) -> str:
    return text if len(text) <= size else text[: size - 1] + CUT


def _tail(text: str, size: int) -> str:
    return text if len(text) <= size else CUT + text[-(size - 1) :]


def _middle(text: str, size: int) -> str:
    if len(text) <= size:
        return text
    half = (size - 1) // 2
    return text[:half] + CUT + text[-half:]
