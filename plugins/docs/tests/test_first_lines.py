"""What a document begins with, or a section of it, for the preview of a link to it
(`docs.first_lines`)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from toft.core.markdown import outline_of
from toft_docs.first_lines import LETTERS, LINES, first_lines, section_at

from .conftest import new, ok, refused


def read(s, doc: str, **more) -> tuple[str, bool, bool | None]:
    said = ok(s.dispatch("docs.first_lines", doc=doc, **more))
    return said["text"], said["more"], said["found"]


@pytest.mark.parametrize(
    ("text", "first", "more"),
    [
        ("One.\n\nTwo.\n", "One.\n\nTwo.", False),
        ("\n\n# Plan\n\nOne.\n", "One.", False),
        ("---\nowner: x\n---\n\n#  PLAN \nOne.\n", "One.", False),
        ("Plan\n====\nOne.", "One.", False),
        ("# Why\nOne.", "# Why\nOne.", False),
        ("", "", False),
        ("# Plan\n", "", False),
        ("a\r\nb\rc", "a\nb\nc", False),
        ("x\n" * (LINES + 1), "x\n" * (LINES - 1) + "x", True),
        ("word " * LETTERS, ("word " * (LETTERS // 5)).rstrip() + "\u2026", True),
        ("w" * 2 * LETTERS, "w" * LETTERS + "\u2026", True),
    ],
)
def test_it_is_the_first_lines_without_the_title_that_the_page_says_too(text, first, more):
    assert first_lines(text, "Plan") == (first, more, None)


SECTIONS = "Before.\n\n## Set up\n\nOne.\n\n### More\n\nTwo.\n\n## Then\n\nThree.\n"


def test_of_a_section_it_is_what_the_section_says():
    assert first_lines(SECTIONS, "Plan", "set  up") == ("One.\n\n### More\n\nTwo.", False, True)
    assert first_lines(SECTIONS, "Plan", "Then") == ("Three.", False, True)
    assert first_lines(SECTIONS, "Plan", "Gone")[::2] == (first_lines(SECTIONS, "Plan")[0], False)


HEADINGS = Path(__file__).parents[3] / "console" / "tests" / "headings.json"


@pytest.mark.parametrize(
    "case", json.loads(HEADINGS.read_text("utf-8")), ids=lambda one: one["heading"]
)
def test_a_section_is_found_where_the_page_finds_it(case):
    headings = outline_of(case["text"]).headings
    at = section_at(headings, case["heading"])
    assert (None if at is None else headings[at].line) == case["line"]


def test_the_text_is_as_it_is_now_and_personals_is_read_from_a_tenant(s, personal):
    plan = new(s, "Plan", "Old.")
    ok(s.dispatch("docs.draft", id=plan, text="New.", base=1))
    assert read(s, plan) == ("New.", False, None)
    mine = new(personal, "Mine", SECTIONS)
    assert read(s, f"personal:{mine}", heading="Then") == ("Three.", False, True)
    refused(s.dispatch("docs.first_lines", doc="Nobody"), "DOCUMENT_NOT_FOUND")
