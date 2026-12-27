"""The Start menu's shortcut. A folder of the test stands for the Start menu, and one for the
desktop: no test looks at, or writes to, those of who runs it."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from toft.capture import shortcut
from toft.capture.windows import folder as windows_folder
from toft.core.errors import HandlerError

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows' own shortcuts")


FOLDERS = {
    "programs": "mine/Start Menu/Programs", "start menu": "mine/Start Menu",
    "start menu of all": "all/Start Menu", "desktop": "OneDrive/Desktop",
    "desktop of all": "all/Desktop",
}  # fmt: skip


@pytest.fixture(autouse=True)
def menu(tmp_path, monkeypatch) -> Path:
    """The folders of the test, in the place of Windows' own."""
    for folder in FOLDERS.values():
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(shortcut, "windows_folder", lambda name: tmp_path / FOLDERS[name])
    return tmp_path / FOLDERS["programs"]


@pytest.fixture
def told(monkeypatch) -> list[tuple[str, bool]]:
    """What Explorer is told: a shortcut's name, and whether it is gone."""
    told: list[tuple[str, bool]] = []
    real = shortcut._tell

    def tell(path: Path, is_gone: bool = False) -> None:
        told.append((path.name, is_gone))
        real(path, is_gone)

    monkeypatch.setattr(shortcut, "_tell", tell)
    return told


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
def test_it_is_made_with_its_key_and_leads_to_this_home(menu, tmp_path, told):
    home = tmp_path / "My tofts" / "Nhà"
    home.mkdir(parents=True)
    made = shortcut.make(home)
    assert [one.name for one in menu.iterdir()] == ["toft Quick capture.lnk"]
    assert (made.key, made.was) == ("Ctrl+Alt+J", None)
    assert told == [
        ("toft Quick capture.lnk", False)
    ]  # else the key works from the next sign-in on
    held = made.path.read_bytes()
    assert held.count(str(home).encode("utf-16-le")) == 2  # its argument, and its working folder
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
def test_the_one_of_another_home_stays_and_remove_takes_away_only_ours(menu, tmp_path, told):
    here, there = tmp_path / "a", tmp_path / "b"
    first, second = shortcut.make(here), shortcut.make(there, "K")
    assert second.path.name == "toft Quick capture (2).lnk"
    told.clear()
    assert shortcut.remove(here).key == "Ctrl+Alt+J"
    assert told == [("toft Quick capture.lnk", True)]
    assert [one.name for one in menu.iterdir()] == [second.path.name] and not first.path.exists()
    with pytest.raises(HandlerError) as refused:
        shortcut.remove(here)
    assert refused.value.code == "SHORTCUT_NOT_FOUND"
    assert shortcut.make(there).path == second.path


@windows
@pytest.mark.parametrize(
    ("name", "below"),
    [("programs", "Notes"), ("start menu", ""), ("start menu of all", "Programs/Notes"),
     ("desktop", ""), ("desktop of all", "")],
)  # fmt: skip
def test_a_key_that_another_shortcut_has_is_refused(menu, tmp_path, name, below):
    """Of the owner's own menu, of the menu that all who use this computer have, or on a desktop."""
    theirs = tmp_path / FOLDERS[name] / below
    theirs.mkdir(parents=True, exist_ok=True)
    shortcut.make(tmp_path).path.rename(theirs / "Notes.lnk")
    with pytest.raises(HandlerError) as refused:
        shortcut.make(tmp_path)
    assert refused.value.code == "KEY_TAKEN" and "Notes" in refused.value.message
    assert shortcut.make(tmp_path, "K").path.parent == menu


@windows
def test_windows_says_where_those_folders_are():
    """It looks at none of them."""
    for name in FOLDERS:
        found = windows_folder(name)
        assert found is not None and found.is_absolute()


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
def test_one_that_windows_does_not_write_leaves_nothing_behind(menu, tmp_path):
    made = shortcut.make(tmp_path)
    made.path.chmod(0o444)
    with pytest.raises(HandlerError) as refused:
        shortcut.make(tmp_path, "K")
    assert refused.value.code == "SHORTCUT_NOT_WRITTEN" and str(menu) in refused.value.hint
    assert [one.name for one in menu.iterdir()] == [made.path.name]
    with pytest.raises(HandlerError) as refused:
        shortcut.remove(tmp_path)
    assert refused.value.code == "SHORTCUT_NOT_REMOVED" and str(made.path) in refused.value.hint
    made.path.chmod(0o666)


@windows
def test_a_home_whose_name_windows_would_change_gets_none(menu, tmp_path):
    with pytest.raises(HandlerError) as refused:
        shortcut.make(tmp_path / "%TEMP%")
    assert refused.value.code == "SHORTCUT_PATH_REFUSED" and "%TEMP%" in refused.value.message
    assert list(menu.iterdir()) == []
    assert shortcut.make(tmp_path / "100% mine").path.exists()


@windows
@pytest.mark.parametrize("place", [None, "nowhere"])
def test_with_no_start_menu_it_says_how_by_hand(tmp_path, monkeypatch, place):
    gone = tmp_path / place if place else None
    monkeypatch.setattr(shortcut, "windows_folder", lambda _: gone)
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
