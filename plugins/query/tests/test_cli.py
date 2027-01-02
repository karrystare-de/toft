"""The query commands from the CLI: `--json`, names on Tab and as `@last`, a missing name asked
for, paging in a terminal, and that a hidden operation is no command."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from toft.testing import TenantCli, answer_prompts, inline_session, row_ids
from toft_query.handlers import Forget

from .conftest import MODULES, ORDERS, save


def report(cli: TenantCli, *argv: str) -> dict:
    code, out, err = cli("--json", *argv)
    assert code == 0, out + err
    return json.loads(out)["report"]


def complete(cli: TenantCli, *words: str) -> list[str]:
    code, out, err = cli("_complete", "--tenant", "acme", *words)
    assert code == 0 and err == "", err
    return out.split()


@pytest.fixture
def orders(cli) -> None:
    code, out, err = cli("query", "save", "orders", ORDERS, "--engine", "sqlite",
                         "--description", "Orders of a region")  # fmt: skip
    assert code == 0, out + err


@pytest.fixture
def local(cli, tmp_path) -> Path:
    """Profile local on an SQLite file with 1,500 orders."""
    path = tmp_path / "data" / "many.db"
    path.parent.mkdir()
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, region TEXT, amount REAL)")
        rows = [(n, "EU", n / 2) for n in range(1500)]
        conn.executemany("INSERT INTO orders VALUES (?, ?, ?)", rows)
    conn.close()
    code, out, err = cli(
        "vault", "add", "local", "--platform", "sqlite", "--settings", f"path={path}"
    )
    assert code == 0, out + err
    return path


def test_every_command_works_with_json(cli, orders):
    saved = report(cli, "query", "save", "orders", "SELECT 2", "--engine", "sqlite")
    assert (saved["rev"], saved["new"]) == (2, True)
    shown = report(cli, "query", "show", "orders", "--rev", "1")
    assert (shown["sql"], shown["binds"], shown["count"]) == (ORDERS, ["region"], 2)
    (row,) = report(cli, "query", "list")["queries"]
    assert (row["name"], row["rev"], row["description"]) == ("orders", 2, "Orders of a region")
    (hit,) = report(cli, "query", "search", "region")["queries"]
    assert hit["name"] == "orders"
    assert report(cli, "query", "diff", "orders", "1", "2")["removed"] == 1
    assert report(cli, "query", "rename", "orders", "by-region")["name"] == "by-region"
    code, out, err = cli("--json", "query", "show", "orders")
    (error,) = json.loads(out)["errors"]
    assert code != 0 and error["code"] == "QUERY_NOT_FOUND"


def test_the_plain_output_shows_the_sql_and_the_diff_as_they_are(cli, orders):
    cli("query", "save", "orders", "SELECT id\nFROM orders", "--engine", "sqlite")
    code, out, err = cli("query", "show", "orders")
    assert code == 0 and "SELECT id\nFROM orders" in out.replace("\n  ", "\n"), out + err
    code, out, err = cli("query", "diff", "orders", "1", "2")
    assert code == 0 and "+SELECT id\n" in out.replace("\n  ", "\n"), out + err
    code, out, err = cli("query", "list")
    assert code == 0 and "Orders of a region" in out, out + err


def test_names_complete_with_last_and_personal_s_after_the_tenant_s(cli, orders):
    with inline_session("personal", modules=MODULES) as personal:
        save(personal, name="shared")
    cli("query", "save", "customers", "SELECT 1", "--engine", "sqlite")
    names = ["customers", "orders", "personal:shared", "@last"]
    for op in ("show", "save", "rename", "diff", "fetch-one", "fetch-many", "fetch-all"):
        assert complete(cli, "query", op, "") == names, op
    assert complete(cli, "query", "") == [
        "diff", "doctor", "draft", "drafts", "fetch_all", "fetch_many", "fetch_one", "forget",
        "list", "rename", "save", "search", "show", "typed",
    ]  # fmt: skip
    assert complete(cli, "query", "save", "x", "SELECT 1", "--engine", "") == [
        "oracle",
        "postgres",
        "sqlite",
        "lakes",
    ]


def test_sql_that_starts_with_a_comment_is_no_option(cli):
    sql = "-- Orders of a region\nSELECT 1"
    assert cli("query", "save", "orders", sql, "--engine", "sqlite")[0] == 0
    assert report(cli, "query", "show", "orders")["sql"] == sql


def test_last_is_the_query_saved_or_renamed_last(cli, orders, local):
    cli("query", "save", "customers", "SELECT 1", "--engine", "sqlite")
    assert report(cli, "query", "show", "@last")["name"] == "customers"
    assert cli("query", "rename", "orders", "sales")[0] == 0
    assert report(cli, "query", "show", "@last")["name"] == "sales"


def test_a_read_or_a_run_of_a_query_never_moves_last(cli, orders, local):
    cli("query", "save", "customers", "SELECT 1", "--engine", "sqlite")
    for argv in (
        ("show", "orders"),
        ("diff", "orders", "1", "1"),
        ("fetch-one", "orders", "local", "--binds", "region=EU"),
        ("fetch-all", "orders", "local", "--binds", "region=EU"),
    ):
        assert cli("query", *argv)[0] == 0, argv
        assert report(cli, "query", "show", "@last")["name"] == "customers", argv


def test_a_missing_name_is_asked_for_in_a_terminal_with_the_known_names(cli, orders, monkeypatch):
    asked = answer_prompts(monkeypatch, "1")
    code, out, err = cli("query", "show", tty=True)
    assert code == 0 and "1) orders" in out, out + err
    assert [p.split(" ")[0] for p in asked] == ["name"]
    code, out, err = cli("query", "show")
    assert code == 2 and "missing required parameter `NAME`" in err


def test_a_fetch_takes_its_binds_as_flags_and_pages_in_a_terminal(cli, orders, local, monkeypatch):
    argv = ("orders", "local", "--binds", "region=EU")
    code, out, err = cli("--json", "query", "fetch-all", *argv, "--max-rows", "2")
    assert [r["id"] for r in json.loads(out)["value"]] == [0, 1], out + err
    asked = answer_prompts(monkeypatch, "y")
    code, out, err = cli("query", "fetch-many", *argv, "--size", "1000", tty=True)
    assert code == 0, out + err
    assert row_ids(out) == list(range(1500)) and asked == ["more? [y/N] "]
    code, out, err = cli("--json", "query", "fetch-many", *argv, "--size", "3")
    assert [r["id"] for r in json.loads(out)["value"]] == [0, 1, 2], out + err


def test_pages_in_a_terminal_say_a_day_once_with_the_first(cli, orders, local, monkeypatch):
    sql = "SELECT id FROM orders WHERE :day IS NOT NULL ORDER BY id"
    assert cli("query", "save", "daily", sql, "--engine", "sqlite")[0] == 0
    argv = ("query", "fetch-many", "daily", "local", "--binds", "day=@today", "--size")
    for size, answers in (("500", ("y", "n")), ("1000", ("y",))):  # closed, and to the last row
        asked = answer_prompts(monkeypatch, *answers)
        code, out, err = cli(*argv, size, tty=True)
        assert code == 0 and len(asked) == len(answers), out + err
        assert (out + err).count("@today") == 1, err


def test_text_is_no_command(cli, orders):
    code, out, err = cli("query", "text", "orders")
    assert code != 0 and "SELECT" not in out


def test_a_draft_is_listed_read_and_thrown_away(cli, orders):
    made = report(cli, "query", "show", "orders")["id"]
    half = "SELECT id FROM orders WHERE region = 'x"
    assert report(cli, "query", "draft", made, half)["edit"] == 1
    code, out, err = cli("query", "drafts")
    assert code == 0 and made in out and half not in out, err
    assert half in cli("query", "typed", made)[1]
    code, out, err = cli("query", "draft", made, "--discard")  # which one it means
    assert code != 0 and f"query typed {made}" in out + err and "--base 1" in out + err
    assert report(cli, "query", "draft", made, "--discard", "--base", "1")["draft"] is False
    assert report(cli, "query", "drafts")["drafts"] == []


def test_a_terminal_says_once_which_day_a_date_word_was(cli, orders, local):
    """A fetch's report shows nowhere, so its days go below the table; a preset's shows."""
    call = ("orders", "local", "--binds", "region=@today")
    code, out, err = cli("runs", "preset-save", "day", "query.fetch_all", *call)
    assert code == 0, out + err
    for argv in (("query", "fetch-all", *call), ("runs", "preset-run", "day")):
        code, out, err = cli(*argv)
        assert code == 0, err
        said = out + err
        assert said.count("@today") == 1 and "region" in said, said


# -- a list where a person reads it: a terminal has what it has room for --------------------------

NEEDED = ["name", "last_status", "last_run_at", "last_rows", "runs_30d"]


@pytest.fixture
def fetched(cli, orders, local) -> None:
    """`orders` ran once, and `never` didn't."""
    assert cli("query", "save", "never", "SELECT 1", "--engine", "sqlite")[0] == 0
    words = ("local", "--binds", "region=EU")
    code, out, err = cli("query", "fetch-all", "orders", *words)
    assert code == 0, out + err


