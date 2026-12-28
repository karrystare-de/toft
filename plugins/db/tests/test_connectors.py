"""The three platforms, their connector configs and `db.connector_schema` (criteria 2 and
3): each platform is a feature with its own driver, every field has a default, the schema
lists each field's name, type, default and help, bad values are INVALID_CONFIG with the close
name, and no driver is imported for any of it. How main installs the plugin is
`tests/unit/core/test_first_party.py`'s, as for every first-party plugin."""

from __future__ import annotations

import dataclasses
import json
import sys
import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement

import toft_db
from toft.core.errors import HandlerError
from toft.dispatch import FetchConfig
from toft.testing import failed, ok
from toft_db.configs import DbConfig, OracleConfig, PostgresConfig, SqliteConfig
from toft_db.platforms import layered
from toft_db.settings import _ORACLE_KEYS, _POSTGRES_KEYS, _SQLITE_KEYS

from .conftest import DRIVERS


def test_each_platform_is_a_feature_with_its_own_driver():
    plugin = tomllib.loads(
        (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    )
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
    assert set(plugin["tool"]["toft"]["features"]) == set(extras)


def test_the_module_owns_the_three_platforms_and_runs_each_query_in_a_runtime():
    spec = toft_db.MODULE
    assert dict(spec.connector_configs) == {
        "oracle": OracleConfig,
        "postgres": PostgresConfig,
        "sqlite": SqliteConfig,
    }
    names = {h.name: h for h in spec.handlers}
    fetches = {"db.fetch_one", "db.fetch_many", "db.fetch_all"}
    kept = {"db.names", "db.object_names", "db.whose_names", "db.keep_names", "db.keep_columns",
            "db.forget_names", "db.doctor", "db.needs_runs"}  # fmt: skip
    assert set(names) == {
        "db.probe", "db.list", "db.show", "db.sqlite", "db.connector_schema", "db.download",
        "db.screen", *fetches, "db.load_names", "db.load_columns", *kept,
    }  # fmt: skip
    in_main = {"db.connector_schema", "db.screen", *kept}  # none asks a database anything
    assert {n for n, h in names.items() if h.runs_in == "runtime"} == set(names) - in_main
    assert names["db.connector_schema"].hidden and names["db.screen"].hidden
    writes = {"db.download", "db.load_names", "db.load_columns", "db.keep_names",
              "db.keep_columns", "db.forget_names"}  # fmt: skip
    assert {n: h.safety_tier for n, h in names.items() if h.safety_tier != "S0"} == {
        n: "S1" for n in writes
    }
    assert names["db.sqlite"].hidden and names["db.sqlite"].child_only


def test_one_table_names_each_platform_and_every_place_reads_it():
    """`toft_db.platforms.PLATFORMS`: each platform's config, its settings check, whether it
    is a server (an engine in types/<name>/, and a call's own values for it) and its help's
    example. Nothing else lists the platforms, so a new one can't be taken for another."""
    from toft_db.engines import engine
    from toft_db.params import ListParams, ShowParams
    from toft_db.platforms import PLATFORMS

    assert list(PLATFORMS) == ["oracle", "postgres", "sqlite"]
    assert dict(toft_db.MODULE.connector_configs) == {n: p.config for n, p in PLATFORMS.items()}
    servers = [p.name for p in PLATFORMS.values() if p.server]
    assert servers == ["oracle", "postgres"]
    for cls in (ListParams, ShowParams):
        fields = {f.name: f for f in dataclasses.fields(cls)}
        assert [n for n in fields if n in PLATFORMS] == servers
        for name in servers:
            assert PLATFORMS[name].example in fields[name].metadata["help"]
    assert [engine(PLATFORMS[n]).__name__ for n in servers] == [
        "toft_db.types.oracle",
        "toft_db.types.postgres",
    ]


def test_the_configs_have_the_designs_defaults():
    assert issubclass(DbConfig, FetchConfig)
    assert dataclasses.asdict(OracleConfig()) == {
        "arraysize": 10_000,
        "prefetchrows": 10_001,
        "fetch_lobs": False,
        "call_timeout_ms": None,
        "number_scale": 10,
    }
    assert dataclasses.asdict(PostgresConfig()) == {
        "itersize": 10_000,
        "statement_timeout_ms": None,
        "number_scale": 10,
    }
    assert dataclasses.asdict(SqliteConfig()) == {}


@pytest.mark.parametrize(
    ("cls", "values", "said"),
    [
        (OracleConfig, {"arraysize": 0}, "arraysize must be 1 or more"),
        (OracleConfig, {"prefetchrows": -1}, "prefetchrows must be 0 or more"),
        (OracleConfig, {"call_timeout_ms": 0}, "call_timeout_ms must be 1 or more"),
        (OracleConfig, {"number_scale": 39}, "number_scale must be 0 to 38"),
        (PostgresConfig, {"itersize": 0}, "itersize must be 1 or more"),
        (PostgresConfig, {"statement_timeout_ms": -5}, "statement_timeout_ms must be 1 or more"),
        (PostgresConfig, {"number_scale": -1}, "number_scale must be 0 to 38"),
        (OracleConfig, {"arraysize": "abc"}, "arraysize"),
    ],
)
def test_a_value_out_of_range_is_invalid_config(cls, values, said):
    with pytest.raises(HandlerError) as e:
        cls.from_dict(values)
    assert e.value.code == "INVALID_CONFIG" and said in e.value.message and e.value.hint


def test_the_schema_lists_each_field_without_importing_a_driver(s, no_drivers):
    report = ok(s.dispatch("db.connector_schema", platform="oracle")).report
    fields = {f["name"]: f for f in report["fields"]}
    assert list(fields) == [
        "arraysize",
        "prefetchrows",
        "fetch_lobs",
        "call_timeout_ms",
        "number_scale",
    ]
    assert fields["arraysize"]["type"] == "int" and fields["arraysize"]["default"] == 10_000
    assert fields["call_timeout_ms"]["default"] is None
    assert all(f["help"] for f in fields.values())
    shown = ok(s.dispatch("db.connector_schema", platform="postgres")).report["fields"]
    assert [f["name"] for f in shown] == ["itersize", "statement_timeout_ms", "number_scale"]
    assert ok(s.dispatch("db.connector_schema", platform="sqlite")).report["fields"] == []
    assert not any(n.split(".")[0] in DRIVERS for n in sys.modules)


def test_bad_values_are_refused_with_the_close_name(s, no_drivers):
    error = failed(
        s.dispatch("db.connector_schema", platform="oracle", values={"arraysiz": 5}),
        "INVALID_CONFIG",
    )
    assert "Did you mean `arraysize`?" in error.hint
    failed(
        s.dispatch("db.connector_schema", platform="oracle", values={"arraysize": "abc"}),
        "INVALID_CONFIG",
    )
    near = failed(s.dispatch("db.connector_schema", platform="oracel"), "UNKNOWN_PLATFORM")
    assert "`oracle`" in near.hint


def test_vault_add_checks_connector_values_on_the_command_line(cli, no_drivers):
    code, out, _ = cli(
        "--json", "vault", "add", "erp", "--platform", "oracle", "--connector", "arraysize=abc"
    )
    (error,) = json.loads(out)["errors"]
    assert code != 0 and error["code"] == "INVALID_CONFIG" and "arraysize" in error["message"]
    code, out, _ = cli(
        "--json", "vault", "add", "erp", "--platform", "oracle", "--connector", "prefetchrow=5"
    )
    (error,) = json.loads(out)["errors"]
    assert error["code"] == "INVALID_CONFIG" and "Did you mean `prefetchrows`?" in error["hint"]
    code, out, err = cli(
        "--json",
        "vault",
        "add",
        "erp",
        "--platform",
        "oracle",
        "--settings",
        "dsn=db1:1521/ORCL",
        "--settings",
        "user=scott",
        "--connector",
        "arraysize=500",
    )
    assert code == 0, out + err
    assert not any(n.split(".")[0] in DRIVERS for n in sys.modules)


@pytest.mark.parametrize(
    ("value", "default"),
    [
        ("prefetchrows=-1", "prefetchrows=10001"),
        ("arraysize=0", "arraysize=10000"),
        ("number_scale=39", "number_scale=10"),
        ("call_timeout_ms=0", "call_timeout_ms=null"),
    ],
)
def test_the_default_a_refusal_gives_can_be_typed_back(cli, value, default):
    """The hint's default is written as `--connector` takes it, so it can be typed back."""
    login = ("--settings", "dsn=db1:1521/ORCL", "--settings", "user=scott")
    code, out, _ = cli("--json", "vault", "add", "erp", "--platform", "oracle", *login,
                       "--connector", value)  # fmt: skip
    (error,) = json.loads(out)["errors"]
    typed = default.split("=")[1]
    assert code != 0 and error["code"] == "INVALID_CONFIG"
    assert f"(default: {typed})." in error["hint"]
    code, out, err = cli("vault", "add", "erp", "--platform", "oracle", *login,
                         "--connector", default)  # fmt: skip
    assert code == 0, out + err


def test_connector_values_layer_default_then_profile_then_call():
    """class default < the profile's `connector` < the call's own (`oracle={...}`)."""
    assert layered("oracle", {}, {}).arraysize == 10_000
    assert layered("oracle", {"arraysize": 500}, {}).arraysize == 500
    made = layered("oracle", {"arraysize": 500, "prefetchrows": 7}, {"oracle": {"arraysize": 50}})
    assert (made.arraysize, made.prefetchrows) == (50, 7)
    pg = layered("postgres", {"itersize": 9}, {"oracle": {"arraysize": 1}})  # not its platform
    assert (pg.itersize, pg.statement_timeout_ms) == (9, None)


@pytest.mark.parametrize(
    ("cls", "takes"),
    [
        (OracleConfig, _ORACLE_KEYS),
        (PostgresConfig, _POSTGRES_KEYS),
        (SqliteConfig, _SQLITE_KEYS),
    ],
)
def test_the_console_s_form_asks_for_every_setting_a_profile_takes(cls, takes):
    form = cls.profile_form()
    asked = [one.name for one in (*form.settings, *form.more)]
    assert sorted(asked) == sorted(takes)
    assert all(one.help for one in (*form.settings, *form.more))
    assert (form.secret is None) is (cls is SqliteConfig)
