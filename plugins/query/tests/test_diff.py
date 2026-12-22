"""A text diff, applied: what it says is what turns one text into the other, whatever they are."""

from __future__ import annotations

import random
import re
import time

import pytest

from toft_query.diff import text_diff

HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def applied(a: str, diff: str) -> str:
    """`a` with `diff` applied, as `patch` does: each hunk where its header says, and every
    line it leaves or takes out the one that is there."""
    lines, out, at = a.split("\n"), [], 0
    lines = [f"{line}\n" for line in lines[:-1]] + ([lines[-1]] if lines[-1] else [])
    for hunk in re.split(r"(?m)^(?=@@ )", diff)[1:]:
        head, *body = hunk.replace("\n\\ No newline at end of file", "\0").split("\n")[:-1]
        old, old_n, new, new_n = (int(n or 1) for n in HUNK.fullmatch(head).groups())
        start = old - 1 if old_n else old
        out += lines[at:start]
        at = start
        assert len(out) == (new - 1 if new_n else new)
        for line in body:
            mark, text = line[0], line[1:-1] if line.endswith("\0") else f"{line[1:]}\n"
            if mark in " -":
                assert lines[at] == text
                at += 1
            if mark in " +":
                out.append(text)
    return "".join(out + lines[at:])


def test_a_diff_applied_to_the_first_text_gives_the_second():
    pick = random.Random(72)
    for _ in range(2000):
        a, b = (
            "".join(f"line {pick.randrange(5)}\n" for _ in range(pick.randrange(25)))[
                : None if pick.random() < 0.7 else -1
            ]
            for _ in range(2)
        )
        found = text_diff(a, b, before="a", after="b")
        assert applied(a, found.text) == b, (a, b, found.text)
        assert (found.text == "") == (a == b)


def test_only_a_newline_ends_a_line():
    a, b = "SELECT 'x\x0cy\u2028z'\r\n", "SELECT 'x\x0cy\u2028Z'\n"
    found = text_diff(a, b, before="a", after="b")
    assert (found.added, found.removed) == (1, 1) and applied(a, found.text) == b


@pytest.mark.parametrize(
    "a, b",
    [
        ("a\nb\n" * 499, "b\nb\na\n" * 333),  # difflib alone: 13 s
        ("a\n" * 500_000, "b\n" * 500_000),
        ("a\n" * 250_000 + "x\n" + "a\n" * 250_000, "a\n" * 250_000 + "y\n" + "a\n" * 250_000),
    ],
)
def test_texts_of_the_same_lines_over_and_over_take_no_longer(a, b):
    start = time.perf_counter()
    found = text_diff(a, b, before="a", after="b")
    assert time.perf_counter() - start < 10
    assert applied(a, found.text) == b
