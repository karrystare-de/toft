"""The dataset commands from the CLI, in a real tenant: completion (`table=` and `to=` as lake
tables, `lake=` as aliases, `trash_id` as dropped tables), `@last`, and `toft dataset write`,
which the CLI cannot give rows to."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator

import pytest

from toft.cli import main
from toft.contracts import Status
from toft.dispatch import Dispatcher, NullRunStore
from toft.session import Session
from toft.tenants import MODULE as TENANTS

from .conftest import ok, orders, write

Run = Callable[..., tuple[int, str, str]]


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
