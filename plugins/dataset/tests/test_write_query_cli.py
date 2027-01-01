"""`toft dataset write-query`: what it asks for, what Tab offers, and what it says was there."""

from __future__ import annotations

import io
import json
import sys
from typing import Any

import pytest

from toft.testing import answer_prompts, run_cli

from .conftest import ok, read, shown, with_ids, write
from .test_cli import INLINE, offered, run, tenant

__all__ = ["run", "tenant"]  # fixtures

COPY = "SELECT * FROM sales.orders WHERE id > 1"


@pytest.fixture
def t(tenant: Any) -> Any:
    ok(write(tenant, "sales.orders", with_ids(1, 2, 3)))
    return tenant


def ids(s: Any, table: str) -> list[int]:
    return sorted(ok(read(s, table)).value["id"].to_pylist())


def test_it_says_what_was_there_and_the_command_that_brings_it_back(t, run):
    words = ("dataset", "write-query", "sales.orders", "--mode", "replace", "--sql", COPY)
    code, out, err = run(*words)
    assert code == 0 and ids(t, "sales.orders") == [2, 3], err
    for said in ("version_before", "rows_before", "restore"):
        assert said in out
    back = "toft --tenant t dataset fetch-all sales.orders@0 --to sales.orders --mode overwrite"
    assert back in " ".join(out.split())
    code, _, err = run(*back.split(" ")[3:])  # it does what it says
    assert code == 0 and ids(t, "sales.orders") == [1, 2, 3], err


def test_json_has_the_whole_report(t, run):
    words = ("--json", "dataset", "write-query", "sales.big", "--mode", "new", "--sql", COPY)
    code, out, _ = run(*words, "--dry-run")
    report = json.loads(out)["report"]
    assert code == 0 and report["dry_run"] is True
    assert [c["name"] for c in report["columns"]] == ["id", "amt", "ts", "note"]
    assert report["would"] == "make sales.big with the query's rows and its 4 columns"
    code, out, _ = run(*words)
    report = json.loads(out)["report"]
    assert code == 0 and (report["rows"], report["created"], report["mode"]) == (2, True, "new")
    assert report["versions"] == {"sales.orders": 0} and "restore" not in report


def test_a_dry_run_is_said_in_words(t, run):
    words = ("dataset", "write-query", "sales.orders", "--mode", "append", "--sql", COPY)
    code, out, _ = run(*words, "--dry-run")
    assert code == 0 and "add the query's rows to sales.orders, which keeps its 3 rows" in out
    assert "amt" in out and "decimal128(18, 2)" in out


def test_a_terminal_asks_for_what_is_missing(t, capsys, monkeypatch):
    asked = answer_prompts(monkeypatch, "sales.big", "new", COPY)
    words = ["--tenant", "t", "dataset", "write-query"]
    code, out, err = run_cli(words, capsys, monkeypatch, tty=True, specs=INLINE)
    assert code == 0, (out, err)
    assert [line.split(" ")[0] for line in asked] == ["table", "mode", "sql"]
    assert "replace" in asked[1] and "append" in asked[1]  # neither is picked for them
    assert ids(t, "sales.big") == [2, 3]


def test_no_mode_is_taken_for_one_who_gives_none(t, run):
    code, out, err = run("dataset", "write-query", "sales.orders", "--sql", COPY)
    assert code == 2 and "--mode" in out + err
    code, out, err = run("dataset", "write-query", "sales.orders", "--sql", COPY, "--mode", "add")
    assert code == 2 and "append" in out + err


def test_a_close_name_is_offered(t, run):
    words = ("dataset", "write-query", "--mode", "append", "--sql", COPY)
    code, _, err = run(*words, "sales.ordres")
    assert code == 3 and "TABLE_NOT_FOUND" in err and "sales.orders" in err


def test_the_text_may_come_from_a_pipe(t, run, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(COPY.encode()), "utf-8"))
    code, _, err = run("dataset", "write-query", "sales.big", "--mode", "new", "--sql", "-")
    assert code == 0 and ids(t, "sales.big") == [2, 3], err


def test_a_bound_value_is_given_by_its_name(t, run):
    sql = "SELECT * FROM sales.orders WHERE id > $least"
    words = ("dataset", "write-query", "sales.big", "--mode", "new", "--sql", sql)
    code, out, err = run(*words, "--binds", '{"least": 2}')
    assert code == 0 and ids(t, "sales.big") == [3], out + err


def test_a_saved_query_is_written_by_its_name(t, run, capsys):
    ok(t.dispatch("query.save", name="above-one", sql=COPY, engine="lakes"))
    words = ("dataset", "write-query", "sales.big", "--mode", "new", "--saved-query")
    assert offered(capsys, *words, "") == ["above-one", "@last"]
    code, _, err = run(*words, "above-one")
    assert code == 0 and ids(t, "sales.big") == [2, 3], err


def test_tab_offers_tables_and_modes(t, capsys):
    words = ("dataset", "write-query")
    assert offered(capsys, *words, "") == ["sales.orders", "@last"]
    assert offered(capsys, *words, "sales.orders", "--mode", "") == ["replace", "append", "new"]


def test_one_that_is_refused_ends_so_and_changes_nothing(t, run):
    words = ("dataset", "write-query", "sales.orders", "--mode", "new", "--sql", COPY)
    code, out, err = run(*words)
    assert code not in (0, 2) and out == "" and "TABLE_EXISTS" in err and "mode append" in err
    assert shown(t)["version"] == 0
