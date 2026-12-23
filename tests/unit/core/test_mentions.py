"""`[[name]]` in a Markdown text: which are links and which are not, what each can mean, and the
same text with other names in them."""

from __future__ import annotations

import time

import pytest

from toft.core.mentions import LONGEST, escaped, mentions_in, readings, reworded


def targets(text: str) -> list[str]:
    return [one.target for one in mentions_in(text)]


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("see [[Orders]] and [[Daily reload#Setup|how]]", ["Orders", "Daily reload#Setup|how"]),
        ("the plan ![[plan.png]]", ["plan.png"]),  # what is shown inside it is mentioned too
        ("[see [[Orders]]] [[[Orders]]]", ["Orders", "Orders"]),
        ("[[a\r\nb]] [[c\nd]] [[e", []),  # one that goes over a line's end is no link
        ("[[]] [[ ]] [[[]]]", [" "]),  # it has no name: `readings`
        ("[[a [b] c]] [[a]b]]", ["a [b] c", "a]b"]),
        ("[[one [[two]]", ["two"]),
        ("[[Orders]] [[Orders]]", ["Orders", "Orders"]),
        # escaped: what the reader sees is brackets
        (r"\[[Orders]] \[\[Orders\]\] [\[Orders]]", []),
        (r"\\[[Orders]]", ["Orders"]),
        (r"[[list [x\]]] [[a\]]", [r"list [x\]"]),
        ("| a | b |\n|---|---|\n| [[Orders\\|them]] | [[Stock]] |", ["Orders\\|them", "Stock"]),
        ("> quoted [[Orders]]\n>\n> > [[Stock]]", ["Orders", "Stock"]),
        ("# About [[Orders]]\n- [ ] ask [[Stock]]\n1. [[Third]]", ["Orders", "Stock", "Third"]),
        ("[[" + "x" * (LONGEST + 1) + "]] [[Orders]]", ["Orders"]),
        ("", []),
    ],
)
def test_what_is_between_two_brackets_on_one_line_is_a_mention(text, found):
    assert targets(text) == found


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("`[[Orders]]` [[Stock]]", ["Stock"]),
        ("``a ` [[Orders]] `` [[Stock]]", ["Stock"]),
        ("a ` [[Orders]]", ["Orders"]),  # a lone backtick opens nothing
        ("a ` [[Orders]]\n\nb ` [[Stock]]", ["Orders", "Stock"]),  # nor one in another paragraph
        ("a `code\nover [[Orders]] lines` [[Stock]]", ["Stock"]),
        (r"\`[[Orders]]`", ["Orders"]),
        ("- a ` b\n- [[Orders]] ` c", ["Orders"]),  # nor one of another point
        ("```sql\nselect 1 -- [[Orders]]\n```\n[[Stock]]", ["Stock"]),
        ("~~~\n[[Orders]]\n```\n[[Orders]]\n~~~~\n[[Stock]]", ["Stock"]),
        ("```\n[[Orders]]", []),  # one that is never closed goes to the end
        ("``` a ` b\n[[Orders]]", ["Orders"]),  # no fence: its line holds a backtick
        ("- how\n  ```\n  [[Orders]]\n  ```\n  [[Stock]]", ["Stock"]),
        ("- a\n  - b\n\n    ```\n    [[Orders]]\n    ```\n    [[Stock]]", ["Stock"]),
        ("> ```\n> [[Orders]]\n\n[[Stock]]", ["Stock"]),  # it ends with its quote
        ("text\n\n    [[Orders]]\n\n    [[Orders]]\n\n[[Stock]]", ["Stock"]),
        ("text\n\n\t[[Orders]]\n[[Stock]]", ["Stock"]),
        ("text\n    [[Orders]]", ["Orders"]),  # it goes on with the paragraph
        ("- a\n\n    [[Orders]]\n\ntext\n\n    [[Stock]]", ["Orders"]),  # of the point, no code
        ("```\r\n[[Orders]]\r\n```\r\n[[Stock]]\r\n", ["Stock"]),
    ],
)
def test_what_is_in_code_is_no_mention(text, found):
    assert targets(text) == found


