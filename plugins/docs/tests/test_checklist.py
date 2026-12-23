"""The checklist lines of a text: which are not ticked, and how they go into another text and out
of it again."""

from __future__ import annotations

import random
import time

import pytest

from toft_docs.checklist import Unticked, picked, put_in, take_out, unticked
from toft_docs.kinds import KINDS

TEMPLATE = KINDS["daily log"].template


def said(text: str, but: str = "") -> list[str]:
    return [one.text for one in unticked(text, but)]


def carried(text: str, into: str = TEMPLATE, *, but: tuple[str, ...] = ()) -> str:
    """`into` with every line of `text` that is not ticked, but for those that say `but`."""
    lines = {one.line for one in unticked(text, into) if one.text not in but}
    return put_in(into, picked(text, lines)).text


# -- which lines ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("- [ ] a\n- [x] b\n- [X] c\n- [ ] d\n", ["a", "d"]),
        ("* [ ] a\n+ [ ] b\n1. [ ] c\n2) [ ] d\n", ["a", "b", "c", "d"]),
        ("- [ ]\n- [ ] \n- []\n- [ ]x\n-[ ] y\n[ ] z\n", []),  # no text, or no box
        ("- [ ] a [ ] b\n- say [ ] c\n", ["a [ ] b"]),
        ("Text\n- [ ] a\nmore of a\n- [ ] b\n", ["a", "b"]),
        ("- [ ] [[Extract by SCN]] and `x`\n", ["[[Extract by SCN]] and `x`"]),
        ("- [ ] a\r\n- [x] b\r\n- [ ] c", ["a", "c"]),
        ("- [ ] a\r- [ ] b\r", ["a", "b"]),
        ("\t- [ ] far in\n", []),  # code
        ("    - [ ] far in\n", []),
        ("text\n    - [ ] more of the text\n", []),
        ("```\n- [ ] code\n```\n- [ ] a\n", ["a"]),
        ("~~~md\n- [ ] code\n```\n- [ ] code\n~~~\n- [ ] a\n", ["a"]),
        ("- point\n\n  ```\n  - [ ] code\n  ```\n  - [ ] a\n", ["a"]),
        ("-     [ ] code\n", []),
        ("> - [ ] quoted\n>\n> - [ ] too\n\n- [ ] a\n", ["a"]),
        ("- [ ] a\n  > - [ ] quoted\n", ["a"]),
        ("<!--\n- [ ] hidden\n-->\n- [ ] a\n<!-- - [ ] too -->\n- [ ] b\n", ["a", "b"]),
        ("```\n<!--\n```\n- [ ] a\n", ["a"]),
        ("- p\n  <!-- never closed\n  - [ ] hidden\n- [ ] a\n", ["a"]),
        ("`code` first\n- [ ] a\n", ["a"]),
        ("---\n- [ ] a\n***\n- [ ] b\n- - -\n", ["a", "b"]),
        ("", []),
    ],
)
def test_the_lines_that_are_not_ticked(text, found):
    assert said(text) == found


def test_a_line_is_numbered_and_says_which_it_stands_under():
    text = "# Mon\n\n- [ ] a\n  - [x] done\n  - [ ] b\n    - [ ] c\n"
    text += "- [x] d\n  - [ ] e\n- p\n  - [ ] f\n"
    assert unticked(text) == [
        Unticked(3, "a", None),
        Unticked(5, "b", 3),
        Unticked(6, "c", 5),
        Unticked(8, "e", None),  # what it is under is ticked
        Unticked(10, "f", None),  # or has no box
    ]


def test_a_line_is_given_once_and_not_when_the_other_text_has_it():
    text = "- [ ] a\n- [ ] A\n- [ ] b\n  - [ ] test\n- [ ] c\n  - [ ] test\n- [ ]  d   e\n"
    assert said(text) == ["a", "b", "test", "c", "test", "d   e"]
    assert said(text, "- [x] D e\n1. [ ] b\n") == ["a", "test", "c", "test"]
    assert said(text, "- [ ] b\n  - [x] test\n") == ["a", "c", "test", "d   e"]
    assert said(text, "```\n- [ ] a\n```\n") == said(text)


