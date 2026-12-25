"""`[[name]]` in a Markdown text: which are links and which are not, what each can mean, and the
same text with other names in them."""

from __future__ import annotations

import json
import os
import random
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from toft.core.mentions import (
    LONGEST,
    MOST_CUTS,
    escaped,
    mentions_in,
    readings,
    renames,
    reworded,
)


def targets(text: str) -> list[str]:
    return [one.target for one in mentions_in(text)]


def as_long_as(work: Callable[[str], object], one: str, others: list[str]) -> bool:
    """Whether `work` takes about as long for `one` text as for all the `others`, which are as
    much text. By what this thread itself works: a computer that others keep busy, or a slow one,
    makes both take longer. The clock of that moves in steps, 16 ms on Windows."""

    def works_s(texts: list[str]) -> float:
        began = time.thread_time()
        for text in texts:
            work(text)
        return time.thread_time() - began

    return works_s([one]) < 3 * works_s(others) + 0.05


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
        # a block that starts on the line of a list's point, or of a quote in one
        ("1. a\n2. ```sh\n   [[Orders]]\n   ```\n3. [[Stock]]\n\n[[Third]]", ["Stock", "Third"]),
        ("- ```sql\n  [[Orders]]\n  ```\n\n[[Stock]]", ["Stock"]),
        ("- ```\n  [[Orders]]\n[[Stock]]", ["Stock"]),  # it ends with its point
        ("- ```\n\n\n  [[Orders]]\n- [[Stock]]", ["Stock"]),
        ("- a\n  ~~~\n  [[Orders]]\n - [[Stock]]", ["Stock"]),
        ("> - ```\n>   [[Orders]]\n>   ```\n\n[[Stock]]", ["Stock"]),
        ("- > ```\n  > [[Orders]]\n  [[Stock]]", ["Stock"]),
        ("- 1. ```\n     [[Orders]]\n     ```\n     [[Stock]]", ["Stock"]),
        ("- ```\n  [[Orders]]\n  ``` x\n  [[Orders]]\n  ````\n  [[Stock]]", ["Stock"]),
        ("```\n- ```\n[[Orders]]\n```\n[[Stock]]", ["Stock"]),  # one mark in it, no end of it
        ("-     [[Orders]]\n\n  [[Stock]]", ["Stock"]),  # far in on the point's own line
        ("- a\n\n      [[Orders]]\n\n    [[Stock]]", ["Stock"]),
        ("# a\n    [[Orders]]\n[[Stock]]", ["Stock"]),  # no paragraph is there to go on with
        ("a\n===\n    [[Orders]]\n---\n    [[Orders]]\n[[Stock]]", ["Stock"]),
        ("<div>\n`[[Orders]]`\n</div>\n\n    [[Third]]", ["Orders"]),  # HTML: shown as it is
        ("| a ` | [[Orders]] ` |\n|---|---|\n| [[Stock]] | ` |", ["Orders", "Stock"]),
        ("[a]: /u\n    [[Orders]]\n[[Stock]]", ["Stock"]),  # after a reference, no paragraph
    ],
)
def test_what_is_in_code_is_no_mention(text, found):
    assert targets(text) == found


@pytest.mark.parametrize(
    ("text", "sure"),
    [
        ("[a](u) `x` [[Orders]] <b>`y`</b> www.a.b `z`", True),
        ("[[Orders]] ` [[The `x` table]]", True),  # a code span of its own
        ("[[Orders]] \\g<0> if 1 <2 or 3> 2 `x`", True),  # no tag, or none with a backtick in it
        ("[[k`l]] `", False),  # it ends in code that starts in it
        ("<a href='`'>[[Orders]]` `", False),  # the tag may hold the first backtick, or not
        ("<`a@b.c> ` [[Orders]] `x`", False),
        ("https://x.y/` [[Orders]] ` `", False),
        ("[a](<`>) ` [[Orders]] `x`", False),
        ("[a][`] ` [[Orders]] `x`", False),
        ("<a href='`'> ` `x\n\n[[Orders]] `x`", True),  # another paragraph's
    ],
)
def test_a_link_that_may_be_code_for_another_reader_is_never_changed(text, sure):
    links = {text[one.start : one.end]: one.sure for one in mentions_in(text)}
    assert set(links.values()) <= {sure}  # it is a link, or none at all
    assert (reworded(text, dict.fromkeys(links, "other")) != text) == (sure and bool(links))


