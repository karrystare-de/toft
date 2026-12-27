"""`dataset.rule_query` (ticket 124): the statement that finds the rows that break a rule of a
table's contract, for the console, which puts it on the Scratch page.

What must never happen: it finds other rows than the check counted. So each kind of rule is
checked here over rows that are hard to tell apart, and its statement is run as the page runs it:
what it finds must be the very rows of the verdict, also after the table was written again.
"""

from __future__ import annotations

import datetime as dt
import json
from collections import Counter
from decimal import Decimal

import pyarrow as pa
import pyarrow.compute as pc
import pytest

from toft.core import rules as core_rules
from toft.core.errors import ErrorCategory

from .conftest import as_json, contract, error, history, lake_folder, ok, shown, write
from .test_sql import sql

TODAY = dt.date(2026, 12, 26)
WHOLE = 9_007_199_254_740_993  # a DOUBLE has no such number: 2**53 + 1
HUE = "Hu\u1ebf"  # one letter
HUE_IN_PARTS = "Hue\u0302\u0301"  # the same to a reader, and another text


def people() -> pa.Table:
    """Rows that a rule may take for one another: a null, NaN and "", numbers a DOUBLE rounds, the
    last moment of a day, names with accents and quotes. "Unit price" tells each from the others."""
    at = dt.datetime(2020, 12, 26, tzinfo=dt.UTC)
    midnight = dt.datetime(2020, 12, 26)
    moment = dt.timedelta(microseconds=1)
    nan = float("nan")
    name = ["Đà Nẵng", "Da Nang", "", None, "it's", 'a "b"\r\\', "Đà Nẵng", " "]
    return pa.table(
        {
            "id": pa.array([1, 2, 2, None, None, WHOLE, 1, WHOLE - 1], pa.int64()),
            "name": name,
            "rate": [0.1, float("nan"), None, float("inf"), 1.25, -0.0, 0.3, 1e-7],
            "price": pa.array(
                [Decimal(p) for p in ("0.10", "1.25", "9.99", "10.00", "10.01", "-1.00")]
                + [None, Decimal("0.00")],
                pa.decimal128(10, 2),
            ),
            "day": [TODAY - dt.timedelta(n) for n in range(7)] + [None],
            "at": pa.array(
                [at - dt.timedelta(microseconds=n) for n in range(7)] + [None],
                pa.timestamp("us", "UTC"),
            ),
            "Unit price": pa.array([1, 2, 3, 4, 5, 6, 7, 8], pa.int32()),
            "customer": [1, 2, 3, None, 1, 99, 100, 2],
            "share": pa.array([0.1, 0.5, nan, nan, None, -0.0, 0.25, 1e-7], pa.float32()),
            "city": [HUE, HUE_IN_PARTS, HUE.upper(), HUE, "Hue", "", None, HUE + " "],
            "paid": [True, False, None, True, False, True, None, True],
            "local": pa.array(
                [midnight, midnight - moment, midnight + moment, midnight, None]
                + [midnight + dt.timedelta(1) - moment, midnight + dt.timedelta(1), midnight],
                pa.timestamp("us"),
            ),
        }
    )


