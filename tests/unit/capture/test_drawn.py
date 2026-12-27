"""The window as Windows draws it, with real keys: on a desktop of its own, so that no window of a
test shows on anybody's screen, and none takes a key (`apart`). What the window does is tested
without a screen in `test_window.py`; here it is the keys, the focus, and what is on the screen."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from toft.core.tenant import last_worked, toft_home
from toft.session import Session

from .apart import NO_CONSOLE, run_apart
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


def test_one_that_is_started_for_a_level_has_the_first_go_there_or_say_that_it_does_not():
    saw = at_the_window("asked_for_another_level")
    assert (saw["level"], saw["button"]) == ("Personal", True)
    assert (left("personal"), left("acme")) == ([], ["One"])


def test_an_error_of_its_own_is_said_and_the_window_works_on():
    saw = at_the_window("says_its_own_error")
    assert not [one for one in saw["words"] if "what was typed" in one]
    assert (waiting("acme"), left("acme")) == (["One"], ["Two"])


def test_one_that_is_closed_as_it_is_drawn_ends():
    at_the_window("closed_as_it_is_drawn")
    assert not list(toft_home().glob("capture-window*"))


def test_a_press_that_comes_just_before_it_ends_shows_it_again():
    assert at_the_window("pressed_as_it_ends")["box"] == "One"
    assert left("acme") == ["One"]


def test_the_keys_of_others_and_of_tk_do_nothing_here(tmp_path, monkeypatch):
    marker = tmp_path / "was run"
    (tmp_path / ".toft.py").write_text(f"open({str(marker)!r}, 'w').close()", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    saw = at_the_window("other_keys")
    assert (saw["with AltGr"], saw["box"]) == ([None, "acme"], "One")
    assert not marker.exists()


def test_it_closes_the_sessions_of_the_levels():
    at_the_window("closes_itself")
    sessions = toft_home() / "tenants" / "acme" / "temp" / "sessions"
    assert not list(sessions.glob("*.lock"))


# -- with no terminal ----------------------------------------------------------------------------


def the_box(*args: str) -> str:
    """What the system's box says to one who pressed the shortcut's key."""
    code, wrote = run_apart(HERE / "box_apart.py", *args)
    assert code == 0, wrote
    saw = json.loads(wrote.splitlines()[-1])
    assert (saw["title"], saw["code"]) == ("toft: Quick capture", 1), saw
    return saw["box"]


def test_a_home_that_is_gone_is_said_in_a_box(tmp_path):
    gone = tmp_path / "Nhà của tôi"
    said = the_box("--home", str(gone))
    assert said.startswith("TOFT_HOME_NOT_FOUND: ") and "tenant create" not in said
    assert f"TOFT_HOME: {gone}" in said and "toft capture --window" in said


# -- the tests' own guard ------------------------------------------------------------------------


@pytest.mark.parametrize("script", ["hand_at_the_window.py", "box_apart.py"])
def test_the_hand_does_nothing_on_the_desktop_of_who_runs_it(script):
    """By a case that is none, for the time when it would."""
    ran = subprocess.run(
        [sys.executable, str(HERE / script), "no_such_case", "--no-such-word"],
        capture_output=True, text=True, timeout=60, check=False, creationflags=NO_CONSOLE,
    )  # fmt: skip
    assert ran.returncode == 1 and "this desktop is the user's" in ran.stderr


@pytest.mark.parametrize("word", ["clipboard", "selection"])
def test_a_case_that_comes_to_the_clipboard_is_ended(word):
    code, wrote = run_apart(HERE / "hand_at_the_window.py", "comes_to_the_clipboard", "1", word)
    assert (code, "the clipboard is the user's" in wrote) == (4, True)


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
