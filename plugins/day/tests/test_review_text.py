"""The text that a week's review is kept as: what things are called does nothing there but be read,
and the notes are found again whatever they hold."""

from __future__ import annotations

import random
from datetime import date

import pytest

from toft.core.markdown import outline_of
from toft.core.mentions import mentions_in, plain
from toft_day.review_text import MOST, Held, as_text, notes_of, text_of
from toft_day.weeks import week_of

DAY = date(2026, 12, 21)
NAMES = (
    "# Load it", "- [ ] a box", "[[Orders]]", "![[plan.png]]", "```", "1. first", "2) second",
    "---", "===", "> said", "<!-- gone", "<b>bold</b>", "`code`", "    far in", "C:\\temp\\", "~~~",
    "a_b_c", "| a | b |", "&amp;", "[x]: /url", "+ more", "* star", "## Done", "## Notes",
    "\\", "[",
)  # fmt: skip


def held(**given) -> Held:
    none = {
        "done": {"tasks": [], "total": 0}, "dropped": [], "planned": [], "later": 0,
        "written": {"documents": [], "total": 0, "logs": []}, "failed": {"runs": [], "total": 0},
    }  # fmt: skip
    return Held(**none | given)


def with_names(names) -> Held:
    return held(
        done={"tasks": [{"title": n, "part_of": n} for n in names], "total": len(names)},
        dropped=[{"title": n, "part_of": None} for n in names],
        planned=[{"title": n, "due": "2026-12-24"} for n in names],
        written={
            "documents": [{"title": n, "kind": "note", "new": False} for n in names],
            "total": len(names), "logs": [],
        },
        failed={
            "runs": [{"operation": "docs.new", "about": n, "ran_well": None} for n in names],
            "total": len(names),
        },
    )  # fmt: skip


def text(notes: str = "", of: Held | None = None) -> str:
    return text_of(week_of(DAY), DAY, notes, of or held())


def test_what_a_thing_is_called_is_read_and_does_nothing():
    said = text(of=with_names(NAMES))
    outline = outline_of(said)
    assert [one.title for one in outline.headings] == [
        "Done", "Dropped", "Planned", "Written", "Failed",
    ]  # fmt: skip
    assert len(outline.points) == 5 * len(NAMES)
    assert all(one.under is None for one in outline.points)
    assert list(mentions_in(said)) == [] and outline.code.spans == []


@pytest.mark.parametrize("name", NAMES)
def test_it_is_the_same_letters_without_the_backslashes(name):
    assert plain(as_text(name)) == name.strip()


@pytest.mark.parametrize(
    "name", ["Call Anna", "Load a_b into R&D (2026)", "3.5 to 4", "Why? Because!", "a/b: c, d; e"]
)
def test_a_name_like_most_is_written_as_it_is(name):
    assert as_text(name) == name


def test_what_a_list_leaves_out_is_counted():
    many = [{"title": f"t{n}", "part_of": None} for n in range(MOST + 7)]
    said = text(of=held(done={"tasks": many, "total": len(many)}))
    assert f"- t{MOST - 1}\n- and 7 more\n\n## Planned" in said


LISTS = ["Done", "Planned", "Written", "Failed"]


@pytest.mark.parametrize("notes", ["```\nopen", "~~~", "<!-- open", "<pre>\nx", "a\n\n````md\n```"])
def test_notes_that_would_take_in_what_follows_stand_last(notes):
    said = text(notes)
    assert [one.title for one in outline_of(said).headings] == [*LISTS, "Notes"]
    assert notes_of(said) == notes


@pytest.mark.parametrize(
    "notes", ["```\nshut\n```", "<details>\nx", "a\n\n- ```\n  open", "- a\n\n  <pre>", "## Done"]
)
def test_notes_that_end_by_themselves_stand_first(notes):
    said = text(notes)
    titles = [one.title for one in outline_of(said).headings]
    assert titles[0] == "Notes" and titles[-4:] == LISTS
    assert notes_of(said) == notes


def test_the_notes_are_found_again_whatever_they_say():
    pick = random.Random(66)
    lines = [
        *NAMES,
        "",
        "",
        "Asked Bo.",
        "## Failed",
        "text\n---",
        "- a\n  - b",
        " ",
        "\t",
        "```py",
    ]
    for _ in range(2000):
        notes = "\n".join(pick.choices(lines, k=pick.randint(1, 9))).strip("\n")
        said = text(notes, with_names(("a", "b")))
        assert notes_of(said) == (notes if notes.strip() else ""), notes
        headings = [one.title for one in outline_of(said).headings]
        assert headings.count("Written") == 1, notes


def test_there_are_no_notes_in_a_text_without_them():
    assert notes_of(text()) == notes_of(text(" \n\n")) == ""
