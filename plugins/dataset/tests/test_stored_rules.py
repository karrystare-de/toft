"""An `expect` rule that is stored in a contract keeps its meaning: each expression here was valid
before the language had arithmetic (2e198e97), and gives what it gave then, row by row."""

from __future__ import annotations

from typing import Any

import duckdb
import pyarrow as pa
import pytest

from toft.core import dsl
from toft.core.rules import load_rules
from toft.testing import ok

from .conftest import contract, dataset_catalog, error, write

FAILS = "fails"  # in DuckDB: a value the types of the two sides don't both hold
COLUMNS = {
    "d": ("DOUBLE", "1.2345678e-20", "0.0", "nan"),
    "e": ("DOUBLE", "1e36", "1e20", "inf"),
    "m": ("DECIMAL(38,2)", "12345678901234567890123456789012345", "0.5", "-0.01"),
    "p": ("DECIMAL(19,2)", "12345678901234567.89", "1.5", "-1.5"),
    "b": ("BIGINT", "1", "9223372036854775807", "-9223372036854775807"),
    "u": ("UBIGINT", "18446744073709551615", "0", "5"),
    "s": ("VARCHAR", "1e-05", "1", "x"),
    "f": ("FLOAT", "0.1", "0.2", "nan"),
    "day": ("DATE", "2026-01-31", "1969-12-31", None),
    "ts": ("TIMESTAMP", "2026-01-31 10:00:00", "1969-12-31 23:59:59", None),
    "ok": ("BOOLEAN", "true", "false", None),
}
GAVE: list[tuple[str, list[Any]]] = [
    ("d == 1.2345678e-20", [True, False, False]),
    ("d < 1.2345678e-20", [False, True, False]),
    ("d == -0.0", [False, True, False]),
    ("d == 0", [False, True, False]),
    ("d > 1e-300", [True, False, True]),
    ("e < 1e36", [False, True, False]),
    ("e == 1e20", [False, True, False]),
    ("e < 1e300", [True, True, False]),
    ("e < 1.7976931348623157e308", [True, True, False]),
    ("m > 1e-05", [True, True, False]),
    ("m > 0.00001", [True, True, False]),
    ("m > 0.0001", [FAILS, True, False]),
    ("m < 1e36", [True, True, True]),
    ("m < 1e16", [False, True, True]),
    ("m < 1e15", [False, True, True]),
    ("m < 1000000000000000.0", [False, True, True]),
    ("m < 10000000000000000.0", [False, True, True]),
    ("m == 0.5", [False, True, False]),
    ("m >= -0.01", [True, True, True]),
    ("p < 1e36", [True, True, True]),
    ("p > 1e-20", [True, True, False]),
    ("p > 0.123456789012345", [True, True, False]),
    ("p == 1.50", [False, True, False]),
    ("b < 1e36", [True, True, True]),
    ("b > 1e-05", [True, True, False]),
    ("b > 1e-20", [True, True, False]),
    ("b > 1e-30", [True, True, False]),
    ("b > 0.00000000000000000001", [True, True, False]),
    ("b > 0.5", [True, True, False]),
    ("b > 0.12345678901234567", [True, True, False]),
    ("b > -1e16", [True, True, False]),
    ("b == 9223372036854775807", [False, True, False]),
    ("b == 9223372036854775807.0", [False, True, False]),
    ("b < 99999999999999999999999999999999999999999", [True, True, True]),
    ("b in (1e16, 1)", [True, False, False]),
    ("b not in (1e-20, 1)", [False, True, True]),
    ("u > 1e-20", [True, False, True]),
    ("u == 18446744073709551615", [True, False, False]),
    ("u < 1e19", [False, True, True]),
    ("s == 1e-05", [True, False, FAILS]),
    ("s == '1'", [False, True, False]),
    ("f == 0.1", [True, False, False]),
    ("f > 1e-05", [True, True, True]),
    ("f < 1e16", [True, True, False]),
    ("f == 0.2", [False, True, False]),
    ("d < 0.33333333333333333333", [True, True, False]),
    ("d < 3.14159265358979323846", [True, True, False]),
    ("d < 3.141592653589793238", [True, True, False]),
    ("f < 0.10000000000000000555", [False, False, False]),
    ("coalesce(b, 1e16) > 1", [False, True, False]),
    ("coalesce(m, 1e-05) > 0", [True, True, False]),
    ("round(d, 2) == 1e-05", [False, False, False]),
    ("round(m, 1) == 0.5", [False, True, False]),
    ("between(m, 1e-05, 1e16)", [False, True, False]),
    ("between(b, 1e-20, 1e20)", [True, True, False]),
    ("nullif(b, 1e-05) > 0", [True, True, False]),
    ("case(b > 1, 1e-05, 1e16) > 0", [True, True, True]),
    ("abs(p) > 1e-05", [True, True, True]),
    ("floor(p) == 1.0", [False, True, False]),
    ("power(b, 0.5) > 1e9", [False, True, True]),
    ("safe_divide(p, 0.5) > 1e-05", [True, True, False]),
    ("safe_divide(b, 1e-05) > 0", [True, True, False]),
    ("cast(s, 'double') > 1e-06", [True, True, FAILS]),
    ("day > '2026-01-01'", [True, False, None]),
    ("date_diff('day', day, '2026-02-01') < 1e3", [True, False, None]),
    ("ts >= '1970-01-01 00:00:00'", [True, False, None]),
    ("ok == None", [False, False, True]),
    ("not ok", [False, True, None]),
    ("length(s) >= 1.0", [True, True, True]),
    ("s in ('x', '1e-05')", [True, False, True]),
    ("d == None or d < 1e16", [True, True, False]),
]


