"""The contract every write to a table keeps, wherever the write runs: here in main, and in
`test_jobs.py` in a job. The table is checked as the write would leave it, before anything is
committed. `test_write_lock.py` tests the lock between processes."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from typing import Any

import deltalake
import duckdb
import pyarrow as pa
import pytest

from toft.contracts import Status
from toft.core import locks
from toft.core.errors import ErrorCategory
from toft.core.tenant import TenantContext, toft_home
from toft.testing import folder_link
from toft_dataset import handlers, locking
from toft_dataset.types.delta import tables as delta_tables
from toft_dataset.types.duckdb import engine

from .conftest import (
    LINK_KINDS,
    NOT_NULL,
    UNIQUE,
    annotate,
    as_json,
    contract,
    dataset_catalog,
    drop,
    error,
    history,
    lake_folder,
    ok,
    orders,
    own,
    read,
    shown,
    table_locks,
    with_ids,
    write,
)

SENTINEL = "ROW-SENTINEL-77e2"
HINT_SET = "toft dataset contract sales.orders --rules-scope SCOPE --rules-file FILE"


def lock_file(s: Any, table: str = "orders") -> Any:
    """The table's write lock: one write under a contract at a time."""
    return table_locks(s, table) / "write.lock"


def temp_left(s: Any) -> list[str]:
    """The temp scopes the calls left: none, as each is discarded with its call."""
    return [t["scope"] for t in ok(s.dispatch("storage.list", kind="temp")).report["scopes"]]


# -- what a write checks -------------------------------------------------------------------


def test_an_append_is_checked_with_the_rows_the_table_holds(t):
    ok(write(t, "sales.orders", orders(2)))  # version 1: ids 0 and 1, twice each
    ok(contract(t, rules=UNIQUE))
    res = write(t, "sales.orders", with_ids(7, 8))  # no duplicate among the new rows
    e = error(res)
    assert (e.code, e.category) == ("CONTRACT_FAILED", ErrorCategory.CONFLICT)
    assert e.message == "1 contract rule failed on sales.orders: rule 1 (unique): 2 violations"
    (v,) = res.report["verdicts"]
    assert (v["passed"], v["violations"]) == (False, 2)  # ids 0 and 1, both in the old rows
    assert {k: res.report[k] for k in ("table", "version", "dry_run", "mode")} == {
        "table": "sales.orders",
        "version": 1,  # unchanged: nothing was written
        "dry_run": False,
        "mode": "append",
    }
    assert (res.metrics["rules"], res.metrics["failed"], res.metrics["warned"]) == (1, 1, 0)
    assert (shown(t)["version"], shown(t)["rows"]) == (1, 4)
    assert not lock_file(t).exists() and temp_left(t) == []


def test_an_overwrite_is_checked_on_the_new_rows_alone(t):
    ok(write(t, "sales.orders", orders(2)))  # duplicates in the rows the overwrite replaces
    ok(contract(t, rules=UNIQUE))
    res = ok(write(t, "sales.orders", with_ids(0, 1), mode="overwrite"))
    assert res.report["verdicts"][0]["passed"] is True and res.report["version"] == 2
    bad = write(t, "sales.orders", with_ids(3, 3), mode="overwrite")
    assert error(bad).code == "CONTRACT_FAILED"
    assert (bad.report["version"], bad.report["mode"]) == (2, "overwrite")
    assert bad.report["verdicts"][0]["violations"] == 1
    assert sorted(ok(read(t, "sales.orders")).value.column("id").to_pylist()) == [0, 1]


def test_a_failed_warn_rule_writes_with_a_warning(t):
    ok(contract(t, rules=[{"type": "not_null", "column": "amt", "level": "warn"}]))
    res = ok(write(t, "sales.orders", orders(2)))  # one null amt in the old rows, one in the new
    (w,) = res.warnings
    assert w.code == "CONTRACT_WARNING" and "verdicts" in w.hint
    assert w.message == (
        "a warn-level rule of sales.orders's contract failed: rule 1 (not_null): 2 violations"
    )
    assert res.report["version"] == 1 and res.report["rows"] == 2
    (v,) = res.report["verdicts"]
    assert (v["passed"], v["level"], len(v["sample"])) == (False, "warn", 2)
    assert (res.metrics["rules"], res.metrics["failed"], res.metrics["warned"]) == (1, 0, 1)
    assert (res.metrics["rows"], res.metrics["batches"]) == (2, 1)
    assert shown(t)["version"] == 1 and temp_left(t) == []


