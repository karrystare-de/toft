"""The commands and the Python the README shows run as they are written."""

from __future__ import annotations

import io
import re
import shlex
import sys
import textwrap
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

import toft
from toft.testing import python_examples
from toft_docs.configs import DocsConfig

from .conftest import MONDAY, show
from .library import PDF, PNG, folder

README = Path(__file__).parents[1] / "README.md"


def test_the_readme_s_examples_make_documents_and_a_library_file(s, monkeypatch, tmp_path):
    monkeypatch.setattr(toft, "init", lambda: s)
    monkeypatch.chdir(tmp_path)
    Path("slides.pdf").write_bytes(PDF)
    names: dict[str, Any] = {}
    examples = re.findall(r"(?s)```python\n(.*?)```", README.read_text(encoding="utf-8"))
    assert len(examples) == 2
    for example in examples:
        exec(compile(textwrap.dedent(example), str(README), "exec"), names)
    assert show(s, "What I learned")["text"] == "From the talk:\n\n![[slides.pdf]]\n"
    assert "-Topics are named by domain." in names["diff"]
    assert "+Topics are named by domain and event." in names["diff"]
    assert show(s, "Kafka naming")["kind"] == "decision"


def commands(block: int, more_than: int) -> list[str]:
    """The lines of one of the README's blocks of commands: documents, templates, what is
    missing of one, a task of a line, what waits, the daily log, designs, a project of one, and
    the library."""
    blocks = re.findall(r"(?s)```sh\n(.*?)```", README.read_text(encoding="utf-8"))
    assert len(blocks) == 9
    lines = [line.strip() for line in blocks[block].strip().splitlines()]
    assert len(lines) > more_than and all("toft " in line for line in lines)
    return lines


@pytest.fixture
def editor(monkeypatch, tmp_path) -> None:
    """An editor that types a word at the end."""
    editor = tmp_path / "editor.py"
    editor.write_text("import sys\nopen(sys.argv[1], 'a').write('typed')\n", encoding="utf-8")
    monkeypatch.setenv("VISUAL", f'"{sys.executable}" "{editor}"')
    monkeypatch.setattr("toft_docs.editing.at_terminal", lambda: True)


def test_each_command_the_readme_shows_runs(cli, editor, monkeypatch, tmp_path):
    text, lines = README.read_text(encoding="utf-8"), commands(0, 12)
    said = [part for line in lines for part in line.split("#")[1:] if "toft " in part]
    others = re.findall(r"`(toft [^`]+ [^`]+ [^`]+)`", " ".join(text.split()))
    monkeypatch.chdir(tmp_path)
    Path("kafka.md").write_text("Topics: domain.event, and the reload hours\n", encoding="utf-8")
    for line in [*lines, *(part[part.index("toft ") :] for part in said), *others]:
        first, _, piped = line.partition(" | ")
        if piped:
            data = Path(shlex.split(first)[1]).read_bytes()
            monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data)))
        words = shlex.split(piped or first, comments=True)
        assert words[0] == "toft"
        code, out, err = cli(*words[1:])
        assert code == 0, (line, out, err)


def test_each_command_the_readme_shows_of_the_templates_runs(cli, monkeypatch, tmp_path):
    mine = ("docs", "template-save", "decision", "--text", "## Mine\n", "--tenant", "personal")
    assert cli(*mine)[0] == 0
    assert cli("work", "initiative-create", "Billing", "--goal", "Off the old one")[0] == 0
    for line in commands(1, 7):
        first, _, piped = line.partition(" | ")
        if piped:
            text = b"# {{title}}\n\nFor {{initiative}}, {{date}}\n\n## Why\n"
            monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(text)))
        code, out, err = cli(*shlex.split(piped or first, comments=True)[1:])
        assert code == 0, (line, out, err)
    assert cli("docs", "show", "Late orders")[1].count("## Mine") == 1


def test_each_command_the_readme_shows_of_missing_sections_runs(cli):
    template = "## Context\n\n## Risks\n\n## Decision\n"
    assert cli("docs", "template-save", "decision", "--text", template)[0] == 0
    asks = ("--kind", "decision", "--text", "## Decision\n")
    assert cli("docs", "new", "Late orders", *asks)[0] == 0
    for line in commands(2, 2):
        code, out, err = cli(*shlex.split(line, comments=True)[1:])
        assert code == 0, (line, out, err)
    has = re.findall(r"## (\w+)", cli("docs", "show", "Late orders")[1])
    assert has == ["Context", "Risks", "Decision"]


