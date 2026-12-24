"""The checklist lines of a text: which are not ticked, and how they go into another text and out
of it again."""

from __future__ import annotations

import random
import time
from collections import Counter

import pytest

from toft_docs.checklist import Put, Unticked, picked, put_in, put_missing, take_out, unticked
from toft_docs.kinds import KINDS

TEMPLATE = KINDS["daily log"].template


def said(text: str, but: str = "") -> list[str]:
    return [one.text for one in unticked(text, but)]


def carried(text: str, into: str = TEMPLATE, *, but: tuple[str, ...] = ()) -> str:
    """`into` with every line of `text` that is not ticked, but for those that say `but`."""
    lines = {one.line for one in unticked(text, into) if one.text not in but}
    return put_in(into, picked(text, lines)).text


def taken(put: Put, text: str | None = None) -> tuple[str, int, int]:
    """`text`, or the one they were put into, without the lines again."""
    out = take_out(put.text if text is None else text, put.text, put.at, len(put.added))
    return out.text, out.gone, out.stay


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
        ("- <!--\n  - [ ] hidden\n- [ ] a\n", ["a"]),
        ("- - [ ] a\n1. - x\n   - [ ] b\n", ["a", "b"]),
        ("<div>\n- [ ] html\n\n- [ ] a\n", ["a"]),
        ("words\n2. [ ] more words\n", []),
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


def test_a_line_is_the_same_only_when_all_below_it_is_and_all_it_stands_under():
    text = "- [ ] Follow up\n  - Ana\n- [ ] Follow up\n  - Bob\n- [ ] follow  up\n  - Ana\n"
    assert [(one.line, one.times) for one in unticked(text)] == [(1, 2), (3, 1)]
    assert carried(text, "") == "- [ ] Follow up\n  - Ana\n- [ ] Follow up\n  - Bob\n"
    for text in (
        "- [ ] a\n  - [ ] call\n- [ ] b\n  - [ ] call\n",
        "- [x] a\n  - [ ] call\n- [x] b\n  - [ ] call\n",
        "- a\n  - [ ] call\n- b\n  - [ ] call\n",
        "- a\n  - [ ] call\n  - with Ana\n- a\n  - [ ] call\n  - with Bob\n",
        "## a\n### c\n- [ ] call\n## b\n### c\n- [ ] call\n",
    ):
        calls = [one for one in unticked(text) if one.text == "call"]
        assert [one.times for one in calls] == [1, 1] and len({one.key for one in calls}) == 2, text
        assert said(text, carried(text, "")) == [], text
        assert "call" in said(text, carried(text, "").replace("- [ ] call", "", 1)), text


def test_the_key_of_a_line_stays_while_lines_come_and_go_before_it():
    text = "- [ ] a\n  - [ ] b\n- [ ] c\n"
    keys = {one.text: one.key for one in unticked(text)}
    assert len(set(keys.values())) == 3
    more = {one.text: one.key for one in unticked(f"words\n\n- [ ] new\n{text}")}
    assert {**more, **keys} == more
    ticked = {one.text: one.key for one in unticked(text.replace("[ ] b", "[x] b"))}
    assert ticked["c"] == keys["c"] and ticked["a"] != keys["a"]


@pytest.mark.parametrize(
    ("text", "has", "left"),
    [
        ("- [ ] a\n- [ ] A\n- [ ]  d   e\n", "- [x] D e\n1. [ ] a\n", []),
        (
            "- [ ] b\n  - [ ] test\n- [ ] c\n  - [ ] test\n",
            "- [ ] b\n  - [x] test\n",
            ["c", "test"],
        ),
        ("- [ ] a\n", "```\n- [ ] a\n```\n- a\n", ["a"]),
        ("- [ ] a\n  - Ana\n", "- [ ] a\n", ["a"]),
        ("- [ ] a\n  - Ana\n", "- [ ] a\n  - Bob\n", ["a"]),
        ("- [ ] a\n  - Ana\n", "- [x] a\n  - Ana\n  - called\n  - [ ] again\n", []),
        ("- [ ] a\n- [ ] a\n  - Ana\n", "- [ ] a\n  - Ana\n", ["a"]),
        ("- [ ] a\n  - [ ] b\n- [ ] a\n  - [ ] c\n", "- [ ] a\n  - [ ] c\n", ["a", "b"]),
        ("- [ ] a\n  - [ ] b\n", "- [ ] a\n", ["b"]),
        ("- [x] a\n  - [ ] b\n", "- [ ] b\n", []),
        ("- [ ] b\n", "- [ ] a\n  - [ ] b\n", ["b"]),
    ],
)
def test_a_line_is_not_given_when_the_other_text_has_it(text, has, left):
    """With all that belongs to it: more may have been written there under it since. Each line there
    stands for one."""
    assert said(text, has) == left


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
        ("- [x] A\n", "- [ ] a\n- [ ] b\n\n- [x] A\n"),
        ("    code\n\nWords\n", "    code\n\nWords\n\n- [ ] a\n- [ ] b\n"),
    ],
)
def test_the_lines_go_to_the_end_of_the_plan(into, after):
    put = put_in(into, ["- [ ] a", "- [ ] b"])
    assert put.text == after
    assert put.text == into[: put.at] + put.added + into[put.at :]
    assert taken(put) == (into, 2, 0)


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


