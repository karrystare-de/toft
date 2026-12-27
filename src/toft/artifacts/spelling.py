"""The names nearest to one that nothing has, by their letters: what a link that leads nowhere was
meant to lead to. Case and marks don't count, nor in which order its words stand.

Every name is looked at, so the many are told from the few by the pairs of letters that they share
with it, and only the best of those are compared letter by letter."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from difflib import SequenceMatcher

from toft.core.search import folded

COMPARED = 40  # of the names that share most pairs of letters, so many are compared
SHARED = 0.25  # of their pairs of letters, both together: with fewer, it is another name
NEAR = 0.6  # how alike two are at least (`difflib`: twice the letters they share, of all)
HOLDS = 0.6  # how near one is that has every word of the other, whatever else it has
SAYS = 3  # letters of the longest of those words, at least


class Spelled:
    """`near(wrong, most)`: where the nearest of `names` are in it, the nearest first."""

    def __init__(self, names: Sequence[str]) -> None:
        self._keys = [_key(name) for name in names]
        self._many: list[int] = []  # how many pairs each has
        self._having: dict[str, list[int]] = {}
        for at, key in enumerate(self._keys):
            pairs = _pairs(key)
            self._many.append(len(pairs))
            for pair in pairs:
                self._having.setdefault(pair, []).append(at)

    def near(self, wrong: str, most: int) -> list[int]:
        key = _key(wrong)
        pairs = _pairs(key)
        shared: Counter[int] = Counter()
        for pair in pairs:
            shared.update(self._having.get(pair, ()))
        alike = {at: 2 * n / (len(pairs) + self._many[at]) for at, n in shared.items()}
        best = sorted(alike, key=lambda at: (-alike[at], at))[:COMPARED]
        scored = [(_alike(key, self._keys[at]), at) for at in best if alike[at] >= SHARED]
        scored.sort(key=lambda one: (-one[0], one[1]))
        return [at for score, at in scored if score >= NEAR][:most]


def _key(name: str) -> str:
    return " ".join(folded(name).split())


def _pairs(key: str) -> set[str]:
    around = f" {key} "
    return {around[at : at + 2] for at in range(len(around) - 1)} if key else set()


def _alike(one: str, other: str) -> float:
    ones, others = one.split(), other.split()
    score = max(_ratio(one, other), _ratio(" ".join(sorted(ones)), " ".join(sorted(others))))
    return max(score, HOLDS) if _begin(ones, others) or _begin(others, ones) else score


def _begin(some: list[str], words: list[str]) -> bool:
    """Whether each of `some` begins one of the words, and not as any letter or two would."""
    each = all(any(word.startswith(one) for word in words) for one in some)
    return each and len(max(some, key=len)) >= SAYS


def _ratio(one: str, other: str) -> float:
    return SequenceMatcher(None, one, other, autojunk=False).ratio()