# -- into another text ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("into", "after"),
    [
        (TEMPLATE, "## Plan\n\n- [ ] a\n- [ ] b\n\n## Log\n\n## Open questions\n"),
        ("## Plan\n\n- [ ] x\n\n## Log\n", "## Plan\n\n- [ ] x\n- [ ] a\n- [ ] b\n\n## Log\n"),
        ("## Plan\n- [ ] x\n## Log\n", "## Plan\n- [ ] x\n- [ ] a\n- [ ] b\n## Log\n"),
        ("## Plan\nWords\n\n\n## Log\n", "## Plan\nWords\n\n- [ ] a\n- [ ] b\n\n\n## Log\n"),
        ("## Plan\n## Log\n", "## Plan\n\n- [ ] a\n- [ ] b\n\n## Log\n"),
        ("## Plan", "## Plan\n\n- [ ] a\n- [ ] b"),
        ("## Plan\n\n- [ ] x", "## Plan\n\n- [ ] x\n- [ ] a\n- [ ] b"),
        ("# plan: #\r\n\r\n### Sub\r\n", "# plan: #\r\n\r\n### Sub\r\n\r\n- [ ] a\r\n- [ ] b\r\n"),
        ("Plan\n----\n\nx\n\nLog\n===\n", "Plan\n----\n\nx\n\n- [ ] a\n- [ ] b\n\nLog\n===\n"),
        ("## Plan\n\n```\nleft open\n", "## Plan\n\n- [ ] a\n- [ ] b\n\n```\nleft open\n"),
        ("```\n## Plan\n```\n", "- [ ] a\n- [ ] b\n\n```\n## Plan\n```\n"),
        ("## Log\n\nWords\n", "- [ ] a\n- [ ] b\n\n## Log\n\nWords\n"),
        ("# Monday\n\nWords\n", "# Monday\n\n- [ ] a\n- [ ] b\n\nWords\n"),
        ("Words", "- [ ] a\n- [ ] b\n\nWords"),
        ("", "- [ ] a\n- [ ] b\n"),
        ("- [x] A\n", "- [ ] b\n\n- [x] A\n"),
        ("    code\n\nWords\n", "    code\n\nWords\n\n- [ ] a\n- [ ] b\n"),
    ],
)
def test_the_lines_go_to_the_end_of_the_plan(into, after):
    put = put_in(into, ["- [ ] a", "- [ ] b"])
    assert put.text == after
    assert put.text == into[: put.at] + put.added + into[put.at :]
    assert take_out(put.text, put.at, put.added)[0] == into


def test_what_belongs_to_a_line_goes_with_it():
    text = (
        "1. [ ] Move the slot\n"
        "   on both sides\n"
        "\n"
        "   As [[Extract by SCN]] says.\n"
        "\n"
        "   ```\n"
        "   \tselect 1\n"
        "   ```\n"
        "   - plain point\n"
        "   - [x] done\n"
        "     its words\n"
        "   - [ ] check it\n"
        "\n"
        "2. [ ] Next\n"
    )
    assert carried(text, "") == (
        "- [ ] Move the slot\n"
        "  on both sides\n"
        "\n"
        "  As [[Extract by SCN]] says.\n"
        "\n"
        "  ```\n"
        "  \tselect 1\n"
        "  ```\n"
        "  - plain point\n"
        "  - [ ] check it\n"
        "- [ ] Next\n"
    )


def test_a_line_whose_parent_stays_stands_alone():
    text = "- [x] a\n  - [ ] b\n    more\n    - [ ] c\n- [ ] d\n  - [ ] e\n    - [ ] f\n"
    assert carried(text, "") == ("- [ ] b\n  more\n  - [ ] c\n- [ ] d\n  - [ ] e\n    - [ ] f\n")
    assert carried(text, "", but=("b", "e")) == "- [ ] c\n- [ ] d\n- [ ] f\n"
    assert carried(text, "", but=("d", "c")) == "- [ ] b\n  more\n- [ ] e\n  - [ ] f\n"