def test_into_a_text_that_was_typed_meanwhile_go_the_lines_it_has_not():
    added = put_in(TEMPLATE, ["- [ ] a\n  - Ana", "- [ ] b\n  - [ ] c", "- [ ] b"]).added
    typed = "## Plan\n\n- [ ] a\n- [ ] b\n\n## Log\n\n09:00 typed\n"
    assert put_missing(typed, added) == typed.replace(
        "- [ ] b\n", "- [ ] b\n- [ ] a\n  - Ana\n- [ ] b\n  - [ ] c\n"
    )
    assert put_missing(TEMPLATE + added, added) == TEMPLATE + added


# -- out again -----------------------------------------------------------------------------------


def test_what_was_typed_since_stays():
    put = put_in(TEMPLATE, ["- [ ] a", "- [ ] b\n  more", "- [ ] c"])
    typed = put.text.replace("## Log\n", "## Log\n\n09:10 Typed\n").replace(
        "## Plan", "# Now\n\n## Plan"
    )
    assert taken(put, typed) == (
        "# Now\n\n## Plan\n\n## Log\n\n09:10 Typed\n\n## Open questions\n", 3, 0)  # fmt: skip
    ticked = typed.replace("- [ ] b", "- [x] b")
    out, gone, stay = taken(put, ticked)
    assert (gone, stay) == (2, 1) and "- [x] b\n  more\n" in out and "- [ ]" not in out
    under = typed.replace("- [ ] c\n", "- [ ] c\n  - [ ] mine\n")  # it is more now than it was
    assert taken(put, under)[1:] == (2, 1)
    assert taken(put, typed.replace("- [ ] c\n", "- [ ] c\nlazy\n"))[1:] == (2, 1)
    assert taken(put, TEMPLATE) == (TEMPLATE, 0, 3)


@pytest.mark.parametrize(
    "typed",
    [
        "## Plan\n\n- [x] a\n- [ ] b\n\n## Log\n\n- [ ] a\n",  # ticked, and typed again below
        "## Plan\n\n- [x] a\n- [ ] a\n- [ ] b\n\n## Log\n",  # or beside it
        "## Plan\n\n- [ ] a\n- [x] a\n- [ ] b\n\n## Log\n",
        "## Plan\n\n- [ ] a\n\n## Log\n\n- [ ] a\n- [ ] b\n",  # of two one is the owner's
        "- [ ] a\n\n## Plan\n\n- [ ] b\n\n## Log\n",  # moved: it is where they want it
    ],
)
def test_a_line_that_was_typed_or_ticked_by_hand_is_never_taken_out(typed):
    put = put_in("## Plan\n\n## Log\n", ["- [ ] a", "- [ ] b"])
    out, gone, stay = taken(put, typed)
    lines = [line for line in typed.splitlines() if "] a" in line]
    if typed.count("- [ ] a") == 2:  # the one in the plan is where it was put
        assert (gone, stay) == (1, 1) and out == "## Plan\n\n## Log\n\n- [ ] a\n- [ ] b\n"
    else:
        assert (gone, stay) == (1, 1)
        assert [line for line in out.splitlines() if "] a" in line] == lines


def test_of_two_that_say_the_same_the_one_that_was_put_there_goes():
    put = put_in("## Plan\n\n- [ ] a\n- [x] b\n\n## Log\n", ["- [ ] a\n  - Ana", "- [ ] b"])
    typed = put.text.replace("## Log\n", "## Log\n\n- [ ] b\n- [ ] a\n  - Ana\n")
    assert taken(put, typed)[0] == (
        "## Plan\n\n- [ ] a\n- [x] b\n\n## Log\n\n- [ ] b\n- [ ] a\n  - Ana\n"
    )


