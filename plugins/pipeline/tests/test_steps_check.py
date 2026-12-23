"""The `check` step: rows tested against rules, with the verdicts `dataset.check` gives for the same
rules on the same rows."""

from __future__ import annotations

import datetime as dt
import json
import math
import random
from typing import Any

import pyarrow as pa
import pytest

from toft.contracts import json_value
from toft.core.errors import ErrorCategory, HandlerError

from .conftest import ok, refused
from .running import Look, Numbers, lake_files, run, run_over
from .stepping import SECRET, pipeline_with, refusal, shown

ROWS = pa.table(
    {
        "id": [1, 2, 2, None],
        "status": ["new", "paid", SECRET, None],
        "amount": [1.0, -5.0, math.nan, None],
        "at": pa.array([dt.datetime(2020, 1, 1)] * 4, pa.timestamp("us")),
    }
)
# one of each type but relationship, which a step refuses, some that these rows break and some
# that they keep
RULES: list[dict[str, Any]] = [
    {"type": "not_null", "column": "id"},
    {"type": "not_null", "column": "ID", "level": "warn", "name": "ids"},
    {"type": "unique", "columns": ["id"]},
    {"type": "unique", "columns": ["id", "status"]},
    {"type": "accepted_values", "column": "status", "values": ["new", "paid"]},
    {"type": "accepted_values", "column": "id", "values": [1, 2, 3]},
    {"type": "range", "column": "amount", "min": 0},
    {"type": "range", "column": "id", "max": 100, "level": "warn"},
    {"type": "range", "column": "at", "min": "2021-01-01"},
    {"type": "freshness", "column": "at", "max_age": "30d"},
    {"type": "sql", "sql": "select id, status from data where length(status) > 4;"},
    {"type": "sql", "sql": "select 1 from data where false"},
    {"type": "row_count", "min": 1, "max": 3},
    {"type": "row_count", "min": 1},
    {"type": "columns", "expect": ["id", "status", "amount", "at"]},
    {"type": "columns", "expect": {"id": "string", "status": "string", "missing": "date"}},
    {"type": "expect", "expr": "amount > 0 or status == 'paid'"},
    {"type": "expect", "expr": "amount / 4 < 100", "level": "warn", "name": "small"},
]


@pytest.fixture
def lake(s: Any) -> Any:
    """A session with a lake, whose `dataset.check` runs here: a real one's asks for a runtime."""
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
    return s


