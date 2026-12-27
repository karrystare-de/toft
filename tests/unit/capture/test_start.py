"""The start of the window: what it reads before it shows, and what it says when there is none."""

from __future__ import annotations

import subprocess
import sys

import pytest

from toft.capture import start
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


def test_a_level_that_is_not_there_is_refused_before_anything_shows(no_screen, capsys):
    tenant("create", "acme")
    assert start.main(["--home", str(toft_home()), "--tenant", "acmee"]) == 1
    said = capsys.readouterr().err
    assert "TENANT_NOT_FOUND" in said and "acme" in said


def test_with_no_level_it_says_how_to_make_one(no_screen, capsys):
    assert start.main(["--home", str(toft_home())]) == 1
    assert "toft tenant create" in capsys.readouterr().err
