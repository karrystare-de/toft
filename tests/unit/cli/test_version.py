from __future__ import annotations

import tomllib
from pathlib import Path

from toft.cli import main

ROOT = Path(__file__).parents[3]


def test_version_prints_the_projects_version(capsys):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]

    assert main(["--version"]) == 0

    assert capsys.readouterr().out == f"toft {project['version']}\n"


def test_toft_alone_prints_its_help(capsys):
    assert main([]) == 0

    out = capsys.readouterr().out
    assert out.startswith("usage: toft")
    assert "--version" in out
