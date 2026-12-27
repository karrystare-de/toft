"""The window as Windows draws it, with real keys: on a desktop of its own, so that no window of a
test shows on anybody's screen, and none takes a key (`apart`). What the window does is tested
without a screen in `test_window.py`; here it is the keys, the focus, and what is on the screen."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from toft.core.tenant import last_worked, toft_home
from toft.session import Session

from .apart import run_apart
from .conftest import tenant

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows' own messages")
HERE = Path(__file__).parent


@pytest.fixture(autouse=True)
def levels() -> None:
    """personal, acme (2), and oldco (3), which is archived."""
    for operation, name in (("create", "acme"), ("create", "oldco"), ("archive", "oldco")):
        tenant(operation, name)


def at_the_window(case: str, *args: str) -> dict:
    code, wrote = run_apart(HERE / "hand_at_the_window.py", case, *args)
    assert code == 0, wrote
    return json.loads(wrote.splitlines()[-1])


def left(level: str) -> list[str]:
    with Session(level, record=False) as session:
        found = session.read("artifacts.drafts", save="inbox.capture").raise_for_error()
    return [one["texts"]["text"] for one in found.report["drafts"]]


def waiting(level: str) -> list[str]:
    with Session(level, record=False) as session:
        listed = session.read("inbox.list").raise_for_error().report["captures"]
    return sorted(one["name"] for one in listed)


def test_vietnamese_is_typed_captured_taken_back_and_kept(levels):
    saw = at_the_window("types_and_saves")
    assert saw["level after"] == "acme"
    assert "Task: Hỏi Anna về tiếng Việt 🙂" in saw["saved"]
    assert saw["after undo"] == "Hỏi Anna về tiếng Việt 🙂"
    assert waiting("acme") == []  # Undo
    assert left("acme") == ["Hỏi Anna về tiếng Việt 🙂!"]  # Esc
    assert (waiting("personal"), left("personal")) == ([], [])
    assert last_worked(toft_home()) == ("acme",)


def test_it_closes_itself_once_it_said_what_it_saved():
    """After 2.5 seconds: `test_window.py` has the clock for that."""
    saw = at_the_window("closes_itself")
    assert saw["ended"] - saw["at"] < 20  # it closes toft's catalogs too
    assert waiting("acme") == ["One"]


def test_what_is_typed_while_it_says_that_it_saved_is_the_next_one():
    saw = at_the_window("goes_on_typing")
    assert saw["box"] == ""
    assert waiting("acme") == ["One", "Two"]


def test_every_button_is_reached_by_tab_and_the_box_has_the_focus_again():
    saw = at_the_window("by_tab_alone")
    assert saw["reached"][-1] == "Idea E" and saw["focus back"]


def test_a_second_one_brings_the_first_to_the_front_and_ends():
    saw = at_the_window("pressed_again")
    assert (saw["second"], saw["box"]) == (0, "One")
    assert left("acme") == ["One"]


def test_an_error_of_its_own_is_said_and_the_text_stays():
    saw = at_the_window("says_its_own_error")
    assert not [one for one in saw["words"] if "what was typed" in one]
    assert left("acme") == ["One"]


@pytest.mark.parametrize("when", ["ctrl_c_while_it_waits", "ctrl_c_while_it_works"])
def test_ctrl_c_closes_it_and_keeps_the_text(when):
    at_the_window(when)
    assert left("acme") == ["One"]


def test_on_a_screen_that_wants_things_larger_all_is_drawn_again():
    saw = at_the_window("goes_to_another_screen", "1")
    assert saw["same words"] and saw["box"] == "One\n" * 20 + "!"
    assert left("acme") == ["One\n" * 20 + "!"]


@pytest.mark.parametrize("scale", ["1", "1.5"])
def test_nothing_is_cut_off_at_any_size_of_a_screen(scale):
    saw = at_the_window("shows_all", scale)
    assert saw["cut"] == {}
    assert abs(saw["wide"] - 520 * float(scale)) <= 2