def test_each_command_the_readme_shows_of_a_line_that_becomes_a_task_runs(cli):
    line = "- [ ] Ask the DBA fri !high #oracle"
    assert cli("docs", "new", "Load plan", "--text", f"## Steps\n\n{line}\n")[0] == 0
    for one in commands(3, 2):
        code, out, err = cli(*shlex.split(one, comments=True)[1:])
        assert code == 0, (one, out, err)
    assert f"{line} [[task:Ask the DBA|task]]\n" in cli("docs", "show", "Load plan")[1]


def test_each_command_the_readme_shows_of_what_waits_runs(cli):
    asks = "## Context\n" + "\n" * 8 + "## Open questions\n\n- [ ] Who owns it?\n"
    assert cli("docs", "new", "Kafka naming", "--text", asks)[0] == 0
    assert cli("docs", "new", "Load the rates", "--kind", "runbook")[0] == 0
    for line in commands(4, 3):
        code, out, err = cli(*shlex.split(line, comments=True)[1:])
        assert code == 0, (line, out, err)
    assert "- [x] Who owns it?" in cli("docs", "show", "Kafka naming")[1]


def test_each_command_the_readme_shows_of_the_daily_log_runs(cli, on, editor):
    on(MONDAY - timedelta(days=1))  # its yesterday
    assert cli("docs", "daily")[0] == 0
    text = "## Plan\n\n- [ ] Ask Ana\n\n## Log\n\n- [ ] Read the grants\n"
    assert cli("docs", "save", "Daily log 2026-12-13", "--text", text)[0] == 0
    on(MONDAY)
    run_id = ""
    for line in commands(5, 8):
        words = shlex.split(line.replace("RUN_ID", run_id), comments=True)
        code, out, err = cli(*words[1:])
        assert code == 0, (line, out, err)
        if undo := re.search(r"(?m)^undo: (\S+)$", out):
            run_id = undo[1]
    assert run_id


def test_each_command_the_readme_shows_of_the_designs_runs(cli):
    assert cli("docs", "new", "An idea of mine", "--kind", "idea")[0] == 0
    for line in commands(6, 9):
        code, out, err = cli(*shlex.split(line, comments=True)[1:])
        assert code == 0, (line, out, err)
        if "docs new" in line:
            assert cli("docs", "save", shlex.split(line)[3], "--text", "Another text.")[0] == 0


def test_each_command_the_readme_shows_of_starting_a_project_runs(cli):
    text = "## Open questions\n\n- [ ] UTC or the source's time?\n- [ ] How late can a day be?\n"
    given = ("--template", "data pipeline", "--text", text)
    assert cli("docs", "new", "Orders pipeline", *given)[0] == 0
    assert cli("docs", "new", "My notes on SCN", "--tenant", "personal")[0] == 0
    mine = "personal:My notes on SCN"
    assert cli("artifacts", "link", "Orders pipeline", "references", mine)[0] == 0
    run_id = ""
    for line in commands(7, 4):
        words = shlex.split(line.replace("RUN_ID", run_id), comments=True)
        code, out, err = cli(*words[1:])
        assert code == 0, (line, out, err)
        if undo := re.search(r"(?m)^undo: (\S+)$", out):
            run_id = undo[1]
    assert run_id


def test_each_command_the_readme_shows_of_the_library_runs(cli, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name, data in {"slides.pdf": PDF, "copies/slides.pdf": PDF, "scans/map.png": PNG}.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_bytes(data)
    assert cli("docs", "new", "Kafka naming")[0] == 0
    for line in commands(8, 8):
        if "put-back" in line:  # what it is for: its stored file is gone
            next(folder("acme").rglob("slides.pdf")).unlink()
        for one in [line, *(part for part in line.split("#")[1:] if "toft " in part)]:
            command = one[one.index("toft ") :].replace("D:/", f"{tmp_path.as_posix()}/")
            words = shlex.split(command, comments=True)
            code, out, err = cli(*words[1:])
            assert code == 0, (one, out, err)
    assert not (tmp_path / "scans/map.png").exists()


def test_the_readme_s_config_is_one_toft_takes(s):
    inits = python_examples(README)
    assert len(inits) == 2
    for init in inits:
        with eval(init, {"toft": toft, "DocsConfig": DocsConfig}) as session:
            assert "docs" in session.groups
