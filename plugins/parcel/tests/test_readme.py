"""The commands and the Python that the README shows run as they are written, from one computer to
another; what it says a take calls things is what the code calls them; and the design's table names
tests that are there."""

from __future__ import annotations

import getpass
import re
import shlex
import textwrap
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from toft.dispatch.carried import Comes
from toft.session import Session
from toft.testing import inline_session, make_tenants

from .conftest import MODULES, PASSWORD, Computer, note, ok

HERE = Path(__file__).parent
README = (HERE.parent / "README.md").read_text(encoding="utf-8")
DESIGN = HERE.parents[2] / "docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md"


def blocks(language: str) -> list[str]:
    return [textwrap.dedent(b) for b in re.findall(rf"(?s)```{language}\n(.*?)```", README)]


def at(computer: Computer, do: Callable[[Session], Any]) -> Any:
    """What `do` gives in the tenant that the command line of the tests is in, at a computer."""
    computer.monkeypatch.setenv("TOFT_HOME", str(computer.home))
    if not computer.home.is_dir():
        make_tenants("acme")
    with inline_session("acme", modules=MODULES) as session:
        return do(session)


def typed(monkeypatch: pytest.MonkeyPatch, asked: list[str], *answers: str) -> None:
    left = list(answers)
    monkeypatch.setattr(getpass, "getpass", lambda p="": asked.append(p) or left.pop(0))


def test_the_commands_run_from_one_computer_to_the_other(cli, work, home, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    doc = at(work, lambda s: note(s, "Kafka naming"))
    at(home, lambda s: None)
    asked: list[str] = []
    ran = 0
    for computer, block in zip((work, home), blocks("sh"), strict=True):
        monkeypatch.setenv("TOFT_HOME", str(computer.home))
        for line in block.splitlines():
            program, *argv = shlex.split(line, comments=True)
            if program == "mkdir":
                Path(*argv).mkdir()
                continue
            typed(monkeypatch, asked, *([PASSWORD] * 2 if "--password" in argv else [""]))
            (sealed,) = [one.name for one in Path("sent").glob("*.toft")] or ["none yet"]
            argv = [word.replace("parcel-DATE.toft", sealed) for word in argv]
            code, out, err = cli(*argv, tty=True)
            assert code == 0, (line, out + err)
            ran += 1
    assert ran == 7 and len(asked) == 1 + 2 + 1 + 2  # the plain one's Enter, one twice, four once
    status = at(home, lambda s: ok(s.dispatch("docs.show", doc=doc)).report["status"])
    assert status == "trashed"


def test_the_python_runs(s, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("sent").mkdir()
    note(s, "Kafka naming")
    monkeypatch.setattr(getpass, "getpass", lambda p="": PASSWORD)
    (example,) = blocks("python")
    names = {"s": s}
    exec(compile(example, "README.md", "exec"), names)
    assert Path(names["sent"].file).is_file()


def test_each_word_for_what_becomes_of_a_thing_is_told():
    table = README.split("| `comes` | What it means |")[1].split("\n\n")[0]
    assert set(re.findall(r"(?m)^\s*\| `(\w+)` \|", table)) == {*Comes, "personal", "trash"}


def test_the_designs_table_names_tests_that_are_there():
    rows = DESIGN.read_text(encoding="utf-8").split("| Someone | Is stopped by |")[1]
    named = re.findall(r"`(test_\w+)`", rows.split("\n\n")[0])
    there = "".join((HERE / one).read_text("utf-8") for one in ("test_sealed.py", "test_export.py"))
    assert len(named) == 6 and [one for one in named if f"def {one}(" not in there] == []