def in_a_lake(s: Any, table: pa.Table, rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The verdicts `dataset.check` gives for the same rows in a lake table."""
    ok(s.dispatch("dataset.write", table, table="sales.checked", mode="overwrite"))
    res = s.dispatch("dataset.check", table="sales.checked", rules=rules)
    return [_plain(verdict) for verdict in res.report["verdicts"]]


def _plain(verdict: Any) -> dict[str, Any]:
    """A verdict to compare: the rows it shows of those that break the rule are in no order."""
    found = dict(verdict)
    found["sample"] = sorted(repr(sorted(dict(row).items())) for row in found["sample"])
    return found


def direct(s: Any, table: pa.Table, rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_plain(verdict) for verdict in s.pipeline.check(table, rules)]


def test_check_gives_the_verdict_of_each_rule(lakes):
    found = lakes.pipeline.check(ROWS, RULES)
    broken = {n for n, verdict in enumerate(found, 1) if not verdict["passed"]}
    assert broken == {1, 2, 3, 5, 7, 9, 10, 11, 13, 16, 17, 18}
    assert [found[n - 1]["violations"] for n in (1, 3, 5, 9)] == [1, 1, 1, 4]
    assert found[1]["name"] == "ids" and str(found[1]["level"]) == "warn"


def test_check_gives_the_verdicts_that_dataset_check_gives(lake):
    assert direct(lake, ROWS, RULES) == in_a_lake(lake, ROWS, RULES)


@pytest.mark.parametrize("seed", range(4))
def test_and_so_on_random_rows_with_random_rules(lake, seed):
    """Few enough rows break each rule that both show all of them."""
    chance = random.Random(seed)
    count = 200

    def odd(value: Any, *others: Any) -> Any:
        return chance.choice(others) if chance.random() < 0.03 else value

    table = pa.table(
        {
            "id": pa.array([odd(n, None, 5, -1) for n in range(count)], pa.int64()),
            "status": [odd("ok", None, "", "OK ", "late") for _ in range(count)],
            "amount": pa.array([odd(1.5, None, math.nan, -0.0, -3.0) for _ in range(count)]),
            "day": [odd(dt.date(2026, 1, 1), None, dt.date(1999, 1, 1)) for _ in range(count)],
        }
    )
    rules: list[dict[str, Any]] = []
    for _ in range(30):
        column = chance.choice(table.column_names)
        low = {"id": 0, "status": "a", "amount": 0, "day": "2000-01-01"}[column]
        rules.append(
            chance.choice(
                [
                    {"type": "not_null", "column": column},
                    {"type": "unique", "columns": chance.sample(["id", "status", "day"], 2)},
                    {"type": "range", "column": column, "min": low},
                    {"type": "accepted_values", "column": "status", "values": ["ok", "late"]},
                    {"type": "row_count", "min": chance.choice([1, 500])},
                    {"type": "expect", "expr": f"amount >= {chance.choice([0, 1])}"},
                    {"type": "sql", "sql": "select * from data where id < 0"},
                ]
            )
            | {"level": chance.choice(["warn", "error"])}
        )
    found = direct(lake, table, rules)
    assert found == in_a_lake(lake, table, rules)
    assert {verdict["passed"] for verdict in found} == {True, False}


def test_check_of_no_rows(lake):
    empty = ROWS.slice(0, 0)
    found = direct(lake, empty, RULES)
    assert found == in_a_lake(lake, empty, RULES)
    assert [n for n, verdict in enumerate(found, 1) if not verdict["passed"]] == [10, 13, 14, 16]


# -- refused as it is written ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rules", "code", "said"),
    [
        ([], "INVALID_RULES", "rules must be a non-empty list of rule tables"),
        ([{"type": "nt_null"}], "INVALID_RULES", "rule 1: its type is not a rule type"),
        ([{"type": "not_null"}], "INVALID_RULES", "rule 1 (not_null) needs column"),
        (
            [RULES[0], {"type": "relationship", "column": "id", "to": "a.b", "to_column": "id"}],
            "INVALID_PARAMS",
            "rule 2 (relationship) reads another table, and a step sees its input alone",
        ),
        (
            [RULES[0], {"type": "not_null", "column": SECRET}],
            "INVALID_PARAMS",
            "rule 2 (not_null) names a column its input has not",
        ),
        (
            [{"type": "unique", "columns": ["id", "statu"]}],
            "INVALID_PARAMS",
            "rule 1 (unique) names a column its input has not",
        ),
        (
            [{"type": "range", "column": "amont", "min": 1}],
            "INVALID_PARAMS",
            "rule 1 (range) names a column its input has not",
        ),
        (
            [{"type": "expect", "expr": "amont > 0"}],
            "EXPRESSION_INVALID",
            "rule 1 (expect): 'amont' is not a column here",
        ),
    ],
)
def test_a_bad_rule_is_refused_as_the_pipeline_is_written(lakes, rules, code, said):
    now = refusal(lambda: lakes.pipeline.check(ROWS, rules))
    assert now.code == code and now.message == f"pipeline.check: {said}" and now.hint
    saved = refusal(lambda: pipeline_with([ROWS], "check", {"rules": rules}).validate())
    assert saved.message == f"step `it` (check): {said}" and saved.hint


def test_a_close_column_stands_in_the_hint(lakes):
    error = refusal(lambda: lakes.pipeline.check(ROWS, [{"type": "not_null", "column": "statu"}]))
    assert "Did you mean `status`?" in error.hint
    assert (
        'how="anti"'
        in refusal(
            lambda: lakes.pipeline.check(
                ROWS, [{"type": "relationship", "column": "id", "to": "a.b", "to_column": "id"}]
            )
        ).hint
    )


def test_a_sql_rule_reads_its_input_alone(lakes, tmp_path):
    (tmp_path / "own.txt").write_text(SECRET, encoding="utf-8")
    place = str(tmp_path / "own.txt").replace("\\", "/")
    for sql in (
        f"select content from read_text('{place}')",
        "select 1; select 2",
        "drop view data",
        "select * from other",
    ):
        with pytest.raises(HandlerError) as e:
            lakes.pipeline.check(ROWS, [{"type": "sql", "sql": sql}])
        assert "rule 1 (sql)" in e.value.message and SECRET not in e.value.message + e.value.hint


# -- in a run --------------------------------------------------------------------------------------

NOT_NULL = {"type": "not_null", "column": "id"}


def checked(s: Any, table: pa.Table, rules: list[dict[str, Any]], *after: Any, **more: Any) -> Any:
    """A run that checks `table`'s rows, with what the check's step says in its report."""
    Numbers.held = (table,)
    try:
        return run(s, ("numbers", {"n": 1}), ("check", {"rules": rules}), *after, **more)
    finally:
        Numbers.held = ()


def in_a_run(s: Any, rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The verdicts of a run over the table that `in_a_lake` wrote; it names the step beside
    each."""
    res = run(s, ("lake", {"table": "sales.checked"}), ("check", {"rules": rules}))
    found = [dict(verdict) for verdict in res.report["verdicts"]]
    assert {(verdict.pop("step"), verdict.pop("first_rows")) for verdict in found} == {("s2", None)}
    return [_plain(verdict) for verdict in found]


def test_a_run_gives_the_verdicts_that_dataset_check_gives(lake):
    for table in (ROWS, ROWS.slice(0, 0)):
        assert in_a_lake(lake, table, RULES) == in_a_run(lake, RULES)


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule["type"])
def test_and_so_for_each_rule_alone(lake, rule):
    assert in_a_lake(lake, ROWS, [rule]) == in_a_run(lake, [rule])


