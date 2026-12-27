"""What the window takes a text for and what it says, by the cases of the console's box."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

import pytest

from toft.capture import words
from toft.capture.levels import INKS
from toft.capture.shortcut import KEY

ROOT = Path(__file__).parents[3]
CASES = json.loads((ROOT / "console" / "tests" / "capture.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 24, 14, 5)


@pytest.mark.parametrize(("text", "is_one"), CASES["address"])
def test_a_web_address_alone_is_a_link(text, is_one):
    assert words.is_address(text) is is_one


@pytest.mark.parametrize(("text", "count"), CASES["lines"])
def test_the_lines_of_a_text_are_those_that_say_something(text, count):
    assert words.lines_of(text) == count


@pytest.mark.parametrize(("name", "type_", "at", "called"), CASES["names"])
def test_a_picture_without_a_name_is_named_by_its_time(name, type_, at, called):
    is_picture = type_.startswith("image/")
    assert words.name_of_file(name, is_picture, datetime.fromisoformat(at)) == called


def test_what_it_says_of_a_line_a_size_and_what_does_not_show_is_what_the_box_says():
    for left, said in CASES["stay"]:
        assert words.stay_words(left) == said
    for one, today, said in CASES["read"]:
        assert words.said_of_read(one, date.fromisoformat(today)) == said
    for size, said in CASES["sizes"]:
        assert words.human_size(size) == said
    for text, shown in CASES["shown"]:
        assert words.visible(text) == shown
    assert [one.hint for one in words.KINDS] == CASES["hints"]


def test_the_letters_of_the_kinds_are_those_of_the_console():
    acts = (ROOT / "console" / "src" / "acts.ts").read_text(encoding="utf-8")
    of = {"note": "asNote", "task": "asTask", "idea": "asIdea", "link": "asLink", "file": "asFile",
          "log": "asLog"}  # fmt: skip
    for one in words.KINDS:
        assert _letter(acts, of[one.kind]) == one.letter
    assert _letter(acts, "keepOpen") == words.KEEP_OPEN


def _letter(acts: str, act: str) -> str:
    found = re.search(rf"\b{act}:[^\n]*?Alt\+(\w)", acts)
    assert found, f"acts.ts has no key for {act}"
    return found[1]


def test_the_colours_of_the_levels_are_those_of_the_console_in_its_light_look():
    source = ROOT / "console" / "src"
    styles = "\n".join(p.read_text(encoding="utf-8") for p in sorted(source.rglob("*.css")))
    for name, ink in INKS.items():
        said = re.search(rf"tone-{name}\b[^#;]*(#[0-9a-fA-F]{{6}})", styles)
        assert said, f"no colour of the console for {name}"
        assert said[1].lower() == ink.lower(), name


@pytest.mark.parametrize(
    ("at", "said"),
    [
        (datetime(2026, 12, 24, 9, 7), "09:07"),
        (datetime(2026, 12, 23, 17, 52), "yesterday 17:52"),
        (datetime(2026, 12, 21, 9, 14), "21 Dec 09:14"),
        (datetime(2025, 12, 24, 9, 14), "24 Dec 2025 09:14"),
    ],
)
def test_when_a_text_was_typed(at, said):
    assert words.moment(at, NOW) == said


@pytest.mark.parametrize(
    ("kind", "text", "has_file", "code"),
    [
        ("note", " \n", False, "VALUE_REQUIRED"),
        ("file", "words", False, "VALUE_REQUIRED"),
        ("link", "docs.python.org", False, "INVALID_PARAMS"),
        ("link", "https://", False, "INVALID_PARAMS"),
        ("file", "", True, None),
        ("link", "https://a.b what it is", False, None),
        ("log", "x", False, None),
    ],
)
def test_what_is_missing(kind, text, has_file, code):
    why = words.missing(kind, text, has_file)
    assert (why and why.code) == code
    assert why is None or why.hint


def test_where_a_capture_went():
    task = {"kind": "task", "name": "Compare the row counts"}
    assert words.saved_to(task, "acme") == "Saved to acme’s Inbox"
    assert words.saved_what(task, "") == "Task: Compare the row counts"
    log = {"kind": "log", "name": "Daily log", "at": "14:05"}
    assert words.saved_to(log, "personal") == "Added to today’s log of Personal"
    assert words.saved_what(log, "Restarted it\nand more") == "14:05 Restarted it"
    assert words.saved_what({"kind": "note", "name": "x" * 200}, "").endswith("x…")


def test_the_readme_names_the_keys_that_the_window_has():
    """`console/tests/pressed.test.ts` holds the other READMEs to the keys of the pages."""
    text = (ROOT / "src" / "toft" / "capture" / "README.md").read_text(encoding="utf-8")
    kinds = next(line for line in text.splitlines() if line.startswith("| `Alt`+`N`"))
    assert re.findall(r"`([A-Z])`", kinds.split("|")[1]) == [one.letter for one in words.KINDS]
    named = {*re.findall(r"`Alt`\+`(\w)`", text)}
    assert named - {one.letter for one in words.KINDS} == {words.KEEP_OPEN, "1"}
    assert f"{KEY} opens it from any program" in text
