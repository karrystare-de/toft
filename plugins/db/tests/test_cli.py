"""db on the command line (criterion 10): profile names complete and take `@last`, a missing
param is asked for in a terminal (off one, its flag is named), `--json` prints the result
contract, and the hidden operations stay out of the CLI."""

from __future__ import annotations

import builtins
import json

import pytest

from .conftest import SECRET


@pytest.fixture
def profiles(cli, oracle, app_db) -> None:
    for argv in (
        ("erp", "--platform", "oracle", "--settings", "dsn=db1:1521/ORCL",
         "--settings", "user=scott", "--secret", SECRET),
        ("local", "--platform", "sqlite", "--settings", f"path={app_db}"),
    ):  # fmt: skip
        code, out, err = cli("vault", "add", *argv)
        assert code == 0, out + err


def complete(cli, *words: str) -> list[str]:
    code, out, err = cli("_complete", *words)
    assert code == 0, err
    return out.split()


def test_profile_names_complete_with_last(cli, profiles):
    for op in ("probe", "list", "show"):
        assert complete(cli, "db", op, "") == ["erp", "local", "@last"], op
    for op in ("fetch-one", "fetch-many", "fetch-all", "download"):
        assert complete(cli, "db", op, "") == ["erp", "local", "@last"], op
    assert complete(cli, "db", "") == [
        "download",
        "fetch_all",
        "fetch_many",
        "fetch_one",
        "list",
        "probe",
        "show",
    ]  # fmt: skip  (sqlite, connector_schema: hidden)


def test_last_is_the_profile_added_or_changed_last(cli, profiles):
    code, out, err = cli("--json", "db", "probe", "@last")
    assert code == 0, out + err
    assert json.loads(out)["report"]["platform"] == "sqlite"  # local, added last
    assert cli("vault", "edit", "erp", "--settings", "user=scott")[0] == 0
    code, out, err = cli("--json", "db", "list", "@last", "--schema", "SCOTT")
    assert code == 0, out + err
    names = [o["name"] for o in json.loads(out)["report"]["objects"]]
    assert names == ["DEPT", "EMP", "EMP_SEQ", "EMP_V"]


def test_json_prints_the_result_contract(cli, profiles):
    code, out, err = cli("--json", "db", "probe", "local")
    assert code == 0, out + err
    result = json.loads(out)
    assert result["operation"] == "db.probe" and result["status"] == "success"
    assert result["report"]["ok"] is True and result["schema_version"] == 1
    code, out, err = cli("--json", "db", "show", "erp", "SCOTT.NOPE")
    (error,) = json.loads(out)["errors"]
    assert code != 0 and error["code"] == "OBJECT_NOT_FOUND"
    assert "toft db list erp --schema SCOTT" in error["hint"]


def test_a_missing_param_is_asked_for_in_a_terminal(cli, profiles, monkeypatch):
    asked: list[str] = []
    typed = iter(["erp", "emp"])
    monkeypatch.setattr(builtins, "input", lambda prompt="": asked.append(prompt) or next(typed))
    code, out, err = cli("db", "show", tty=True)
    assert code == 0, out + err
    assert [p.split(" ")[0] for p in asked] == ["profile", "object"]
    assert 'CREATE TABLE "SCOTT"."EMP"' in out


def test_off_a_terminal_a_missing_param_names_its_flag(cli, profiles, monkeypatch):
    monkeypatch.setattr(builtins, "input", lambda p="": pytest.fail(f"asked: {p}"))
    code, out, err = cli("--json", "db", "show", "erp")
    (error,) = json.loads(out)["errors"]
    assert code == 2 and "missing required parameter `OBJECT`" in error["message"]


def test_a_call_takes_connector_values_as_flags(cli, profiles, oracle):
    code, out, err = cli("--json", "db", "list", "erp", "--oracle", "arraysize=50",
                         "--oracle", "prefetchrows=3")  # fmt: skip
    assert code == 0, out + err
    assert (oracle.cursors[-1]["arraysize"], oracle.cursors[-1]["prefetchrows"]) == (50, 3)
    code, out, err = cli("--json", "db", "list", "erp", "--oracle", "arraysiz=50")
    (error,) = json.loads(out)["errors"]
    assert error["code"] == "INVALID_CONFIG" and "Did you mean `arraysize`?" in error["hint"]


@pytest.mark.parametrize("op", ["list", "show"])
def test_the_help_gives_connector_values_that_act_there(cli, capsys, op):
    """A list or a show runs a few catalog queries and opens no server-side cursor, so the
    help's example is a value that acts on them (a timeout), not `itersize`."""
    with pytest.raises(SystemExit) as done:
        cli("db", op, "--help")
    assert done.value.code == 0
    flat = " ".join(capsys.readouterr().out.split())
    assert "e.g. statement_timeout_ms=30000" in flat and "itersize" not in flat
    assert "e.g. arraysize=500" in flat  # an oracle cursor's: it reads the catalog rows