def test_rows_that_keep_every_rule_go_on_as_they_are(lakes):
    out = run_over(lakes, ROWS, ("check", {"rules": [{"type": "row_count", "min": 4}]}))
    assert shown(out) == shown(ROWS)


def test_a_rule_that_rows_break_stops_the_run_before_any_later_write(lakes):
    before = lake_files(lakes)
    rules = [{"type": "row_count", "min": 1}, NOT_NULL, {"type": "unique", "columns": ["id"]}]
    write = ("write", {"table": "sales.kept", "mode": "overwrite"})
    res = checked(lakes, ROWS, rules, write)
    error = refused(res, "CHECK_FAILED")
    said = "2 rules failed: rule 2 (not_null): 1 violation; rule 3 (unique): 1 violation"
    assert error.message == f"step `s2` (check): {said}"
    assert "`verdicts`" in error.hint and "level" in error.hint
    assert error.category is ErrorCategory.CONFLICT
    assert res.report["failed"] == "s2" and [line["id"] for line in res.report["steps"]] == [
        "s1",
        "s2",
    ]
    assert [v["passed"] for v in res.report["verdicts"]] == [True, False, False]
    assert res.report["verdicts"][2]["sample"] and res.report["writes"] == []
    assert lake_files(lakes) == before


def test_what_was_written_before_a_check_stays_and_is_said(lakes):
    write = ("write", {"table": "sales.kept", "mode": "overwrite"})
    Numbers.held = (ROWS,)
    res = run(lakes, ("numbers", {"n": 1}), write, ("check", {"rules": [NOT_NULL]}), ("look", {}))
    error = refused(res, "CHECK_FAILED")
    assert "Written before it, and kept: sales.kept version 0." in error.hint and Look.seen == []


def test_a_warn_rule_is_a_warning_and_the_run_goes_on(lakes):
    res = checked(lakes, ROWS, [{**NOT_NULL, "level": "warn", "name": SECRET}], ("look", {}))
    assert res.ok, res.errors
    (warning,) = res.warnings
    assert (warning.code, warning.message) == (
        "CHECK_WARNING",
        "step `s2` (check): a warn-level rule failed: rule 1 (not_null): 1 violation",
    )
    assert SECRET not in warning.message + warning.hint
    assert Look.seen[-1].table.num_rows == 4