def test_a_dry_run_checks_the_contract_and_writes_nothing(t):
    ok(contract(t, rules=UNIQUE))
    good = ok(write(t, "sales.orders", with_ids(7, 8), dry_run=True))
    assert own(good.report) == {
        "table": "sales.orders",
        "version": 1,  # the version a write would make
        "rows": 2,
        "mode": "append",
        "created": False,
        "dry_run": True,
        "rows_before": 2,
        "rows_after": 4,
        "contract_id": shown(t)["contract"]["id"],
        "broken": None,
        "verdicts": [
            {
                "rule": "1:unique",
                "type": "unique",
                "name": None,
                "level": "error",
                "passed": True,
                "violations": 0,
                "sample": [],
            }
        ],
    }
    assert not good.artifacts  # wrote nothing, touched nothing
    bad = write(t, "sales.orders", with_ids(0, 9), dry_run=True)
    assert error(bad).code == "CONTRACT_FAILED"
    assert (bad.report["dry_run"], bad.report["version"]) == (True, 0)
    assert bad.report["verdicts"][0]["sample"] == [{"id": 0, "duplicates": 2}]
    assert shown(t)["version"] == 0
    held = locks.try_lock(lock_file(t))  # another write is on: a dry run takes no lock
    try:
        ok(write(t, "sales.orders", with_ids(7), dry_run=True))
    finally:
        locks.drop(held, lock_file(t))
    other = error(write(t, "sales.orders", pa.table({"code": ["a"]}), dry_run=True))
    assert other.code == "SCHEMA_MISMATCH"  # the schema is compared before the contract


def test_a_real_session_checks_a_write_in_main_without_a_runtime(main):
    ok(write(main, "sales.orders", orders()))
    ok(contract(main, rules=UNIQUE))
    assert error(write(main, "sales.orders", with_ids(1))).code == "CONTRACT_FAILED"
    res = ok(write(main, "sales.orders", with_ids(5)))
    assert res.report["version"] == 1 and res.report["verdicts"][0]["passed"] is True


def test_a_write_with_no_contract_opens_no_duckdb_and_takes_no_write_lock(t, monkeypatch):
    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a write without a contract reached this")

    ok(annotate(t))  # a note alone is no contract
    monkeypatch.setattr(handlers, "duckdb_engine", forbidden)
    monkeypatch.setattr(locking, "one_write", forbidden)
    monkeypatch.setattr(delta_tables, "staged", forbidden)
    res = ok(write(t, "sales.orders", orders(2)))
    assert own(res.report) == {
        "table": "sales.orders",
        "version": 1,
        "rows": 2,
        "mode": "append",
        "created": False,
        "dry_run": False,
        "rows_before": 2,
        "rows_after": 4,
    }
    assert res.classification is None and set(res.metrics) == {"rows", "batches"}
    ok(write(t, "sales.orders", orders(2), dry_run=True))
    ok(contract(t, rules=[{"type": "row_count", "min": 1}]))
    with_contract = write(t, "sales.orders", orders(2))
    assert with_contract.status is Status.FAILED  # the patched entry points are the ones used


def test_the_contract_reads_the_values_the_table_will_hold(s):
    """Two nanosecond timestamps in one microsecond are one value in the table, so one to a
    `unique` rule: the rows are cast before the contract reads them, and cut once."""
    first = pa.table({"at": pa.array([1], pa.timestamp("ns", "UTC"))})
    ok(write(s, "sales.ticks", first))
    ok(contract(s, "sales.ticks", rules=[{"type": "unique", "columns": ["at"]}]))
    same = pa.table({"at": pa.array([1_000_000_001, 1_000_000_002], pa.timestamp("ns", "UTC"))})
    assert error(write(s, "sales.ticks", same)).code == "CONTRACT_FAILED"
    res = ok(write(s, "sales.ticks", same.slice(0, 1)))
    (w,) = res.warnings
    assert w.code == "TIMESTAMP_TRUNCATED" and "1 value of at" in w.message


# -- the rows are read once ----------------------------------------------------------------


def feed(s: Any, **params: Any) -> Any:
    """sales.raw's rows into sales.orders, as a reader (`fetch_all(to=)`)."""
    return s.dispatch("dataset.fetch_all", table="sales.raw", to="sales.orders", **params)


def test_fetch_all_to_returns_the_write_s_verdicts_as_its_own(t):
    ok(write(t, "sales.raw", with_ids(1, 5, note=SENTINEL)))
    ok(contract(t, rules=UNIQUE))
    res = feed(t)
    e = error(res)
    assert e.code == "CONTRACT_FAILED" and SENTINEL not in e.message + e.hint
    written = res.report["written"]
    assert (written["table"], written["version"]) == ("sales.orders", 0)
    assert written["verdicts"][0]["sample"] == [{"id": 1, "duplicates": 2}]
    assert (res.report["table"], res.report["version"]) == ("sales.raw", 0)  # what it read
    assert (res.metrics["rules"], res.metrics["failed"]) == (1, 1)
    assert shown(t)["version"] == 0 and temp_left(t) == []
    warn = [{**NOT_NULL, "column": "amt", "level": "warn"}, *UNIQUE]
    ok(contract(t, rules=warn))
    res = ok(feed(t, mode="overwrite"))
    assert [w.code for w in res.warnings] == ["CONTRACT_WARNING"]
    assert [v["passed"] for v in res.report["written"]["verdicts"]] == [False, True]
    assert SENTINEL not in history(t)  # the samples stay out of it


