"""What changed between two revisions of a query's SQL, line by line, as a unified diff.

`difflib` looks at every pair of equal lines once for each block it finds, so two texts of the
same few lines over and over could take hours. The lines both start and end with are set aside
first, which leaves little of an edit; when what is left could take more than `MOST_STEPS`, it
is one block, taken out and put in: a true diff too."""

from __future__ import annotations

import difflib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

CONTEXT = 3  # unchanged lines shown around a change
MOST_STEPS = 50_000_000  # about a second of difflib's work
NO_NEWLINE = "\\ No newline at end of file"


@dataclass(frozen=True, kw_only=True)
class TextDiff:
    """A unified diff (`text`, empty when the texts are the same) and how many lines of the
    second text are not in the first (`added`), and of the first not in the second."""

    text: str
    added: int
    removed: int


@dataclass(frozen=True)
class _Change:
    """Lines `a1:a2` of the first text became lines `b1:b2` of the second."""

    a1: int
    a2: int
    b1: int
    b2: int


def text_diff(a: str, b: str, *, before: str, after: str) -> TextDiff:
    """What changed from `a` to `b`, which the diff's header names `before` and `after`."""
    old, new = _lines(a), _lines(b)
    changes = _changes(old, new)
    if not changes:
        return TextDiff(text="", added=0, removed=0)
    out = [f"--- {before}", f"+++ {after}"]
    for hunk in _hunks(changes):
        first, last = hunk[0], hunk[-1]
        lead = min(CONTEXT, first.a1)
        end = min(last.a2 + CONTEXT, len(old))
        old_part = _range(first.a1 - lead, end)
        new_part = _range(first.b1 - lead, last.b2 + end - last.a2)
        out.append(f"@@ -{old_part} +{new_part} @@")
        at = first.a1 - lead
        for change in hunk:
            out += _marked(" ", old[at : change.a1])
            out += _marked("-", old[change.a1 : change.a2])
            out += _marked("+", new[change.b1 : change.b2])
            at = change.a2
        out += _marked(" ", old[at:end])
    return TextDiff(
        text="\n".join(out) + "\n",
        added=sum(c.b2 - c.b1 for c in changes),
        removed=sum(c.a2 - c.a1 for c in changes),
    )


def _lines(text: str) -> list[str]:
    """The text's lines, each with its newline: the last has none when the text ends in none.
    Only `\\n` ends one: str.splitlines also cuts at characters a string in the SQL may hold."""
    *whole, last = text.split("\n")
    return [f"{line}\n" for line in whole] + ([last] if last else [])


def _changes(old: Sequence[str], new: Sequence[str]) -> list[_Change]:
    """The changes, in order, with the lines both start and end with set aside."""
    head = _same(old, new)
    tail = _same(old[head:][::-1], new[head:][::-1])
    a, b = old[head : len(old) - tail], new[head : len(new) - tail]
    if not a and not b:
        return []
    if _steps(a, b) > MOST_STEPS:
        return [_Change(head, head + len(a), head, head + len(b))]
    ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    return [
        _Change(a1 + head, a2 + head, b1 + head, b2 + head)
        for tag, a1, a2, b1, b2 in ops
        if tag != "equal"
    ]


def _steps(a: Sequence[str], b: Sequence[str]) -> int:
    """What difflib does at most: the pairs of equal lines, for each block there can be."""
    count = Counter(b)
    return min(len(a), len(b)) * sum(count[line] for line in a)


def _same(a: Sequence[str], b: Sequence[str]) -> int:
    """How many lines both start with."""
    pairs = enumerate(zip(a, b, strict=False))
    return next((i for i, (x, y) in pairs if x != y), min(len(a), len(b)))


def _hunks(changes: Sequence[_Change]) -> list[list[_Change]]:
    """Changes near enough to share the unchanged lines between them, together."""
    hunks: list[list[_Change]] = []
    for change in changes:
        if hunks and change.a1 - hunks[-1][-1].a2 <= 2 * CONTEXT:
            hunks[-1].append(change)
        else:
            hunks.append([change])
    return hunks


def _range(start: int, stop: int) -> str:
    """A hunk's lines, numbered from 1: `3,4`; `3` for one; the line before for none."""
    count = stop - start
    return str(start + 1) if count == 1 else f"{start + 1 if count else start},{count}"


def _marked(mark: str, lines: Sequence[str]) -> list[str]:
    return [
        mark + (line[:-1] if line.endswith("\n") else f"{line}\n{NO_NEWLINE}") for line in lines
    ]