HOLD_NOTHING = [  # each is broken by some of the rows above, and by not all of them
    {"type": "not_null", "column": "id"},
    {"type": "not_null", "column": "rate"},  # NaN is a value
    {"type": "unique", "columns": ["id"]},
    {"type": "unique", "columns": ["name"]},
    {"type": "unique", "columns": ["id", "name"]},
    {"type": "accepted_values", "column": "name", "values": ["Đà Nẵng", "it's", ""]},
    {"type": "accepted_values", "column": "id", "values": [1, 2, WHOLE]},
    {"type": "accepted_values", "column": "price", "values": [0.1, 1.25, "9.99"]},
    {"type": "accepted_values", "column": "rate", "values": [0.1, 0.3, 1e-7]},
    {"type": "accepted_values", "column": "rate", "values": [1.25, 1]},
    {"type": "accepted_values", "column": "name", "values": ['a "b"\r\\', "it's"]},
    {"type": "accepted_values", "column": "day", "values": ["2026-12-26", "2026-12-25"]},
    {"type": "range", "column": "id", "max": WHOLE - 1},
    {"type": "range", "column": "id", "min": 1.5, "max": 7.5},
    {"type": "range", "column": "price", "min": 0, "max": 10},
    {"type": "range", "column": "price", "max": "9.99"},
    {"type": "range", "column": "rate", "min": 0.1, "max": 1.25},
    {"type": "range", "column": "day", "min": "2026-12-22", "max": "2026-12-25"},
    {"type": "range", "column": "at", "min": "2020-12-26T07:00:00+07:00"},
    {"type": "range", "column": "Unit price", "min": -3, "max": 5},
    {"type": "relationship", "column": "customer", "to": "sales.customers", "to_column": "id"},
    {"type": "relationship", "column": "customer", "to": "sales.people", "to_column": "id"},
    {"type": "freshness", "column": "at", "max_age": "1d"},
    {"type": "sql", "sql": "SELECT * FROM data WHERE length(name) < 2 -- too short"},
    {"type": "sql", "sql": "SELECT id FROM DATA WHERE customer NOT IN (SELECT id FROM __to_0);"},
    {"type": "sql", "sql": "SELECT id\r\nFROM data -- the ids\r\nWHERE name = E'a \"b\"\\r\\\\'"},
    {"type": "sql", "sql": "WITH data AS (SELECT * FROM data WHERE id > 1) SELECT id FROM data"},
    {"type": "expect", "expr": "price > 1 and name != 'it\\'s'"},
    {"type": "expect", "expr": "rate < 1"},
    # a FLOAT's 0.1 is no DOUBLE's 0.1, and is one that is written as a decimal
    {"type": "accepted_values", "column": "share", "values": [0.1, 0.5]},
    {"type": "range", "column": "share", "max": 0.1},
    {"type": "range", "column": "share", "min": 0.1, "max": "0.25"},
    {"type": "accepted_values", "column": "city", "values": [HUE, "Hue"]},
    {"type": "accepted_values", "column": "city", "values": [HUE_IN_PARTS]},
    {"type": "range", "column": "city", "min": "Hue", "max": HUE},
    {"type": "accepted_values", "column": "paid", "values": [True]},
    {"type": "accepted_values", "column": "at", "values": ["2020-12-26T07:00:00+07:00"]},
    {"type": "accepted_values", "column": "local", "values": ["2020-12-26", "2020-12-27"]},
    {"type": "range", "column": "local", "min": "2020-12-26", "max": "2020-12-26T23:59:59.999999"},
    {"type": "range", "column": "day", "max": "2026-12-25"},
    # DuckDB alone would round WHOLE to the DOUBLE beside it, and find no such row
    {"type": "accepted_values", "column": "id", "values": [1, 2, float(WHOLE - 1)]},
    {"type": "range", "column": "id", "max": float(WHOLE - 1)},
    {"type": "relationship", "column": "id", "to": "sales.places", "to_column": "number"},
    {"type": "expect", "expr": f"id <= {float(WHOLE - 1)}"},
    {"type": "unique", "columns": ["share"]},
    {"type": "unique", "columns": ["city"]},
    {"type": "unique", "columns": ["local", "paid"]},
    {"type": "relationship", "column": "city", "to": "sales.places", "to_column": "city"},
    {"type": "relationship", "column": "share", "to": "sales.places", "to_column": "share"},
    {"type": "relationship", "column": "rate", "to": "sales.places", "to_column": "share"},
    {"type": "relationship", "column": "price", "to": "sales.places", "to_column": "price"},
    {"type": "relationship", "column": "local", "to": "sales.places", "to_column": "day"},
    {"type": "sql", "sql": "SELECT * FROM data WHERE \"at\"::DATE < DATE '2020-12-26'"},
    {"type": "sql", "sql": f"SELECT * FROM data WHERE lower(city) = '{HUE.lower()}'"},
    {
        "type": "sql",
        "sql": "SELECT city, count(*) AS n FROM data GROUP BY ALL ORDER BY ALL LIMIT 2",
    },
    {"type": "expect", "expr": f"city != '{HUE}'"},
    {"type": "expect", "expr": "share <= 0.1 or paid"},
    {"type": "accepted_values", "column": "rate", "values": [0.1, "NaN", "Infinity"]},
    {"type": "accepted_values", "column": "share", "values": ["NaN", 0.5]},
]
ONE_OF_EACH = [  # each is broken by rows 3 to 6 alone, too
    {"type": "not_null", "column": "id"},
    {"type": "unique", "columns": ["share"]},
    {"type": "accepted_values", "column": "city", "values": [HUE, "Hue"]},
    {"type": "range", "column": "price", "min": 0, "max": 10},
    {"type": "relationship", "column": "customer", "to": "sales.customers", "to_column": "id"},
    {"type": "freshness", "column": "at", "max_age": "1d"},
    {"type": "sql", "sql": "SELECT * FROM data WHERE length(name) < 2"},
    {"type": "expect", "expr": "rate < 1"},
]