def test_a_checked_reader_is_read_once_and_its_rows_are_all_written(t, monkeypatch):
    ok(write(t, "sales.raw", with_ids(*range(10, 510))))
    ok(contract(t, rules=UNIQUE))
    opened: list[str] = []
    real = delta_tables.read_batches

    def counted(read: delta_tables.Whole, size: int) -> Any:
        opened.append(read.found.ref.name)
        return real(read, size)

    monkeypatch.setattr(delta_tables, "read_batches", counted)
    res = ok(feed(t))
    assert opened == ["sales.raw"] and res.report["written"]["rows"] == 500
    assert shown(t)["rows"] == 502


def test_the_schema_is_compared_before_a_row_is_staged(t, monkeypatch):
    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a row was staged")

    ok(contract(t, rules=UNIQUE))
    monkeypatch.setattr(delta_tables, "staged", forbidden)
    e = error(write(t, "sales.orders", pa.table({"code": ["a"]})))
    assert e.code == "SCHEMA_MISMATCH"
    assert not lock_file(t).exists() and temp_left(t) == []


def test_a_source_that_fails_while_it_is_staged_writes_nothing(t):
    ok(contract(t, rules=UNIQUE))

    def batches() -> Iterator[pa.RecordBatch]:
        yield from with_ids(5).to_batches()
        raise ValueError(f"the source broke at {SENTINEL}")

    reader = pa.RecordBatchReader.from_batches(orders(0).schema, batches())
    e = error(write(t, "sales.orders", reader))
    assert e.code == "VALUE_STREAM_FAILED" and SENTINEL not in e.message + e.hint
    assert shown(t)["version"] == 0 and not lock_file(t).exists() and temp_left(t) == []


# -- refusals ------------------------------------------------------------------------------


def test_the_level_is_refused_before_the_contract_is_looked_at(t):
    """A write too strict for the lake is told so, not what its contract says: also when the
    contract can't be read."""
    ok(contract(t, rules=UNIQUE))
    with dataset_catalog() as cat:
        cat.execute("UPDATE entries SET rules_json = 'null'")
    ok(t.dispatch("storage.create", scope="work/hr", kind="lake", classification="restricted"))
    ok(write(t, "hr.pay", with_ids(1), allow_classification="restricted"))
    e = error(t.dispatch("dataset.fetch_all", table="hr.pay", to="sales.orders"))
    assert e.code == "CLASSIFICATION_BLOCKED"


def test_a_write_and_a_check_are_refused_while_the_contract_cannot_be_read(t):
    ok(contract(t, rules=UNIQUE))
    with dataset_catalog() as cat:
        cat.execute("UPDATE entries SET rules_json = ?", (SENTINEL,))
    for refused in (
        write(t, "sales.orders", with_ids(5)),
        write(t, "sales.orders", with_ids(5), mode="overwrite"),
        write(t, "sales.orders", with_ids(5), dry_run=True),
        t.dispatch("dataset.check", table="sales.orders"),  # the contract, checked
    ):
        e = error(refused)
        assert (e.code, e.category) == ("CONTRACT_UNREADABLE", ErrorCategory.CONFLICT)
        assert e.message == "sales.orders's contract cannot be read"
        assert f"Set it again: {HINT_SET}" in e.hint and "--clear" in e.hint
    assert shown(t)["version"] == 0 and SENTINEL not in history(t)
    ok(t.dispatch("dataset.check", table="sales.orders", rules=UNIQUE))  # rules given: no contract
    ok(contract(t, clear=True))  # put right
    assert ok(write(t, "sales.orders", with_ids(5))).report["version"] == 1


def test_messages_name_a_rule_by_place_kind_and_count_and_never_a_value(t):
    """A rule may hold a value (its name, a bound, a list) and a failing row holds data: the
    verdicts keep them, in the report; a message and run history never do."""
    ok(write(t, "sales.orders", orders(1, note=SENTINEL)))  # version 1: id 0 again
    rules = [
        {
            "type": "accepted_values",
            "column": "note",
            "values": ["LIST-kilo47"],
            "name": "NAME-kilo47",
        },
        *UNIQUE,
        {"type": "row_count", "max": 2},
    ]
    ok(contract(t, rules=rules))
    res = write(t, "sales.orders", orders(1, note=SENTINEL))
    e = error(res)
    assert e.message == (
        "3 contract rules failed on sales.orders: rule 1 (accepted_values): 4 violations; "
        "rule 2 (unique): 1 violation; rule 3 (row_count): 4 rows"
    )
    for said in ("verdicts", "Nothing was written", "toft dataset check sales.orders", HINT_SET):
        assert said in e.hint
    first, _, third = res.report["verdicts"]  # the report keeps every verdict and its rows
    assert first["name"] == "NAME-kilo47" and SENTINEL in {r["note"] for r in first["sample"]}
    assert third["detail"] == "4 rows, max 2"
    kept = history(t)
    for value in (SENTINEL, "LIST-kilo47"):
        assert value not in kept
    assert "kilo47" not in json.dumps([x.to_dict() for x in (*res.errors, *res.warnings)])


