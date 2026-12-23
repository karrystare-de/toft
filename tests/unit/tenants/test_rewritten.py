"""toft.tenants.rewritten: a text with some places rewritten knows where each part came from."""

from __future__ import annotations

import random
import re

from toft.tenants.rewritten import Rewritten, rewritten


def test_each_part_says_where_it_came_from() -> None:
    given = "ab%41%42cd\n\nef"
    seen = Rewritten.of(given, [(2, 5, "A"), (5, 8, "B"), (10, 12, "")])
    assert seen.text == "abABcdef"
    for part in ("ab", "cd", "ef", "d", "f"):
        at = seen.text.index(part)
        start, end = seen.back(at, at + len(part))
        assert given[start:end] == part
    assert given[slice(*seen.back(2, 3))] == "%41"
    assert given[slice(*seen.back(3, 4))] == "%42"
    assert given[slice(*seen.back(1, 5))] == "b%41%42c"
    assert given[slice(*seen.back(4, 8))] == "cd\n\nef"  # over what was taken out
    assert given[slice(*seen.back(4, 6))] == "cd"  # and not beyond the end


def test_a_place_that_grew_comes_back_whole() -> None:
    given = "x½y"
    seen = Rewritten.of(given, [(1, 2, "1/2")])
    assert seen.text == "x1/2y"
    assert seen.back(2, 3) == (1, 2)
    assert seen.back(4, 5) == (2, 3)
    assert seen.back(0, 5) == (0, 3)


def test_a_match_that_is_left_stays() -> None:
    seen = rewritten("a1b2", re.compile(r"\d"), lambda m: "two" if m[0] == "2" else None)
    assert seen.text == "a1btwo"
    assert seen.back(0, 3) == (0, 3)


def test_any_part_that_was_not_rewritten_is_found_again() -> None:
    chance = random.Random(95)
    for _ in range(300):
        given = "".join(chance.choices("abcXYZ", k=30))
        seen = rewritten(given, re.compile("[XYZ]"), lambda m: {"X": "", "Y": "yy", "Z": "z"}[m[0]])
        for m in re.finditer("[abc]+", given):
            starts = [n.start() for n in re.finditer(f"(?={m[0]})", seen.text)]
            assert m.span() in [seen.back(at, at + len(m[0])) for at in starts], (given, m[0])
