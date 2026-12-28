"""db on the command line (criterion 10): profile names complete and take `@last`, a missing
param is asked for in a terminal (off one, its flag is named), `--json` prints the result
contract, and the hidden operations stay out of the CLI."""

from __future__ import annotations

import builtins
import json
import sqlite3

import pytest

from toft.core.tenant import toft_home
from toft.testing import answer_prompts, row_ids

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
    # sqlite, connector_schema and what the names' jobs hand to main are hidden
    assert complete(cli, "db", "") == [
        "doctor", "download", "fetch_all", "fetch_many", "fetch_one", "forget_names", "list",
        "load_columns", "load_names", "names", "probe", "show",
    ]  # fmt: skip


def test_the_names_that_are_kept_complete_an_object(cli, profiles):
    assert complete(cli, "db", "show", "local", "") == []  # none is kept, and none is read
    assert cli("db", "load-names", "erp")[0] == 0
    assert complete(cli, "db", "show", "erp", "") == ["DEPT", "EMP", "EMP_V", "SALES.ORDERS"]
    assert complete(cli, "db", "show", "erp", "emp") == ["emp", "emp_v"]
    assert complete(cli, "db", "download", "erp", "--objects", "sales.") == ["sales.orders"]
    assert complete(cli, "db", "show", "nobody", "") == []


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
    assert "toft --tenant acme db list erp --schema SCOTT" in error["hint"]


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


# -- fetch and download ----------------------------------------------------------------------

BY_ID = "SELECT id FROM orders ORDER BY id"


@pytest.fixture
def many(app_db) -> None:
    """2,500 orders in the SQLite file."""
    with sqlite3.connect(app_db) as conn:
        conn.executemany("INSERT INTO orders (id, note) VALUES (?, ?)",
                         [(i, f"note {i}") for i in range(2500)])  # fmt: skip
    conn.close()


def test_fetch_many_in_a_terminal_shows_1000_rows_and_asks_for_more(
    cli, profiles, many, monkeypatch
):
    asked = answer_prompts(monkeypatch, "y", "n")
    code, out, err = cli("db", "fetch-many", "local", BY_ID, "--size", "1000", tty=True)
    assert code == 0, out + err
    assert row_ids(out) == list(range(2000))  # two batches of 1,000, then no
    assert asked == ["more? [y/N] ", "more? [y/N] "]


@pytest.mark.parametrize("json_out", [True, False])
def test_fetch_many_with_json_or_off_a_terminal_returns_the_first_batch(
    cli, profiles, many, monkeypatch, json_out
):
    monkeypatch.setattr(builtins, "input", lambda p="": pytest.fail(f"asked: {p}"))
    argv = ("db", "fetch-many", "local", BY_ID, "--size", "1000")
    code, out, err = cli(*(("--json", *argv) if json_out else argv))
    assert code == 0, out + err
    ids = [r["id"] for r in json.loads(out)["value"]] if json_out else row_ids(out)
    assert ids == list(range(1000))


def test_a_fetch_takes_its_binds_as_flags(cli, profiles, many):
    sql = "SELECT id FROM orders WHERE note = :note OR id < :below ORDER BY id"
    code, out, err = cli("--json", "db", "fetch-all", "local", sql, "--binds", "note=note 7",
                         "--binds", "below=2")  # fmt: skip
    assert code == 0, out + err
    assert [r["id"] for r in json.loads(out)["value"]] == [0, 1, 7]


@pytest.mark.parametrize("form", ["json", "terminal"])
def test_a_refusal_says_its_line_though_a_bound_value_is_the_same_number(cli, profiles, form):
    sql = "SELECT id,\n regin\nFROM orders WHERE id > :least AND note <> :other"
    binds = ("--binds", "least=2", "--binds", "other=bound-7c1e-value")
    argv = ("db", "fetch-all", "local", sql, *binds)
    code, out, err = cli(*(("--json", *argv) if form == "json" else argv), tty=form == "terminal")
    assert code != 0 and "bound-7c1e-value" not in out + err
    said = json.loads(out)["errors"][0]["message"] if form == "json" else err
    assert "line 2: regin: there is no such column" in said


def test_a_download_of_rows_asks_for_its_file_name_in_a_terminal(cli, profiles, many, monkeypatch):
    assert cli("storage", "create", "exports")[0] == 0
    asked = answer_prompts(monkeypatch, "orders.csv")
    options = '{"delimiter": ";"}'
    code, out, err = cli("db", "download", "local", "--sql", BY_ID, "--format", "csv",
                         "--csv", options, "--to-scope", "exports", tty=True)  # fmt: skip
    assert code == 0, out + err
    assert [p.split(" ")[0] for p in asked] == ["to_name"]
    assert "orders.csv" in out
    written = toft_home() / "tenants" / "acme" / "files" / "exports" / "orders.csv"
    assert written.read_text(encoding="utf-8").splitlines()[:2] == ['"id"', "0"]


def test_off_a_terminal_a_download_of_rows_names_the_to_name_flag(cli, profiles, monkeypatch):
    assert cli("storage", "create", "exports")[0] == 0
    monkeypatch.setattr(builtins, "input", lambda p="": pytest.fail(f"asked: {p}"))
    code, out, err = cli("--json", "db", "download", "local", "--sql", BY_ID, "--to-scope",
                         "exports")  # fmt: skip
    (error,) = json.loads(out)["errors"]
    assert code == 2 and error["code"] == "INVALID_PARAMS" and "--to-name" in error["hint"]


def test_a_download_named_as_another_format_says_what_to_type(cli, profiles, many):
    assert cli("storage", "create", "exports")[0] == 0
    words = ["--json", "db", "download", "local", "--sql", BY_ID, "--to-scope", "exports"]
    code, out, _ = cli(*words, "--to-name", "orders.csv")
    (error,) = json.loads(out)["errors"]
    assert code == 2 and error["code"] == "INVALID_PARAMS"
    assert "--format csv" in error["hint"] and "orders.parquet" in error["hint"]
    assert cli(*words, "--to-name", "orders.csv", "--format", "csv")[0] == 0
    assert cli(*words, "--to-name", "orders.parquet")[0] == 0


@pytest.mark.parametrize("op", ["fetch-one", "fetch-many", "fetch-all", "download"])
def test_the_help_of_a_query_names_its_binds_and_a_cursor_value(cli, capsys, op):
    with pytest.raises(SystemExit) as done:
        cli("db", op, "--help")
    assert done.value.code == 0
    flat = " ".join(capsys.readouterr().out.split())
    assert "--binds" in flat and "e.g. itersize=50000" in flat and "e.g. arraysize=50000" in flat