@pytest.mark.parametrize(
    ("rule", "code", "near"),
    [
        ({"type": "not_null", "column": "nte"}, "INVALID_RULES", "Did you mean `note`?"),
        ({"type": "expect", "expr": f"{SENTINEL[:3]} == 'x'"}, "EXPRESSION_INVALID", "columns are"),
        (
            {"type": "sql", "sql": f'SELECT * FROM data WHERE note = "{SENTINEL}"'},
            "INVALID_RULES",
            "note",
        ),
        (
            {"type": "sql", "sql": f"SELECT * FROM read_text('{SENTINEL}')"},
            "SQL_SANDBOX_REFUSED",
            "no files",
        ),
    ],
)
def test_a_contract_rule_that_cannot_run_says_which_and_repeats_none_of_it(t, rule, code, near):
    """A rule of the contract that cannot run on the table is the contract's to fix. DuckDB's
    words can repeat the rule, so the refusal names its place and kind; a trial check with
    the same rules says them."""
    ok(contract(t, rules=[*UNIQUE, {**rule, "name": "NAME-kilo47"}]))
    before = history(t)
    for res in (
        write(t, "sales.orders", with_ids(5)),
        t.dispatch("dataset.check", table="sales.orders"),
    ):
        e = error(res)
        assert e.code == code
        assert e.message.startswith(
            f"rule 2 ({rule['type']}) of sales.orders's contract cannot run on the table"
        )
        assert HINT_SET in e.hint and "toft dataset check sales.orders --rules-scope" in e.hint
        assert near in e.hint
        assert SENTINEL not in as_json(res) and "kilo47" not in as_json(res)
    assert SENTINEL not in history(t).replace(before, "")
    assert shown(t)["version"] == 0 and not lock_file(t).exists() and temp_left(t) == []
    ok(contract(t, rules=[NOT_NULL]))
    assert ok(write(t, "sales.orders", orders(2))).report["version"] == 1  # the lock is free


@pytest.mark.parametrize(
    "rule",
    [
        {"type": "not_null", "column": "note"},
        {"type": "expect", "expr": "note != 'x'"},
        {"type": "sql", "sql": "SELECT * FROM data WHERE note = 'kilo47'"},
    ],
)
def test_a_warn_rule_that_cannot_run_lets_the_write_through_with_a_warning(t, rule):
    """An overwrite that drops the rule's column: the rule is the contract's to fix, and a
    warn-level one never stops a write."""
    ok(contract(t, rules=[*UNIQUE, {**rule, "level": "warn", "name": "NAME-kilo47"}]))
    ids_only = pa.table({"id": pa.array([1, 2], pa.int64())})
    for dry_run in (True, False):
        res = ok(write(t, "sales.orders", ids_only, mode="overwrite", dry_run=dry_run))
        (w,) = res.warnings
        assert w.code == "CONTRACT_WARNING"
        kind = rule["type"]
        assert w.message.endswith(f"failed: rule 2 ({kind}): it cannot run on the table")
        assert "toft dataset check sales.orders" in w.hint and "kilo47" not in w.message + w.hint
        assert res.metrics["rules"] == 2 and res.metrics["warned"] == 1
        passed, unable = res.report["verdicts"]
        assert passed["passed"] and not unable["passed"]
        assert (unable["violations"], unable["sample"]) == (0, [])
        assert unable["detail"] == "it cannot run on the table"
    assert shown(t)["version"] == 1
    checked = ok(t.dispatch("dataset.check", table="sales.orders"))  # as a write would say it
    (w,) = checked.warnings
    assert "rule 2" in w.message and "toft dataset check sales.orders" in w.hint
    ok(contract(t, rules=[{**rule, "level": "error"}]))  # the same rule, as an error
    e = error(write(t, "sales.orders", ids_only))
    assert "rule 1" in e.message and "cannot run on the table" in e.message


def test_a_warn_rule_that_is_cut_short_still_refuses_the_write(t, monkeypatch):
    """An interrupt (Ctrl-C), or no memory left, says nothing of the rule."""

    class Interrupted:
        def __init__(self, con: Any) -> None:
            self.con = con

        def __getattr__(self, name: str) -> Any:
            return getattr(self.con, name)

        def execute(self, sql: str, *binds: Any) -> Any:
            if "count(*)" in sql and "id < 0" in sql:
                raise duckdb.InterruptException("INTERRUPT Error: Interrupted!")
            return self.con.execute(sql, *binds)

    real = engine.sandboxed
    monkeypatch.setattr(engine, "sandboxed", lambda *a, **kw: Interrupted(real(*a, **kw)))
    rule = {"type": "sql", "sql": "SELECT * FROM data WHERE id < 0", "level": "warn"}
    ok(contract(t, rules=[rule]))
    e = error(write(t, "sales.orders", with_ids(2)))
    assert e.code == "SQL_ERROR" and "InterruptException" in e.message
    assert shown(t)["version"] == 0


