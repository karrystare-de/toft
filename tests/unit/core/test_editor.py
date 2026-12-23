"""Which program `$VISUAL` and `$EDITOR` name, and how it is started."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from toft.core import editor
from toft.core.errors import HandlerError


@pytest.fixture
def programs(tmp_path, monkeypatch):
    """`programs(*names)`: programs of these names, the only ones on PATH; their folder."""
    folder = tmp_path / "some programs"
    folder.mkdir()
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)

    def make(*names: str):
        for name in names:
            program = folder / (f"{name}.cmd" if sys.platform == "win32" else name)
            program.write_text("", encoding="utf-8")
            program.chmod(0o755)
        return folder

    return make


def test_visual_comes_before_editor(programs, monkeypatch):
    programs("vim", "ed")
    monkeypatch.setenv("EDITOR", "ed")
    assert "ed" in editor.find_editor()[0]
    monkeypatch.setenv("VISUAL", "vim -n")
    program, option = editor.find_editor()
    assert "vim" in program and option == "-n"


def test_a_path_with_a_space_needs_no_quotes_and_may_have_them(programs, monkeypatch):
    folder = programs("vim")
    monkeypatch.setenv("EDITOR", str(folder / "vim"))
    assert len(editor.find_editor()) == 1
    monkeypatch.setenv("EDITOR", f'"{folder / "vim"}" -n')
    assert editor.find_editor()[1:] == ["-n"]


@pytest.mark.parametrize(
    ("given", "options"),
    [
        ("code", ["--wait"]),
        ("code --wait", ["--wait"]),
        ("code -w -n", ["-w", "-n"]),
        ("subl", ["--wait"]),
        ("vim", []),
    ],
)
def test_an_editor_that_would_not_wait_for_its_window_is_told_to(
    programs, monkeypatch, given, options
):
    programs("code", "subl", "vim")
    monkeypatch.setenv("EDITOR", given)
    assert editor.find_editor()[1:] == options


@pytest.fixture
def here(tmp_path, monkeypatch):
    """The folder toft runs in, with a program `nice` of its own. Windows looks there before
    PATH, unless this variable says not to: a downloaded folder could hold a `code.cmd`."""
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    folder = tmp_path / "here"
    folder.mkdir()
    for name in ("nice.cmd", "nice"):
        (folder / name).write_text("", encoding="utf-8")
        (folder / name).chmod(0o755)
    monkeypatch.chdir(folder)
    return folder


def test_a_program_in_the_folder_toft_runs_in_is_no_editor(programs, here, monkeypatch):
    programs("vim")
    for given in ("nice", "./nice", "nice --wait"):
        monkeypatch.setenv("EDITOR", given)
        with pytest.raises(HandlerError) as refused:
            editor.find_editor()
        assert refused.value.code == "NO_EDITOR"


def test_an_editor_on_path_is_found_beside_one_of_that_name_where_toft_runs(
    programs, here, monkeypatch
):
    folder = programs("nice")
    monkeypatch.setenv("EDITOR", "nice -n")
    program, option = editor.find_editor()
    assert Path(program).parent == folder and option == "-n"


def test_the_editor_runs_until_it_ends_and_is_looked_at_meanwhile(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "EVERY_S", 0.02)
    seen = tmp_path / "seen"
    wait = f"import pathlib, sys, time; p = pathlib.Path({str(seen)!r})\n"
    wait += "while not p.exists(): time.sleep(0.01)\nsys.exit(7)"
    ticks: list[int] = []

    def meanwhile() -> None:
        ticks.append(1)
        seen.touch()

    code = editor.run_editor([sys.executable, "-c", wait], "x.md", tmp_path, meanwhile)
    assert code == 7 and ticks


def test_the_file_is_looked_at_once_more_when_a_person_leaves(tmp_path, monkeypatch):
    class Left:
        def __init__(self, *args, **kwargs):
            pass

        def wait(self, timeout):
            raise KeyboardInterrupt

    monkeypatch.setattr(editor.subprocess, "Popen", Left)
    looked: list[int] = []
    with pytest.raises(KeyboardInterrupt):
        editor.run_editor(["x"], "x.md", tmp_path, lambda: looked.append(1))
    assert looked == [1]


def test_an_editor_that_can_not_start_is_refused(tmp_path):
    with pytest.raises(HandlerError) as refused:
        editor.run_editor([str(tmp_path / "none")], "x.md", tmp_path, lambda: None)
    assert refused.value.code == "EDITOR_FAILED" and refused.value.hint