def first_line(out: str) -> list[str]:
    return out.splitlines()[0].split()


def test_a_narrow_terminal_has_the_columns_that_matter_first(cli, fetched, monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    code, out, err = cli("query", "list", tty=True)
    assert code == 0 and max(map(len, out.splitlines())) < 80
    assert first_line(out)[: len(NEEDED)] == NEEDED
    assert err.startswith("hint: ") and "description" in err and "--json" in err
    assert not set(first_line(out)) & set(err.replace(",", " ").split())


def test_a_terminal_with_room_has_every_column_and_says_nothing(cli, fetched, monkeypatch):
    monkeypatch.setenv("COLUMNS", "600")
    _, out, err = cli("query", "list", tty=True)
    assert sorted(first_line(out)) == sorted(report(cli, "query", "list")["queries"][0])
    assert err == ""


def test_wide_has_every_column_however_narrow_the_terminal(cli, fetched, monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    assert " --wide or --json has them" in cli("query", "list", tty=True)[2]
    _, out, err = cli("query", "list", "--wide", tty=True)
    assert first_line(out) == list(report(cli, "query", "list", "--wide")["queries"][0])
    assert err == ""


def test_a_search_says_in_a_narrow_terminal_where_each_hit_is(cli, fetched, monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    _, out, err = cli("query", "search", "region", tty=True)
    assert first_line(out)[:3] == ["name", "found_in", "line"]
    assert max(map(len, out.splitlines())) < 80 and "updated" in err


@pytest.mark.parametrize("width", [60, 72, 80, 100])
def test_a_search_in_a_narrow_terminal_says_what_was_found_before_all_else(
    cli, fetched, monkeypatch, width
):
    """The text around a hit is cut around it, to the room there is: an engine is not worth it."""
    sql = f"SELECT {', '.join(f'column_{n}' for n in range(20))} FROM warehouse WHERE day >= :day"
    assert cli("query", "save", "orders.of_all_regions", sql, "--engine", "sqlite")[0] == 0
    monkeypatch.setenv("COLUMNS", str(width))
    _, out, err = cli("query", "search", "warehouse", tty=True)
    assert first_line(out)[:4] == ["name", "found_in", "line", "snippet"]
    assert "**warehouse**" in out.splitlines()[1] and max(map(len, out.splitlines())) < width
    assert ("engine" in first_line(out)) is (width == 100) is not ("engine" in err)


def test_a_terminal_says_a_time_as_every_listing_does(cli, fetched, monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    _, out, _ = cli("query", "list", tty=True)
    (at,) = filter(None, (line["last_run_at"] for line in report(cli, "query", "list")["queries"]))
    assert f" {at} " in out


def test_a_list_says_of_a_query_over_the_lakes_that_it_runs_on_them(cli, fetched, monkeypatch):
    assert cli("query", "save", "all", "SELECT 1", "--engine", "lakes")[0] == 0
    monkeypatch.setenv("COLUMNS", "100")
    _, out, _ = cli("query", "list", tty=True)
    assert "runs_on" in first_line(out)
    told = {line["name"]: line["runs_on"] for line in report(cli, "query", "list")["queries"]}
    assert told == {"all": "the lakes", "never": None, "orders": "local"}


def test_a_pipe_has_every_column_however_wide(cli, fetched, monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    _, out, err = cli("query", "list")
    assert first_line(out) == list(report(cli, "query", "list")["queries"][0]) and err == ""


def test_the_lists_of_one_query_have_room_too(cli, fetched, monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    code, out, err = cli("query", "show", "orders", tty=True)
    lines = out.splitlines()
    runs, revisions = lines.index("runs:"), lines.index("revisions:")
    assert code == 0 and all(len(x) < 80 for x in lines[runs : runs + 3] + lines[revisions:])
    assert lines[runs + 1].split()[:4] == ["started_at", "status", "rows", "seconds"]
    assert err.startswith("hint: ") and "run_id" in err and "sha256" in err


@pytest.mark.parametrize(
    ("operation", "says"),
    [
        ("list", ("runs on", "last run", "last 30 days", "pinned", "personal alone")),
        ("show", ("profile", "last five runs", "last 30 days", "who uses it", "--secret")),
        ("forget", ("backup", "archived", "--secret BIND")),
    ],
)
def test_the_help_says_what_is_told_of_a_query_and_what_stays(cli, capsys, operation, says):
    with pytest.raises(SystemExit):
        cli("query", operation, "--help")
    about = " ".join(capsys.readouterr().out.split("options:")[0].split())
    assert [words for words in says if words not in about] == []


def test_forget_asks_with_what_a_backup_keeps_and_brief_says_what_it_leaves_out(cli, capsys):
    assert "backup" in str(Forget.asks_first)
    with pytest.raises(SystemExit):
        cli("query", "show", "--help")
    brief = " ".join(capsys.readouterr().out.split("--brief, --no-brief")[1].split())
    assert "what was typed" not in brief  # show never tells that, brief or not