@pytest.mark.parametrize("name", ["__new", "__current", "__NEW"])
def test_a_sql_rule_reads_data_and_the_targets_only(t, name):
    """A rule that names one of a write's own views would pass on writes and be refused by a
    check: both refuse it, and a check with the rule says why."""
    rule = {"type": "sql", "sql": f"SELECT id FROM {name} WHERE id < 0"}
    ok(contract(t, rules=[rule]))
    for refused in (
        write(t, "sales.orders", with_ids(5)),
        write(t, "sales.orders", with_ids(5), mode="overwrite"),
        t.dispatch("dataset.check", table="sales.orders"),
    ):
        assert error(refused).code == "INVALID_RULES"
    assert shown(t)["version"] == 0
    assert (
        f"with name {name}"
        in error(t.dispatch("dataset.check", table="sales.orders", rules=[rule])).message
    )


# -- relationships -------------------------------------------------------------------------


def relationship(to: str, column: str = "id") -> dict[str, Any]:
    return {"type": "relationship", "column": column, "to": to, "to_column": "id"}


def test_a_relationship_reads_its_target_and_counts_its_level(t):
    ok(t.dispatch("storage.create", scope="work/hr", kind="lake", classification="restricted"))
    people = pa.table({"id": pa.array([0, 1, 2], pa.int64())})
    ok(write(t, "hr.people", people, allow_classification="restricted"))
    ok(contract(t, rules=[relationship("hr.people")]))
    good = ok(write(t, "sales.orders", with_ids(2)))
    assert good.classification == "restricted"  # the verdicts read a stricter lake
    bad = write(t, "sales.orders", with_ids(2, 5))
    e = error(bad)
    assert e.code == "CONTRACT_FAILED" and "rule 1 (relationship): 1 violation" in e.message
    assert bad.classification == "restricted"
    assert [row["id"] for row in bad.report["verdicts"][0]["sample"]] == [5]


def test_a_relationship_s_target_in_the_trash_refuses_until_it_is_restored(t):
    ok(t.dispatch("storage.create", scope="work/hr", kind="lake"))
    ok(write(t, "hr.people", with_ids(0, 1, 2, 3)))
    ok(contract(t, rules=[relationship("hr.people")]))
    first = drop(t, "hr.people")
    ok(t.dispatch("dataset.restore", trash_id=first))
    tid = drop(t, "hr.people")
    named = "rule 1 (relationship) of sales.orders's contract names hr.people"
    e = error(write(t, "sales.orders", with_ids(3)))
    assert e.code == "TABLE_NOT_FOUND" and named in e.message
    assert f"toft dataset restore {tid}" in e.hint and "alias" not in e.hint
    (w,) = [w for w in t.dispatch("dataset.doctor").warnings if w.code == "CONTRACT_TARGET_GONE"]
    assert named in w.message and f"toft dataset restore {tid}" in w.hint
    ok(t.dispatch("dataset.restore", trash_id=tid))
    ok(write(t, "sales.orders", with_ids(3)))
    lake = ok(t.dispatch("storage.trash", scope="work/hr")).report["trash_id"]  # its whole lake
    e = error(write(t, "sales.orders", with_ids(2)))
    assert e.code == "LAKE_NOT_FOUND" and f"toft storage restore {lake}" in e.hint
    ok(t.dispatch("storage.restore", trash_id=lake))
    ok(write(t, "sales.orders", with_ids(2)))


def test_a_relationship_never_reads_another_lake_that_took_its_target_s_alias(t):
    """The contract keeps which lake it meant: the alias alone would switch the rule to
    another table, without a word."""
    ok(t.dispatch("storage.create", scope="work/hr", kind="lake"))
    ok(write(t, "hr.people", with_ids(0, 1, 2)))
    ok(contract(t, rules=[relationship("hr.people")]))
    ok(t.dispatch("storage.mark", scope="work/hr", alias="staff"))
    ok(t.dispatch("storage.create", scope="work/other", kind="lake", alias="hr"))
    ok(write(t, "hr.people", with_ids(9)))
    for res in (
        write(t, "sales.orders", with_ids(9)),
        t.dispatch("dataset.check", table="sales.orders"),
    ):
        e = error(res)
        assert (e.code, e.category) == ("LAKE_NOT_FOUND", ErrorCategory.NOT_FOUND)
        assert "rule 1 (relationship)" in e.message and "another lake" in e.message
        assert HINT_SET in e.hint and "name it staff.people" in e.hint
    (w,) = t.dispatch("dataset.doctor").warnings
    assert w.code == "CONTRACT_TARGET_GONE" and "another lake" in w.message
    ok(contract(t, rules=[relationship("staff.people")]))  # the table as it is now
    ok(write(t, "sales.orders", with_ids(2)))


