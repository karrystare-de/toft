"""How the db plugin is installed: main's `main` extra and FIRST_PARTY, its features (the
drivers a runtime gets, one platform at a time), and its light part with no driver."""

from __future__ import annotations

import tomllib
from pathlib import Path

from packaging.requirements import Requirement

import toft_db
from toft import modules
from toft_db.configs import OracleConfig, PostgresConfig, SqliteConfig

ROOT = Path(__file__).parents[3]
PLUGIN = Path(__file__).parents[1]  # plugins/db/


def _project(path: Path) -> dict:
    return tomllib.loads((path / "pyproject.toml").read_text(encoding="utf-8"))


def test_main_installs_the_plugin_with_its_main_extra_and_a_lower_bound_only():
    root = _project(ROOT)
    (pin,) = [r for r in root["project"]["optional-dependencies"]["main"] if "toft-db" in r]
    assert str(Requirement(pin).specifier) == ">=0.1"  # from the workspace: no cap
    assert root["tool"]["uv"]["sources"]["toft-db"] == {"workspace": True}
    assert "toft-db" not in str(root["project"]["dependencies"])  # never a base one
    assert "db" in modules.FIRST_PARTY
    main = " ".join(root["project"]["optional-dependencies"]["main"])
    assert "oracledb" not in main and "psycopg" not in main  # a driver's bounds: the plugin's


def test_each_platform_is_a_feature_with_its_own_driver():
    plugin = _project(PLUGIN)
    assert plugin["project"]["dependencies"] == ["toft"]  # the light part needs toft alone
    extras = {
        name: sorted(Requirement(r).name for r in reqs)
        for name, reqs in plugin["project"]["optional-dependencies"].items()
    }
    assert extras == {
        "run": ["pyarrow"],
        "oracle": ["oracledb"],
        "postgres": ["psycopg"],
        "sqlite": [],
    }
    assert set(plugin["tool"]["toft"]["features"]) == {"run", "oracle", "postgres", "sqlite"}


def test_the_module_owns_the_three_platforms():
    spec = toft_db.MODULE
    assert spec.name == "db"
    assert dict(spec.connector_configs) == {
        "oracle": OracleConfig,
        "postgres": PostgresConfig,
        "sqlite": SqliteConfig,
    }
    names = {h.name: h for h in spec.handlers}
    assert set(names) == {"db.probe", "db.list", "db.show", "db.sqlite", "db.connector_schema"}
    assert {n for n, h in names.items() if h.runs_in == "runtime"} == {
        "db.probe",
        "db.list",
        "db.show",
        "db.sqlite",
    }
    assert names["db.connector_schema"].runs_in == "main" and names["db.connector_schema"].hidden
    assert {h.safety_tier for h in spec.handlers} == {"S0"}
    assert names["db.sqlite"].hidden and names["db.sqlite"].child_only


def test_the_readme_names_every_feature_and_where_each_operation_runs():
    readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
    assert "| Operation | Runs in | Tier | Help |" in readme
    for feature in ("`db`", "`db[oracle]`", "`db[postgres]`", "`db[sqlite]`"):
        assert f"| {feature} |" in readme, feature
    assert "| `db.probe` | runtime | S0 |" in readme
    assert "| `db.connector_schema` | main | S0 |" in readme
    assert 'toft runtimes download "db[oracle]"' in readme  # before working offline
