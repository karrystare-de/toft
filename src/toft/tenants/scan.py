"""What gives a tenant away in a text: promote's scan.

It finds credentials (`toft.tenants.credentials`), email addresses, IP addresses and hostnames
(`toft.tenants.addresses`), the words of the tenant's list and the tenant's own names
(`toft.tenants.wanted`), in the text as it is and as it reads with its URL codes and escapes
undone.

**A credential is covered before anything else is looked for.** What the scan gives back is the
text with `‹password, covered›` where one was; every other finding, its place and what matched
come from that text, so nothing of a credential can be told as something else. One that was
found is covered wherever else it stands, in all the texts of the scan. A cover left in a copy is
a finding: it holds the place of something the owner has still to write. A cover keeps the line
breaks of what it covers, so a line has the same number in the original and in the copy."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from toft.core.redact import REDACT_MIN, Scrubber, is_secret_name
from toft.tenants.addresses import Address, addresses
from toft.tenants.credentials import apart, credentials, secrets_of
from toft.tenants.rewritten import Place, Rewritten, unescaped
from toft.tenants.unread import unread
from toft.tenants.values import Credential, Kind
from toft.tenants.wanted import folded, pattern_of, places_of, short_of


class FindingKind(StrEnum):
    """What a finding is."""

    CREDENTIAL = "credential"
    EMAIL = "email"
    IP = "ip"
    HOST = "host"
    WORD = "word"
    TENANT = "tenant"


@dataclass(frozen=True)
class Text:
    """A text to scan; `code`: in a language where a bare word is a variable. `own` gives the
    places of it, in order, that toft wrote and nobody can change: what is in one is no finding,
    but for a credential."""

    text: str
    code: bool = False
    own: Callable[[str], Iterable[Place]] | None = None


@dataclass(frozen=True)
class Finding:
    """Something that gives the tenant away. `start` and `end` are its place in the text as
    covered; `matched` is what stands there, or a credential's kind, and `shown` always what
    stands there. `first` to `last` is the whole word around it."""

    kind: FindingKind
    line: int
    start: int
    end: int
    matched: str
    first: int = 0
    last: int = 0
    around: str | None = None

    @property
    def shown(self) -> str:
        return cover(self.matched) if self.kind is FindingKind.CREDENTIAL else self.matched

    def __post_init__(self) -> None:
        if not self.last:  # nothing around it
            object.__setattr__(self, "first", self.start)
            object.__setattr__(self, "last", self.end)


@dataclass(frozen=True)
class Scanned:
    """A text with its credentials covered, what is in it, in order (of more than
    `MOST_FINDINGS`, the first), how much there is of each kind, and what is in it that no scan
    reads: a picture, say."""

    text: str
    findings: tuple[Finding, ...]
    counts: Mapping[FindingKind, int]
    unread: tuple[str, ...] = ()

    @property
    def count(self) -> int:
        return sum(self.counts.values())


MOST_TIMES = 20  # that a password stands in the texts which is a word of them
MOST_FINDINGS = 1000  # of one text: nobody reads more, and the first ones have to go anyway

_BREAK = re.compile(r"\r\n|\r|\n")
_COVER = re.compile(rf"‹({'|'.join(map(re.escape, Kind))}), covered›")
_LETTERS = re.compile(r"[^\W\d_]+")
_WORD_BEFORE = re.compile(r"[\w-]{1,80}\Z")
_WORD_AFTER = re.compile(r"(?:[\w-]|\.(?=\w)){1,80}")


class Scanner:
    """The scan for one tenant: its own names (`own`) and the words of its list."""

    def __init__(self, own: Sequence[str], words: Sequence[str]) -> None:
        # inside other words, a name this short would be found in every text, and nobody can
        # change a tenant's name as a word of the list
        self.short = short_of(own)
        self._own = pattern_of(name for name in own if name not in short_of([name]))
        self._alone = pattern_of(self.short, alone=True)
        self._words = pattern_of(words)

    def scan(self, texts: Sequence[Text]) -> list[Scanned]:
        """Each of `texts`, scanned; a credential of one is covered in the others too."""
        found = [credentials(one.text, code=one.code) for one in texts]
        again = _Again.of(texts, found)
        return [
            self._scan(one, [*known, *again.places(one.text)])
            for one, known in zip(texts, found, strict=True)
        ]

    def _scan(self, given: Text, known: list[Credential]) -> Scanned:
        covers = [*known]
        covers += [Credential(*m.span(), Kind(m[1])) for m in _COVER.finditer(given.text)]
        text, taken, kinds = _covered(given.text, covers)
        own = list(given.own(text)) if given.own is not None else []
        for kind, places in self._looked(text, given.code):
            taken = _with(taken, kind, _outside(places, own))
        starts = [0, *(m.end() for m in _BREAK.finditer(text))]
        covered = iter(kinds)
        found = [
            _finding(text, starts, one, next(covered) if one[2] is FindingKind.CREDENTIAL else None)
            for one in taken[:MOST_FINDINGS]
        ]
        return Scanned(text, tuple(found), Counter(kind for _, _, kind in taken), unread(text))

    def _looked(self, text: str, code: bool) -> Iterator[tuple[FindingKind, list[Place]]]:
        """Everything but credentials, what is most telling first."""
        plain = unescaped(text)
        views = [Rewritten.of(text, ())]
        if plain.text != text:
            views.append(plain)
        at: dict[FindingKind, list[Place]] = {FindingKind(kind.value): [] for kind in Address}
        for view in views:
            for kind, start, end in addresses(view.text, code=code):
                at[FindingKind(kind.value)].append(view.back(start, end))
        yield from at.items()
        seen = [(view, folded(view.text)) for view in views]
        for kind, pattern in (
            (FindingKind.WORD, self._words),
            (FindingKind.TENANT, self._own),
            (FindingKind.TENANT, self._alone),
        ):
            yield (
                kind,
                [
                    view.back(*place)
                    for view, fold in seen
                    for place in places_of(pattern, fold, view.text)
                ],
            )


def _finding(text: str, starts: Sequence[int], one: _Taken, credential: Kind | None) -> Finding:
    start, end, kind = one
    line = bisect_right(starts, start)
    if credential is not None:
        return Finding(kind, line, start, end, credential.value)
    first, last = start, end
    if kind in (FindingKind.WORD, FindingKind.TENANT):
        if before := _WORD_BEFORE.search(text, max(0, start - 80), start):
            first = before.start()
        if after := _WORD_AFTER.match(text, end):
            last = after.end()
    around = text[first:last] if (first, last) != (start, end) else None
    return Finding(kind, line, start, end, text[start:end], first, last, around)


type _Taken = tuple[int, int, FindingKind]


# what may stand in a credential's place: no scan finds it, wherever a credential may be
STAND_IN = "<from the vault>"


def cover(kind: str) -> str:
    """What stands where a credential was."""
    return f"‹{kind}, covered›"


def _covered(text: str, known: Sequence[Credential]) -> tuple[str, list[_Taken], list[Kind]]:
    """`text` with each credential covered, where the covers are in it, and of what kinds."""
    places, taken, kinds, grown = [], [], [], 0
    for one in apart(known):
        breaks = "".join(_BREAK.findall(text, one.start, one.end))
        covered = cover(one.kind)
        places.append((one.start, one.end, covered + breaks))
        start = one.start + grown
        taken.append((start, start + len(covered), FindingKind.CREDENTIAL))
        kinds.append(one.kind)
        grown += len(covered) + len(breaks) - (one.end - one.start)
    return Rewritten.of(text, places).text, taken, kinds


def _outside(places: list[Place], own: Sequence[Place]) -> list[Place]:
    """Those of `places` that no one of `own`, which are in order and apart, holds whole."""
    if not own:
        return places
    starts = [start for start, _ in own]

    def held(place: Place) -> bool:
        n = bisect_right(starts, place[0]) - 1
        return n >= 0 and place[1] <= own[n][1]

    return [place for place in places if not held(place)]


def _with(taken: list[_Taken], kind: FindingKind, places: Iterable[Place]) -> list[_Taken]:
    """`taken` and those of `places` that are apart from all of it: one place is one finding."""
    out: list[_Taken] = []
    before, n = 0, 0
    for start, end in sorted(set(places), key=lambda place: (place[0], -place[1])):
        while n < len(taken) and taken[n][0] < end:
            out.append(taken[n])
            before = max(before, taken[n][1])
            n += 1
        if start >= before:
            out.append((start, end, kind))
            before = end
    return sorted([*out, *taken[n:]])


@dataclass(frozen=True)
class _Again:
    """The credentials that were found, to find each wherever else it stands."""

    kinds: dict[str, Kind]
    scrubber: Scrubber
    words: re.Pattern[str] | None

    @classmethod
    def of(cls, texts: Sequence[Text], found: Sequence[Sequence[Credential]]) -> _Again:
        kinds: dict[str, Kind] = {}
        for one, known in zip(texts, found, strict=True):
            for credential in known:
                for secret, kind in secrets_of(one.text, credential):
                    # one shorter is in every text, and `password` is no secret elsewhere
                    if len(secret) < REDACT_MIN or is_secret_name(secret):
                        continue
                    if not _COVER.search(secret):
                        kinds.setdefault(secret, kind)
        # a password that is a word is only covered as a word, and not one of every page: where
        # it is said that often, it tells of nothing
        words = {s for s in kinds if _LETTERS.fullmatch(s)}
        if words:
            said = Counter(w for t in texts for w in _LETTERS.findall(t.text) if w in words)
            words = {s for s in words if said[s] <= MOST_TIMES}
        longest = sorted(words, key=len, reverse=True)
        alone = re.compile(rf"(?<!\w)(?:{'|'.join(longest)})(?!\w)") if words else None
        return cls(kinds, Scrubber(s for s in kinds if not _LETTERS.fullmatch(s)), alone)

    def places(self, text: str) -> Iterator[Credential]:
        for start, end in self.scrubber.values_in(text):
            yield Credential(start, end, self.kinds.get(text[start:end], Kind.SECRET))
        for m in self.words.finditer(text) if self.words is not None else ():
            yield Credential(*m.span(), self.kinds[m[0]])