def test_a_relationship_to_the_table_itself_is_no_other_table_that_takes_its_name(s):
    """sales.tree refers to itself; then its lake's alias goes to another lake."""
    tree = pa.table({"id": pa.array([1], pa.int64()), "parent": pa.array([1], pa.int64())})
    ok(write(s, "sales.tree", tree))
    ok(contract(s, "sales.tree", rules=[relationship("sales.tree", "parent")]))
    ok(s.dispatch("storage.mark", scope="work/sales", alias="old"))
    e = error(write(s, "old.tree", tree))
    assert e.code == "LAKE_NOT_FOUND" and "name it old.tree" in e.hint
    # and one that means another lake's table is not itself once their aliases are swapped
    ok(s.dispatch("storage.create", scope="work/hr", kind="lake", alias="hr"))
    ok(write(s, "hr.tree", tree))
    ok(contract(s, "old.tree", rules=[relationship("hr.tree", "parent")]))
    ok(s.dispatch("storage.mark", scope="work/hr", alias="sales"))
    ok(s.dispatch("storage.mark", scope="work/sales", alias="hr"))
    e = error(write(s, "hr.tree", tree, mode="overwrite"))
    assert e.code == "LAKE_NOT_FOUND" and "name it sales.tree" in e.hint


def test_a_warn_relationship_whose_table_is_gone_lets_the_write_through(t):
    ok(t.dispatch("storage.create", scope="work/hr", kind="lake"))
    for table in ("hr.people", "hr.teams"):
        ok(write(t, table, with_ids(0, 1, 2)))
    # the sql rule reads the second target, whatever became of the first
    rules = [
        {**relationship("hr.people"), "level": "warn"},
        {"type": "sql", "sql": "SELECT * FROM data WHERE id NOT IN (SELECT id FROM __to_1)"},
        relationship("hr.teams"),
    ]
    ok(contract(t, rules=rules))
    tid = drop(t, "hr.people")
    (w,) = ok(write(t, "sales.orders", with_ids(2))).warnings
    assert w.message.endswith("rule 1 (relationship): it cannot run on the table")
    assert "CONTRACT_TARGET_GONE" in [w.code for w in t.dispatch("dataset.doctor").warnings]
    ok(t.dispatch("dataset.restore", trash_id=tid))
    log = lake_folder(t, "work/hr") / "people" / "_delta_log"  # there, and can't be opened
    for file in log.iterdir():
        file.write_bytes(b"{")
    assert len(ok(write(t, "sales.orders", with_ids(2))).warnings) == 1
    assert "rule 3" in error(write(t, "sales.orders", with_ids(8))).message


def test_a_relationship_to_the_table_itself_reads_it_after_the_write(s):
    tree = pa.table({"id": pa.array([1], pa.int64()), "parent": pa.array([None], pa.int64())})
    ok(write(s, "sales.tree", tree))
    ok(contract(s, "sales.tree", rules=[relationship("sales.tree", "parent")]))
    # 3's parent is 2, which this write adds: the table after the write has it
    more = pa.table({"id": pa.array([2, 3], pa.int64()), "parent": pa.array([1, 2], pa.int64())})
    ok(write(s, "sales.tree", more))
    orphan = pa.table({"id": pa.array([4], pa.int64()), "parent": pa.array([9], pa.int64())})
    assert error(write(s, "sales.tree", orphan)).code == "CONTRACT_FAILED"
    ok(s.dispatch("dataset.check", table="sales.tree"))  # itself again, as it is


def test_a_relationship_names_its_target_by_alias_and_must_follow_it(t):
    """A contract survives an alias change, but a relationship rule names its other table by
    alias: every write is refused until the contract names it as it is now."""
    ok(t.dispatch("storage.create", scope="work/hr", kind="lake"))
    ok(write(t, "hr.people", pa.table({"id": pa.array([0, 1, 2], pa.int64())})))
    ok(contract(t, rules=[*UNIQUE, relationship("hr.people")]))
    ok(t.dispatch("storage.mark", scope="work/hr", alias="staff"))
    for res in (
        write(t, "sales.orders", with_ids(2)),
        t.dispatch("dataset.check", table="sales.orders"),
    ):
        e = error(res)
        assert e.code == "LAKE_NOT_FOUND" and "rule 2 (relationship)" in e.message
        assert "sales.orders's contract" in e.message and "hr.people" in e.message
        assert HINT_SET in e.hint and "name it staff.people" in e.hint
    # rules given to check name their own tables: no contract to update
    rules = [relationship("hr.people")]
    e = error(t.dispatch("dataset.check", table="sales.orders", rules=rules))
    assert e.code == "LAKE_NOT_FOUND" and "contract" not in e.message + e.hint
    ok(contract(t, rules=[*UNIQUE, relationship("staff.people")]))  # updated: writes again
    assert ok(write(t, "sales.orders", with_ids(2))).report["version"] == 1