# -- out again -----------------------------------------------------------------------------------


def test_what_was_typed_since_stays():
    put = put_in(TEMPLATE, ["- [ ] a", "- [ ] b\n  more", "- [ ] c"])
    typed = put.text.replace("## Log\n", "## Log\n\n09:10 Typed\n").replace(
        "## Plan", "# Now\n\n## Plan"
    )
    assert take_out(typed, put.at, put.added) == (
        "# Now\n\n## Plan\n\n## Log\n\n09:10 Typed\n\n## Open questions\n", 3, 0)  # fmt: skip
    ticked = typed.replace("- [ ] b", "- [x] b")
    out, gone, left = take_out(ticked, put.at, put.added)
    assert (gone, left) == (2, 1) and "- [x] b\n  more\n" in out and "- [ ]" not in out
    under = typed.replace("- [ ] c\n", "- [ ] c\n  - [ ] mine\n")  # it is more now than it was
    assert take_out(under, put.at, put.added)[1:] == (2, 1)
    assert take_out(typed.replace("- [ ] c\n", "- [ ] c\nlazy\n"), put.at, put.added)[1:] == (2, 1)
    assert take_out(TEMPLATE, put.at, put.added) == (TEMPLATE, 0, 3)


PARTS = (
    ["- [ ] a", "- [x] b", "  - [ ] c", "* [ ] d", "1. [ ] f", "    - [ ] e", "\t- [ ] g"]
    + ["  more", "words", "", "", "## Plan", "## Log", "# T", "===", "---"]
    + ["```", "  ```", "> q", "<!--", "-->"]
)


def test_whatever_the_texts_hold_each_line_goes_in_once_and_out_again():
    rng, alone = random.Random(55), 0
    for _ in range(4000):
        eol = rng.choice(["\n", "\r\n"])
        old, into = (
            eol.join(rng.choices(PARTS, k=rng.randrange(12))) + rng.choice(["", eol]) for _ in "ab"
        )
        found = unticked(old, into)
        lines = {one.line for one in found if rng.random() < 0.7}
        chunks = picked(old, lines)
        assert all(c.startswith("- [ ] ") for c in chunks)
        put = put_in(into, chunks)
        assert into[: put.at] + into[put.at :] == into and put_in(put.text, chunks).added == ""
        left = {one.line for one in unticked(old, put.text)}
        assert not {one.line for one in found if one.line in lines and one.under is None} & left
        out, _, stay = take_out(put.text, put.at, put.added)
        assert out == into or stay
        alone += not stay
    assert alone > 3800  # but for texts that begin far in and end in code or a comment left open


@pytest.mark.parametrize(
    "text",
    [
        "- [ ] a\n" * 100_000,
        "".join(f"- [ ] {n}\n" for n in range(60_000)),
        "".join(f"{'  ' * n}- [ ] {n}\n" for n in range(900)) + "a\n" * 100_000,
        "- " * 400_000,
        "# " * 400_000 + "x",
        "-" * 800_000 + "x",
        "<!--\n" * 150_000,
        "`\n- [ ] a\n" * 75_000,
        "- [ ] a\n\n" * 75_000 + "## Plan\n" * 25_000,
    ],
    ids=["same", "many", "deep", "marks", "hashes", "dashes", "comments", "ticks", "plans"],
)
def test_a_long_text_takes_a_second_or_two(text):
    began = time.perf_counter()
    lines = [one.line for one in unticked(text)]
    put = put_in("", picked(text, lines))
    assert take_out(put.text + "\n", put.at, put.added)[2] == 0
    assert (
        time.perf_counter() - began < 30
    )  # where a line is read again for each other one: minutes
