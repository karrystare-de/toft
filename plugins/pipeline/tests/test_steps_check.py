"""The `check` step: rows tested against rules, with the verdicts `dataset.check` gives for the same
rules on the same rows."""

from __future__ import annotations

import datetime as dt
import math
import random
from typing import Any

import pyarrow as pa
import pytest

from toft.core.errors import HandlerError

from .conftest import ok
from .running import run_over
from .stepping import SECRET, pipeline_with, refusal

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


def test_a_pipeline_with_a_check_is_refused_until_a_run_can_do_it(lakes):
    """Refused by its name before a row is read, and never passed over."""
    rules = [{"type": "not_null", "column": "id"}]
    error = refusal(lambda: run_over(lakes, ROWS, ("check", {"rules": rules})))
    assert error.code == "STEP_NOT_RUNNABLE" and error.hint
    assert error.message.startswith("step `over` (check): this toft can save a pipeline with")