def test_a_contract_follows_its_table_through_an_alias_change(t):
    ok(contract(t, rules=UNIQUE))
    ok(t.dispatch("storage.mark", scope="work/sales", alias="shop"))
    assert error(write(t, "shop.orders", with_ids(1))).code == "CONTRACT_FAILED"
    assert ok(write(t, "shop.orders", with_ids(2))).report["verdicts"][0]["passed"] is True


# -- check with no rules -------------------------------------------------------------------


def test_check_without_rules_checks_the_contract(t):
    ok(contract(t, rules=[{"type": "row_count", "min": 1}]))
    res = ok(t.dispatch("dataset.check", table="sales.orders"))
    assert [v["type"] for v in res.report["verdicts"]] == ["row_count"]
    ok(contract(t, rules=[{"type": "row_count", "min": 5, "name": "NAME-kilo47"}]))
    e = error(t.dispatch("dataset.check", table="sales.orders"))
    assert (e.code, e.message) == ("RULE_FAILED", "1 rule failed: rule 1 (row_count): 2 rows")
    # rules given win over the contract
    ok(t.dispatch("dataset.check", table="sales.orders", rules=[{"type": "row_count", "min": 1}]))


def test_check_without_rules_or_a_contract_is_rules_required(t):
    e = error(t.dispatch("dataset.check", table="sales.orders"))
    assert (e.code, e.category) == ("RULES_REQUIRED", ErrorCategory.INVALID_INPUT)
    assert "sales.orders has no contract" in e.message
    assert "--rules-file" in e.hint and "toft dataset contract sales.orders" in e.hint
    ok(contract(t, rules=UNIQUE))
    ok(contract(t, clear=True))
    assert error(t.dispatch("dataset.check", table="sales.orders")).code == "RULES_REQUIRED"


# -- one write at a time -------------------------------------------------------------------


def test_a_second_write_waits_for_the_first_then_is_table_busy(t, monkeypatch):
    ok(contract(t, rules=UNIQUE))
    assert locking.WRITE_WAIT_S == 60  # up to a minute
    monkeypatch.setattr(locking, "WRITE_WAIT_S", 0.2)
    held = locks.try_lock(lock_file(t))  # another handle: another write, on its way
    try:
        e = error(write(t, "sales.orders", with_ids(5)))
        assert (e.code, e.category) == ("TABLE_BUSY", ErrorCategory.CONFLICT)
        assert "sales.orders is being written by another call" in e.message
    finally:
        locks.unlock(held)
    assert shown(t)["version"] == 0 and temp_left(t) == []
    monkeypatch.setattr(locking, "WRITE_WAIT_S", 60.0)
    held = locks.try_lock(lock_file(t))
    waited = threading.Event()
    real = locks.wait_for

    def seen(take: Any, **kwargs: Any) -> Any:  # the other write ends once this one waits
        return real(take, **{**kwargs, "waiting": waited.set})

    monkeypatch.setattr(locks, "wait_for", seen)
    first = threading.Thread(target=lambda: (waited.wait(30), locks.unlock(held)))
    first.start()
    try:
        res = ok(write(t, "sales.orders", with_ids(5)))
    finally:
        first.join()
    assert waited.is_set() and res.report["version"] == 1 and not lock_file(t).exists()


def after_staging(monkeypatch: Any, change: Any) -> None:
    """Make `change()` between the staging of a checked write's rows and its lock: what
    another process does while a slow source is read."""
    real = locking.one_write

    def changed(*write: Any) -> Any:
        change()
        return real(*write)

    monkeypatch.setattr(locking, "one_write", changed)


def test_a_table_another_writer_changed_meanwhile_has_its_schema_compared_again(t, monkeypatch):
    ok(contract(t, rules=UNIQUE))
    folder = str(lake_folder(t) / "orders")
    compared: list[str] = []
    real = delta_tables.fit_for_write

    def counted(found: Any, schema: Any, mode: Any, *rest: Any) -> Any:
        compared.append(mode)
        return real(found, schema, mode, *rest)

    monkeypatch.setattr(delta_tables, "fit_for_write", counted)
    ok(write(t, "sales.orders", with_ids(5)))
    assert len(compared) == 1  # the table was as the first comparison saw it
    other = pa.table({"code": ["a"]})
    after_staging(
        monkeypatch,
        lambda: deltalake.write_deltalake(folder, other, mode="overwrite", schema_mode="overwrite"),
    )
    e = error(write(t, "sales.orders", with_ids(6)))
    assert e.code == "SCHEMA_MISMATCH" and len(compared) == 3
    assert not lock_file(t).exists()


