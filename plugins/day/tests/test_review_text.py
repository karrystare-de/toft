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
        planned=[{"title": n, "due": "2026-12-24", "time_block": None} for n in names],
        written={
            "documents": [{"title": n, "kind": "note", "new": False} for n in names],
            "total": len(names), "logs": [],
        },
        failed={
            "runs": [{"operation": "docs.new", "about": n, "ran_well": None} for n in names],
            "total": len(names),
        },
    )  # fmt: skip


LISTS = ["Done", "Dropped", "Planned", "Written", "Failed"]
BEGUN = "\n\n".join(f"## {one}" for one in ["Notes", *LISTS]) + "\n"  # the built-in template


def text(notes: str = "", of: Held | None = None, begun: str = BEGUN) -> str:
    return text_of(begun, week_of(DAY), DAY, notes, of or held())


def headings(said: str) -> list[str]:
    return [one.title for one in outline_of(said).headings]


def test_the_built_in_template_is_what_docs_has(s):
    assert s.dispatch("docs.template_show", template="review").report["text"] == BEGUN


def test_what_a_thing_is_called_is_read_and_does_nothing():
    said = text(of=with_names(NAMES))
    outline = outline_of(said)
    assert [one.title for one in outline.headings] == ["Notes", *LISTS]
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
    assert f"- t{MOST - 1}\n- and 7 more\n\n## Dropped" in said


@pytest.mark.parametrize("notes", ["```\nopen", "~~~", "<!-- open", "<pre>\nx", "a\n\n````md\n```"])
def test_notes_that_would_take_in_what_follows_stand_last(notes):
    said = text(notes)
    assert headings(said) == [*LISTS, "Notes"]
    assert notes_of(said) == notes


@pytest.mark.parametrize(
    "notes", ["```\nshut\n```", "<details>\nx", "a\n\n- ```\n  open", "- a\n\n  <pre>", "## Done"]
)
def test_notes_that_end_by_themselves_stand_first(notes):
    said = text(notes)
    assert headings(said)[0] == "Notes" and headings(said)[-5:] == LISTS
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
    own_lines = [*lines, "", "", "", "## Done", "# Notes", "### Planned:"]
    for _ in range(2000):
        notes = "\n".join(pick.choices(lines, k=pick.randint(1, 9))).strip("\n")
        said = text(notes, with_names(("a", "b")))
        assert notes_of(said) == (notes if notes.strip() else ""), notes
        assert headings(said).count("Written") == 1, notes
        own = "\n".join(pick.choices(own_lines, k=pick.randint(0, 12)))
        assert notes_of(text(notes, with_names(("a", "b")), own)) == notes_of(said), (own, notes)


def test_there_are_no_notes_in_a_text_without_them():
    assert notes_of(text()) == notes_of(text(" \n\n")) == ""
    assert notes_of(text(begun="## Done\n\n\n\nx\n\n\n\ny\n")) == ""


# -- a template of the level's own -----------------------------------------------------------------

OWN = """\
# Week 52

What I look at each Friday.

## FAILED:

Look at each one.

## What I learned

- this

### done

## notes

What to keep.

## Thanks
"""


def test_its_sections_stay_and_each_list_goes_under_its_own():
    of = held(
        done={"tasks": [{"title": "Load", "part_of": None}], "total": 1},
        failed={"runs": [{"operation": "docs.new", "about": "", "ran_well": None}], "total": 1},
    )
    assert (
        text("Ask Bo.", of, OWN)
        == """\
# Week 52

What I look at each Friday.

The weekly review of Mon 21 Dec 2026 to Sun 27 Dec 2026, finished on Mon 21 Dec 2026.

## FAILED:

Look at each one.

- docs.new

## What I learned

- this

### done

- Load

## notes

What to keep.


Ask Bo.


## Thanks
"""
    )


