"""What changed between two texts (two revisions of a query's SQL, two versions of a document),
line by line, as a unified diff.

`difflib` looks at every pair of equal lines once for each block it finds, so two texts of the
same few lines over and over could take hours. The lines both start and end with are set aside
first, and `MOST_STEPS` bounds the rest: when a first look alone could pass it, the lines a text
is full of start no block (difflib's own `autojunk`), and a part that is still too much is taken
out and put in as one. That is a true diff too, and `coarse` says that it has lines which did
not change among the changed."""

from __future__ import annotations

import difflib
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import accumulate

CONTEXT = 3  # unchanged lines shown around a change
MOST_STEPS = 10_000_000  # of difflib's, about three seconds
NO_NEWLINE = "\\ No newline at end of file"


@dataclass(frozen=True, kw_only=True)
class TextDiff:
    """A unified diff (`text`, empty when the texts are the same) and how many lines of the
    second text are not in the first (`added`), and of the first not in the second. `coarse`:
    a shorter one may say it, as lines that did not change are among them. `endings`: the
    second text's lines, by number, that differ from the first's only in ending with `\\r\\n` or
    `\\n`."""

    text: str = ""
    added: int = 0
    removed: int = 0
    coarse: bool = False
    endings: tuple[int, ...] = ()


def text_diff(a: str, b: str, *, before: str, after: str, context: int = CONTEXT) -> TextDiff:
    """What changed from `a` to `b`, which the diff's header names `before` and `after`, with
    `context` unchanged lines around each change (0: only the lines that changed)."""
    old, new = _lines(a), _lines(b)
    if old == new:
        return TextDiff()
    out = [f"--- {before}\n", f"+++ {after}\n"]
    added = removed = 0
    coarse, endings = False, []
    for hunk in _matcher(old, new).get_grouped_opcodes(context):
        first, last = hunk[0], hunk[-1]
        out.append(f"@@ -{_range(first[1], last[2])} +{_range(first[3], last[4])} @@\n")
        for tag, a1, a2, b1, b2 in hunk:
            if tag == "equal":
                out += [f" {line}" for line in old[a1:a2]]
                continue
            out += [f"-{line}" for line in old[a1:a2]] + [f"+{line}" for line in new[b1:b2]]
            added, removed = added + b2 - b1, removed + a2 - a1
            gone = set(old[a1:a2])
            coarse = coarse or not gone.isdisjoint(new[b1:b2])
            endings += [n for n in range(b1, b2) if _other_ending(new[n]) in gone]
    return TextDiff(
        text="".join(x if x.endswith("\n") else f"{x}\n{NO_NEWLINE}\n" for x in out),
        added=added,
        removed=removed,
        coarse=coarse,
        endings=tuple(n + 1 for n in endings),
    )


def _lines(text: str) -> list[str]:
    """The text's lines, each with its newline: the last has none when the text ends in none.
    Only `\\n` ends one: str.splitlines also cuts at characters a line may hold."""
    *whole, last = text.split("\n")
    return [f"{line}\n" for line in whole] + ([last] if last else [])


def _other_ending(line: str) -> str:
    """The line ending in `\\n` where it ends in `\\r\\n`, and the other way round."""
    if line.endswith("\r\n"):
        return f"{line[:-2]}\n"
    return f"{line[:-1]}\r\n" if line.endswith("\n") else line


class _Bounded(difflib.SequenceMatcher[str]):
    """difflib's matcher, which looks no further in a part than its steps allow."""

    def __init__(self, a: Sequence[str], b: Sequence[str], *, autojunk: bool = False) -> None:
        super().__init__(None, a, b, autojunk=autojunk)
        # what a look at a's first lines takes: the lines of b that are equal to each
        self._steps = [0, *accumulate(len(self.b2j.get(line, ())) for line in a)]
        self._left = MOST_STEPS

    @property
    def too_much(self) -> bool:
        """Whether the first look, at everything, would be more than there may be."""
        return self._steps[-1] > MOST_STEPS

    def find_longest_match(
        self, alo: int = 0, ahi: int | None = None, blo: int = 0, bhi: int | None = None
    ) -> difflib.Match:
        steps = self._steps[len(self.a) if ahi is None else ahi] - self._steps[alo]
        if steps > self._left:
            return difflib.Match(alo, blo, 0)  # nothing equal here, as far as anyone looked
        self._left -= steps
        return super().find_longest_match(alo, ahi, blo, bhi)


def _matcher(old: Sequence[str], new: Sequence[str]) -> difflib.SequenceMatcher[str]:
    """A matcher of both whole texts, for which only what lies between the lines both start and
    end with is compared."""
    head = _same(old, new)
    tail = _same(old[head:][::-1], new[head:][::-1])
    a, b = old[head : len(old) - tail], new[head : len(new) - tail]
    matcher = _Bounded(a, b)
    if matcher.too_much:
        matcher = _Bounded(a, b, autojunk=True)
    changed = [
        (tag, a1 + head, a2 + head, b1 + head, b2 + head)
        for tag, a1, a2, b1, b2 in matcher.get_opcodes()
    ]
    end_a, end_b = len(old), len(new)
    whole = [("equal", 0, head, 0, head), *changed]
    whole.append(("equal", end_a - tail, end_a, end_b - tail, end_b))
    matcher.opcodes = whole  # what get_grouped_opcodes groups
    return matcher


def _same(a: Sequence[str], b: Sequence[str]) -> int:
    """How many lines both start with."""
    pairs = enumerate(zip(a, b, strict=False))
    return next((i for i, (x, y) in pairs if x != y), min(len(a), len(b)))


def _range(start: int, stop: int) -> str:
    """A hunk's lines, numbered from 1: `3,4`; `3` for one; the line before for none."""
    count = stop - start
    return str(start + 1) if count == 1 else f"{start + 1 if count else start},{count}"
