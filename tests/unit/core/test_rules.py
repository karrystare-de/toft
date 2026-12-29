"""The rule engine in core: validation, compile_rule and evaluate. No driver: `evaluate`
runs on a fake connection that records the SQL and returns canned rows."""

from __future__ import annotations

import json
import pickle
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import pytest

from toft.core.dsl import ExpressionError
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.rules import (
    RULES,
    Family,
    Query,
    RuleNotRun,
    Verdict,
    compile_rule,
    constant_rules,
    evaluate,
    family,
    json_safe,
    load_rules,
    parse_rules_toml,
    refuse_not_finite,
    statement,
    verdict,
)

from .conftest import (
    BinderException,
    ConversionException,
    FakeCursor,
    FakeStatement,
    ParserException,
    PermissionException,
    statements,
)

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
SENTINEL = "ROW-SENTINEL-77aa"
COLUMNS = {"id": "BIGINT", "country": "VARCHAR", "amount": "DOUBLE", "seen": "TIMESTAMP"}

ALL_TEN = [
    {"type": "not_null", "column": "id"},
    {"type": "unique", "columns": ["id", "country"]},
    {"type": "accepted_values", "column": "country", "values": ["VN", "GB"]},
    {"type": "range", "column": "amount", "min": 0, "max": 100},
    {"type": "relationship", "column": "country", "to": "ref.countries", "to_column": "code"},
    {"type": "freshness", "column": "seen", "max_age": "24h"},
    {"type": "sql", "sql": "SELECT * FROM data WHERE amount > 15"},
    {"type": "row_count", "min": 1, "max": 9},
    {"type": "columns", "expect": {"id": "integer"}},
    {"type": "expect", "expr": "amount >= 0 and not country == 'XX'"},
]


# -- validation ---------------------------------------------------------------------------


def test_all_ten_types_are_covered():
    assert {r["type"] for r in ALL_TEN} == set(RULES)


def test_valid_rules_load_with_level_filled_in():
    loaded = load_rules(ALL_TEN)
    assert [r["level"] for r in loaded] == ["error"] * 10
    assert load_rules([{"type": "row_count", "min": 1, "level": "warn"}])[0]["level"] == "warn"
    assert "level" not in ALL_TEN[0]  # the caller's rules are not changed


BAD_RULES = [
    "rules",
    [],
    ["not a table"],
    [{"type": "nope"}],
    [{"type": ["not_null"]}],
    [{"type": "not_null", "column": "id", "a": 1, 2: 3}],
    [{}],
    [{"type": "not_null"}],
    [{"type": "not_null", "column": "id", "colum": "x"}],
    [{"type": "not_null", "column": 3}],
    [{"type": "not_null", "column": "id", "name": ""}],
    [{"type": "unique", "columns": []}],
    [{"type": "unique", "columns": "id"}],
    [{"type": "accepted_values", "column": "a", "values": []}],
    [{"type": "accepted_values", "column": "a", "values": [None]}],
    [{"type": "range", "column": "a"}],
    [{"type": "range", "column": "a", "min": True}],
    [{"type": "relationship", "column": "a", "to": "x.t@3", "to_column": "b"}],
    [{"type": "relationship", "column": "a", "to": 5, "to_column": "b"}],
    [{"type": "freshness", "column": "a", "max_age": "soon"}],
    [{"type": "freshness", "column": "a", "max_age": 5}],
    [{"type": "sql", "sql": 5}],
    [{"type": "row_count"}],
    [{"type": "row_count", "min": -1}],
    [{"type": "row_count", "min": 1, "level": "fatal"}],
    [{"type": "columns", "expect": "amount"}],
    [{"type": "columns", "expect": []}],
    [{"type": "columns", "expect": [["a"]]}],
    [{"type": "columns", "expect": {"amount": "int"}}],
    [{"type": "columns", "expect": {"amount": 3}}],
    [{"type": "expect"}],
    [{"type": "expect", "expr": 5}],
]


@pytest.mark.parametrize("rules", BAD_RULES)
def test_every_invalid_rules_has_hint(rules):
    with pytest.raises(HandlerError) as exc:
        load_rules(rules)
    assert exc.value.code == "INVALID_RULES"
    assert exc.value.category is ErrorCategory.INVALID_INPUT
    assert exc.value.hint


def test_a_refusal_names_the_rule_by_its_place_and_type_not_by_its_name():
    rules = [{"type": "not_null", "column": "id"}, {"type": "range", "column": "a", "name": "pos"}]
    with pytest.raises(HandlerError) as exc:
        load_rules(rules)
    assert "rule 2 (range)" in exc.value.message and "pos" not in exc.value.message


def test_unknown_rule_type_suggests_close_name():
    with pytest.raises(HandlerError) as exc:
        load_rules([{"type": "not_nul", "column": "id"}])
    assert "not_null" in exc.value.hint


def test_unknown_field_suggests_close_name():
    with pytest.raises(HandlerError) as exc:
        load_rules([{"type": "accepted_values", "column": "a", "value": ["x"]}])
    assert "values" in exc.value.hint


