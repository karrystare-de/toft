"""`toft capture --window` and `--shortcut`, beside the operation that the word stands for. Neither
a window nor a shortcut is made here (`tests/unit/capture` does, apart from anybody's screen)."""

from __future__ import annotations

import json
import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pytest

from toft import modules
from toft.__main__ import main
from toft.capture import shortcut
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import last_worked, toft_home
from toft.dispatch import ModuleSpec

cli_main = import_module("toft.cli.main")  # the package has the function of that name


@pytest.fixture
def specs() -> tuple[ModuleSpec, ...]:
    """Every module: the tests beside these run without the plugins."""
    return modules.MODULES


@pytest.fixture
def shown(monkeypatch) -> list[tuple[Path, str | None]]:
    """The windows that were asked for, instead of showing one."""
    asked: list[tuple[Path, str | None]] = []

    def run(home: Path, level: str | None = None, specs: object = None) -> bool:
        asked.append((home, level))
        return len(asked) == 1

    monkeypatch.setattr("toft.capture.start.run", run)
    return asked


@pytest.fixture
def made(monkeypatch) -> list[tuple]:
    asked: list[tuple] = []

    def make(home: Path, key: str = "", *, dry_run: bool = False) -> shortcut.Shortcut:
        asked.append(("make", home, key, dry_run))
        return shortcut.Shortcut(Path("Programs/toft.lnk"), shortcut.read_key(key), "pythonw -m")

    def remove(home: Path, *, dry_run: bool = False) -> shortcut.Shortcut:
        asked.append(("remove", home, dry_run))
        return shortcut.Shortcut(Path("Programs/toft.lnk"), "Ctrl+Alt+J", "pythonw -m")

    monkeypatch.setattr(shortcut, "make", make)
    monkeypatch.setattr(shortcut, "remove", remove)
    return asked


@pytest.mark.parametrize(
    ("words", "level"),
    [
        (["capture", "--window"], None),
        (["capture", "--window", "--tenant", "acme"], "acme"),
        (["--tenant", "acme", "capture", "--window"], "acme"),
        (["capture", "--window", "--json"], None),
    ],
)
def test_the_window_opens_in_the_level_that_is_named(shown, capsys, words, level):
    assert main(words) == 0
    assert shown == [(toft_home(), level)]
    said = capsys.readouterr().out
    if "--json" in words:
        assert json.loads(said)["report"] == {"window": "closed"}
    else:
        assert said == ""
        assert main(words) == 0
        assert "It was open already" in capsys.readouterr().out


def test_the_window_captures_with_the_modules_of_its_command(monkeypatch, specs):
    given: list[object] = []
    monkeypatch.setattr("toft.capture.start.run", lambda home, level, its: given.append(its))
    some = tuple(spec for spec in specs if spec.name != "day")
    assert cli_main.main(["capture", "--window"], some) == 0
    assert given == [some]


def test_what_is_typed_most_is_not_kept_waiting_by_the_cli():
    """The window shows in a second, and the CLI alone takes longer than that to read."""
    code = (
        "import sys, toft.__main__ as m, toft.capture.start as s;"
        "s.run = lambda home, level: True;"
        "code = m.main(['capture', '--window']);"
        "print(code, *(one for one in ('toft.cli', 'toft.session') if one in sys.modules))"
    )
    ran = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=True
    )
    assert ran.stdout.split() == ["0"]


@pytest.mark.parametrize("quick", [True, False])
def test_what_it_refuses_is_said_as_by_any_command(monkeypatch, capsys, quick):
    def run(home: Path, level: str | None = None, specs: object = None) -> bool:
        raise HandlerError(ErrorCategory.UNSUPPORTED, "NO_WINDOW", "there is no screen", "Type it.")

    monkeypatch.setattr("toft.capture.start.run", run)
    assert main(["capture", "--window", *([] if quick else ["--json"])]) != 0
    said = capsys.readouterr()
    assert "NO_WINDOW" in (said.err if quick else said.out)


@pytest.mark.parametrize(
    ("words", "why"),
    [
        (["--window", "--shortcut"], "two commands"),
        (["--window", "Call Anna"], "--window takes no TEXT"),
        (["--window", "--kind", "task"], "--window takes no --kind"),
        (["--window", "--environment", "dev"], "--window takes no --environment"),
        (["--shortcut", "K", "Call Anna"], "--shortcut takes no TEXT"),
        (["--shortcut", "--tenant", "acme"], "--shortcut takes no --tenant"),
        (["--dry-run"], "--dry-run goes with --shortcut"),
        (["Call Anna", "--dry-run"], "--dry-run goes with --shortcut"),
        (["--shortcut", "Ctrl+Alt+Space"], "a letter or a number"),
    ],
)
def test_what_does_not_go_together_is_refused(shown, monkeypatch, capsys, words, why):
    monkeypatch.setattr(shortcut, "_write", lambda *_: pytest.fail("it wrote a shortcut"))
    assert main(["capture", *words]) == 2
    assert why in capsys.readouterr().err
    assert shown == []


def test_a_shortcut_is_made_with_the_key_that_is_offered_or_given(made, capsys):
    assert main(["capture", "--shortcut"]) == 0
    said = capsys.readouterr().out
    assert "Ctrl+Alt+J opens the capture window now" in said
    assert "toft capture --shortcut remove" in said
    assert main(["capture", "--shortcut", "k", "--dry-run", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)["report"]
    assert (report["key"], report["made"], report["dry_run"]) == ("Ctrl+Alt+K", False, True)
    assert made == [("make", toft_home(), "Ctrl+Alt+J", False), ("make", toft_home(), "k", True)]


def test_a_shortcut_is_taken_away(made, capsys):
    assert main(["capture", "--shortcut", "remove"]) == 0
    assert "Took away the shortcut toft." in capsys.readouterr().out
    assert made == [("remove", toft_home(), False)]


def help_of(*words: str, capsys) -> str:
    assert main([*words, "--help"]) == 0
    return capsys.readouterr().out


def test_help_and_tab_know_them(run, capsys):
    out = help_of("capture", capsys=capsys)
    assert "--window" in out and "--shortcut [KEY]" in out and "TEXT" in out
    assert {"--window", "--shortcut", "--kind"} <= set(run("_complete", "capture", "--")[1].split())
    assert run("_complete", "capture", "--shortcut", "")[1].split() == ["Ctrl+Alt+J", "remove"]
    # the operation itself is as it was
    assert "--window" not in help_of("inbox", "capture", capsys=capsys)


def test_a_command_at_a_terminal_notes_its_level_and_a_script_does_not(run, acme, no_tty):
    assert run("--tenant", "acme", "sessions", "list")[0] == 0
    assert last_worked(toft_home()) == ()


def test_a_command_in_a_console_that_nobody_sees_notes_no_level(run, acme, tty, monkeypatch):
    monkeypatch.setattr("toft.cli.prompts.is_seen", lambda: False)
    assert run("--tenant", "acme", "sessions", "list")[0] == 0
    assert last_worked(toft_home()) == ()


def test_a_command_that_somebody_types_notes_its_level(run, acme, tty):
    assert run("--tenant", "acme", "sessions", "list", "--json")[0] == 0  # what a script reads
    assert last_worked(toft_home()) == ()
    assert run("--tenant", "acme", "sessions", "list")[0] == 0
    assert last_worked(toft_home()) == ("acme",)
