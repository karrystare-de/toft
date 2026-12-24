"""What the README shows runs as it is written."""

from __future__ import annotations

import json
import re
import shlex
import textwrap
from pathlib import Path
from typing import Any

import toft

README = Path(__file__).parents[1] / "README.md"


def examples(language: str) -> str:
    found = re.findall(rf"(?s)```{language}\n(.*?)```", README.read_text(encoding="utf-8"))
    return "".join(textwrap.dedent(one) for one in found)


def test_the_readme_s_python_makes_a_task_that_comes_back(s, monkeypatch):
    monkeypatch.setattr(toft, "init", lambda: s)
    names: dict[str, Any] = {}
    exec(compile(examples("python"), str(README), "exec"), names)
    assert names["left"]["due"].to_pylist() == ["2026-12-28"]


def test_the_readme_s_commands_run_one_after_the_other(cli):
    for argv in (("work", "create", "Build customer billing"), ("storage", "create", "erp")):
        assert cli(*argv)[0] == 0
    run_id, task = None, None
    for line in examples("sh").splitlines():
        toft_, *argv = shlex.split(line, comments=True)
        assert toft_ == "toft"
        given = {"RUN_ID": str(run_id), "TASK_ID": str(task)}
        code, out, err = cli(*(given.get(word, word) for word in argv))
        assert code == 0, (line, err)
        if argv[:2] == ["work", "create"]:
            task = json.loads(cli("work", "show", "@last", "--json")[1])["report"]["id"]
        if argv[0] == "work" and (found := re.search(r"undo\W+(\w{26})", out)):
            run_id = found[1]