def test_a_list_whose_section_is_not_there_is_left_out_and_notes_never_are():
    of = with_names(("a",))
    said = text("Ask Bo.", of, "## Done\n")
    assert headings(said) == ["Done", "Notes"] and notes_of(said) == "Ask Bo."
    assert headings(text("", of, "## Done\n")) == ["Done"]
    bare = text("Ask Bo.", of, "")
    assert headings(bare) == ["Notes"] and bare.startswith("The weekly review of")


def test_notes_with_no_end_take_their_section_to_the_end():
    said = text("```\nopen", begun=OWN)
    assert headings(said)[-2:] == ["Thanks", "notes"] and headings(said).count("notes") == 1
    assert "## notes\n\nWhat to keep.\n\n\n```\nopen" in said and notes_of(said) == "```\nopen"


def test_the_first_section_of_a_name_has_the_list():
    said = text(of=with_names(("a",)), begun="## Done\n\n## Done\n")
    assert said.count("- a") == 1 and said.endswith("- a, of a\n\n## Done\n")


WEEK = "The weekly review of Mon 21 Dec 2026 to Sun 27 Dec 2026, finished on Mon 21 Dec 2026."


@pytest.mark.parametrize(
    ("own", "said"),
    [
        ("# Weekly review\n", f"# Weekly review\n\n{WEEK}\n"),
        ("# Weekly review\n\nEach Friday.\n", f"# Weekly review\n\nEach Friday.\n\n{WEEK}\n"),
        ("Weekly review\n===\n\nEach Friday.\n", f"Weekly review\n===\n\nEach Friday.\n\n{WEEK}\n"),
        ("Hello.\n\n# Weekly review\n", f"Hello.\n\n# Weekly review\n\n{WEEK}\n"),
        ("# Week\n\n# Failed\n", f"# Week\n\n{WEEK}\n\n# Failed\n\nNo run failed.\n"),
        ("# Week\n\n# Mine\n\n## Thanks\n", f"# Week\n\n{WEEK}\n\n# Mine\n\n## Thanks\n"),
        ("# Failed:\n\nEach.\n", f"{WEEK}\n\n# Failed:\n\nEach.\n\nNo run failed.\n"),
        ("# Failed\n\n## Mine\n", f"{WEEK}\n\n# Failed\n\nNo run failed.\n\n## Mine\n"),
        ("# Notes\n", f"{WEEK}\n\n# Notes\n"),
        ("Each Friday.\n\n## Mine\n", f"Each Friday.\n\n{WEEK}\n\n## Mine\n"),
        ("Each Friday.\n", f"Each Friday.\n\n{WEEK}\n"),
    ],
)  # fmt: skip
def test_of_which_week_it_is_stands_after_the_title_and_before_all_sections(own, said):
    assert text(begun=own) == said


def test_the_notes_stand_under_their_own_heading_whatever_the_title_is():
    for own in ("# Week\n\n# Notes\n\n# Thanks\n", "# Notes\n\n# Thanks\n", "# Thanks\n"):
        said = text("Ask Bo.", begun=own)
        assert "Notes\n\n\nAsk Bo." in said and notes_of(said) == "Ask Bo.", own


@pytest.mark.parametrize(
    "code",
    [
        "```sql\nselect 1\n\n\n\n\nselect 2\n```",
        "```\n\n\n\nx\n\n\n```",
        "~~~\n## Done\n\n\n## Notes\n~~~",
        "    far in\n\n\n    and on",
        "- ```\n  a\n\n\n  b\n  ```",
    ],
)
def test_the_empty_lines_of_a_code_block_stay_and_the_notes_are_found(code):
    own = f"# Week\n\n{code}\n\n\n\n## Notes\n\n{code}\n\n\n\n## Thanks\n\n{code}\n"
    said = text("a\n\n\n\nb", begun=own)
    assert notes_of(said) == "a\n\n\n\nb"
    assert [line.rstrip() for line in said.split("\n")] == [
        *f"# Week\n\n{code}\n\n{WEEK}\n\n## Notes\n\n{code}\n\n\na\n\n\n\nb".split("\n"),
        *f"\n\n\n## Thanks\n\n{code}\n".split("\n")[1:],
    ]
