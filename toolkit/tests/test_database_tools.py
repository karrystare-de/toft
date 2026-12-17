"""The database tools in this checkout: `kit list --tag database` finds every one, and only the
oracle tool bundles Oracle Instant Client (`kit bundle ... --with-client`)."""

from __future__ import annotations

import json
import zipfile

import pytest

from toft_kit.bundle import build
from toft_kit.catalog import find_source, get_kit
from toft_kit.cli import main
from tool_harness import TOOLKIT_DIR

DATABASE_TOOLS = {
    "postgres",
    "mysql",
    "mssql",
    "oracle",
    "sqlite",
    "duckdb",
    "db2",
    "snowflake",
    "clickhouse",
    "trino",
    "presto",
    "hana",
    "teradata",
    "redshift",
    "databricks",
    "hiveserver2",
    "bigquery",
    "vertica",
    "mongodb",
    "cassandra",
    "elasticsearch",
    "neo4j",
    "couchbase",
    "dynamodb",
    "cosmosdb",
    "influxdb",
}
WITHOUT_A_CLIENT = sorted(DATABASE_TOOLS - {"oracle"})


def test_kit_list_tag_database_lists_every_database_tool(capsys, monkeypatch):
    monkeypatch.chdir(TOOLKIT_DIR)
    assert main(["--json", "list", "--tag", "database"]) == 0
    kits = json.loads(capsys.readouterr().out)["kits"]
    tools = {kit["name"] for kit in kits if kit["kind"] == "tool"}
    assert tools == DATABASE_TOOLS


@pytest.mark.parametrize("target", ["linux", "windows"])
def test_the_oracle_package_carries_instant_client_when_asked(tmp_path, target, fake_downloads):
    oracle = get_kit(find_source(cwd=TOOLKIT_DIR), "oracle")
    result = build(
        oracle,
        mode="package",
        target=target,
        out_dir=tmp_path / "dist",
        downloads=fake_downloads,
        with_client=True,
    )
    with zipfile.ZipFile(result.path) as bundle:
        assert "oracle/instantclient/libclntsh.so.23.1" in bundle.namelist()
        assert "# ORACLE_MODE=thick" in bundle.read("oracle/.env").decode("utf-8")


@pytest.mark.parametrize("tool", WITHOUT_A_CLIENT)
def test_every_other_database_tool_refuses_with_client(tool, tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(TOOLKIT_DIR)
    out = str(tmp_path / "dist")
    argv = ["bundle", tool, "--mode", "package", "--target", "linux", "--with-client"]
    assert main([*argv, "--out", out]) == 2
    assert "CLIENT_NOT_ALLOWED" in capsys.readouterr().err
    assert not (tmp_path / "dist").exists()