@pytest.fixture
def t(s):
    """sales.people, whose contract has every rule that finds rows, checked."""
    ok(write(s, "sales.customers", pa.table({"id": [1, 2, 3]})))
    places = {
        "city": [HUE, "", None],
        "share": [0.1, float("nan"), None],
        "price": pa.array([Decimal("0.1000"), Decimal("9.9900"), None], pa.decimal128(12, 4)),
        "day": [dt.date(2020, 12, 26), dt.date(2020, 12, 27), None],
        "number": [1.0, 2.0, float(WHOLE - 1)],
    }
    ok(write(s, "sales.places", pa.table(places)))
    ok(write(s, "sales.people", people()))
    ok(contract(s, "sales.people", rules=[{**rule, "level": "warn"} for rule in HOLD_NOTHING]))
    return s


def check(s, table="sales.people"):
    return s.dispatch("dataset.check", table=table)


def statement(s, place: int, table="sales.people", **params):
    asked = {
        "table": table,
        "place": place,
        "checked_as": shown(s, table.partition("@")[0])["contract"]["checked_as"],
    }
    return s.dispatch("dataset.rule_query", **asked | params)


def found(res) -> Counter[str]:
    return Counter(
        json.dumps(core_rules.json_safe(row), sort_keys=True) for row in ok(res).value.to_pylist()
    )


def test_every_kind_of_rule_that_a_row_breaks_is_among_them():
    kinds = {str(k) for k in core_rules.RuleType} - {"row_count", "columns"}
    assert {r["type"] for r in HOLD_NOTHING} == kinds == {r["type"] for r in ONE_OF_EACH}


@pytest.mark.parametrize("first", [1, 2, 3])  # every third rule: they are many for one test
def test_each_statement_finds_the_rows_that_the_check_counted(t, first):
    checked = ok(check(t)).report
    statements = {
        place: ok(statement(t, place)).report["sql"]
        for place in range(first, len(HOLD_NOTHING) + 1, 3)
    }
    # the table is another by the time that the statement runs
    ok(write(t, "sales.people", people().slice(0, 1), mode="append"))
    for place, text in statements.items():
        rows, verdict = found(sql(t, text)), checked["verdicts"][place - 1]
        assert 0 < rows.total() == verdict["violations"], (verdict["rule"], text)
        assert rows == Counter(json.dumps(r, sort_keys=True) for r in verdict["sample"]), text
        assert '"sales"."people@0"' in text
        assert "\r" not in text  # the box on the page would make a line end of it


@pytest.mark.parametrize(
    ("mode", "more"), [("overwrite", {}), ("append", {}), ("merge", {"keys": ["Unit price"]})]
)
def test_each_statement_finds_the_rows_that_a_write_counted(s, mode, more):
    """The page has the verdicts of the last write, which tested the rows before they were in the
    table: with the older ones for an append, and in place of some of them for a merge."""
    ok(write(s, "sales.customers", pa.table({"id": [1, 2, 3]})))
    ok(write(s, "sales.people", people()))
    ok(contract(s, "sales.people", rules=[{**rule, "level": "warn"} for rule in ONE_OF_EACH]))
    new = people().slice(2, 4)
    if mode == "merge":
        half = pc.divide(new["price"], pa.scalar(Decimal(2))).cast(pa.decimal128(10, 2), safe=False)
        new = new.set_column(new.column_names.index("price"), "price", half)
    wrote = ok(write(s, "sales.people", new, mode=mode, **more)).report
    for place, verdict in enumerate(wrote["verdicts"], 1):
        rows = found(sql(s, ok(statement(s, place)).report["sql"]))
        assert 0 < rows.total() == verdict["violations"], verdict["rule"]
        assert rows == Counter(json.dumps(r, sort_keys=True) for r in verdict["sample"])