@pytest.fixture(scope="module")
def con():
    values = ", ".join(
        f"unnest(CAST(${name} AS {of}[])) AS {name}" for name, (of, *_) in COLUMNS.items()
    )
    with duckdb.connect() as con:
        rows = {name: values for name, (_, *values) in COLUMNS.items()}
        con.execute(f"CREATE TABLE t AS SELECT {values}", rows)
        yield con


@pytest.mark.parametrize(("expr", "gave"), GAVE)
def test_a_stored_expression_gives_what_it_gave(con, expr, gave):
    (rule,) = load_rules([{"type": "expect", "expr": expr}], stored=True)
    test = dsl.to_sql(dsl.parse(rule["expr"], stored=True), COLUMNS).sql
    got = []
    for row in range(3):
        try:
            one = f"(SELECT * FROM t LIMIT 1 OFFSET {row})"
            got.append(con.execute(f"SELECT {test} FROM {one}").fetchall()[0][0])
        except duckdb.ConversionException:
            got.append(FAILS)
    assert got == gave


def test_a_stored_contract_with_a_number_no_new_one_may_have_still_guards_its_table(s):
    """New text with it is refused, as Python reads another number there. A stored one was let
    through: refused now, it would block every write of its table."""
    expr = "ratio < 0.33333333333333333333"
    rules = [{"type": "expect", "expr": "ratio < 0.3"}]
    ok(write(s, "sales.r", pa.table({"ratio": [0.1]})))
    ok(contract(s, "sales.r", rules=rules))
    with dataset_catalog() as cat:
        (row,) = cat.query("SELECT rules_json FROM entries")
        stored = row["rules_json"].replace("ratio < 0.3", expr)
        cat.execute("UPDATE entries SET rules_json = ?", (stored,))
    refused = contract(s, "sales.r", rules=[{"type": "expect", "expr": expr}])
    assert error(refused).code == "EXPRESSION_INVALID" and "digits" in error(refused).message
    ok(write(s, "sales.r", pa.table({"ratio": [0.2]})))
    assert error(write(s, "sales.r", pa.table({"ratio": [0.5]}))).code == "CONTRACT_FAILED"
    checked = ok(s.dispatch("dataset.check", table="sales.r"))
    assert [v["passed"] for v in checked.report["verdicts"]] == [True]
