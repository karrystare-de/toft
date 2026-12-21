"""The connector configs and `db.connector_schema` (criteria 2 and 3): every field has a
default, the schema lists each field's name, type, default and help, bad values are
INVALID_CONFIG with the close name, and no driver is imported for any of it."""

from __future__ import annotations

import dataclasses
import json
import sys

import pytest

from toft.core.errors import HandlerError
from toft.dispatch import FetchConfig
from toft_db.configs import DbConfig, OracleConfig, PostgresConfig, SqliteConfig, layered

from .conftest import failed, ok

DRIVERS = ("oracledb", "psycopg")


class _Refuse:
    """A meta-path finder that fails every import of a db driver."""

    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in DRIVERS:
            raise ModuleNotFoundError(f"No module named {name!r} (refused by the test)", name=name)
        return None


@pytest.fixture
def no_drivers(monkeypatch) -> None:
    for name in [n for n in sys.modules if n.split(".")[0] in DRIVERS]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(sys, "meta_path", [_Refuse(), *sys.meta_path])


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


def test_connector_values_layer_default_then_profile_then_call():
    """class default < the profile's `connector` < the call's own (`oracle={...}`)."""
    assert layered("oracle", {}, {}).arraysize == 10_000
    assert layered("oracle", {"arraysize": 500}, {}).arraysize == 500
    made = layered("oracle", {"arraysize": 500, "prefetchrows": 7}, {"oracle": {"arraysize": 50}})
    assert (made.arraysize, made.prefetchrows) == (50, 7)
    pg = layered("postgres", {"itersize": 9}, {"oracle": {"arraysize": 1}})  # not its platform
    assert (pg.itersize, pg.statement_timeout_ms) == (9, None)
