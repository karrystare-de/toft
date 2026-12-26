"""The commands and the Python that the README shows run as they are written, one after another."""

from __future__ import annotations

import re
import shlex
import textwrap
from pathlib import Path

from .conftest import seen
from .files import calendar, event, saved

README = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")


def test_the_python_runs(s):
    (example,) = re.findall(r"(?s)```python\n(.*?)```", README)
    exec(compile(textwrap.dedent(example), "README.md", "exec"), {"s": s})
    assert seen(s) == ["2026-12-22 22:00-00:00 Load window"]


def test_the_commands_run(cli, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for n, name in enumerate(("invitation.ics", "calendar.ics")):
        times = "DTSTART:20261224T133000Z\nDURATION:PT45M"
        saved(tmp_path, calendar(event(times, uid=str(n), title=f"From a file {n}")), name)
    lines = [
        line for block in re.findall(r"(?s)```sh\n(.*?)```", README) for line in block.split("\n")
    ]
    commands = [shlex.split(line, comments=True) for line in lines if line.strip()]
    assert len(commands) == 19
    for _, *argv in commands:
        code, _, err = cli(*argv)
        assert code == 0, (argv, err)
