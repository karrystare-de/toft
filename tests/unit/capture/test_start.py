"""The start of the window: what it reads before it shows, and what it says when there is none."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from toft import modules
from toft.capture import __main__ as by_shortcut
from toft.capture import start
from toft.capture.__main__ import main
from toft.capture.work import Home
from toft.core.errors import HandlerError
from toft.core.tenant import toft_home

from .conftest import tenant

HEAVY = {"toft.session", "toft.cli", "toft.modules", "toft.artifacts", "toft_inbox", "pyarrow"}


def test_nothing_heavy_is_read_before_the_window_shows():
    """`toft.session` and the plugins take a second and a half: they are read behind the window."""
    code = (
        "import sys, toft.capture.start, toft.capture.window, toft.capture.work;"
        "print(' '.join(sys.modules))"
    )
    ran = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=True
    )
    read = set(ran.stdout.split())
    assert "toft.capture.start" in read
    assert not HEAVY & read and "importlib.metadata" not in read


def test_nothing_of_toft_is_read_before_an_error_can_be_said():
    code = "import sys, toft.capture.__main__; print(*(m for m in sys.modules if 'toft' in m))"
    ran = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=True
    )
    assert set(ran.stdout.split()) == {"toft", "toft.capture", "toft.capture.__main__"}


@pytest.fixture
def no_screen(monkeypatch):
    tk = pytest.importorskip("tkinter")
    drawn = pytest.importorskip("toft.capture.drawn")

    def root():
        raise tk.TclError("no display name and no $DISPLAY environment variable")

    monkeypatch.setattr(drawn, "Root", root)


def test_with_no_screen_it_says_so_and_what_to_do(no_screen):
    tenant("create", "acme")
    with pytest.raises(HandlerError) as refused:
        start.run(toft_home())
    assert refused.value.code == "NO_WINDOW" and "toft capture TEXT" in refused.value.hint
    assert not list(toft_home().glob("capture-window*"))  # and the next one can start


def test_it_captures_with_the_modules_it_is_given(no_screen, monkeypatch):
    tenant("create", "acme")
    given: list[object] = []

    def home(at: Path, specs: object = None) -> Home:
        given.append(specs)
        return Home(at, specs)

    monkeypatch.setattr(start, "Home", home)
    for its in (modules.MANAGING, None):
        with pytest.raises(HandlerError):
            start.run(toft_home(), None, its)
    assert given == [modules.MANAGING, None]


def test_a_level_that_is_not_there_is_refused_before_anything_shows(no_screen, capsys):
    tenant("create", "acme")
    assert main(["--home", str(toft_home()), "--tenant", "acmee"]) == 1
    said = capsys.readouterr().err
    assert "TENANT_NOT_FOUND" in said and "acme" in said


def test_with_no_level_it_says_how_to_make_one(no_screen, capsys):
    toft_home().mkdir(parents=True, exist_ok=True)
    assert main(["--home", str(toft_home())]) == 1
    assert "toft tenant create" in capsys.readouterr().err


# -- `python -m toft.capture`, as the shortcut runs it --------------------------------------------


@pytest.fixture
def boxed(monkeypatch) -> list[str]:
    """What the system's boxes say: there is no terminal, as under `pythonw`."""
    said: list[str] = []
    monkeypatch.setattr(by_shortcut, "sys", SimpleNamespace(stdout=None, stderr=None))
    monkeypatch.setattr(by_shortcut, "_box", lambda title, text: said.append(text))
    return said


def test_it_opens_the_window_of_the_home_and_in_the_level_that_it_names(monkeypatch, tmp_path):
    shown = []
    monkeypatch.setattr(start, "run", lambda *asked: shown.append(asked))
    monkeypatch.setenv("TOFT_HOME", str(tmp_path / "another"))
    home = tmp_path / "Nhà"
    home.mkdir()
    assert main(["--home", str(home), "--tenant", "acme"]) == 0
    assert shown == [(home, "acme")]


def test_without_a_terminal_what_is_wrong_is_in_a_box_with_the_home_and_the_command(
    boxed, no_screen
):
    tenant("create", "acme")
    assert main(["--home", str(toft_home())]) == 1
    (said,) = boxed
    assert said.startswith("NO_WINDOW: there is no screen here") and "toft capture TEXT" in said
    assert f"TOFT_HOME: {toft_home()}" in said
    assert said.endswith("run in a terminal: toft capture --window")


@pytest.mark.parametrize(
    ("exc", "said"),
    [
        (ImportError("No module named 'toft.core'"), "ImportError: No module named 'toft.core'"),
        (PermissionError(13, "Permission denied"), "PermissionError: [Errno 13]"),
        (ValueError("what was typed"), "The window can't open: ValueError\n"),
    ],
)
def test_an_error_of_its_own_is_said_too_and_not_what_was_typed(boxed, monkeypatch, exc, said):
    def fails(*_):
        raise exc

    monkeypatch.setattr(start, "run_for", fails)
    assert main([]) == 1
    assert said in boxed[0] and "what was typed" not in boxed[0]


def test_a_toft_that_cannot_be_read_is_said_as_that(boxed, monkeypatch):
    """An update that stopped halfway, say: nothing of toft is read before that is caught."""
    monkeypatch.setitem(sys.modules, "toft.capture.start", None)
    assert main(["--home", "D:/toft"]) == 1
    assert "import of toft.capture.start halted" in boxed[0] and "TOFT_HOME: D:/toft" in boxed[0]


def test_an_argument_that_it_has_not_is_said(boxed):
    assert main(["--homes", "D:/toft"]) == 1
    assert "--homes" in boxed[0]


def test_in_a_terminal_an_error_of_its_own_has_its_whole_trace(monkeypatch):
    def fails(*_):
        raise ZeroDivisionError

    monkeypatch.setattr(start, "run_for", fails)
    with pytest.raises(ZeroDivisionError):
        main([])
