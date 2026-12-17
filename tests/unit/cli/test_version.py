from __future__ import annotations

import tomllib
from pathlib import Path

from toft.cli import main

ROOT = Path(__file__).parents[3]


def test_version_prints_the_projects_version(capsys):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]

    assert main(["--version"]) == 0

    assert capsys.readouterr().out == f"toft {project['version']}\n"


def test_the_toft_command_runs_main():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]

    assert project["scripts"]["toft"] == "toft.cli:main"
