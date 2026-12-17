"""Main's dependency rules, read from the root `pyproject.toml`."""

from __future__ import annotations

import tomllib
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).parents[3]
BASE = {"pyarrow", "tzdata"}
DRIVERS = {"oracledb", "psycopg", "paramiko", "exchangelib"}
# tzdata is versioned by date (2024.1), so a cap on the next major would block new zone data.
NO_CAP = {"tzdata"}
WINDOWS_ONLY = {"tzdata"}


def broken_rules(project: dict) -> list[str]:
    """Each way `project` breaks main's dependency rules, as a message saying how to fix it."""
    base = [Requirement(r) for r in project.get("dependencies", [])]
    extras = [
        Requirement(r) for reqs in project.get("optional-dependencies", {}).values() for r in reqs
    ]
    problems = []
    for req in base:
        if req.name not in BASE:
            problems.append(f"{req.name}: not a base dependency; move it to an extra")
        elif req.name in WINDOWS_ONLY and str(req.marker) != 'sys_platform == "win32"':
            problems.append(f"{req.name}: add the marker sys_platform == 'win32'")
    for req in base + extras:
        if req.name in DRIVERS:
            problems.append(f"{req.name}: a driver belongs in a plugin's extra")
        operators = {spec.operator for spec in req.specifier}
        if ">=" not in operators:
            problems.append(f"{req.name}: add a lower bound")
        elif req.name not in NO_CAP and "<" not in operators:
            problems.append(f"{req.name}: cap it on the next major")
    return problems


def test_mains_dependencies_follow_the_rules():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]

    assert broken_rules(project) == []


def test_the_rules_name_what_breaks_them():
    project = {
        "dependencies": ["pyarrow>=17", "tzdata>=2024.1", "requests>=2,<3"],
        "optional-dependencies": {"main": ["duckdb", "oracledb>=2,<3"], "notebook": ["x>=1,<2"]},
    }

    assert broken_rules(project) == [
        "tzdata: add the marker sys_platform == 'win32'",
        "requests: not a base dependency; move it to an extra",
        "pyarrow: cap it on the next major",
        "duckdb: add a lower bound",
        "oracledb: a driver belongs in a plugin's extra",
    ]