def test_a_table_removed_while_its_contract_is_checked_is_table_gone(t, monkeypatch):
    """toft's own drop waits for the write; a folder removed by hand does not."""
    ok(contract(t, rules=UNIQUE))
    folder, real = lake_folder(t) / "orders", engine.contract

    def removed(*args: Any, **kwargs: Any) -> Any:
        checked = real(*args, **kwargs)
        (folder / "_delta_log").rename(folder / "_gone")
        return checked

    monkeypatch.setattr(engine, "contract", removed)
    assert error(write(t, "sales.orders", with_ids(5))).code == "TABLE_GONE"
    assert not (folder / "_delta_log").exists() and not lock_file(t).exists()


def test_a_table_whose_folder_was_removed_by_hand_is_made_again_under_its_contract(t):
    """Its contract is still there (`dataset.doctor` finds it): a first write keeps it, and
    one it refuses leaves no folder behind."""
    ok(contract(t, rules=UNIQUE))
    (lake_folder(t) / "orders").rename(lake_folder(t).parent / "moved")
    bad = write(t, "sales.orders", with_ids(1, 1))
    assert error(bad).code == "CONTRACT_FAILED" and bad.report["version"] is None
    assert not (lake_folder(t) / "orders").exists()
    res = ok(write(t, "sales.orders", with_ids(1)))
    assert res.report["version"] == 0 and not lock_file(t).exists()


def test_a_file_where_the_table_was_refuses_a_checked_write(t):
    ok(contract(t, rules=UNIQUE))
    folder = lake_folder(t) / "orders"
    folder.rename(lake_folder(t).parent / "moved")
    folder.write_text("mine", encoding="utf-8")  # no folder for the table
    e = error(write(t, "sales.orders", with_ids(5)))
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
    assert str(folder.parent) not in e.message
    assert folder.read_text(encoding="utf-8") == "mine"


def test_a_link_at_the_lock_s_name_is_refused_not_followed(t, tmp_path):
    """The lock is made inside the lake: a link planted at its name never makes, or locks, a
    file outside it."""
    ok(contract(t, rules=UNIQUE))
    outside = tmp_path / "outside.lock"
    try:
        lock_file(t).symlink_to(outside)
    except OSError:
        pytest.skip("this system lets no test make a file symlink")
    e = error(write(t, "sales.orders", with_ids(5)))
    assert e.code == "TABLE_LOCK_FAILED" and not outside.exists()
    assert shown(t)["version"] == 0


@pytest.mark.parametrize("kind", LINK_KINDS)
@pytest.mark.parametrize("linked", ["the table's folder", "its Delta log"])
def test_a_link_to_a_table_is_no_way_around_its_contract(t, kind, linked):
    """A link in the lake to another table of it is no table: a write by the link's name
    would change the other table with no contract, as a contract is kept by folder."""
    ok(contract(t, rules=UNIQUE))
    lake = lake_folder(t)
    if linked == "the table's folder":
        folder_link(lake / "copy", lake / "orders", kind)
    else:
        (lake / "copy").mkdir()
        folder_link(lake / "copy" / "_delta_log", lake / "orders" / "_delta_log", kind)
    for operation, params in (
        ("dataset.write", {}),
        ("dataset.write", {"mode": "overwrite"}),
        ("dataset.write", {"dry_run": True}),
        ("dataset.fetch_all", {}),
        ("dataset.contract", {"rules": UNIQUE}),
        ("dataset.drop", {}),
    ):
        value = with_ids(0) if operation == "dataset.write" else None
        e = error(t.dispatch(operation, value, table="sales.copy", **params))
        assert (e.code, e.category) == ("TABLE_IS_LINK", ErrorCategory.PERMISSION), operation
        assert e.message.startswith("sales.copy is a link") and "sales.copy" not in e.hint
    ok(t.dispatch("dataset.fetch_all", table="sales.orders", to="sales.lines"))
    assert read(t, "sales.lines").value.num_rows == 2  # the rest of the lake works
    assert shown(t)["version"] == 0 and (lake / "orders" / "_delta_log").is_dir()


def test_the_checks_of_a_write_leave_nothing_in_the_tenant(t):
    """No value of a row stays in a temp scope, a log or the catalogs' files."""
    ok(contract(t, rules=UNIQUE))
    ok(write(t, "sales.orders", with_ids(5, note=SENTINEL)))
    error(write(t, "sales.orders", with_ids(5, note=SENTINEL)))
    tenant = TenantContext.at(toft_home(), "t")
    lake = lake_folder(t)
    held = [
        str(path)
        for path in tenant.root.rglob("*")
        if path.is_file()
        and lake not in path.parents
        and path.suffix != ".lock"
        and SENTINEL.encode() in path.read_bytes()
    ]
    assert held == []