def test_a_dry_run_goes_on_after_a_check_and_says_when_it_saw_the_first_rows_only(lakes):
    lake = ("lake", {"table": "sales.orders"})
    rules = [{"type": "row_count", "min": 1000}]
    steps = lake, ("check", {"rules": rules}), ("check", {"rules": rules}), ("look", {})
    res = run(lakes, *steps, dry_run=True, rows=2)
    assert [e.code for e in res.errors] == ["CHECK_FAILED"] * 2
    assert "with only the first 2 rows of a source" in res.errors[0].message
    assert [seen.table.num_rows for seen in Look.seen] == [2]
    assert {v["first_rows"] for v in res.report["verdicts"]} == {2}


def test_no_row_and_no_text_of_a_rule_reaches_run_history(lakes):
    """Not from the verdicts, whose sample rows and names stay in the answer, nor from a rule that
    can't run, which the message names by its place."""
    named = {"type": "accepted_values", "column": "status", "values": ["new"], "name": SECRET}
    found = checked(lakes, ROWS, [named])
    assert SECRET in json.dumps(found.to_dict()["report"]["verdicts"])
    texts = [
        ({"type": "sql", "sql": f"select '{SECRET}'::int as a from data"}, "rule 1 (sql)"),
        (
            {"type": "sql", "sql": f"select nope from data where status = '{SECRET}'"},
            "rule 1 (sql)",
        ),
        ({"type": "expect", "expr": f"status + 1 == '{SECRET}'"}, "rule 1 (expect)"),
        ({"type": "range", "column": "id", "min": SECRET}, "rule 1 (range)"),
    ]
    runs = [found]
    for rule, place in texts:
        res = checked(lakes, ROWS, [rule], ("look", {}))
        (error,) = res.errors
        assert error.message.startswith(f"step `s2` (check): {place} can't run on its rows")
        assert error.hint and Look.seen == []
        # a reason that is left out can be had where nothing is kept
        assert ("toft.pipeline.check(" in error.hint) == error.message.endswith("on its rows")
        assert SECRET not in error.message + error.hint
        runs.append(res)
    for res in runs:
        shown = lakes.dispatch("runs.show", run_id=res.run_id).raise_for_error().report
        log = lakes.dispatch("runs.log", run_id=res.run_id)
        assert SECRET not in json.dumps(json_value(shown)) + json.dumps(log.to_dict())


def test_a_rule_that_divides_by_zero_says_so_in_a_run(lakes):
    rule = {"type": "expect", "expr": "amount / (id - 1) > 0"}
    error = refused(checked(lakes, ROWS, [rule]), "DIVISION_BY_ZERO")
    assert error.message == (
        "step `s2` (check): rule 1 (expect) can't run on its rows: a division by zero"
    )
    assert "safe_divide(a, b)" in error.hint


def test_a_column_no_step_named_before_is_refused_in_the_run(lakes):
    error = refused(checked(lakes, ROWS, [{"type": "not_null", "column": "idd"}]), "INVALID_PARAMS")
    assert error.message == "step `s2` (check): rule 1 (not_null) names a column its input has not"
    assert "Did you mean `id`?" in error.hint


def test_a_check_reads_its_own_input_and_no_file_in_a_run(lakes, tmp_path):
    """Not another step's rows either, by its name or its file."""
    (tmp_path / "own.txt").write_text(SECRET, encoding="utf-8")
    place = str(tmp_path / "own.txt").replace("\\", "/")
    for sql in (f"select content from read_text('{place}')", "select * from s1", "select * from t"):
        rule = {"type": "sql", "sql": sql}
        Numbers.held = (ROWS,)
        res = run(
            lakes, {"id": "t", "op": "numbers", "args": {"n": 1}, "inputs": []},
            {"id": "part", "op": "select", "args": {"columns": ["id"]}},
            ("check", {"rules": [rule]}), ("look", {}),
        )  # fmt: skip
        assert not res.ok and "rule 1 (sql) can't run" in res.errors[0].message, sql
        assert SECRET not in json.dumps(res.to_dict())
