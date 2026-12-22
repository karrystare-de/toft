"""Main's dependency rules, read from the root `pyproject.toml` and `uv.lock`."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

ROOT = Path(__file__).parents[3]
BASE = {"pyarrow", "tzdata"}
DRIVERS = {"oracledb", "psycopg", "paramiko", "exchangelib"}
# tzdata is versioned by date (2024.1), so a cap on the next major would block new zone data.
NO_CAP = {"tzdata"}


def next_major(version: Version) -> Version:
    """The first release a cap on the next major leaves out: 27 after 26.0.1, and 0.18 after
    0.17.7 (a 0.x release may break on its minor)."""
    if version.major == 0:
        return Version(f"0.{version.minor + 1}")
    return Version(str(version.major + 1))


def broken_rules(pyproject: dict, locked: Mapping[str, str]) -> list[str]:
    """Each way `pyproject` breaks main's dependency rules, given the versions `uv.lock`
    holds, as a message saying how to fix it."""
    project = pyproject["project"]
    base = [Requirement(r) for r in project.get("dependencies", [])]
    extras = [
        Requirement(r) for rs in project.get("optional-dependencies", {}).values() for r in rs
    ]
    groups = [
        Requirement(r)
        for rs in pyproject.get("dependency-groups", {}).values()
        for r in rs
        if isinstance(r, str)  # not an {include-group = ...} table
    ]
    build = [Requirement(r) for r in pyproject.get("build-system", {}).get("requires", [])]
    locked = {canonicalize_name(name): version for name, version in locked.items()}
    sources = pyproject.get("tool", {}).get("uv", {}).get("sources", {})
    # a workspace plugin comes from beside main: a lower bound, no cap (plugins/README.md)
    workspace = {canonicalize_name(n) for n, s in sources.items() if s.get("workspace")}

    problems = []
    named = {canonicalize_name(req.name): req for req in base}
    problems += [f"{n}: not a base dependency; move it to an extra" for n in named if n not in BASE]
    if "pyarrow" not in named:
        problems.append("pyarrow: missing from the base dependencies")
    elif named["pyarrow"].marker is not None:
        problems.append("pyarrow: drop its marker; every system needs it")
    if "tzdata" not in named:
        problems.append("tzdata: missing from the base dependencies (Windows only)")
    elif str(named["tzdata"].marker) != 'sys_platform == "win32"':
        problems.append("tzdata: add the marker sys_platform == 'win32'")

    for req in base + extras + groups + build:
        name = canonicalize_name(req.name)
        if name in DRIVERS:
            problems.append(f"{name}: a driver belongs in a plugin's extra")
        caps = [Version(spec.version) for spec in req.specifier if spec.operator == "<"]
        if not any(spec.operator == ">=" for spec in req.specifier):
            problems.append(f"{name}: add a lower bound")
        elif name in workspace:
            if caps:
                problems.append(
                    f"{name}: drop its cap; a workspace plugin takes a lower bound only"
                )
        elif name in NO_CAP:
            continue
        elif not caps:
            problems.append(f"{name}: cap it on the next major")
        elif name in locked and caps[0] != next_major(Version(locked[name])):
            problems.append(
                f"{name}: cap it on the next major (<{next_major(Version(locked[name]))})"
            )
    return problems


def test_the_rules_name_what_breaks_them():
    pyproject = {
        "project": {
            "dependencies": ["pyarrow>=17,<27; sys_platform == 'linux'", "requests>=2,<3"],
            "optional-dependencies": {"main": ["duckdb", "oracledb>=2,<3"]},
        },
        "dependency-groups": {"dev": ["pytest>=8,<100"]},
        "build-system": {"requires": ["hatchling"]},
    }
    locked = {"pyarrow": "26.0.1", "requests": "2.32.0", "oracledb": "2.5.1", "pytest": "9.2.0"}

    assert broken_rules(pyproject, locked) == [
        "requests: not a base dependency; move it to an extra",
        "pyarrow: drop its marker; every system needs it",
        "tzdata: missing from the base dependencies (Windows only)",
        "duckdb: add a lower bound",
        "oracledb: a driver belongs in a plugin's extra",
        "pytest: cap it on the next major (<10)",
        "hatchling: add a lower bound",
    ]


def test_tzdata_is_windows_only_and_needs_no_cap():
    pyproject = {"project": {"dependencies": ["pyarrow>=17,<27", "tzdata>=2024.1"]}}

    assert broken_rules(pyproject, {"pyarrow": "26.0.1", "tzdata": "2026.6"}) == [
        "tzdata: add the marker sys_platform == 'win32'",
    ]


def test_a_workspace_plugin_takes_a_lower_bound_only():
    """A first-party plugin main installs comes from the workspace beside it
    (`[tool.uv.sources]`), so it takes a lower bound and no cap, as a plugin takes toft."""
    pyproject = {
        "project": {
            "dependencies": ["pyarrow>=17,<27", "tzdata>=2024.1; sys_platform == 'win32'"],
            "optional-dependencies": {"main": ["toft-dataset>=0.1", "toft-files"]},
        },
        "tool": {"uv": {"sources": {"toft-dataset": {"workspace": True}}}},
    }
    locked = {"pyarrow": "26.0.1", "toft-dataset": "0.1.0", "toft-files": "0.1.0"}

    # toft-files is no workspace source here: the rule for any dependency
    assert broken_rules(pyproject, locked) == ["toft-files: add a lower bound"]
    pyproject["project"]["optional-dependencies"]["main"] = ["toft-dataset>=0.1,<0.2"]
    assert broken_rules(pyproject, locked) == [
        "toft-dataset: drop its cap; a workspace plugin takes a lower bound only"
    ]


def test_mains_dependencies_follow_the_rules():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = {p["name"]: p["version"] for p in lock["package"] if "version" in p}

    assert broken_rules(pyproject, locked) == []


def differing_bounds(main: dict, plugins: Mapping[str, dict]) -> list[str]:
    """Each package a plugin's extra bounds unlike main does (its base or an extra): one
    bound for each, so main and the runtimes that install the plugin's feature agree."""
    project = main["project"]
    mains = [*project.get("dependencies", [])]
    mains += [r for rs in project.get("optional-dependencies", {}).values() for r in rs]
    bound = {canonicalize_name(Requirement(r).name): Requirement(r).specifier for r in mains}
    problems = []
    for plugin, pyproject in sorted(plugins.items()):
        extras = pyproject["project"].get("optional-dependencies", {})
        for extra, reqs in extras.items():
            for req in map(Requirement, reqs):
                name = canonicalize_name(req.name)
                if name in bound and req.specifier != bound[name]:
                    problems.append(
                        f"{name}: {plugin}'s {extra} extra says {req.specifier}, main says "
                        f"{bound[name]}; give both one bound"
                    )
    return problems


