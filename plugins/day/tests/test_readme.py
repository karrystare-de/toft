"""The commands and the Python that the README shows run as they are written."""

from __future__ import annotations

import json
import os
import re
import shlex
import textwrap
from pathlib import Path

import pytest

from toft_day.show import PARTS as DAY
from toft_day.week import PARTS as WEEK

from .conftest import new

README = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")


def test_the_python_runs(s):
    new(s, "Call Anna", due="18 Dec")
    (example,) = re.findall(r"(?s)```python\n(.*?)```", README)
    names = {"s": s}
    exec(compile(textwrap.dedent(example), "README.md", "exec"), names)
    assert names["late"] == ["Call Anna"]


def test_the_commands_run(cli):
    Path(os.environ["TOFT_BACKUP_DIR"]).mkdir()  # one that was named and isn't there is an error
    assert cli("docs", "archive", "no such document")[0] == 3
    report = json.loads(cli("today", "--json")[1])["report"]
    run_id = report["failures"]["runs"][0]["run_id"]
    log = json.loads(cli("docs", "daily", "--json")[1])["report"]["id"]
    text = "# Today\n\n## Plan\n\n- [ ] Read\n- [x] Call Anna\n- [ ] Write\n"
    assert cli("docs", "save", log, "--text", text)[0] == 0
    plan = json.loads(cli("today", "log", "--json")[1])["report"]["log"]["plan"]
    (key,) = [one["key"] for one in plan if one["line"] == 7]
    of_day, of_week = re.findall(r"(?s)```sh\n(.*?)```", README)
    assert run_all(cli, of_day, run_id, a3f2c1=key) == 8
    assert cli("capture", "Not sorted")[0] == 0
    left = cli("day", "week-finish")[2]
    assert "WEEK_NOT_DECIDED" in left
    assert cli("inbox", "delete", "Not sorted")[0] == 0
    assert run_all(cli, of_week, run_id) == 5


def run_all(cli, block: str, run_id: str, **given: str) -> int:
    commands = [shlex.split(line, comments=True) for line in block.splitlines() if line.strip()]
    for _, *argv in commands:
        words = given | {"RUN_ID": run_id}
        code, out, err = cli(*(words.get(word, word) for word in argv))
        assert code == 0, (argv, err)
        run_id = (re.findall(r"undo: (\w+)", out) or [run_id])[0]
    return len(commands)


@pytest.mark.parametrize(("nth", "parts"), [(1, DAY), (2, WEEK)])
def test_it_names_each_part(nth, parts):
    table = README.split("| Part | What it holds")[nth].split("\n\n")[0]
    assert re.findall(r"(?m)^  \| `(\w+)`", table) == list(parts)