# What a text of the comparison is made of: marks that mean something together, in lines that start
# in every way a block does. The odd ones hold what may take a backtick itself.
INLINE = ["[[a]]", "[[b#c]]", "[[d|e]]", "[[f", "]]", "[[", "[", "]", "\\", "`", "``", "```"]
INLINE += ["x", "é", "![[g]]", "\\[", "[[h\\]i]]", "*", "(u)", "[[k`l]]", "`[[m]]`", "|", "\\`"]
INLINE += ["-", "1", " ", "  ", "word "]
STARTS = ["", "", "", "- ", "  - ", "1. ", "> ", "> > ", "# ", "    ", "\t", "  ", "```", "~~~"]
STARTS += ["```sql", "> ```", "  ```", "    ```", "- ```", "| ", "* ", "2. ```sh", "> - ~~~"]
STARTS += ["- > ```", "-\t", "-   ", "      ", "-", "2)", "10. ", ">", "- - ", "* * *", "---"]
STARTS += ["===", "````", "- \t", "-     ", "> \t", ">\t", "+ 1. ", "- # "]
ODD = ["<b>", "<a href='`'>", "<!--", "-->", "<?", "?>", "<!X", "<div>", "<pre>", "</pre>"]
ODD += ["<x y=`", "<a@b.c>", "<http://`>", "<`a@b.c>", "www.a.b`c ", "https://x.y/`) ", "[a]: /u"]
ODD += ["(x `y)", "](", "][", '"', "'t'", "&amp;", "|---|", "---|---", ":-:|", "<![CDATA[", "]]>"]
ODD += ["[`]", "[x](/u '`')", "<0>", " <2 ", "<é", ">"]
ODD_STARTS = ["<div>", "<!-- ", "|a|b|", "|-|-|", "[a]: /u", "[a]:", '  "t"', "'t`' ", "<pre>"]
ODD_STARTS += ["- [ ] "]
TEXTS = Path(__file__).parents[3] / "console" / "tests" / "mentions.json"


def random_text(chance: random.Random, inline: list[str], starts: list[str]) -> str:
    lines = []
    for _ in range(chance.randint(2, 8)):
        if chance.random() < 0.2:
            lines.append(chance.choice(["", "", "  ", ">", "      "]))
            continue
        within = chance.choice(starts) if chance.random() < 0.25 else ""
        words = (chance.choice(inline) for _ in range(chance.randint(1, 5)))
        lines.append(chance.choice(starts) + within + "".join(words))
    return "\n".join(lines)


def test_the_console_reads_the_same_texts():
    """`console/tests/mentions.test.ts` reads these with the page's own reader. Each has where its
    links start: the ones a rename may change, then the others. Write them again, once a link is
    another, with TOFT_WRITE_ANSWERS=1."""
    chance = random.Random(52)
    kinds = {
        "ordinary": (900, INLINE, STARTS),
        "odd": (600, INLINE + ODD, STARTS + ODD_STARTS),
    }
    said = {}
    for kind, (many, inline, starts) in kinds.items():
        said[kind] = rows = []
        while len(rows) < many:
            text = random_text(chance, inline, starts)
            if "[[" in text:
                links = [(one.start - 2, one.sure) for one in mentions_in(text)]
                rows.append(
                    [text, *([at for at, sure in links if sure is s] for s in (True, False))]
                )
    lines = {kind: ",\n".join(json.dumps(row) for row in rows) for kind, rows in said.items()}
    whole = "{" + ",\n".join(f'"{kind}": [\n{one}\n]' for kind, one in lines.items()) + "}\n"
    if os.environ.get("TOFT_WRITE_ANSWERS"):
        TEXTS.write_text(whole, encoding="utf-8", newline="\n")
    assert json.loads(TEXTS.read_text(encoding="utf-8")) == said


def test_a_mention_says_where_its_target_is():
    text = "é [[Orders|x]]."
    (one,) = mentions_in(text)
    assert text[one.start : one.end] == one.target == "Orders|x"


