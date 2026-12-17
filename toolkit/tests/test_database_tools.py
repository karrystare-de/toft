"""The database tools in this checkout: `kit list --tag database` finds every one, and only the
oracle tool bundles Oracle Instant Client (`kit bundle ... --with-client`)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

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


class FakeDownloads:
    """uv, Python, wheels and the client, made up on disk: nothing is downloaded."""

    def __init__(self, root: Path):
        self.root = root

    def _file(self, *parts: str) -> Path:
        path = self.root.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fake")
        return path

    def uv_binary(self, target):
        return self._file("uv", target, "uv.exe" if target == "windows" else "uv")

    def python_dir(self, target):
        return self._file("python", target, "cpython-3.12-fake", "bin", "python3.12").parents[1]

    def wheels(self, kit, target):
        return self._file("wheels", target, "oracledb-3.4.0-cp312-cp312-fake.whl").parent

    def instant_client(self, target):
        return self._file("ic", target, "libclntsh.so.23.1").parent


def test_kit_list_tag_database_lists_every_database_tool(capsys, monkeypatch):
    monkeypatch.chdir(TOOLKIT_DIR)
    assert main(["--json", "list", "--tag", "database"]) == 0
    kits = json.loads(capsys.readouterr().out)["kits"]
    tools = {kit["name"] for kit in kits if kit["kind"] == "tool"}
    assert tools == DATABASE_TOOLS


@pytest.mark.parametrize("target", ["linux", "windows"])
def test_the_oracle_package_carries_instant_client_when_asked(tmp_path, target):
    oracle = get_kit(find_source(cwd=TOOLKIT_DIR), "oracle")
    result = build(
        oracle,
        mode="package",
        target=target,
        out_dir=tmp_path / "dist",
        downloads=FakeDownloads(tmp_path / "downloads"),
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