def test_a_number_that_json_has_not_is_written_as_the_check_binds_it(s):
    """A contract from before toft refused one as a number: `nan` alone is a column's name."""
    nan, inf = float("nan"), float("inf")
    values = [1.5, nan, -inf]
    rule = {"type": "accepted_values", "column": "x", "values": values, "level": "warn"}
    ok(write(s, "sales.people", pa.table({"x": [1.5]})))
    ok(contract(s, "sales.people", rules=[rule], put_back=True))
    rows = pa.table({"x": [1.5, nan, inf, -inf, 2.0, None]})
    (verdict,) = ok(write(s, "sales.people", rows, mode="overwrite")).report["verdicts"]
    text = ok(statement(s, 1)).report["sql"]
    assert verdict["violations"] == 2
    assert ok(sql(s, text)).value["x"].to_pylist() == [inf, 2.0]


def test_it_says_which_other_tables_the_statement_reads_as_they_are_now(t):
    others = {place: ok(statement(t, place)).report["others"] for place in (1, 21, 22, 24, 25)}
    assert others == {1: [], 21: ["sales.customers"], 22: [], 24: [], 25: ["sales.customers"]}


def test_a_statement_is_as_strict_as_the_other_table_that_its_contract_reads(s):
    """Its text holds a rule's values, which may be of either."""
    lake = {"scope": "work/crm", "kind": "lake", "classification": "restricted"}
    ok(s.dispatch("storage.create", **lake))
    ok(write(s, "crm.people", pa.table({"id": [1, 2]})))
    ok(write(s, "sales.orders", pa.table({"id": [1, 9]})))
    own = {"type": "range", "column": "id", "max": 5, "level": "warn"}
    ok(contract(s, "sales.orders", rules=[own]))
    assert ok(statement(s, 1, table="sales.orders")).classification == "internal"
    looks = {"type": "relationship", "column": "id", "to": "crm.people", "to_column": "id"}
    ok(contract(s, "sales.orders", rules=[own, {**looks, "level": "warn"}]))
    for place in (1, 2):
        assert ok(statement(s, place, table="sales.orders")).classification == "restricted"


@pytest.mark.parametrize(
    ("rules", "place", "of", "code", "category", "says"),
    [
        ([{"type": "row_count", "max": 1}], 1, None, "RULE_HAS_NO_ROWS",
         ErrorCategory.INVALID_INPUT, "rule 1 (row_count) is about the table as a whole"),
        ([{"type": "columns", "expect": ["gone"]}], 1, None, "RULE_HAS_NO_ROWS",
         ErrorCategory.INVALID_INPUT, "rule 1 (columns) is about the table as a whole"),
        ([{"type": "not_null", "column": "gone"}], 1, None, "INVALID_RULES",
         ErrorCategory.INVALID_INPUT, "rule 1 (not_null)"),
        ([{"type": "sql", "sql": "SELECT * FROM main.data"}], 1, None, "RULE_NOT_A_QUERY",
         ErrorCategory.INVALID_INPUT, "rule 1 (sql) of sales.people's contract can't be written"),
        ([{"type": "sql", "sql": "SELECT * FROM data WHERE name = 'a\rb'"}], 1, None,
         "RULE_NOT_A_QUERY", ErrorCategory.INVALID_INPUT, "rule 1 (sql) of sales.people's"),
        ([{"type": "not_null", "column": "id"}], 1, "01A@0.x", "CONTRACT_REPLACED",
         ErrorCategory.CONFLICT, "sales.people or its contract is another"),
        ([{"type": "not_null", "column": "id"}], 2, None, "CONTRACT_REPLACED",
         ErrorCategory.CONFLICT, "sales.people or its contract is another"),
        ([{"type": "not_null", "column": "id"}], 0, None, "CONTRACT_REPLACED",
         ErrorCategory.CONFLICT, "sales.people or its contract is another"),
    ],
)  # fmt: skip
def test_what_has_no_statement(s, rules, place, of, code, category, says):
    ok(write(s, "sales.people", people()))
    ok(contract(s, "sales.people", rules=[{**rule, "level": "warn"} for rule in rules]))
    res = statement(s, place, **({} if of is None else {"checked_as": of}))
    issue = error(res)
    assert (issue.code, issue.category) == (code, category)
    assert says in issue.message and issue.hint
    assert "gone" not in as_json(res)  # a message is kept, and a rule may hold a value


