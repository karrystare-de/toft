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


def unions(n: int) -> list[str]:
    """One SELECT for each of `n` rows: every second line is the same."""
    return [x for i in range(n) for x in (f"SELECT {i} AS id FROM dual", "UNION ALL")][:-1]


TEXTS = {
    "unions-599": unions(300),
    "unions-3999": unions(2000),
    "columns-7200": [f"  col_{i}," for i in range(7200)],
    "columns-10000": [f"  col_{i}," for i in range(10_000)],
    "half-the-same-20000": ["  AND TRUE"] * 10_000 + [f"  AND a > {i}" for i in range(10_000)],
}


@pytest.mark.parametrize("name", TEXTS)
def test_an_edit_of_the_first_and_the_last_line_is_two_changes_however_long_the_text(name):
    lines = TEXTS[name]
    new = [f"{lines[0]} -- edited", *lines[1:-1], f"{lines[-1]} -- edited"]
    a, b = "\n".join(lines), "\n".join(new)
    start = time.perf_counter()
    found = text_diff(a, b, before="a", after="b")
    assert time.perf_counter() - start < 10
    assert (found.added, found.removed, found.coarse) == (2, 2, False)
    assert applied(a, found.text) == b


def test_a_diff_with_equal_lines_taken_out_and_put_in_says_it_is_coarse():
    a, b = "a\nb\n" * 90_000, "b\nb\na\n" * 60_000
    found = text_diff("x\n" + a, "y\n" + b, before="a", after="b")
    assert found.coarse and applied("x\n" + a, found.text) == "y\n" + b
    assert not text_diff("a\n" * 9, "b\n" * 9, before="a", after="b").coarse


def test_lines_that_differ_only_in_how_they_end_are_named():
    a = "SELECT id\r\nFROM orders\r\nWHERE id = 1\r\nORDER BY id"
    b = "SELECT id\nFROM orders\nWHERE id = 2\r\nORDER BY id\n"
    found = text_diff(a, b, before="a", after="b")
    assert found.endings == (1, 2)  # the last has a mark of its own: no newline at the end
    assert text_diff(b, a, before="b", after="a").endings == (1, 2)
    assert applied(a, found.text) == b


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