def test_differing_bounds_names_each_package_bounded_twice():
    main = {
        "project": {
            "dependencies": ["pyarrow>=17,<27"],
            "optional-dependencies": {"main": ["deltalake>=1.7,<2"]},
        }
    }
    plugin = {"project": {"optional-dependencies": {"run": ["pyarrow>=18,<27", "duckdb>=2,<3"]}}}
    assert differing_bounds(main, {"dataset": plugin}) == [
        "pyarrow: dataset's run extra says <27,>=18, main says <27,>=17; give both one bound"
    ]


def test_main_and_its_first_party_plugins_bound_each_package_alike():
    def read(path: Path) -> dict:
        return tomllib.loads(path.read_text(encoding="utf-8"))

    main = read(ROOT / "pyproject.toml")
    sources = main["tool"]["uv"]["sources"]
    plugins = {
        folder.name: read(folder / "pyproject.toml")
        for folder in sorted((ROOT / "plugins").iterdir())
        if f"toft-{folder.name}" in sources
    }
    assert "dataset" in plugins  # deltalake and pyarrow: main's and the dataset feature's
    assert differing_bounds(main, plugins) == []


def test_main_reads_writes_and_queries_lakes_itself_so_its_main_extra_has_their_drivers():
    """ADR 0004: main runs dataset's reads, writes and SQL fetches, so deltalake and duckdb
    are in main's `main` extra by their own names (each bounded as the plugin's `run` extra
    bounds it: the test above); the plugin is named bare, so its other drivers stay in its
    `run` extra. DuckDB 1.1 has no allowed_directories, and DuckDB 1 no to_arrow_reader."""
    main = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    named = {r.name: r for r in map(Requirement, main["project"]["optional-dependencies"]["main"])}
    assert {"deltalake", "duckdb", "toft-dataset"} <= set(named)
    assert named["toft-dataset"].extras == set()
    assert str(named["duckdb"].specifier) == "<3,>=2.0"
