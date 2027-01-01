"""The dataset commands from the CLI, in a real tenant: completion (`table=` and `to=` as lake
tables, `lake=` as aliases, `trash_id` as dropped tables), `@last`, `toft dataset write`,
which the CLI cannot give rows to, and stats, check and reconcile, whose failures print their
report and exit 1. Those three run in a runtime: here an inline one (a stand-in `runtimes`
module), as in toft's own CLI tests, so no runtime is built."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from decimal import Decimal

import pyarrow as pa
import pytest

from toft import modules
from toft.cli import main
from toft.contracts import Status
from toft.core.config import ModuleConfig
from toft.dispatch import Dispatcher, HandlerContext, ModuleSpec, NullRunStore
from toft.dispatch._inline import InlineExecutor
from toft.session import Session
from toft.tenants import MODULE as TENANTS
from toft.testing import EXECUTOR_MODULE, answer_prompts, run_cli, without_runtimes

from .conftest import lake_folder, ok, orders, write

Run = Callable[..., tuple[int, str, str]]


def _executor(context: HandlerContext) -> InlineExecutor:
    return InlineExecutor(context)


@pytest.fixture(autouse=True)
def inline_runtime(monkeypatch) -> None:
    """Every module main has, with a `runtimes` stand-in that runs each runtime call inline."""
    runtimes = ModuleSpec(EXECUTOR_MODULE, ModuleConfig, (), executor=_executor)
    monkeypatch.setattr(modules, "MODULES", (*without_runtimes(modules.MODULES), runtimes))


@pytest.fixture
def tenant() -> Iterator[Session]:
    """The tenant t with the lake sales (work/sales), and a session in it."""
    with Dispatcher(None, {}, NullRunStore()) as tenants:
        tenants.register(TENANTS)
        assert tenants.dispatch("tenant.create", name="t").status is Status.SUCCESS
    with Session("t") as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
        yield s


@pytest.fixture
def run(capsys) -> Run:
    """`run(*argv)` in tenant t: the exit code, stdout and stderr."""

    def call(*argv: str) -> tuple[int, str, str]:
        code = main(["--tenant", "t", *argv])
        out, err = capsys.readouterr()
        return code, out, err

    return call


def offered(capsys, *words: str) -> list[str]:
    """What Tab offers after `toft --tenant t WORDS...`."""
    code = main(["_complete", "--tenant", "t", *words])
    out, err = capsys.readouterr()
    assert code == 0 and err == "", err
    return out.split()


def test_tables_lakes_and_dropped_tables_complete(tenant, capsys):
    ok(write(tenant, "sales.orders", orders()))
    ok(write(tenant, "sales.lines", orders()))
    ok(tenant.dispatch("storage.create", scope="work/hr", kind="lake"))
    for words in (("dataset", "show"), ("dataset", "history"), ("dataset", "drop")):
        assert offered(capsys, *words, "") == ["sales.lines", "sales.orders", "@last"], words
    assert offered(capsys, "dataset", "fetch-all", "--table", "sales.o") == ["sales.orders"]
    assert offered(capsys, "dataset", "fetch-all", "sales.orders", "--to", "") == [
        "sales.lines",
        "sales.orders",
        "@last",
    ]
    assert offered(capsys, "dataset", "tables", "--lake", "") == ["hr", "sales"]  # no @last
    table = ok(tenant.dispatch("dataset.drop", table="sales.lines")).report["trash_id"]
    ok(tenant.dispatch("storage.create", scope="work/docs"))
    ok(tenant.dispatch("storage.write_file", b"x", scope="work/docs", path="a.txt"))
    ok(tenant.dispatch("storage.trash", scope="work/docs", path="a.txt"))  # not a table
    assert offered(capsys, "dataset", "restore", "") == [table]  # a trash id is no artifact
    assert offered(capsys, "dataset", "show", "") == ["sales.orders", "@last"]  # active only


def test_at_last_names_the_last_table_written(tenant, run):
    ok(write(tenant, "sales.orders", orders()))
    ok(write(tenant, "sales.lines", orders(3)))
    code, out, _ = run("--json", "dataset", "show", "@last")
    assert code == 0 and json.loads(out)["report"]["table"] == "sales.lines"
    ok(write(tenant, "sales.orders", orders(1)))  # written again: the last one touched
    code, out, _ = run("--json", "dataset", "show", "@last")
    shown = json.loads(out)["report"]
    assert (shown["table"], shown["rows"]) == ("sales.orders", 3)
    code, out, _ = run("--json", "dataset", "tables", "--lake", "@last")
    (problem,) = json.loads(out)["errors"]
    assert code != 0 and problem["code"] == "NOT_AVAILABLE"  # an alias is no artifact's name


def test_toft_dataset_write_is_refused_and_says_how_to_write(tenant, run):
    code, out, err = run("--json", "dataset", "write", "sales.orders")
    assert code != 0
    (problem,) = json.loads(out)["errors"]
    assert problem["code"] == "VALUE_REQUIRED"
    assert "s.dataset.write('sales.orders', value=table)" in problem["hint"]
    assert "toft dataset fetch-all sales.raw --to sales.orders" in problem["hint"]
    runs = ok(tenant.dispatch("runs.recent")).report["runs"]
    assert "dataset.write" not in [r["operation"] for r in runs]  # refused before a run
    code, out, err = run("dataset", "write", "sales.orders")
    assert code != 0 and "VALUE_REQUIRED" in out + err


def test_fetch_all_to_writes_a_table_from_the_cli(tenant, run):
    ok(write(tenant, "sales.raw", orders(4)))
    code, out, _ = run("--json", "dataset", "fetch-all", "sales.raw", "--to", "sales.orders")
    assert code == 0, out
    written = json.loads(out)["report"]["written"]
    assert (written["table"], written["rows"], written["created"]) == ("sales.orders", 4, True)
    assert ok(tenant.dispatch("dataset.fetch_all", table="sales.orders")).value.num_rows == 4


def test_fetch_all_to_merges_by_key_from_the_cli(tenant, run):
    ok(write(tenant, "sales.orders", orders(2)))
    ok(write(tenant, "sales.raw", orders(4, note="new")))
    to = ("dataset", "fetch-all", "sales.raw", "--to", "sales.orders", "--mode", "merge")
    code, out, err = run(*to)
    assert code != 0 and "INVALID_PARAMS" in out + err and "--keys" in out + err
    code, out, _ = run("--json", *to, "--keys", "id")
    assert code == 0, out
    written = json.loads(out)["report"]["written"]
    assert (written["mode"], written["version"], written["rows"]) == ("merge", 1, 4)
    rows = ok(tenant.dispatch("dataset.fetch_all", table="sales.orders")).value.to_pylist()
    assert sorted((r["id"], r["note"]) for r in rows) == [(i, "new") for i in range(4)]


def test_fetch_all_sql_queries_the_lakes_from_the_cli(tenant, run):
    ok(write(tenant, "sales.orders", orders(3)))
    code, out, _ = run("--json", "dataset", "fetch-all", "--sql", "select * from sales.orders")
    assert code == 0, out
    got = json.loads(out)
    id_ = ok(tenant.dispatch("dataset.show", table="sales.orders")).report["version_id"]
    assert got["report"] == {
        "versions": {"sales.orders": 0},
        "version_ids": {"sales.orders": id_},
        "strictest_lake": "sales",
        "read": "sales.orders@0 (the newest then)",
    }
    assert [row["id"] for row in got["value"]] == [0, 1, 2]
    code, out, _ = run("dataset", "fetch-all", "--sql", "select id from sales.orders where id = 2")
    assert code == 0 and "2" in out, out
    code, out, _ = run("--json", "dataset", "fetch-all", "--sql", "drop view sales.orders")
    (problem,) = json.loads(out)["errors"]
    assert code != 0 and problem["code"] == "READ_ONLY_SQL"
    for verb in ("fetch-one", "fetch-many", "fetch-all"):  # neither a table nor a query
        code, out, _ = run("--json", "dataset", verb)
        (problem,) = json.loads(out)["errors"]
        assert code != 0 and problem["code"] == "TABLE_OR_SQL"
        assert (
            f"toft --tenant t dataset {verb} --sql 'SELECT * FROM sales.orders'" in problem["hint"]
        )
        assert f"toft --tenant t dataset {verb} sales.orders" in problem["hint"]


def test_an_interval_is_said_in_words_in_the_terminal_and_in_json(tenant, run):
    ok(write(tenant, "sales.orders", orders(1)))
    sql = "select interval '1 month 2 days 3 hours' as i, [interval 1 day] as l from sales.orders"
    code, out, _ = run("dataset", "fetch-all", "--sql", sql)
    assert code == 0 and '1 month 2 days 03:00:00  ["1 day"]' in out
    code, out, _ = run("--json", "dataset", "fetch-all", "--sql", sql)
    assert json.loads(out)["value"] == [{"i": "1 month 2 days 03:00:00", "l": ["1 day"]}]


def test_a_terminal_asks_for_the_table_when_no_query_is_given(tenant, capsys, monkeypatch):
    """`table` is optional now that `sql` can stand in for it: a terminal still asks for the
    table when neither is given, and asks nothing when the query is."""
    ok(write(tenant, "sales.orders", orders(3)))
    asked = answer_prompts(monkeypatch, "sales.orders")
    code, out, _ = run_cli(["--tenant", "t", "dataset", "fetch-all"], capsys, monkeypatch, tty=True)
    assert code == 0, out
    assert [p.split(" ")[0] for p in asked] == ["table"]
    asked.clear()
    query = ["--sql", "select 1 as x"]
    code, out, _ = run_cli(
        ["--tenant", "t", "dataset", "fetch-all", *query], capsys, monkeypatch, tty=True
    )
    assert code == 0 and asked == [], (out, asked)


# -- stats, check and reconcile --------------------------------------------------------------


def accounts(last: str) -> pa.Table:
    return pa.table(
        {
            "account_id": [1, 2],
            "branch": ["HN", "SG"],
            "balance": pa.array([Decimal("1.00"), Decimal(last)], pa.decimal128(38, 2)),
        }
    )


def test_stats_prints_each_column(tenant, run):
    ok(write(tenant, "sales.orders", orders()))
    code, out, err = run("dataset", "stats", "sales.orders")
    assert code == 0, err
    assert "column_name" in out and "DECIMAL(18,2)" in out and "null_count" in out
    code, out, _ = run("--json", "dataset", "stats", "sales.orders@0")
    columns = json.loads(out)["report"]["columns"]
    assert [c["column_name"] for c in columns] == ["id", "amt", "ts", "note"]


def test_a_failed_check_prints_its_verdicts_and_exits_1(tenant, run):
    ok(write(tenant, "sales.orders", orders(3)))
    rules = '[{"type": "not_null", "column": "amt"}, {"type": "row_count", "min": 1}]'
    code, out, err = run("dataset", "check", "sales.orders", "--rules", rules)
    assert code == 1 and "RULE_FAILED" in err and "hint:" in err
    assert "rule 1 (not_null): 2 violations" in err and "row_count" not in err
    assert "verdicts" in out and "not_null" in out  # the verdicts, on stdout
    code, out, _ = run("--json", "dataset", "check", "sales.orders", "--rules", rules)
    data = json.loads(out)
    assert code == 1 and data["errors"][0]["code"] == "RULE_FAILED"
    assert [v["violations"] for v in data["report"]["verdicts"]] == [2, 0]
    assert data["report"]["verdicts"][0]["sample"][0]["id"] == 1
    passing = '[{"type": "not_null", "column": "id"}]'
    code, out, err = run("dataset", "check", "sales.orders", "--rules", passing)
    assert code == 0, err


def test_a_warn_rule_prints_a_warning_and_exits_0(tenant, run):
    ok(write(tenant, "sales.orders", orders(3)))
    rules = '[{"type": "not_null", "column": "amt", "level": "warn"}]'
    code, out, err = run("dataset", "check", "sales.orders", "--rules", rules)
    assert code == 0 and "RULE_WARNING" in out + err


def test_check_reads_a_rules_file_from_the_cli(tenant, run):
    ok(write(tenant, "sales.orders", orders(3)))
    ok(tenant.dispatch("storage.create", scope="work/rules"))
    text = b'[[rules]]\ntype = "not_null"\ncolumn = "amt"\nlevel = "warn"\n'
    ok(tenant.dispatch("storage.write_file", text, scope="work/rules", path="orders.toml"))
    argv = ("dataset", "check", "sales.orders", "--rules-scope", "work/rules")
    code, out, _ = run("--json", *argv, "--rules-file", "orders.toml")
    data = json.loads(out)
    assert code == 0 and data["report"]["verdicts"][0]["level"] == "warn"
    code, out, _ = run("--json", *argv)  # half the pair
    (problem,) = json.loads(out)["errors"]
    assert code == 2 and problem["code"] == "INVALID_PARAMS" and "rules_file" in problem["hint"]
    code, out, _ = run("--json", "dataset", "check", "sales.orders")
    (problem,) = json.loads(out)["errors"]
    assert code == 2 and problem["code"] == "RULES_REQUIRED"


def test_reconcile_exits_1_on_a_difference_and_prints_the_report(tenant, run):
    ok(write(tenant, "sales.a", accounts("2.00")))
    ok(write(tenant, "sales.b", accounts("2.01")))
    args = ("dataset", "reconcile", "sales.a", "sales.b", "--keys", "account_id")
    code, out, err = run(*args)
    assert code == 1 and "TABLES_DIFFER" in err and "hint:" in err
    assert "balance" in out  # the mismatch row is on stdout
    code, out, _ = run(*args, "--json")
    data = json.loads(out)
    assert code == 1 and data["errors"][0]["code"] == "TABLES_DIFFER"
    assert data["report"]["summary"]["mismatched_values"] == 1
    code, out, _ = run(*args, "--group-by", "branch", "--measures", "balance", "--json")
    assert code == 1 and json.loads(out)["report"]["summary"]["group_differences"] == 1
    code, out, err = run("dataset", "reconcile", "sales.a", "sales.a", "--keys", "account_id")
    assert code == 0, err


def test_stats_check_and_reconcile_complete_tables_and_scopes(tenant, capsys):
    ok(write(tenant, "sales.orders", orders()))
    ok(tenant.dispatch("storage.create", scope="work/rules"))
    for words in (("dataset", "stats"), ("dataset", "check"), ("dataset", "reconcile")):
        assert offered(capsys, *words, "") == ["sales.orders", "@last"], words
    assert offered(capsys, "dataset", "reconcile", "sales.orders", "") == [
        "sales.orders",
        "@last",
    ]
    scopes = offered(capsys, "dataset", "check", "sales.orders", "--rules-scope", "work/r")
    assert scopes == ["work/rules"]


# -- notes, contracts and the doctor ---------------------------------------------------------


def test_a_note_and_a_contract_from_the_cli(tenant, run):
    ok(write(tenant, "sales.orders", orders(2)))
    code, out, err = run("dataset", "annotate", "sales.orders", "The web shop's orders.")
    assert code == 0, err
    rules = '[{"type": "unique", "columns": ["id"]}]'
    code, out, err = run("dataset", "contract", "sales.orders", "--rules", rules)
    assert code == 0, err
    code, out, _ = run("dataset", "show", "sales.orders")
    lines = out.splitlines()
    assert code == 0 and "note: The web shop's orders." in lines
    contract = [x.split() for x in lines[lines.index("contract:") + 1 :]]
    told = ["count:", "id:", "checked_as:", "tested:", "broken:", "fresh_for_s:", "others:"]
    assert [name for name, *_ in contract[:7]] == told
    assert contract[7:-1] == [  # and the mark
        ["rules:"],
        ["type", "columns", "level"],
        ["unique", '["id"]', "error"],
    ]
    code, out, _ = run("--json", "dataset", "fetch-all", "sales.orders", "--to", "sales.orders")
    doc = json.loads(out)  # its own rows again: every id twice
    assert code == 1 and [e["code"] for e in doc["errors"]] == ["CONTRACT_FAILED"]
    assert "rule 1 (unique): 2 violations" in doc["errors"][0]["message"]
    code, out, _ = run("--json", "dataset", "check", "sales.orders")  # no rules: its contract
    assert code == 0 and len(json.loads(out)["report"]["verdicts"]) == 1
    code, out, err = run("dataset", "contract", "sales.orders", "--clear")
    assert code == 0, err
    code, _, err = run("dataset", "contract", "sales.orders")  # nothing to do
    assert code == 2 and "--clear" in err


def test_a_contract_from_a_rules_file_and_what_completes(tenant, run, capsys):
    ok(write(tenant, "sales.orders", orders(2)))
    ok(tenant.dispatch("storage.create", scope="work/rules"))
    text = '[[rules]]\ntype = "not_null"\ncolumn = "id"\n'
    params = {"scope": "work/rules", "path": "orders.toml"}
    ok(tenant.dispatch("storage.write_file", text.encode("utf-8"), **params))
    argv = ("--rules-scope", "work/rules", "--rules-file", "orders.toml")
    code, _, err = run("dataset", "contract", "sales.orders", *argv)
    assert code == 0, err
    assert offered(capsys, "dataset", "annotate", "sales.o") == ["sales.orders"]
    assert offered(capsys, "dataset", "contract", "sales.o") == ["sales.orders"]
    assert offered(capsys, "dataset", "contract", "x", "--rules-scope", "w") == [
        "work/rules",
        "work/sales",
    ]
    assert offered(capsys, "dataset", "doctor", "--lake", "s") == ["sales"]


def test_the_doctor_from_the_cli(tenant, run):
    ok(write(tenant, "sales.orders", orders(2)))
    code, out, err = run("dataset", "doctor")
    assert code == 0 and "sales" in out and err == ""
    lake = lake_folder(tenant)
    (lake / "notes.txt").write_text("x", encoding="utf-8")
    code, out, err = run("dataset", "doctor", "--lake", "sales")
    assert code == 0 and "STRAY_ENTRY" in err  # a warning: the call itself succeeded
    code, out, _ = run("--json", "dataset", "doctor", "--lake", "sales", "--deep")
    doc = json.loads(out)
    assert code == 0 and [w["code"] for w in doc["warnings"]] == ["STRAY_ENTRY"]
    assert doc["report"]["lakes"] == [
        {"lake": "sales", "scope": "work/sales", "tables": 1, "opened": 1, "issues": 1}
    ]
    code, _, err = run("dataset", "doctor", "--lake", "nope")
    assert code == 3 and "LAKE_NOT_FOUND" in err


@pytest.mark.parametrize("given", ["--parquet", "--classification", "--level-from"])
def test_write_offers_nothing_a_calling_operation_sets(tenant, run, given):
    code, out, err = run("dataset", "write", "sales.orders", given, "public")
    assert (code, out) == (2, "") and given in err
