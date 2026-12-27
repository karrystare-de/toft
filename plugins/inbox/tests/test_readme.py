"""The commands and the Python that the README shows run as they are written, and its table of
suggestions is what the rules say."""

from __future__ import annotations

import re
import shlex
import textwrap
from datetime import date
from pathlib import Path

from toft_inbox.words import suggested

from .conftest import capture, ok, waiting

README = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")


def test_the_python_runs(s):
    (example,) = re.findall(r"(?s)```python\n(.*?)```", README)
    exec(compile(textwrap.dedent(example), "README.md", "exec"), {"s": s})
    assert waiting(s) == ["Load failed with ORA-01555"]


def test_the_commands_run(cli, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("slides.pdf").write_bytes(b"%PDF-1.7 slides")
    made = {}
    for name, line in (("problem", "Load failed"), ("task", "Call Anna"), ("gone", "Call Bo")):
        code, out, _ = cli("capture", line)
        made[name] = re.findall(r"undo: (\w+)", out)[0]
        assert code == 0
    ids = [re.findall(r"id: (\w+)", cli("capture", f"Load {n} failed")[1])[0] for n in range(4)]
    goal = ("work", "initiative-create", "Oracle move", "--goal", "Off 11g")
    assert cli(*goal)[0] == 0, cli(*goal)
    lines = [
        line for block in re.findall(r"(?s)```sh\n(.*?)```", README) for line in block.split("\n")
    ]
    commands = [shlex.split(line, comments=True) for line in lines if line.strip()]
    assert len(commands) == 14
    given = iter(ids)
    last = made["task"]
    for _, *argv in commands:
        argv = [next(given) if word == "ID" else word for word in argv]
        argv = [word.replace("RUN_ID", last) for word in argv]
        code, out, err = cli(*argv)
        assert code == 0, (argv, err)
        last = (re.findall(r"undo: (\w+)", out) or [last])[0]


def test_each_suggestion_of_the_table_is_what_the_rules_say(s):
    table = README.split("| The capture | Suggested |")[1].split("\n\n")[0]
    said = [line.strip(" |").split(" | ") for line in table.splitlines()[2:]]
    monday = date(2026, 12, 21)
    for what, as_ in said:
        begins = re.findall(r"`([^`]+)`", what)
        for word in begins:
            line = f"{word} the load"
            if what.startswith(("ends", "says")) and not word.startswith("ORA"):
                line = f"The load {word}"
            found = suggested("document", "note", line, monday)
            assert found is not None and found.kind == as_, (line, found)
        if what.startswith("ends in a question"):
            found = suggested("document", "note", "Does it run?", monday)
            assert found is not None and found.kind == as_
    assert len(said) == 11 and suggested("document", "note", "Bo sits here", monday) is None
    assert capture(s, "x")["kind"] == "note" and ok(s.dispatch("inbox.list"))["captures"]
