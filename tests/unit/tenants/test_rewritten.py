"""toft.tenants.rewritten: a text with some places rewritten knows where each part came from."""

from __future__ import annotations

import random
import re
import time
from collections.abc import Mapping

import pytest

from toft.tenants.rewritten import Rewritten, unescaped


def rewritten(given: str, new: Mapping[str, str]) -> Rewritten:
    """`given` with another text for each character that `new` has."""
    return Rewritten.of(
        given, ((at, at + 1, new[char]) for at, char in enumerate(given) if char in new)
    )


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
    seen = rewritten("a1b2", {"2": "two"})
    assert seen.text == "a1btwo"
    assert seen.back(0, 3) == (0, 3)


def test_any_part_that_was_not_rewritten_is_found_again() -> None:
    chance = random.Random(95)
    for _ in range(300):
        given = "".join(chance.choices("abcXYZ", k=30))
        seen = rewritten(given, {"X": "", "Y": "yy", "Z": "z"})
        for m in re.finditer("[abc]+", given):
            starts = [n.start() for n in re.finditer(f"(?={m[0]})", seen.text)]
            assert m.span() in [seen.back(at, at + len(m[0])) for at in starts], (given, m[0])


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("%C3%A9 %2541 %25", "é A %"),
        (
            r"\xe9 \xc3\xa9 \303\251 \u00e9 \U0001F600 \u{e9} \ud83d\ude00",
            "é é é é \U0001f600 é \U0001f600",
        ),
        (r"a\nb\tc \\u00e9", "a\nb\tc é"),
        ("&eacute; &#233; &#xE9; &amp;eacute; &amp; a&b;", "é é é é & a&b;"),
        ("a<br>b <b>c</b>d <x>", "a\nb cd <x>"),
        ("Con-\ntoso, a -\nb, x-\n1 and a\\\nb", "Contoso, a -\nb, x-\n1 and ab"),
        ("Con**to**so *a* 2*3", "Contoso *a* 2*3"),
        ("Con\u00adto\u200bso", "Contoso"),
        # what can't be read stays: half a character, one there is none of, a word of no code
        (
            r"%C3 \ud83d \U00110000 &#99999999; \u{110000}",
            r"%C3 \ud83d \U00110000 &#99999999; \u{110000}",
        ),
    ],
)
def test_the_codes_of_a_text_are_undone(written: str, read: str) -> None:
    assert unescaped(written).text == read


@pytest.mark.parametrize(
    "part", ["%", "%25", "\\", "\\\\\\\\u", "&", "&amp;", "<b ", "-\n", "a*", "\u00ad"]
)
def test_a_text_made_to_be_slow_is_not(part: str) -> None:
    begun = time.process_time()
    unescaped(part * (1_000_000 // len(part)))
    assert time.process_time() - begun < 10
