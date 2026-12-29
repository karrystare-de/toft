"""What a hit shows: a text cut to a few words around its matches (`snippet_of`), or a name whole
(`highlighted`), each matched word between `HIGHLIGHT`s; and a snippet cut to the room that a table
has for it (`narrowed`)."""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence

from toft.core.search.words import WORD, folded, places

HIGHLIGHT = "**"  # around each matched word of a snippet: **revenue**
# how much a snippet keeps: of each matched word, and of the text before the first match, between
# two, and after the last
MATCH_CHARS = 40
AROUND_CHARS = 60
CUT = "…"
NEAR_CHARS = 120  # `snippet_of` shows the matches this near to the first one it shows
# and looks for the best place among this many. The console finds that place again in the text that
# opens, so it counts as many (`MOST` in `console/src/found.ts`): `tests/found.json` holds both
_MOST_MATCHES = 5000
_LONGEST = 200  # a longer word is not looked for
_SPACES = re.compile(r"\s+")


def snippet_of(text: str, words: Iterable[str], *, starts: bool = False) -> str | None:
    """`text` around those of `words` it holds, each marked and at most `MATCH_CHARS` long, with at
    most `AROUND_CHARS` of text around each, on one line: from where the most of the words stand
    near each other (`_best`). None when it holds none. A word is read as the search index reads it
    (`folded`), and matches whole words only (`orders_daily` is two in a row); with `starts`, also
    a word that starts so. What is marked is the text's own word, with the marks its letters have,
    in NFC. A `**` the text has itself (`**bold**`) is left out: it would read as a match.

    For a text of any length: FTS5's own `snippet()` takes a time that grows with the square of
    the matches in one row (40,000 of them: 7 s)."""
    text = unicodedata.normalize("NFC", text)
    found = _best(_matches(text, words, starts))
    if not found:
        return None
    at = max(found[0][0] - 2 * AROUND_CHARS, 0)
    parts = _parted(text, found, at, 2 * AROUND_CHARS)
    return _bounded([_one_line(part) for part in parts])


def highlighted(text: str, words: Iterable[str], *, starts: bool = False) -> str | None:
    """`text` whole, on one line, with what `snippet_of` marks marked: for a name. None when it
    holds none of `words`."""
    text = unicodedata.normalize("NFC", text)
    found = _matches(text, words, starts)
    if not found:
        return None
    return HIGHLIGHT.join(_one_line(part) for part in _parted(text, found, 0, len(text))).strip()


def narrowed(snippet: str, width: int) -> str:
    """`snippet` in at most `width` letters (12 or more), cut around its first match: that always
    shows, whole when it fits. Of the room that is left a quarter is for what stands before it, and
    more when what follows needs less. Every mark that is opened is closed."""
    if len(snippet) <= width:
        return snippet
    before, *rest = snippet.split(HIGHLIGHT)
    if len(rest) < 2:  # nothing is marked
        return _head(snippet, width)
    needs = len(HIGHLIGHT.join(rest[1:]))
    room = width - 2 * len(HIGHLIGHT)
    word = _head(rest[0], room - bool(before) - bool(needs))  # a letter for each cut
    room -= len(word)
    after = rest[1:]
    if word != rest[0]:  # nothing follows what is cut itself
        after, needs = [""], 0
    lead = _tail(before, max(room // 4, room - needs, 1)) if before else ""
    return lead + HIGHLIGHT + word + HIGHLIGHT + _begins(after, room - len(lead))


def _begins(parts: Sequence[str], room: int) -> str:
    """The beginning of what follows a match, in turn a text and a match, in at most `room` letters:
    another match is there whole or not at all."""
    if len(whole := HIGHLIGHT.join(parts)) <= room:
        return whole
    said = ""
    for i, part in enumerate(parts):
        marked = HIGHLIGHT + part + HIGHLIGHT if i % 2 else part
        if len(said) + len(marked) >= room:  # and a letter for the cut
            return said + ("" if i % 2 else part[: room - len(said) - 1]) + CUT
        said += marked
    return said


type _Match = tuple[int, int, int | None]  # where it starts and ends, and which of the words it is


def _best(found: Sequence[_Match]) -> Sequence[_Match]:
    """Those of `found` that stand within `NEAR_CHARS` of each other where the most different words
    do. Of several such places it is the one where these words stand the closest, so that a small
    word long before them (`the`) doesn't lead there; of those the first. It looks at each match
    once or twice, as a long text may hold thousands."""
    counts: Counter[int | None] = Counter()
    ends: list[int] = []  # of each match, the first after it that is too far from it
    most = 0  # different words in one place
    for start, *_, term in found:
        end = ends[-1] if ends else 0
        while end < len(found) and (end == len(ends) or found[end][1] <= start + NEAR_CHARS):
            counts[found[end][2]] += 1
            end += 1
        ends.append(end)
        most = max(most, len(counts))
        _without(counts, term)
    counts.clear()
    best, closest, end = 0, None, 0
    for at, (start, *_, term) in enumerate(found):
        while end < ends[at] and len(counts) < most:
            counts[found[end][2]] += 1
            end += 1
        if len(counts) == most and (closest is None or found[end - 1][0] - start < closest):
            best, closest = at, found[end - 1][0] - start
        _without(counts, term)
    return found[best : ends[best]] if found else ()


def _without(counts: Counter[int | None], term: int | None) -> None:
    counts[term] -= 1
    if not counts[term]:
        del counts[term]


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
    return [(place[m.start()], _end(text, place[m.end()]), m.lastindex) for m in matches]


def _end(text: str, at: int) -> int:
    """`at`, where a word's last letter ends, or where the marks that belong to that letter do:
    `folded` keeps those that are not Latin's (a vowel of Hindi), and a word is only letters."""
    while at < len(text) and unicodedata.category(text[at])[0] == "M":
        at += 1
    return at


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
    return text if len(text) <= size else CUT + text[len(text) - size + 1 :]


def _middle(text: str, size: int) -> str:
    if len(text) <= size:
        return text
    half = (size - 1) // 2
    return text[:half] + CUT + text[-half:]
