from __future__ import annotations

import json
import sys
import types

import pytest

from tool_checks import assert_scrubbed, leaky_errors, untried_codes
from tool_harness import FakeConnection, load_script

dk = load_script("duckdb")


class Driver(types.SimpleNamespace):
    def __init__(self, error=None, answers=None):
        super().__init__(__version__="1.1.0", error=error, answers=answers or {}, calls=[])

    def connect(self, database, **kwargs):
        self.calls.append((database, kwargs))
        if self.error:
            raise self.error
        return FakeConnection(self.answers)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(dk, "DEFAULT_ENV", tmp_path / "none")
    path = tmp_path / "demo.duckdb"
    path.write_bytes(b"x")
    return {"DUCKDB_PATH": str(path)}


def test_duckdb_ok_read_only_by_default(env, capsys):
    driver = Driver()
    assert dk.main(["--all"], driver=driver, environ=env) == 0
    database, kwargs = driver.calls[0]
    assert database == env["DUCKDB_PATH"] and kwargs == {"read_only": True, "config": {}}


def test_duckdb_motherduck_token_is_secret(env, capsys):
    driver = Driver(error=RuntimeError("MotherDuck: invalid token tok-123456"))
    env = {"DUCKDB_PATH": "md:prod", "DUCKDB_MOTHERDUCK_TOKEN": "tok-123456"}
    assert dk.main(["--json"], driver=driver, environ=env) == 3
    out = capsys.readouterr().out
    assert "tok-123456" not in out and json.loads(out)["error"]["code"] == "MOTHERDUCK_AUTH"


@pytest.mark.parametrize(
    ("change", "code"),
    [({"DUCKDB_PATH": ""}, "MISSING_SETTING"), ({"DUCKDB_PATH": "/no/x.duckdb"}, "FILE_NOT_FOUND")],
)
def test_duckdb_settings_errors_exit_2(env, change, code, capsys):
    env |= change
    assert dk.main(["--json"], driver=Driver(), environ=env) == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == code


RULE_CASES = [
    ('IO Error: Could not set lock on file "x": Conflicting lock is held', "LOCKED", 1),
    (
        'IO Error: The file "x" exists, but it is not a valid DuckDB database file!',
        "NOT_A_DATABASE",
        2,
    ),
    (
        "Serialization Error: Failed to deserialize: storage version 65 is not supported",
        "STORAGE_VERSION",
        4,
    ),
    ("IO Error: Cannot open file: Permission denied", "NO_ACCESS", 3),
    (
        'HTTP Error: Failed to download extension "motherduck" at URL '
        '"http://extensions.duckdb.org/v1.1.0/linux_amd64/motherduck.duckdb_extension.gz"',
        "EXTENSION",
        1,
    ),
    (
        "IO Error: Initialization of the MotherDuck extension failed: Unauthenticated: invalid "
        "token",
        "MOTHERDUCK_AUTH",
        3,
    ),
]


@pytest.mark.parametrize(
    ("text", "code", "exit_code"),
    RULE_CASES,
)
def test_duckdb_rules(env, text, code, exit_code, capsys):
    assert dk.main(["--json"], driver=Driver(error=RuntimeError(text)), environ=env) == exit_code
    assert json.loads(capsys.readouterr().out)["error"]["code"] == code


def test_every_rule_code_is_tried():
    assert untried_codes(dk, RULE_CASES) == []


def test_duckdb_failed_probe_not_fatal(env, capsys):
    answers = {"duckdb_extensions": RuntimeError("Catalog Error: no such function")}
    assert dk.main(["--info", "--json"], driver=Driver(answers=answers), environ=env) == 0
    status = {i["name"]: i["status"] for i in json.loads(capsys.readouterr().out)["info"]}
    assert status["loaded_extensions"] == "error" and status["tables"] == "ok"


def test_duckdb_missing_driver_exit_4(env, monkeypatch):
    monkeypatch.setitem(sys.modules, "duckdb", None)
    assert dk.main([], environ=env) == 4


@pytest.mark.parametrize("text", leaky_errors("tok-123456"))
def test_a_token_in_a_url_or_connection_string_is_scrubbed(text, capsys):
    env = {"DUCKDB_PATH": "md:prod", "DUCKDB_MOTHERDUCK_TOKEN": "tok-123456"}
    assert dk.main(["--json"], driver=Driver(error=RuntimeError(text)), environ=env) != 0
    assert_scrubbed(capsys.readouterr().out, "tok-123456")


def test_a_token_inside_duckdb_path_is_scrubbed(capsys):
    path = "md:shop?motherduck_token=eyJhbGciOiJIUzI1NiJ9.TOKEN"
    error = RuntimeError(f'IO Error: Failed to attach database "{path}": connection refused')
    assert dk.main(["--json"], driver=Driver(error=error), environ={"DUCKDB_PATH": path}) != 0
    assert_scrubbed(capsys.readouterr().out, "eyJhbGciOiJIUzI1NiJ9.TOKEN")