def test_relationship_to_with_version_refused():
    rule = {"type": "relationship", "column": "a", "to": "lake.t@3", "to_column": "b"}
    with pytest.raises(HandlerError) as exc:
        load_rules([rule])
    assert "current version" in exc.value.hint


def test_old_max_age_in_seconds_still_loads():
    (rule,) = load_rules([{"type": "freshness", "column": "seen", "max_age": "90s"}])
    query = compile_rule(rule, NOW, view="v", columns=COLUMNS)
    assert query.binds == ("2026-12-08T11:58:30+00:00",)


def test_the_age_hint_names_the_digit_cap():
    with pytest.raises(HandlerError) as e:
        load_rules([{"type": "freshness", "column": "a", "max_age": "604800s"}])
    assert e.value.code == "INVALID_RULES" and "at most 5 digits" in e.value.hint
    assert "7d" in e.value.hint


def test_bad_max_age_is_invalid_rules_naming_the_rule():
    with pytest.raises(HandlerError) as exc:
        load_rules([{"type": "freshness", "column": "a", "max_age": "1w", "name": "fresh"}])
    assert exc.value.code == "INVALID_RULES" and "fresh" in exc.value.message
    assert "90s" in exc.value.hint


@pytest.mark.parametrize(
    "expr",
    ["amount >=", "__import__('os')", "amount in ()", "evil(amount) > 1", "id % 2 == 0", ":since"],
)
def test_a_bad_expect_expression_is_expression_invalid_naming_the_rule(expr):
    with pytest.raises(ExpressionError) as exc:
        load_rules([{"type": "row_count", "min": 1}, {"type": "expect", "expr": expr}])
    assert exc.value.code == "EXPRESSION_INVALID"
    assert exc.value.category is ErrorCategory.INVALID_INPUT
    assert exc.value.message.startswith("rule 2 (expect): ") and exc.value.hint


def test_an_expect_rule_with_a_variable_is_refused_when_the_rules_load():
    with pytest.raises(ExpressionError) as exc:
        load_rules([{"type": "expect", "expr": "amount > :since and code in :ids"}])
    assert exc.value.message == "rule 1 (expect): a rule has no variables (:since, :ids)"
    assert "no variables" in exc.value.hint


def test_an_unknown_function_names_the_allowed_ones():
    with pytest.raises(ExpressionError) as exc:
        load_rules([{"type": "expect", "expr": "evil(amount) > 1", "name": "positive"}])
    assert "rule 1 (expect): " in exc.value.message
    assert "trim" in exc.value.hint and "coalesce" in exc.value.hint


def test_rules_that_are_the_same_for_each_row_are_told_by_place_with_their_texts():
    """`load_rules` lets them through: it knows no columns to name in a hint, and a contract that is
    stored keeps its own."""
    given = [
        {"type": "expect", "expr": "amount >= 0"},
        {"type": "expect", "expr": "\"Trạng thái\" != 'open'"},
        {"type": "sql", "sql": "SELECT * FROM data WHERE 1 = 1"},
        {"type": "expect", "expr": "amount > 0 or 'a' == 'b' or is_null('c')"},
        {"type": "expect", "expr": "1"},
        {"type": "expect", "expr": "country == 'amount'"},
    ]
    assert constant_rules(load_rules(given)) == [
        (2, ("Trạng thái", "open")),
        (4, ("a", "b", "c")),
        (5, ()),
    ]
    assert constant_rules(load_rules(ALL_TEN)) == []


def test_a_stored_rule_that_no_new_one_may_be_is_told_too():
    (old,) = load_rules([{"type": "expect", "expr": "0.33333333333333333333 < 1"}], stored=True)
    assert constant_rules([old]) == [(1, ())]