def test_a_mention_says_where_its_target_is():
    text = "é [[Orders|x]]."
    (one,) = mentions_in(text)
    assert text[one.start : one.end] == one.target == "Orders|x"


def read(target: str) -> list[tuple[str | None, str, str | None]]:
    return [(one.type, one.name, one.heading) for one in readings(target)]


def test_a_target_means_the_longest_start_of_it_that_is_a_name():
    assert read("Orders") == [(None, "Orders", None)]
    assert read(" Orders ") == [(None, "Orders", None)]
    assert read("Orders#Set up|how") == [
        (None, "Orders#Set up|how", None),
        (None, "Orders#Set up", None),
        (None, "Orders", "Set up"),
    ]
    assert read("C# notes") == [(None, "C# notes", None), (None, "C", "notes")]
    assert read("query:orders#top") == [
        (None, "query:orders#top", None),
        ("query", "orders#top", None),
        (None, "query:orders", "top"),
        ("query", "orders", "top"),
    ]
    assert read(r"list [x\]") == [(None, "list [x]", None)]
    assert read(r"Orders\|them") == [(None, "Orders|them", None), (None, "Orders", None)]
    assert read(r"C:\notes") == [(None, r"C:\notes", None)]  # which hides no `n`
    assert read("query:") == [(None, "query:", None)]
    assert read("  ") == [] and read(":a") == [(None, ":a", None)]
    assert read("a#") == [(None, "a#", None), (None, "a", None)]
    assert read("#top") == [(None, "#top", None)]  # a name may start so; before it there is none


def test_the_names_of_personals_say_so():
    (one,) = readings("personal:Orders")
    assert (one.personal, one.type, one.name) == (True, None, "Orders")
    both = list(readings("personal: query:orders"))
    assert [(r.personal, r.type, r.name) for r in both] == [
        (True, None, "query:orders"),
        (True, "query", "orders"),
    ]
    assert list(readings("personal:")) == []


def test_a_name_no_artifact_can_have_is_not_looked_for():
    assert read("x" * 201) == []
    assert read("x" * 200 + "#top") == [(None, "x" * 200, "top")]


def test_a_reading_says_where_the_name_is():
    target = " query: orders #top"
    one = list(readings(target))[-1]
    assert (one.name, target[one.start : one.end]) == ("orders", "orders")


def test_another_target_takes_the_place_of_each_mention_and_of_nothing_else():
    text = "[[a]] `[[a]]` [[a|x]] a\n```\n[[a]]\n```\n![[a]]"
    assert reworded(text, {"a": "b c"}) == "[[b c]] `[[a]]` [[a|x]] a\n```\n[[a]]\n```\n![[b c]]"
    assert reworded(text, {}) == text
    assert reworded(text, {"zz": "y"}) == text


@pytest.mark.parametrize("name", ["Orders", "list [x]", "a]]b", "[[a", r"a\b", r"a\]", "C#", "a|b"])
def test_an_escaped_name_reads_as_itself(name):
    (one,) = mentions_in(f"[[{escaped(name)}]]")
    assert next(iter(readings(one.target))).name == name


@pytest.mark.parametrize(
    "part",
    [
        "[[a",
        "[[",
        "`" * 3 + "a",
        "[[a#b#c|d]] ",
        "` [[x]] ``",
        "    [[a]]\n\n",
        "> - [[a\\",
        "[[a]b]",
    ],
)
def test_a_text_of_any_shape_takes_a_time_that_grows_with_its_length(part):
    text = part * (500_000 // len(part))
    began = time.perf_counter()
    for one in mentions_in(text):
        assert one.end > one.start
    assert time.perf_counter() - began < 5  # 0.3 s; one that grew with its square: minutes
