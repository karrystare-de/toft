"""The commands and the Python that the README shows run as they are written."""

from __future__ import annotations

import json
import re
import shlex
import textwrap
from pathlib import Path

from toft_day.show import PARTS

from .conftest import new

README = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")


def test_the_python_runs(s):
    new(s, "Call Anna", due="18 Dec")
    (example,) = re.findall(r"(?s)```python\n(.*?)```", README)
    names = {"s": s}
    exec(compile(textwrap.dedent(example), "README.md", "exec"), names)
    assert names["late"] == ["Call Anna"]


def test_the_commands_run(cli):
    assert cli("docs", "archive", "no such document")[0] == 3
    report = json.loads(cli("today", "--json")[1])["report"]
    run_id = report["failures"]["runs"][0]["run_id"]
    log = json.loads(cli("docs", "daily", "--json")[1])["report"]["id"]
    text = "# Today\n\n## Plan\n\n- [ ] Read\n- [x] Call Anna\n- [ ] Write\n"
    assert cli("docs", "save", log, "--text", text)[0] == 0
    plan = json.loads(cli("today", "log", "--json")[1])["report"]["log"]["plan"]
    (key,) = [one["key"] for one in plan if one["line"] == 7]
    (block,) = re.findall(r"(?s)```sh\n(.*?)```", README)
    commands = [shlex.split(line, comments=True) for line in block.splitlines() if line.strip()]
    assert len(commands) == 6
    for _, *argv in commands:
        given = {"RUN_ID": run_id, "a3f2c1": key}
        code, out, err = cli(*(given.get(word, word) for word in argv))
        assert code == 0, (argv, err)
        run_id = (re.findall(r"undo: (\w+)", out) or [run_id])[0]


def test_it_names_each_part():
    table = README.split("| Part | What it holds")[1].split("\n\n")[0]
    assert re.findall(r"(?m)^  \| `(\w+)`", table) == list(PARTS)