def test_family_names_a_type_s_family_or_none():
    assert family("DECIMAL(12,2)") is Family.DECIMAL and family("VARCHAR") is Family.STRING
    assert family(None) is None and family("STRUCT") is None
    for whole in ("BIGINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "HUGEINT", "UHUGEINT"):
        assert family(whole) is Family.INTEGER
    assert family("INTERVAL") is None and family("BIGINT[]") is None and family("DATE[3]") is None
    assert "integer" in Family and "other" not in Family


# -- TOML ---------------------------------------------------------------------------------


def test_parse_rules_toml_reads_rules_tables():
    text = '[[rules]]\ntype = "not_null"\ncolumn = "id"\n\n[[rules]]\ntype = "row_count"\nmin = 1\n'
    assert parse_rules_toml(text, source="rules.toml") == [
        {"type": "not_null", "column": "id"},
        {"type": "row_count", "min": 1},
    ]
    assert parse_rules_toml("", source="rules.toml") == []


def test_parse_rules_toml_dates_become_iso_text():
    text = (
        '[[rules]]\ntype = "range"\ncolumn = "d"\nmin = 2024-01-31\n'
        'max = 2024-02-01T10:30:00Z\n\n[[rules]]\ntype = "accepted_values"\ncolumn = "t"\n'
        "values = [07:30:00]\n"
    )
    first, second = parse_rules_toml(text, source="rules.toml")
    assert first["min"] == "2024-01-31" and first["max"] == "2024-02-01T10:30:00+00:00"
    assert second["values"] == ["07:30:00"]
    json.dumps([first, second])  # JSON-safe


def test_parse_rules_toml_error_names_source_not_path():
    with pytest.raises(HandlerError) as exc:
        parse_rules_toml('[[rules]]\ntype = "x\n', source="my-rules.toml")
    assert exc.value.code == "INVALID_RULES" and exc.value.hint
    assert "my-rules.toml" in exc.value.message and "line 2" in exc.value.message
    with pytest.raises(HandlerError) as exc:
        parse_rules_toml("[rules]\ntype = 1\n", source="r.toml")
    assert exc.value.code == "INVALID_RULES" and exc.value.hint


# -- compile_rule -------------------------------------------------------------------------


def _compile(rule, view="v", **kw):
    kw.setdefault("views", {"ref.countries": "ref_view"})
    return compile_rule(load_rules([rule])[0], NOW, view=view, columns=COLUMNS, **kw)


def test_seven_sql_rules_and_expect_select_violating_rows():
    for rule in ALL_TEN:
        if rule["type"] not in ("row_count", "columns"):
            query = _compile(rule)
            assert query.kind == "rows" and query.sql.startswith("SELECT"), rule["type"]


def test_compiled_sql_and_binds():
    assert _compile(ALL_TEN[0]) == Query('SELECT * FROM "v" WHERE "id" IS NULL', (), "rows")
    q = _compile(ALL_TEN[1])
    assert q.sql == (
        'SELECT "id", "country", count(*) AS duplicates FROM "v" '
        'WHERE ("id" IS NOT NULL AND "country" IS NOT NULL) GROUP BY "id", "country" '
        "HAVING count(*) > 1"
    )
    q = _compile(ALL_TEN[2])
    assert q.sql.endswith('"country" NOT IN (?, ?)') and q.binds == ("VN", "GB")
    q = _compile(ALL_TEN[3])
    assert q.sql.endswith('"amount" < ? OR "amount" > ?') and q.binds == (0, 100)
    q = _compile(ALL_TEN[4])
    assert 'FROM "ref_view"' in q.sql and q.binds == ()
    q = _compile(ALL_TEN[5])
    assert q.binds == ("2026-12-07T12:00:00+00:00",) and "?::TIMESTAMPTZ" in q.sql
    assert _compile(ALL_TEN[6]).sql == "SELECT * FROM data WHERE amount > 15"
    assert _compile({"type": "sql", "sql": "SELECT 1 ;\n"}).sql == "SELECT 1"
    assert _compile(ALL_TEN[7]) == Query('SELECT count(*) FROM "v"', (), "count")
    assert _compile(ALL_TEN[8]) == Query("", (), "schema")


def test_expect_rule_compiles_with_core_dsl():
    q = _compile({"type": "expect", "expr": "amount >= 0 and country != 'XX'"})
    assert q == Query(
        'SELECT * FROM "v" WHERE NOT COALESCE((("amount" >= 0) AND ("country" <> \'XX\')), false)',
        (),
        "rows",
    )


def test_expect_takes_the_whole_expression_language_but_its_variables():
    """`in` and the conditions of `toft.core.dsl` work in an expect rule (ticket 80); a
    rule has no variables, so `:name` is refused when the rule compiles."""
    q = _compile({"type": "expect", "expr": "country in ('VN', 'US') and between(amount, 0, 9)"})
    assert q.sql == (
        "SELECT * FROM \"v\" WHERE NOT COALESCE(((\"country\" IN ('VN', 'US')) AND "
        '("amount" BETWEEN 0 AND 9)), false)'
    )
    with pytest.raises(ExpressionError) as exc:
        _compile({"type": "expect", "expr": "amount > :since"})
    assert "no variables" in exc.value.hint


def test_expect_with_unknown_column_is_a_hinted_expression_error():
    with pytest.raises(HandlerError) as exc:
        _compile({"type": "expect", "expr": "amout >= 0"})
    assert exc.value.code == "EXPRESSION_INVALID" and "amount" in exc.value.hint


def test_identifiers_are_quoted_with_quotes_doubled():
    q = _compile({"type": "not_null", "column": 'we"ird'}, view='a"b')
    assert q.sql == 'SELECT * FROM "a""b" WHERE "we""ird" IS NULL'


def test_relationship_without_its_view_is_refused_with_close_names():
    rule = {"type": "relationship", "column": "a", "to": "ref.country", "to_column": "b"}
    with pytest.raises(HandlerError) as exc:
        _compile(rule)
    assert exc.value.code == "INVALID_RULES" and "ref.countries" in exc.value.hint


def test_same_rules_compile_to_same_sql_for_both_users():
    for rule in ALL_TEN:
        qa = _compile(rule, view="a.t")
        qb = _compile(rule, view="step_out")
        assert qa.kind == qb.kind and qa.binds == qb.binds, rule["type"]
        assert qa.sql.replace('"a.t"', '"step_out"') == qb.sql, rule["type"]


def test_binds_are_json_safe():
    for rule in ALL_TEN:
        json.dumps(_compile(rule).binds)


# -- json_safe ----------------------------------------------------------------------------


def test_a_decimal_is_said_with_its_digits():
    """`0E-10` is what Python says of a zero with ten places. One of a thousand places stays short:
    a number of JSON's may have a million."""
    said = {"0E-10": "0.0000000000", "-1E-10": "-0.0000000001", "1E+2": "100", "NaN": "NaN"}
    said |= {"1.50": "1.50", "1E+1000000": "1E+1000000", "1E-1000000": "1E-1000000"}
    assert {one: json_safe(Decimal(one)) for one in said} == said


def test_json_safe_converts_decimal_dates_bytes():
    got = json_safe(
        {
            "d": Decimal("1.50"),
            "day": date(2024, 1, 31),
            "ts": datetime(2024, 1, 31, 10, 0),
            "t": time(7, 30),
            "b": b"\x00\xff",
            "nested": [(Decimal("2"), None, 3, "x")],
        }
    )
    assert got == {
        "d": "1.50",
        "day": "2024-01-31",
        "ts": "2024-01-31T10:00:00",
        "t": "07:30:00",
        "b": "00ff",
        "nested": [["2", None, 3, "x"]],
    }
    json.dumps(got)


def test_json_safe_writes_a_float_json_cannot_hold_as_text():
    """Strict JSON (the wire's) has no NaN or Infinity: a sample row holding one would lose
    the whole report on its way back from a runtime."""
    got = json_safe({"x": [float("nan"), float("inf"), float("-inf"), 1.5, -0.0]})
    assert got == {"x": ["NaN", "Infinity", "-Infinity", 1.5, -0.0]}
    json.dumps(got, allow_nan=False)


# -- evaluate on a fake connection --------------------------------------------------------


SERIALIZED_SELECT = json.dumps({"error": False, "statements": [{"node": {"type": "SELECT_NODE"}}]})


class FakeConnection:
    """Records every SQL and answers from canned results; `fail_on` raises for a fragment."""

    def __init__(self, *, total=3, count=0, rows=(), names=("id",), types=("SELECT",), fail=None):
        self.total, self.count = total, count
        self.rows, self.names, self.types = list(rows), list(names), types
        self.fail = fail  # (sql fragment, exception)
        self.calls: list[tuple[str, tuple]] = []

    def extract_statements(self, sql: str) -> Sequence[FakeStatement]:
        return statements(*self.types)

    def execute(self, sql: str, params: Sequence[Any] = (), /) -> FakeCursor:
        if sql == "SELECT json_serialize_sql(?)":  # single_select reading a sql rule: a SELECT
            return FakeCursor([(SERIALIZED_SELECT,)], ["json"])
        self.calls.append((sql, tuple(params)))
        if self.fail and self.fail[0] in sql:
            raise self.fail[1]
        if sql.startswith("DESCRIBE"):
            return FakeCursor([(k, v, "YES") for k, v in COLUMNS.items()], ["column_name"])
        if sql.startswith("SELECT count(*) FROM ("):
            return FakeCursor([(self.count,)], ["count"])
        if sql.startswith("SELECT count(*)"):
            return FakeCursor([(self.total,)], ["count"])
        if sql.startswith("CREATE"):
            return FakeCursor([], [])
        return FakeCursor(self.rows, self.names)

    @property
    def sqls(self) -> list[str]:
        return [c[0] for c in self.calls]


def _run(rules, con=None, **kw):
    kw.setdefault("sample", 20)
    con = con or FakeConnection()
    return evaluate(con, "v", load_rules(rules), NOW, **kw), con


def _statement(rule, con=None, **kw):
    con = con or FakeConnection()
    (loaded,) = load_rules([rule])
    kw = {"rows": 'sales."people@3"', "others": {}, "views": {}} | kw
    return statement(con, 2, loaded, NOW, **kw), con


def test_the_statement_of_a_rule_has_its_values_and_the_table_and_is_only_read():
    rule = {"type": "accepted_values", "column": "country", "values": ["O'Neil", "VN"]}
    sql, con = _statement(rule)
    assert 'sales."people@3"' in sql and "'O''Neil'" in sql and "?" not in sql
    assert con.sqls == ['DESCRIBE SELECT * FROM sales."people@3"', f"DESCRIBE {sql}"]
    assert all(params == () for _, params in con.calls)
    to = {"type": "relationship", "column": "country", "to": "ref.codes", "to_column": "code"}
    assert 'FROM ref."codes"' in _statement(to, others={"ref.codes": 'ref."codes"'})[0]


@pytest.mark.parametrize("rule", [ALL_TEN[7], ALL_TEN[8]], ids=["row_count", "columns"])
def test_a_rule_about_the_table_as_a_whole_has_no_statement(rule):
    sql, con = _statement(rule)
    assert sql is None and con.calls == []


def test_an_sql_rule_stands_whole_over_a_with_for_what_it_names():
    own = "SELECT * FROM Data JOIN ref_codes USING (id)"
    read = [{"type": "BASE_TABLE", "table_name": name} for name in ("Data", "ref_codes")]
    # one with a schema is another table
    read.append({"type": "BASE_TABLE", "table_name": "other", "schema_name": "main"})
    tree = {"error": False, "statements": [{"node": {"type": "SELECT_NODE", "from_table": read}}]}
    con = FakeConnection()
    of_con, con.execute = (
        con.execute,
        lambda sql, params=(): (
            FakeCursor([(json.dumps(tree),)], ["json"])
            if sql == "SELECT json_serialize_sql(?)"
            else of_con(sql, params)
        ),
    )
    views = {"ref_codes": "SELECT * FROM ref.codes", "other": "SELECT * FROM ref.other"}
    sql, _ = _statement({"type": "sql", "sql": own}, con, views=views)
    assert sql == (
        'WITH data AS (SELECT * FROM sales."people@3"), ref_codes AS (SELECT * FROM ref.codes)\n'
        f"SELECT * FROM (\n{own}\n)"
    )


def test_a_line_end_that_a_text_box_changes_is_kept_only_where_it_says_nothing():
    sql, _ = _statement({"type": "sql", "sql": "SELECT *\r\nFROM data\rWHERE id > 1"})
    assert "SELECT *\nFROM data\nWHERE id > 1" in sql and "\r" not in sql
    for where in (f"country = '{SENTINEL}\r\n'", f'"{SENTINEL}\r" > 1'):  # a text, or a name
        with pytest.raises(RuleNotRun) as exc:
            _statement({"type": "sql", "sql": f"SELECT * FROM data WHERE {where}"})
        assert exc.value.code == "INVALID_RULES"
        assert SENTINEL not in f"{exc.value.message}{exc.value.hint}"
    # a value of the rule's own is written so that no box changes it
    rule = {"type": "accepted_values", "column": "country", "values": ["a\r\nb"]}
    assert "E'a\\r\nb'" in _statement(rule)[0]


def test_a_statement_that_duckdb_can_not_read_names_the_rule_and_no_value():
    con = FakeConnection(
        fail=("DESCRIBE SELECT * FROM (", BinderException(f"Binder Error: {SENTINEL}"))
    )
    with pytest.raises(RuleNotRun) as exc:
        _statement({"type": "sql", "sql": f"SELECT * FROM data WHERE id = '{SENTINEL}'"}, con)
    assert exc.value.message.startswith("rule 2 (sql): ") and exc.value.rule_is_wrong
    assert SENTINEL not in f"{exc.value.message}{exc.value.hint}"


def test_a_rule_that_holds_more_than_one_select_has_no_statement():
    """Its text is put between brackets: one that closes them would bring its own statement."""
    con = FakeConnection(types=("SELECT", "DROP", "SELECT"))
    own = "SELECT 1); DROP TABLE orders; SELECT * FROM (SELECT 1"
    with pytest.raises(RuleNotRun) as exc:
        _statement({"type": "sql", "sql": own}, con)
    assert exc.value.code == "INVALID_RULES" and "holds 3 statements" in exc.value.message
    assert not any("DROP" in sql for sql in con.sqls)


def test_verdict_shape_and_labels():
    con = FakeConnection(count=2, rows=[(1,), (2,)])
    verdicts, _ = _run(
        [
            {"type": "not_null", "column": "id"},
            {"type": "not_null", "column": "id", "name": "ids", "level": "warn"},
        ],
        con,
    )
    first, second = verdicts
    assert isinstance(first, Verdict) and first.rule == "1:not_null" and first.name is None
    assert (second.rule, second.name, second.level) == ("ids", "ids", "warn")
    assert first.to_dict() == {
        "rule": "1:not_null",
        "type": "not_null",
        "name": None,
        "level": "error",
        "passed": False,
        "violations": 2,
        "sample": [{"id": 1}, {"id": 2}],
    }
    json.dumps(first.to_dict())


def test_passing_rule_runs_no_sample_query():
    (v,), con = _run([{"type": "not_null", "column": "id"}])
    assert v.passed and v.violations == 0 and v.sample == []
    assert not any("LIMIT" in s for s in con.sqls)


def test_sample_is_limited_and_values_are_json_safe():
    con = FakeConnection(count=50, rows=[(Decimal("1.5"), date(2024, 1, 1))], names=("a", "b"))
    (v,), con = _run([{"type": "not_null", "column": "id"}], con, sample=5)
    assert v.violations == 50 and v.sample == [{"a": "1.5", "b": "2024-01-01"}]
    assert any(s.endswith("LIMIT 5") for s in con.sqls)


def test_sample_zero_returns_no_rows_but_still_counts():
    con = FakeConnection(count=4, rows=[(1,)])
    (v,), con = _run([{"type": "not_null", "column": "id"}], con, sample=0)
    assert v.violations == 4 and v.sample == [] and not v.passed
    assert not any("LIMIT" in s for s in con.sqls)


def test_binds_reach_the_connection():
    _, con = _run([{"type": "accepted_values", "column": "country", "values": ["VN"]}])
    sql = 'SELECT * FROM "v" WHERE "country" NOT IN (?)'
    assert (f"SELECT count(*) FROM (\n{sql}\n)", ("VN",)) in con.calls


def test_a_trailing_line_comment_cannot_swallow_the_closing_bracket():
    rule = {"type": "sql", "sql": "SELECT * FROM data WHERE id < 0 -- negatives"}
    (v,), con = _run([rule], FakeConnection(count=1, rows=[(1,)]))
    counted = [q for q, _ in con.calls if q.startswith("SELECT count(*) FROM (")]
    sampled = [q for q, _ in con.calls if q.startswith("SELECT * FROM (") and "LIMIT" in q]
    assert counted and sampled
    for q in (*counted, *sampled):  # the comment ends at its own line, then the bracket
        assert "-- negatives\n)" in q


def test_row_count_pass_and_fail():
    (ok,), _ = _run([{"type": "row_count", "min": 1, "max": 3}], FakeConnection(total=3))
    assert ok.passed and ok.sample == []
    (low,), _ = _run([{"type": "row_count", "min": 5}], FakeConnection(total=3))
    assert not low.passed and low.violations == 1 and low.sample == [{"rows": 3}]
    (high,), _ = _run([{"type": "row_count", "max": 2}], FakeConnection(total=3), sample=0)
    assert not high.passed and high.violations == 1 and high.sample == []


def test_a_failed_row_count_says_how_far_off_it_is_in_numbers_only():
    (low,), _ = _run([{"type": "row_count", "min": 5}], FakeConnection(total=3))
    assert low.detail == "3 rows, min 5" and low.to_dict()["detail"] == "3 rows, min 5"
    (high,), _ = _run([{"type": "row_count", "min": 1, "max": 2}], FakeConnection(total=3))
    assert high.detail == "3 rows, max 2"
    (fine,), _ = _run([{"type": "row_count", "min": 1}], FakeConnection(total=3))
    assert fine.detail is None and "detail" not in fine.to_dict()


def test_columns_missing_and_wrong_family():
    (v,), con = _run(
        [{"type": "columns", "expect": {"id": "string", "country": "string", "x": "string"}}]
    )
    assert not v.passed and v.violations == 2
    assert v.sample == [
        {"column": "id", "problem": "expected string, found integer"},
        {"column": "x", "problem": "missing"},
    ]
    assert len(con.calls) == 1  # DESCRIBE only: no SQL for a schema rule
    (ok,), _ = _run([{"type": "columns", "expect": ["id", "country"]}])
    assert ok.passed


def test_expect_rule_runs_the_compiled_predicate():
    _, con = _run([{"type": "expect", "expr": "amount >= 0"}])
    assert any('NOT COALESCE(("amount" >= 0), false)' in s for s in con.sqls)


def test_sql_rule_sees_the_view_as_data():
    _, con = _run([{"type": "sql", "sql": "SELECT * FROM data WHERE amount > 1"}])
    assert 'CREATE OR REPLACE TEMP VIEW data AS SELECT * FROM "v"' in con.sqls
    con = FakeConnection()
    evaluate(con, "data", load_rules([{"type": "sql", "sql": "SELECT * FROM data"}]), NOW, sample=1)
    assert not any(s.startswith("CREATE") for s in con.sqls)


def test_sql_rule_refused_when_not_one_select():
    for types in (("INSERT",), ("SELECT", "SELECT"), ()):
        with pytest.raises(HandlerError) as exc:
            _run([{"type": "sql", "sql": "SELECT 1"}], FakeConnection(types=types))
        assert exc.value.code == "INVALID_RULES" and exc.value.hint
        assert exc.value.message.startswith("rule 1 (sql): ")


def test_binder_exception_becomes_invalid_rules_with_the_rule_s_place():
    err = BinderException('Binder Error: Referenced column "amout" not found in FROM clause!\nmore')
    con = FakeConnection(fail=("count(*) FROM (", err))
    with pytest.raises(HandlerError) as exc:
        _run([{"type": "not_null", "column": "amout", "name": "has-amount"}], con)
    assert exc.value.code == "INVALID_RULES"
    assert exc.value.message == (
        'rule 1 (not_null): Binder Error: Referenced column "amout" not found in FROM clause!'
    )
    assert "amount" in exc.value.hint  # close names from DESCRIBE


def test_long_binder_message_is_cut():
    con = FakeConnection(fail=("count(*) FROM (", BinderException("x" * 1000)))
    with pytest.raises(HandlerError) as exc:
        _run([{"type": "sql", "sql": "SELECT 1"}], con)
    assert len(exc.value.message) <= len("rule 1 (sql): ") + 300 and exc.value.hint


def test_permission_exception_is_the_sandbox_refusal():
    con = FakeConnection(fail=("count(*) FROM (", PermissionException("read_csv /etc/x")))
    with pytest.raises(HandlerError) as exc:
        _run([{"type": "sql", "sql": "SELECT 1"}], con)
    assert exc.value.code == "SQL_SANDBOX_REFUSED"
    assert exc.value.category is ErrorCategory.PERMISSION
    assert "/etc/x" not in exc.value.message and exc.value.hint


@pytest.mark.parametrize(
    "rule",
    [
        {"type": "sql", "sql": f"SELECT * FROM data WHERE s['{SENTINEL}'] = 1"},
        {"type": "expect", "expr": f"json_get(country, '{SENTINEL}') == 'a'"},
    ],
)
def test_a_rule_s_own_text_is_not_in_the_error_that_is_kept(rule):
    err = BinderException(f'Binder Error: Could not find key "{SENTINEL}" in struct')
    with pytest.raises(HandlerError) as exc:
        _run([rule], FakeConnection(fail=("count(*) FROM (", err)))
    assert exc.value.code == "INVALID_RULES" and SENTINEL not in str(exc.value.message)
    assert 'Could not find key "..." in struct' in exc.value.message


def test_a_rule_s_json_path_is_not_in_the_error_that_is_kept():
    """DuckDB repeats the path of a `json_get` in an expect rule, a literal of its author's."""
    err = BinderException(f"Binder Error: JSON path error near '.[{SENTINEL}'")
    con = FakeConnection(fail=("count(*) FROM (", err))
    with pytest.raises(HandlerError) as exc:
        _run([{"type": "expect", "expr": "amount > 0"}], con)
    assert exc.value.code == "INVALID_RULES" and "JSON path error" in exc.value.message
    assert SENTINEL not in exc.value.message + (exc.value.hint or "")


def test_other_driver_error_keeps_no_row_value():
    err = ConversionException(f"Conversion Error: could not convert '{SENTINEL}' to INT")
    con = FakeConnection(fail=("count(*) FROM (", err))
    with pytest.raises(HandlerError) as exc:
        _run([{"type": "not_null", "column": "id"}], con)
    assert exc.value.code == "SQL_ERROR"
    assert SENTINEL not in exc.value.message + (exc.value.hint or "")
    assert exc.value.message.startswith("rule 1 (not_null): ")


def test_describe_failure_is_a_safe_error():
    con = FakeConnection(fail=("DESCRIBE", ConversionException(SENTINEL)))
    with pytest.raises(HandlerError) as exc:
        _run([{"type": "not_null", "column": "id"}], con)
    assert SENTINEL not in exc.value.message


def test_expression_error_from_compile_names_the_rule_s_place():
    with pytest.raises(HandlerError) as exc:
        _run([{"type": "expect", "expr": "nope > 1"}])
    assert exc.value.code == "EXPRESSION_INVALID" and exc.value.message.startswith(
        "rule 1 (expect): "
    )
    assert exc.value.hint


def test_sql_rule_parse_error_is_invalid_rules_with_its_place_and_rule_hint():
    class _Parsing(FakeConnection):
        def extract_statements(self, sql):
            raise ParserException("Parser Error: syntax error at or near FORM")

    with pytest.raises(HandlerError) as exc:
        _run([{"type": "sql", "sql": "SELECT * FORM data", "name": "bad"}], _Parsing())
    assert exc.value.code == "INVALID_RULES" and exc.value.message.startswith("rule 1 (sql): ")
    assert "`data`" in exc.value.hint


def test_a_rule_that_cannot_run_is_named_by_its_place_with_none_of_its_words():
    """For a caller that must repeat nothing of the rule: the message may hold its SQL."""
    rules = [
        {"type": "not_null", "column": "id"},
        {"type": "sql", "sql": "SELECT 1", "name": SENTINEL},
    ]
    words = BinderException(f'Binder Error: Referenced column "{SENTINEL}" not found')
    con = FakeConnection(fail=("SELECT 1", words))
    with pytest.raises(RuleNotRun) as exc:
        _run(rules, con)
    assert (exc.value.place, exc.value.rule["type"], exc.value.safe) == (2, "sql", "")
    assert SENTINEL in exc.value.message and SENTINEL not in exc.value.safe_hint
    refused = FakeConnection(fail=("SELECT 1", PermissionException("read_csv /etc/x")))
    with pytest.raises(RuleNotRun) as exc:
        _run(rules, refused)
    assert exc.value.safe and exc.value.message == f"rule 2 (sql): {exc.value.safe}"
    copy = pickle.loads(pickle.dumps(exc.value))
    assert (copy.code, copy.message) == (exc.value.code, exc.value.message)


def test_unable_says_what_a_rule_that_cannot_run_is_and_the_others_still_run():
    rules = [{"type": "sql", "sql": "SELECT 1", "level": "warn"}, {"type": "row_count", "max": 9}]
    con = FakeConnection(fail=("SELECT 1", BinderException("nope")))
    verdicts, _ = _run(
        rules, con, unable=lambda e: verdict(e.place, e.rule, False, detail="cannot")
    )
    assert [(v.type, v.passed, v.detail) for v in verdicts][0] == ("sql", False, "cannot")
    assert len(verdicts) == 2 and verdicts[0].to_dict()["level"] == "warn"


def test_a_rule_that_was_cut_short_is_told_from_one_that_is_wrong():
    """An interrupted query, or one out of memory, says nothing of the rule: a caller that
    lets a wrong rule pass must still stop."""

    class InterruptException(Exception):
        """DuckDB's, by name."""

    rules = [{"type": "sql", "sql": "SELECT 1", "level": "warn"}]
    seen = {}
    for err in (BinderException("no"), InterruptException("stop"), RuntimeError("stop")):
        with pytest.raises(RuleNotRun) as exc:
            _run(rules, FakeConnection(fail=("SELECT 1", err)))
        seen[type(err).__name__] = exc.value.rule_is_wrong
    assert seen == {"BinderException": True, "InterruptException": False, "RuntimeError": False}
    with pytest.raises(RuleNotRun) as exc:  # refused before it ran: its own fault
        _run([{"type": "expect", "expr": "nope > 1"}], FakeConnection())
    assert exc.value.rule_is_wrong


def test_json_safe_uuid_interval_and_map_keys():
    ident = uuid.UUID("12345678-1234-5678-1234-567812345678")
    sample = {
        "u": ident,
        "iv": timedelta(days=1, hours=2, seconds=3),
        "map": {1: Decimal("1.5"), date(2024, 1, 1): [b"\x01"]},
        "nested": [(ident, timedelta(0))],
    }
    got = json_safe(sample)
    assert got["u"] == "12345678-1234-5678-1234-567812345678"
    assert got["iv"] == "1 day, 2:00:03"  # str(timedelta)
    assert got["map"] == {"1": "1.5", "2024-01-01": ["01"]}
    json.dumps(got)


def test_missing_view_names_the_view_not_the_rules():
    con = FakeConnection(fail=("DESCRIBE", BinderException("Catalog Error: nope")))
    with pytest.raises(HandlerError) as exc:
        _run([{"type": "not_null", "column": "id"}], con)
    assert exc.value.code == "VIEW_MISSING" and '"v"' in exc.value.hint


def test_trailing_semicolons_are_stripped():
    assert _compile({"type": "sql", "sql": "SELECT 1 ; ;\n"}).sql == "SELECT 1"


def test_every_unknown_field_is_reported():
    with pytest.raises(HandlerError) as exc:
        load_rules([{"type": "not_null", "column": "id", "colum": 1, "levl": "x"}])
    assert "colum" in exc.value.message and "levl" in exc.value.message


# -- no driver, and no value in a refusal ------------------------------------------------


def test_the_rules_and_the_expressions_import_no_driver():
    """Only the standard library and toft.core: the pipeline's check step runs the same rules
    on a DuckDB connection of its own, and core never imports a driver."""
    import ast
    import sys
    from pathlib import Path

    import toft.core

    core = Path(toft.core.__file__).parent
    for name in ("rules.py", "dsl.py", "sql.py"):
        tree = ast.parse((core / name).read_text(encoding="utf-8"))
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        for module in imported:
            top = module.split(".")[0]
            assert top in sys.stdlib_module_names or module.startswith("toft.core"), module


@pytest.mark.parametrize(
    "rule",
    [
        {"type": "freshness", "column": "a", "max_age": SENTINEL},
        {"type": SENTINEL},
        {"type": "accepted_values", "column": "a", "values": [SENTINEL, None]},
        {"type": "range", "column": "a", "min": [SENTINEL]},
        {"type": "columns", "expect": {"a": SENTINEL}},
    ],
)
def test_a_refusal_quotes_no_value_it_was_given(rule):
    with pytest.raises(HandlerError) as exc:
        load_rules([rule])
    assert exc.value.code == "INVALID_RULES"
    assert SENTINEL not in exc.value.message and SENTINEL not in (exc.value.hint or "")


@pytest.mark.parametrize("bound", ["min", "max"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_a_range_bound_that_is_no_finite_number_is_refused_naming_the_rule(bound, value):
    """Every row compares false with NaN and true against an infinite bound's other side: such
    a bound tests nothing, so it is refused when the rules load."""
    rules = [{"type": "not_null", "column": "a"}, {"type": "range", "column": "a", bound: value}]
    with pytest.raises(HandlerError) as exc:
        load_rules(rules)
    assert exc.value.code == "INVALID_RULES"
    assert exc.value.message.startswith("rule 2 (range): ") and bound in exc.value.message
    assert "nan" not in exc.value.message.lower() and "inf" not in exc.value.message.lower()


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_a_new_accepted_value_to_keep_that_is_no_finite_number_is_refused(value):
    """JSON has none, so no job could be given a contract that holds one. A rule that is used at
    once may, and one that was kept before."""
    rules = [
        {"type": "not_null", "column": "a"},
        {"type": "accepted_values", "column": "a", "values": [1.5, value]},
    ]
    assert load_rules(rules) == load_rules(rules, stored=True)
    with pytest.raises(HandlerError) as exc:
        refuse_not_finite(rules)
    assert exc.value.code == "INVALID_RULES"
    assert exc.value.message.startswith("rule 2 (accepted_values): ")
    assert "nan" not in exc.value.message.lower() and "inf" not in exc.value.message.lower()
    assert "values = [1, 2, 'NaN', 'Infinity', '-Infinity']" in (exc.value.hint or "")
    refuse_not_finite([*rules[:1], {**rules[1], "values": [1.5, "NaN", "Infinity"]}])