@pytest.mark.parametrize(
    ("text", "links"),
    [
        ("![[a.png]] and [[a.png]]", ["![[a.png]]", "a.png"]),
        ("!![[a]] ! [[b]] [[!c]]", ["![[a]]", "b", "!c"]),
        (r"\![[a]] \\![[b]]", ["a", "![[b]]"]),  # an escaped `!` is a mark of the text
        ("![[[a]]", ["a"]),  # its `!` is before a bracket of the text
        (r"![[a \[draft\].pdf#page=2|the plan]]", [r"![[a \[draft\].pdf#page=2|the plan]]"]),
        ("`!`[[a]] `![[b]]`", ["a"]),
    ],
)
def test_what_a_text_shows_is_told_apart_from_what_it_names(text, links):
    assert [one.link for one in mentions_in(text)] == links
    assert [one.shows for one in mentions_in(text)] == [one[:3] == "![[" for one in links]


def test_what_is_shown_means_what_its_target_does():
    for target in ("Orders", " query: orders #top|x", r"a \[b\].pdf", "personal:C#", "#", "  "):
        named, shown = list(readings(target)), list(readings(f"![[{target}]]"))
        assert [replace(one, start=one.start - 3, end=one.end - 3) for one in shown] == named


def test_a_link_and_what_is_shown_are_changed_each_for_itself():
    text = "[[a]] ![[a]] ![[b]]"
    assert reworded(text, {"a": "x"}) == "[[x]] ![[a]] ![[b]]"
    assert reworded(text, {"![[a]]": "![[x]]"}) == "[[a]] ![[x]] ![[b]]"
    assert [renames(text, {one: one}) for one in ("a", "![[a]]", "b", "![[b]]")] == [1, 1, 0, 1]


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
    assert read("a#b|c#d") == [
        (None, "a#b|c#d", None),
        (None, "a#b|c", "d"),
        (None, "a#b", None),
        (None, "a", "b"),
    ]
    # a backslash that hides another is of the name: it hides no `#` after it
    assert read(r"a\\#b") == [(None, r"a\#b", None), (None, "a\\", "b")]
    assert read(r"a\#b") == [(None, "a#b", None), (None, "a", "b")]


def test_of_a_target_full_of_cuts_the_first_ones_are_tried():
    many = "#".join("abcdefghijklmnopqrstuvwxyz")
    assert len(read(many)) == MOST_CUTS + 1
    assert read(many)[0] == (None, many, None)  # the whole of it may still be a name
    assert read(many)[-1][1] == "a"

    def none_is_a_name(text: str) -> None:
        assert all(list(readings(one.target)) == [] for one in mentions_in(text))

    full = "[[" + "x" * 800 + "#" * 199 + "]] "
    few = "[[" + "x" * (999 - MOST_CUTS) + "#" * MOST_CUTS + "]] "
    assert as_long_as(none_is_a_name, full * 1000, [few * 1000])  # 40 times when each was tried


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
    text = "[[a]] `[[a]]` [[a|x]] a\n```\n[[a]]\n```\n[[a]]"
    assert reworded(text, {"a": "b c"}) == "[[b c]] `[[a]]` [[a|x]] a\n```\n[[a]]\n```\n[[b c]]"
    assert reworded(text, {}) == text
    assert reworded(text, {"zz": "y"}) == text
    # what comes after a name that ends in a backslash is no part of it
    (one,) = mentions_in(f"[[{escaped('a' + chr(92))}#top]]")
    last = list(readings(one.target))[-1]
    assert one.target[last.end :] == "#top"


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
        "- ",
        "-\t",
        "1. ",
        "- `a\n",
        "> ```\n",
        "| a | b |\n|---|---|\n",
        "`a` www.",
        "`a` <",
        "`a` ](",
        "<a b ",
        "[a]: ",
        "\n",
    ],
)
def test_a_text_of_any_shape_takes_a_time_that_grows_with_its_length(part):
    def text(length: int) -> str:
        return part * (length // len(part)) + "\n`x` [[y]]"

    def found(text: str) -> None:
        assert all(one.end > one.start for one in mentions_in(text))

    # eight times as long as them when it grows with the square of its length
    assert as_long_as(found, text(400_000), [text(50_000)] * 8)


def test_points_and_quotes_a_thousand_deep_take_no_longer():
    def text(deep: int) -> str:
        quotes = ">" * 25 * deep + " a\n" + "+\n" * 125 * deep + "\t" * deep + "a\n"
        return quotes + "-\t" * deep + "a\n" + ("\t" * deep + "b\n") * 300 + "`x` [[y]]"

    def found(text: str) -> None:
        assert targets(text) == ["y"]

    assert as_long_as(found, text(800), [text(100)] * 8)
