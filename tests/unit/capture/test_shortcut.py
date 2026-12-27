"""The Start menu's shortcut. A folder of the test stands for the Start menu, and one for the
desktop: no test looks at, or writes to, those of who runs it."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from toft.capture import shortcut
from toft.core.errors import HandlerError

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows' own shortcuts")


@pytest.fixture
def menu(tmp_path, monkeypatch) -> Path:
    for name in ("APPDATA", "PROGRAMDATA", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / name))
    menu = tmp_path / "APPDATA" / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    menu.mkdir(parents=True)
    return menu


@pytest.mark.parametrize(
    ("said", "key"),
    [("Ctrl+Alt+J", "Ctrl+Alt+J"), ("ctrl + alt + k", "Ctrl+Alt+K"), ("n", "Ctrl+Alt+N"),
     ("Ctrl+Alt+7", "Ctrl+Alt+7")],
)  # fmt: skip
def test_a_key_is_read_as_it_is_typed(said, key):
    assert shortcut.read_key(said) == key


@pytest.mark.parametrize(
    "said", ["Ctrl+Alt+Space", "Ctrl+J", "Win+J", "", "é", "Ctrl+Alt+F5", "j k"]
)
def test_a_key_that_windows_gives_no_shortcut_is_refused(said):
    with pytest.raises(HandlerError) as refused:
        shortcut.read_key(said)
    assert refused.value.code == "INVALID_PARAMS" and "Ctrl+Alt+J" in refused.value.hint


@windows
def test_it_is_made_with_its_key_and_leads_to_this_home(menu, tmp_path):
    home = tmp_path / "My tofts" / "Nhà"
    home.mkdir(parents=True)
    made = shortcut.make(home)
    assert [one.name for one in menu.iterdir()] == ["toft Quick capture.lnk"]
    assert (made.key, made.was) == ("Ctrl+Alt+J", None)
    held = made.path.read_bytes()
    assert held[0x40:0x42] == bytes((ord("J"), 0x06))  # what Windows reads: the letter, Ctrl+Alt
    assert shortcut._arguments(made.path) == f'-P -m toft.capture --home "{home}"'
    assert "pythonw.exe" in held.decode("utf-16-le", "ignore") + held[1:].decode(
        "utf-16-le", "ignore"
    )


@windows
def test_another_key_takes_the_place_of_the_first(menu, tmp_path):
    shortcut.make(tmp_path)
    made = shortcut.make(tmp_path, "Ctrl+Alt+K")
    assert (made.key, made.was) == ("Ctrl+Alt+K", "Ctrl+Alt+J")
    assert len(list(menu.iterdir())) == 1
    assert shortcut.make(tmp_path, "k").key == "Ctrl+Alt+K"  # its own key is not another's


@windows
def test_the_one_of_another_home_stays_and_remove_takes_away_only_ours(menu, tmp_path):
    here, there = tmp_path / "a", tmp_path / "b"
    first, second = shortcut.make(here), shortcut.make(there, "K")
    assert second.path.name == "toft Quick capture (2).lnk"
    assert shortcut.remove(here).key == "Ctrl+Alt+J"
    assert [one.name for one in menu.iterdir()] == [second.path.name] and not first.path.exists()
    with pytest.raises(HandlerError) as refused:
        shortcut.remove(here)
    assert refused.value.code == "SHORTCUT_NOT_FOUND"
    assert shortcut.make(there).path == second.path


@windows
@pytest.mark.parametrize(
    "place", ["APPDATA/{}/Notes", "PROGRAMDATA/{}", "PROGRAMDATA/{}/Notes", "USERPROFILE/Desktop"]
)
def test_a_key_that_another_shortcut_has_is_refused(menu, tmp_path, place):
    """One of his own menu, of the menu that all who use this computer have, or on his desktop."""
    theirs = tmp_path / place.format("Microsoft/Windows/Start Menu/Programs")
    theirs.mkdir(parents=True)
    shortcut.make(tmp_path).path.rename(theirs / "Notes.lnk")
    with pytest.raises(HandlerError) as refused:
        shortcut.make(tmp_path)
    assert refused.value.code == "KEY_TAKEN" and "Notes" in refused.value.message
    assert shortcut.make(tmp_path, "K").path.parent == menu


@windows
def test_a_dry_run_says_it_and_does_nothing(menu, tmp_path):
    would = shortcut.make(tmp_path, dry_run=True)
    assert would.path.name == "toft Quick capture.lnk" and list(menu.iterdir()) == []
    shortcut.make(tmp_path)
    assert shortcut.remove(tmp_path, dry_run=True).path.exists()


@windows
def test_one_that_is_none_of_toft_is_left_alone(menu, tmp_path):
    (menu / "toft Quick capture.lnk").write_bytes(b"no shortcut at all")
    assert shortcut.make(tmp_path).path.name == "toft Quick capture (2).lnk"
    assert (menu / "toft Quick capture.lnk").read_bytes() == b"no shortcut at all"


@windows
def test_with_no_start_menu_it_says_how_by_hand(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "nowhere"))
    with pytest.raises(HandlerError) as refused:
        shortcut.make(tmp_path)
    assert refused.value.code == "START_MENU_NOT_FOUND"
    assert "-m toft.capture --home" in refused.value.hint


@pytest.mark.parametrize(("system", "where"), [("linux", "keyboard"), ("darwin", "Shortcuts app")])
def test_elsewhere_it_says_how_to_do_it_there(tmp_path, monkeypatch, system, where):
    monkeypatch.setattr("toft.capture.shortcut.sys", _System(system))
    with pytest.raises(HandlerError) as refused:
        shortcut.make(tmp_path)
    assert refused.value.code == "SHORTCUT_ON_WINDOWS_ONLY"
    assert where in refused.value.hint and "-P -m toft.capture --home" in refused.value.hint


class _System:
    """What `sys` says on another system."""

    def __init__(self, platform: str) -> None:
        self.platform = platform
        self.executable = "/home/anna/toft/.venv/bin/python"
