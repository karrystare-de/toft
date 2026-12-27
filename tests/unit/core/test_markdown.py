"""What a Markdown text is made of: its list points and its headings (`toft.core.markdown`). Its
code is tested by what the links in it are (`test_mentions.py`)."""

from __future__ import annotations

import json
import os
import random
import time
from pathlib import Path

import pytest

from toft.core.markdown import code_in, outline_of, section_in

from .test_mentions import INLINE, ODD, ODD_STARTS, STARTS, random_text

OUTLINES = Path(__file__).parents[3] / "console" / "tests" / "outline.json"


def points(text: str) -> list[tuple[int, int, str, int | None]]:
    """Of each point its lines, what it says up to the line's end, and the one it is under."""
    found = outline_of(text).points
    return [
        (p.line, p.end, text[p.text :].split("\n", 1)[0], None if p.under is None else p.under)
        for p in found
    ]


def headings(text: str) -> list[tuple[int, int, int, str]]:
    return [(h.line, h.end, h.level, h.title) for h in outline_of(text).headings]


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("- a\n  - b\n\n    more\n- c\n", [(0, 4, "a", None), (1, 4, "b", 0), (4, 5, "c", None)]),
        ("- - a\n  - b\n", [(0, 2, "- a", None), (0, 1, "a", 0), (1, 2, "b", 0)]),
        ("1. a\nlazy\n\n2) b\n", [(0, 2, "a", None), (3, 4, "b", None)]),
        ("words\n2. no list\n1. a\n", [(2, 3, "a", None)]),
        ("- a\n2. of a\n", [(0, 2, "a", None)]),
        ("-\n  a\n-\n\n  b\n", [(0, 2, "", None), (2, 3, "", None)]),
        ("-     code\n-\tb\n", [(0, 1, "code", None), (1, 2, "b", None)]),
        ("    - code\n\n```\n- code\n```\n", []),
        ("<!--\n- hidden\n-->\n<div>\n- html\n\n- a\n", [(6, 7, "a", None)]),
        ("- a\n  <!--\n  - hidden\n- b\n", [(0, 3, "a", None), (3, 4, "b", None)]),
        ("> - quoted\nlazy\n\n- a\n  > - too\n", [(3, 5, "a", None)]),
        ("- a\n***\n- - -\n- b", [(0, 1, "a", None), (3, 4, "b", None)]),
        ("- a\r\n  b\r- c\n", [(0, 2, "a\r", None), (2, 3, "c", None)]),
        ("", []),
    ],
)
def test_the_points_of_a_text(text, found):
    if "\r" in text:
        both = zip(found, outline_of(text).points, strict=True)
        found = [
            (line, end, text[p.text :].split("\n", 1)[0], under)
            for (line, end, _, under), p in both
        ]
    assert points(text) == found


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("a\n\n<details>\nb\n</details>\n\nc", ["<details>\nb\n</details>\n"]),
        ("<!--\n\nb\n-->\nc", ["<!--\n\nb\n-->\n"]),
        ("- a\n\n  <div>\n  b\n- c", ["<div>\n  b\n"]),
        ("<!-- never closed\nb", ["<!-- never closed\nb"]),
        ("a <b>c</b> d\n```\n<div>\n```\n", []),
    ],
)
def test_the_blocks_of_html_of_a_text(text, found):
    assert [text[start:end] for start, end in outline_of(text).html] == found


def test_a_point_says_where_its_text_starts_and_in_which_column():
    text = "  10.  a\n\t\t- b\n-     code\n-\n"
    assert [(text[p.text : p.text + 1], p.inside) for p in outline_of(text).points] == [
        ("a", 7),
        ("b", 10),
        ("c", 2),
        ("\n", 2),
    ]


@pytest.mark.parametrize(
    ("text", "found"),
    [
        (
            "# A\n\n##\tB b ##\n### C#\n####no\n",
            [(0, 1, 1, "A"), (2, 3, 2, "B b"), (3, 4, 3, "C#")],
        ),
        ("A\nb\n===\n\nC\n---\n---\n", [(0, 3, 1, "A\nb"), (4, 6, 2, "C")]),
        ("- # in a list\n- B\n  ---\n> # in a quote\n\n    # code\n#", [(6, 7, 1, "")]),
        ("```\n# code\n```\n<!--\n# hidden\n-->\n# A", [(6, 7, 1, "A")]),
        ("## Plan ## \n", [(0, 1, 2, "Plan")]),
    ],
)
def test_the_headings_of_a_text(text, found):
    assert headings(text) == found


def test_the_code_of_a_text_is_said_with_it():
    text = "- a `b`\n\n```\nc\n```\n"
    assert outline_of(text).code == code_in(text) and outline_of(text).code.has(5)


def test_the_console_reads_the_same_points_and_headings():
    """`console/tests/outline.test.ts` reads these texts with the page's own reader. Each has its
    points, `[line, end, text, under]`, and its headings, `[line, end, level]`. Write them again,
    once one is another, with TOFT_WRITE_ANSWERS=1."""
    chance, said = random.Random(55), []
    for _ in range(1500):
        text = random_text(chance, INLINE + ODD, STARTS + ODD_STARTS)
        found = outline_of(text)
        said.append(
            [
                text,
                [[p.line, p.end, p.text, p.under] for p in found.points],
                [[h.line, h.end, h.level] for h in found.headings],
            ]
        )
    if os.environ.get("TOFT_WRITE_ANSWERS"):
        whole = "[\n" + ",\n".join(json.dumps(row) for row in said) + "\n]\n"
        OUTLINES.write_text(whole, encoding="utf-8", newline="\n")
    assert json.loads(OUTLINES.read_text(encoding="utf-8")) == said


@pytest.mark.parametrize(
    "text",
    [
        "- [ ] a\n" * 100_000,
        "".join(f"{'  ' * n}- {n}\n" for n in range(500)) * 8 + "a\n" * 100_000,
        "- " * 200_000 + "a",
        "# a\n\nb\n===\n" * 50_000,
    ],
    ids=["many", "deep", "on one line", "headings"],
)
def test_the_time_grows_with_the_text_alone(text):
    began = time.perf_counter()
    assert outline_of(text).points or outline_of(text).headings
    assert time.perf_counter() - began < 30  # where a line is read again for each other: minutes


@pytest.mark.parametrize("line", ["## Done", "# DONE:", "###  done ", "Done\n----"])
def test_a_section_is_found_by_its_name_however_that_is_typed(line):
    text = f"a\n\n```\n## Done\n```\n\n{line}\n\n## Done\n"
    found = section_in(text, "Done")
    assert found is not None and found.line == 6
    assert section_in(text, "Don") is None