def test_a_version_that_came_again_with_other_rows_is_no_longer_the_one(t):
    """The number alone does not say which rows were checked: a restore brings it again."""
    before = shown(t, "sales.people")["contract"]["checked_as"]
    ok(write(t, "sales.people", people(), mode="append"))
    assert error(statement(t, 1, checked_as=before)).code == "CONTRACT_REPLACED"
    assert ok(statement(t, 1, table="sales.people@0", checked_as=before)).report["version"] == 0


def test_a_table_whose_other_table_is_gone_has_no_statement(t):
    for file in lake_folder(t).glob("customers/**/*"):
        if file.is_file():
            file.unlink()
    issue = error(statement(t, 21))
    assert issue.code == "INVALID_RULES" and "rule 21 (relationship)" in issue.message


def test_there_is_none_that_would_read_an_archived_lake(s):
    """A query sees the active lakes alone, so it would be refused: of the table's own lake, and of
    one that a rule looks into. A check reads both still."""
    ok(s.dispatch("storage.create", scope="work/crm", kind="lake"))
    ok(write(s, "crm.people", pa.table({"id": [1, 2]})))
    ok(write(s, "sales.orders", pa.table({"id": [1, 2, 9]})))
    looks = {"type": "relationship", "column": "id", "to": "crm.people", "to_column": "id"}
    rules = [looks, {"type": "range", "column": "id", "max": 5}]
    rules += [{"type": "sql", "sql": "SELECT * FROM data WHERE id NOT IN (SELECT id FROM __to_0)"}]
    ok(contract(s, "sales.orders", rules=[{**rule, "level": "warn"} for rule in rules]))
    ok(s.dispatch("storage.mark", scope="work/crm", status="archived"))
    counted = ok(s.dispatch("dataset.check", table="sales.orders")).report["verdicts"]
    assert [one["violations"] for one in counted] == [1, 1, 1]
    of = {"table": "sales.orders"}
    of["checked_as"] = shown(s, "sales.orders")["contract"]["checked_as"]
    for place in (1, 3):
        issue = error(s.dispatch("dataset.rule_query", place=place, **of))
        assert (issue.code, issue.category) == ("LAKE_ARCHIVED", ErrorCategory.CONFLICT)
        assert "crm is archived" in issue.message
        assert "toft storage mark work/crm --status open" in issue.hint
        assert "toft dataset check sales.orders" in issue.hint
    text = ok(s.dispatch("dataset.rule_query", place=2, **of)).report["sql"]
    assert ok(sql(s, text)).value.to_pylist() == [{"id": 9}]
    (made,) = [r for r in ok(s.dispatch("storage.list", kind="lake")).report["scopes"]
               if r["alias"] == "sales"]  # fmt: skip
    ok(s.dispatch("storage.mark", scope=made["name"], status="archived"))
    issue = error(s.dispatch("dataset.rule_query", place=2, **of))
    assert issue.code == "LAKE_ARCHIVED" and "sales is archived" in issue.message


def test_the_values_of_a_rule_are_in_the_answer_alone(s):
    """The statement holds them, as the page shows them; a message and run history do not."""
    ok(write(s, "sales.people", people()))
    ok(contract(s, "sales.people", rules=[
        {"type": "accepted_values", "column": "name", "values": ["PLANTED"], "level": "warn"}
    ]))  # fmt: skip
    res = ok(statement(s, 1))
    assert "'PLANTED'" in res.report["sql"]
    assert "PLANTED" not in history(s)