def test_what_toft_changed_in_a_line_since_is_no_change():
    put = put_in("See Old\n\n## Plan\n", ["- [ ] Load Old", "- [ ] b"])
    renamed = put.text.replace("Old", "Another title")
    assert take_out(renamed, put.text, put.at, len(put.added)).stay == 1
    out = take_out(
        renamed, put.text, put.at, len(put.added), lambda text: text.replace("Old", "Another title")
    )
    assert (out.text, out.gone, out.stay) == ("See Another title\n\n## Plan\n", 2, 0)


PARTS = (
    ["- [ ] a", "- [x] b", "  - [ ] c", "* [ ] d", "1. [ ] f", "    - [ ] e", "\t- [ ] g"]
    + ["  more", "words", "", "", "## Plan", "## Log", "# T", "===", "---"]
    + ["```", "  ```", "> q", "<!--", "-->"]
)


def test_whatever_the_texts_hold_each_line_goes_in_once_and_out_again():
    rng, alone, twice = random.Random(55), 0, 0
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
        assert into[: put.at] + into[put.at :] == into
        assert into[: put.at] + put.added + into[put.at :] == put.text
        assert len(chunks) == sum(one.line in lines and one.under not in lines for one in found)
        out, gone, stay = taken(put)
        if stay or not gone:  # it begins far in, and ends in code or a comment left open
            assert not Counter(into.splitlines()) - Counter([*out.splitlines(), "", ""])
            continue
        assert (out, gone) == (into, len(chunks))
        assert put_missing(put.text, put.added) == put.text
        left = Counter(one.text for one in found if one.line not in lines)
        again = Counter(said(old, put.text))
        assert not left - again  # what was left is offered still
        twice += (again - left).total()  # one of two that say the same, for the other one
        alone += 1
    assert alone > 1000 and twice < 8


def test_whatever_is_typed_since_only_the_lines_that_were_put_there_go():
    """Each line of the other text and each that was typed is marked: none of them goes."""
    rng, gone = random.Random(56), 0
    for _ in range(3000):
        own = [f"{rng.choice(PARTS)}" for _ in range(rng.randrange(8))]
        put = put_in("\n".join(["## Plan", *own, ""]), ["- [ ] a", "- [ ] c\n  more", "- [ ] z"])
        lines = put.text.split("\n")
        mine = Counter(own)
        for _ in range(rng.randrange(4)):
            at, what = (
                rng.randrange(len(lines)),
                rng.choice(["typed", "- [ ] a", "- [ ] z", "tick"]),
            )
            if what == "tick":
                lines[at] = lines[at].replace("[ ]", "[x]")
            else:
                lines.insert(at, what)
                mine[what] += 1
        out = taken(put, "\n".join(lines))
        left = Counter(out[0].split("\n"))
        for line, many in mine.items():
            if line and "[ ]" not in line:
                assert left[line] >= many, (put.text, lines, out)
        for line in ("- [ ] a", "- [ ] z"):
            ticked = lines.count(line.replace("[ ]", "[x]")) - mine[line.replace("[ ]", "[x]")]
            assert left[line] >= mine[line] - max(ticked, 0), (put.text, lines, out)
        gone += out[1]
    assert gone > 3000


@pytest.mark.parametrize(
    "text",
    [
        "- [ ] a\n" * 50_000,
        "".join(f"- [ ] {n}\n" for n in range(30_000)),
        "".join(f"{'  ' * n}- [ ] {n}\n" for n in range(500)) + "a\n" * 50_000,
        "".join(f"- [ ] a\n  - {n}\n" for n in range(20_000)),
        "- " * 200_000 + "x",
        "# " * 200_000 + "x",
        "-" * 400_000 + "x",
        "<!--\n" * 75_000,
        "`\n- [ ] a\n" * 40_000,
        "- [ ] a\n\n" * 40_000 + "## Plan\n" * 12_000,
    ],
    ids=[
        "same",
        "many",
        "deep",
        "same words",
        "marks",
        "hashes",
        "dashes",
        "comments",
        "ticks",
        "plans",
    ],
)
def test_a_long_text_takes_a_second_or_two(text):
    began = time.perf_counter()
    lines = [one.line for one in unticked(text)]
    put = put_in("", picked(text, lines))
    assert taken(put, put.text + "\n")[2] == 0
    assert (
        time.perf_counter() - began < 30
    )  # where a line is read again for each other one: minutes
