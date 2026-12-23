"""Main's and every plugin's dependency rules, read from their `pyproject.toml` and
`uv.lock`."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

from toft.core.checkout import kit_projects
from toft.modules import FIRST_PARTY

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
        if name == canonicalize_name(project.get("name", "")):
            continue  # its own extras, by name: each is bounded where it is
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
    """Each package a plugin's extra bounds unlike where it is first bounded (main's base or
    an extra, else the first plugin's extra, by name): one bound for each, so main and the
    runtimes that install any plugin's feature agree."""
    project = main["project"]
    mains = [*project.get("dependencies", [])]
    mains += [r for rs in project.get("optional-dependencies", {}).values() for r in rs]
    first = {
        canonicalize_name(Requirement(r).name): ("main", Requirement(r).specifier) for r in mains
    }
    problems = []
    for plugin, pyproject in sorted(plugins.items()):
        own = canonicalize_name(pyproject["project"].get("name", ""))
        extras = pyproject["project"].get("optional-dependencies", {})
        for extra, reqs in extras.items():
            for req in map(Requirement, reqs):
                name = canonicalize_name(req.name)
                if name == own:  # one of the plugin's own extras, bounded where it is
                    continue
                where, bound = first.setdefault(name, (f"{plugin}'s {extra} extra", req.specifier))
                if req.specifier != bound:
                    problems.append(
                        f"{name}: {plugin}'s {extra} extra says {req.specifier}, {where} says "
                        f"{bound}; give both one bound"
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


def test_differing_bounds_names_a_package_two_plugins_bound_unlike():
    """duckdb is in dataset's and pipeline's run extras: a runtime with both features gets
    one duckdb, so both name the same bound."""
    main = {"project": {"dependencies": ["pyarrow>=17,<27"]}}
    dataset = {"project": {"optional-dependencies": {"run": ["duckdb>=2.0,<3"]}}}
    pipeline = {"project": {"optional-dependencies": {"run": ["duckdb>=1.1,<3"]}}}
    assert differing_bounds(main, {"dataset": dataset, "pipeline": pipeline}) == [
        "duckdb: pipeline's run extra says <3,>=1.1, dataset's run extra says <3,>=2.0; "
        "give both one bound"
    ]
    pipeline["project"]["optional-dependencies"]["run"] = ["duckdb>=2.0,<3"]
    assert differing_bounds(main, {"dataset": dataset, "pipeline": pipeline}) == []


def test_main_and_its_first_party_plugins_bound_each_package_alike():
    def read(path: Path) -> dict:
        return tomllib.loads(path.read_text(encoding="utf-8"))

    main = read(ROOT / "pyproject.toml")
    sources = main["tool"]["uv"]["sources"]
    plugins = {
        folder.name: own_extras(folder)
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


def own_extras(folder: Path) -> dict:
    """The plugin's pyproject.toml without the extras of the toolkit's kits: a kit bounds its
    own packages (the kit contract holds it to a lower bound and a cap), many kits name one
    package, and scripts/gen_kit_extras.py copies them (test_kit_extras.py)."""
    pyproject = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    if folder.name == "toolkit":
        extras = pyproject["project"]["optional-dependencies"]
        for kit in kit_projects(ROOT):
            del extras[kit.name]
    return pyproject


def test_all_names_every_feature_of_every_plugin_and_no_kits():
    """`uv sync --all-packages --extra all` is how a checkout is set up: every plugin's
    packages and main's, and none of what only a kit needs."""
    main = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = main["project"]["optional-dependencies"]
    named = {r.name: r.extras for r in map(Requirement, extras["all"])}

    assert named.pop("toft") == set(extras) - {"all"}
    assert named == {
        f"toft-{name}": set(own_extras(ROOT / "plugins" / name)["project"]["optional-dependencies"])
        for name in FIRST_PARTY
    }


def plugin_bounds(plugins: Mapping[str, dict], locked: Mapping[str, str]) -> list[str]:
    """Each way a plugin's extras break the rules main's follow: a package needs a lower
    bound and a cap on the next major of the version locked, and is bounded in one extra of
    the plugin only (another extra names that one: `toft-files[xml]`)."""
    locked = {canonicalize_name(name): version for name, version in locked.items()}
    problems = []
    for plugin, pyproject in sorted(plugins.items()):
        own = canonicalize_name(pyproject["project"]["name"])
        seen: dict[str, str] = {}
        for extra, reqs in pyproject["project"].get("optional-dependencies", {}).items():
            for req in map(Requirement, reqs):
                name = canonicalize_name(req.name)
                if name == own:  # one of the plugin's own extras, bounded where it is
                    continue
                if name in seen:
                    problems.append(
                        f"{name}: {plugin} bounds it in its {seen[name]} and {extra} extras; "
                        f"bound it in one, and name that extra in the other "
                        f"({own}[{seen[name]}])"
                    )
                seen.setdefault(name, extra)
                caps = [Version(s.version) for s in req.specifier if s.operator == "<"]
                if not any(s.operator == ">=" for s in req.specifier):
                    problems.append(f"{name}: {plugin}'s {extra} extra needs a lower bound")
                elif name in locked and caps[:1] != [next_major(Version(locked[name]))]:
                    problems.append(
                        f"{name}: {plugin}'s {extra} extra should cap it on the next major "
                        f"(<{next_major(Version(locked[name]))})"
                    )
    return problems


def test_plugin_bounds_names_a_package_bounded_twice_or_capped_past_its_next_major():
    plugin = {
        "project": {
            "name": "toft-files",
            "optional-dependencies": {
                "excel": ["openpyxl>=3.1,<4", "defusedxml>=0.7,<1"],
                "xml": ["defusedxml>=0.7,<1"],
                "pdf": ["pypdf", "toft-files[xml]"],
            },
        }
    }
    assert plugin_bounds({"files": plugin}, {"defusedxml": "0.7.1", "openpyxl": "3.1.5"}) == [
        "defusedxml: files's excel extra should cap it on the next major (<0.8)",
        "defusedxml: files bounds it in its excel and xml extras; bound it in one, and name "
        "that extra in the other (toft-files[excel])",
        "defusedxml: files's xml extra should cap it on the next major (<0.8)",
        "pypdf: files's pdf extra needs a lower bound",
    ]


def test_every_plugin_bounds_its_extras_by_the_rules():
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = {p["name"]: p["version"] for p in lock["package"] if "version" in p}
    plugins = {
        folder.name: own_extras(folder)
        for folder in sorted((ROOT / "plugins").iterdir())
        if (folder / "pyproject.toml").is_file()
    }
    assert {"dataset", "files", "pipeline"} <= set(plugins)
    assert plugin_bounds(plugins, locked) == []
