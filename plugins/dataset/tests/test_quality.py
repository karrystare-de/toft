"""dataset.stats, dataset.check and dataset.read_rules: what a lake table holds, and whether
it keeps quality rules. stats and check run in a runtime (here the inline one); check's rules
file is read in main (`dataset.read_rules`). `test_jobs_quality.py` runs them in a job."""

from __future__ import annotations

import datetime as dt
import json
import sys
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pytest

import toft_dataset
from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import toft_home
from toft.session import operations
from toft.testing import inline_session
from toft_dataset.configs import DatasetConfig

from .conftest import as_json, error, history, lake_folder, ok, orders, write

SENTINEL = "ROW-SENTINEL-5b1e"
NOTE_TOML = '[[rules]]\ntype = "not_null"\ncolumn = "note"\n'

RULES_TOML = """
[[rules]]
type = "not_null"
column = "id"

[[rules]]
type = "row_count"
min = 1
"""


@pytest.fixture
def rules_scope(s) -> str:
    ok(s.dispatch("storage.create", scope="work/rules"))
    return "work/rules"


def put_rules(s, scope: str, path: str, text: str | bytes = RULES_TOML):
    data = text.encode("utf-8") if isinstance(text, str) else text
    return ok(s.dispatch("storage.write_file", data, scope=scope, path=path))


def host_paths() -> list[str]:
    """What a message must not hold: the home and the tenant's files folder, as given and
    resolved. (Not the anchor: on POSIX that is `/`, which every `scope/path` holds.)"""
    home = toft_home()
    folders = [home, home / "tenants", home / "tenants" / "t" / "files"]
    return sorted({str(p) for f in folders for p in (f, f.resolve())})


def assert_no_host_path(*texts: str | None) -> None:
    forbidden = host_paths()
    for text in texts:
        assert not any(path in (text or "") for path in forbidden), text


def people() -> pa.Table:
    """ids 1, 2, 2 (a duplicate), notes a, null, c: every rule has something to find."""
    return pa.table({"id": [1, 2, 2], "note": ["a", None, "c"]})


@pytest.fixture
def t(s):
    """The session with sales.people written."""
    ok(write(s, "sales.people", people()))
    return s


def check(s, table="sales.people", **params):
    return s.dispatch("dataset.check", table=table, **params)


def stats(s, table="sales.people"):
    return s.dispatch("dataset.stats", table=table)


def verdicts(res) -> list[dict]:
    return [dict(v) for v in res.report["verdicts"]]


# -- the config ----------------------------------------------------------------------------


def test_sample_rows_is_20_by_default_and_0_to_1000():
    assert DatasetConfig().sample_rows == 20
    assert DatasetConfig.from_dict({"sample_rows": 5}).sample_rows == 5
    assert DatasetConfig(sample_rows=0).sample_rows == 0
    assert DatasetConfig(sample_rows=1000).sample_rows == 1000
    for bad in (-1, 1001):
        with pytest.raises(HandlerError) as e:
            DatasetConfig(sample_rows=bad)
        assert e.value.code == "INVALID_CONFIG" and "sample_rows" in e.value.hint


# -- read_rules, through check -------------------------------------------------------------


def test_stats_check_and_reconcile_run_in_a_runtime_and_read_rules_in_main():
    """In main, dataset only reads and writes lake tables (ADR 0004): the rest runs in a
    runtime, which installs the dataset feature (duckdb with it). `check` plans read_rules,
    which main answers."""
    infos = {o.name: o for o in operations() if o.name.startswith("dataset.")}
    for name in ("dataset.stats", "dataset.check", "dataset.reconcile"):
        assert infos[name].runs_in == "runtime", name


def test_read_rules_is_hidden_child_only_and_main(s):
    (info,) = [o for o in operations() if o.name == "dataset.read_rules"]
    assert (info.hidden, info.child_only, info.runs_in, info.safety_tier) == (
        True,
        True,
        "main",
        "S0",
    )
    refused = s.dispatch("dataset.read_rules", scope="work/x", path="a.toml")
    assert refused.errors[0].code == "CHILD_ONLY"
    assert not hasattr(s.dataset, "read_rules")  # hidden: no method


def test_a_rules_file_is_read_and_checked(t, rules_scope):
    put_rules(t, rules_scope, "people.toml", NOTE_TOML)
    res = check(t, rules_scope=rules_scope, rules_file="people.toml")
    assert res.status is Status.FAILED and verdicts(res)[0]["violations"] == 1
    put_rules(t, rules_scope, "other.toml")
    got = ok(check(t, rules_scope=rules_scope, rules_file="other.toml"))
    assert [(v["type"], v["level"]) for v in verdicts(got)] == [
        ("not_null", "error"),
        ("row_count", "error"),
    ]


def test_a_rules_file_over_1_mib_is_refused(t, rules_scope):
    put_rules(t, rules_scope, "big.toml", b"#" * (1024 * 1024 + 1))
    e = error(check(t, rules_scope=rules_scope, rules_file="big.toml"))
    assert e.code == "RULES_TOO_LARGE" and "1 MiB" in e.message
    assert_no_host_path(e.message, e.hint)
    pad = 1024 * 1024 - len(RULES_TOML)
    put_rules(t, rules_scope, "edge.toml", RULES_TOML + "#" * pad)  # exactly 1 MiB is allowed
    assert len(verdicts(ok(check(t, rules_scope=rules_scope, rules_file="edge.toml")))) == 2


def test_a_missing_rules_file_is_unreadable_with_a_close_name(t, rules_scope):
    e = error(check(t, rules_scope=rules_scope, rules_file="nope.toml"))
    assert (e.code, e.category) == ("RULES_UNREADABLE", ErrorCategory.INVALID_INPUT)
    assert "nope.toml" in e.message
    assert_no_host_path(e.message, e.hint)
    put_rules(t, rules_scope, "people.toml")
    close = error(check(t, rules_scope=rules_scope, rules_file="peple.toml"))
    assert "Did you mean `people.toml`?" in close.hint
    assert_no_host_path(close.message, close.hint)
    put_rules(t, rules_scope, "sub/inner.toml")
    folder = error(check(t, rules_scope=rules_scope, rules_file="sub"))  # a folder: no file
    assert (folder.code, folder.category) == ("RULES_UNREADABLE", ErrorCategory.INVALID_INPUT)


@pytest.mark.parametrize("path", ["", " ", ".", "./"])
def test_an_empty_rules_file_path_is_refused_before_it_looks_beside_it(t, rules_scope, path):
    put_rules(t, rules_scope, "people.toml")
    e = error(check(t, rules_scope=rules_scope, rules_file=path))
    assert (e.code, e.category) == ("INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
    assert "Did you mean" not in e.hint and "--rules-file" in e.hint
    assert_no_host_path(e.message, e.hint)


def test_a_rules_file_with_a_byte_order_mark_is_read(t, rules_scope):
    put_rules(t, rules_scope, "bom.toml", b"\xef\xbb\xbf" + RULES_TOML.encode("utf-8"))
    assert len(verdicts(ok(check(t, rules_scope=rules_scope, rules_file="bom.toml")))) == 2


def test_a_rules_file_not_in_utf8_is_unreadable(t, rules_scope):
    put_rules(t, rules_scope, "bad.toml", b"\xff\xfe\x00 not text")
    e = error(check(t, rules_scope=rules_scope, rules_file="bad.toml"))
    assert (e.code, e.category) == ("RULES_UNREADABLE", ErrorCategory.INVALID_INPUT)
    assert_no_host_path(e.message, e.hint)


def test_a_rules_file_outside_its_scope_is_refused(t, rules_scope):
    put_rules(t, rules_scope, "a.toml")
    e = error(check(t, rules_scope=rules_scope, rules_file="../../outside.toml"))
    assert e.code == "PATH_OUTSIDE_SCOPE"
    assert_no_host_path(e.message, e.hint)


def test_a_toml_error_names_the_file_and_the_line_not_the_path(t, rules_scope):
    put_rules(t, rules_scope, "bad.toml", '[[rules]]\ntype = "not_null"\ncolumn = \n')
    e = error(check(t, rules_scope=rules_scope, rules_file="bad.toml"))
    assert e.code == "INVALID_RULES" and "work/rules:bad.toml" in e.message
    assert "line 3" in e.message
    assert_no_host_path(e.message, e.hint)


# -- stats ---------------------------------------------------------------------------------


def test_stats_reports_every_column_json_safe(s):
    ok(write(s, "sales.orders", orders()))  # a decimal and a UTC timestamp column
    res = ok(s.dispatch("dataset.stats", table="sales.orders"))
    assert res.report["table"] == "sales.orders" and res.report["version"] == 0
    columns = [dict(c) for c in res.report["columns"]]
    assert [c["column_name"] for c in columns] == ["id", "amt", "ts", "note"]
    by_name = {c["column_name"]: c for c in columns}
    assert by_name["amt"]["column_type"] == "DECIMAL(18,2)"
    assert by_name["amt"]["min"] == by_name["amt"]["max"] == "1.50"  # a Decimal, as text
    assert by_name["ts"]["min"].startswith("2026-12-06")  # a timestamp, as ISO text
    assert by_name["amt"]["null_count"] == 1 and by_name["id"]["count"] == 2
    assert by_name["id"]["approx_distinct"] == 2  # an estimate, and named so
    assert "null_percentage" not in by_name["id"] and "approx_unique" not in by_name["id"]
    json.dumps(res.to_dict())  # nothing JSON cannot hold
    assert res.classification == "internal"
    assert (res.metrics["columns"], res.metrics["rows"]) == (4, 2)


def test_stats_counts_every_null_exactly(s):
    """One null in 200,001 rows is 1, not a percentage rounded to 0.00."""
    rows = pa.table({"id": pa.array([None, *range(200_000)], pa.int64()), "full": [1] * 200_001})
    ok(write(s, "sales.big", rows))
    columns = {c["column_name"]: c for c in ok(stats(s, "sales.big")).report["columns"]}
    assert (columns["id"]["null_count"], columns["full"]["null_count"]) == (1, 0)
    assert columns["id"]["count"] == 200_001


GONE_RULES = [
    {"type": "not_null", "column": "id"},  # the log's statistics alone say: no file is read
    {"type": "range", "column": "id", "min": 0},
    {"type": "columns", "expect": {"id": "integer"}},  # no query at all
    {"type": "row_count", "min": 1},
]


@pytest.mark.parametrize("rule", GONE_RULES, ids=[r["type"] for r in GONE_RULES])
def test_stats_check_and_reconcile_of_a_table_whose_files_are_gone_fail_alike(s, rule):
    ok(write(s, "sales.orders", pa.table({"id": [1, 2]})))
    for data in (lake_folder(s) / "orders").glob("*.parquet"):
        data.unlink()  # the log still names them
    failed = [
        error(stats(s, "sales.orders")),
        error(check(s, "sales.orders", rules=[rule])),
        error(
            s.dispatch("dataset.reconcile", left="sales.orders", right="sales.orders", keys=["id"])
        ),
    ]
    assert {(e.code, e.category, e.message, e.hint) for e in failed} == {
        (
            "TABLE_UNREADABLE",
            ErrorCategory.EXTERNAL,
            "1 data file of sales.orders (version 0) is missing",
            failed[0].hint,
        )
    }
    assert "backup" in failed[0].hint and "toft dataset history sales.orders" in failed[0].hint
    for e in failed:
        assert_no_host_path(e.message, e.hint)


def test_stats_and_check_read_version_n(s):
    ok(write(s, "sales.orders", orders(2)))
    ok(write(s, "sales.orders", orders(3)))  # version 1: 5 rows
    old, new = ok(stats(s, "sales.orders@0")), ok(stats(s, "sales.orders"))
    assert (old.report["version"], new.report["version"]) == (0, 1)
    assert old.report["table"] == "sales.orders"  # the name, never `@N`
    assert (old.report["columns"][0]["count"], new.report["columns"][0]["count"]) == (2, 5)
    rules = [{"type": "row_count", "max": 3}]
    at0 = ok(check(s, "sales.orders@0", rules=rules))
    assert at0.report["version"] == 0 and verdicts(at0)[0]["passed"] is True
    latest = check(s, "sales.orders", rules=rules)
    assert latest.status is Status.FAILED and latest.report["version"] == 1
    assert error(stats(s, "sales.orders@9")).code == "TABLE_VERSION_NOT_FOUND"


def test_stats_of_an_unknown_table_suggests_a_name(t):
    e = error(stats(t, "sales.peple"))
    assert e.code == "TABLE_NOT_FOUND" and "sales.people" in e.hint


def test_stats_and_check_classify_by_the_table_s_lake(s):
    ok(s.dispatch("storage.create", scope="work/hr", kind="lake", classification="restricted"))
    ok(write(s, "hr.staff", pa.table({"id": [1, 1]}), allow_classification="restricted"))
    assert ok(stats(s, "hr.staff")).classification == "restricted"
    failed = check(s, "hr.staff", rules=[{"type": "unique", "columns": ["id"]}])
    assert failed.status is Status.FAILED and failed.classification == "restricted"
    assert verdicts(failed)[0]["violations"] == 1


def test_stats_and_check_leave_no_temp_scope(t):
    ok(stats(t))
    ok(check(t, rules=[{"type": "row_count", "min": 1}]))
    assert ok(t.dispatch("storage.list", kind="temp")).report["scopes"] == []


# -- check: every rule type, passing and failing -------------------------------------------

RULE_CASES = [
    # (rule, violations when it fails, a rule that passes)
    ({"type": "not_null", "column": "note"}, 1, {"type": "not_null", "column": "id"}),
    ({"type": "unique", "columns": ["id"]}, 1, {"type": "unique", "columns": ["id", "note"]}),
    (
        {"type": "accepted_values", "column": "id", "values": [1]},
        2,
        {"type": "accepted_values", "column": "id", "values": [1, 2]},
    ),
    (
        {"type": "range", "column": "id", "min": 2},
        1,
        {"type": "range", "column": "id", "min": 1, "max": 2},
    ),
    (
        {"type": "sql", "sql": "SELECT * FROM data WHERE id > 1"},
        2,
        {"type": "sql", "sql": "SELECT * FROM data WHERE id > 5"},
    ),
    ({"type": "expect", "expr": "id < 2"}, 2, {"type": "expect", "expr": "id < 3"}),
    ({"type": "row_count", "max": 2}, 1, {"type": "row_count", "min": 3, "max": 3}),
    (
        {"type": "columns", "expect": {"id": "string"}},
        1,
        {"type": "columns", "expect": {"id": "integer", "note": "string"}},
    ),
]


@pytest.mark.parametrize(("failing", "violations", "passing"), RULE_CASES)
def test_each_rule_type_fails_and_passes(t, failing, violations, passing):
    bad = check(t, rules=[failing])
    assert bad.status is Status.FAILED
    (v,) = verdicts(bad)
    assert (v["type"], v["passed"], v["violations"]) == (failing["type"], False, violations)
    assert v["sample"]  # the violating rows
    good = ok(check(t, rules=[passing]))
    assert verdicts(good)[0]["passed"] is True and verdicts(good)[0]["sample"] == []


def test_freshness_takes_days_and_seconds(t):
    now = dt.datetime.now(dt.UTC)
    for name, when in (("fresh", now), ("stale", now - dt.timedelta(days=90))):
        rows = pa.table({"ts": pa.array([when], pa.timestamp("us", "UTC"))})
        ok(write(t, f"sales.{name}", rows))
    for age in ("30d", "3600s"):
        rule = {"type": "freshness", "column": "ts", "max_age": age}
        ok(check(t, "sales.fresh", rules=[rule]))
        stale = check(t, "sales.stale", rules=[rule])
        assert stale.status is Status.FAILED and verdicts(stale)[0]["violations"] == 1


def test_a_relationship_checks_its_target(t):
    ok(write(t, "sales.customers", pa.table({"id": [1, 2]})))
    rel = {"type": "relationship", "column": "id", "to": "sales.customers", "to_column": "id"}
    ok(check(t, rules=[rel]))
    ok(write(t, "sales.people", pa.table({"id": [3], "note": ["q"]})))
    res = check(t, rules=[rel])
    assert res.status is Status.FAILED and verdicts(res)[0]["violations"] == 1


def test_a_missing_relationship_target_suggests_a_name(t):
    ok(write(t, "sales.customers", pa.table({"id": [1]})))
    rel = {"type": "relationship", "column": "id", "to": "sales.custmers", "to_column": "id"}
    e = error(check(t, rules=[rel]))
    assert e.code == "TABLE_NOT_FOUND" and "sales.customers" in e.hint


def test_a_relationship_target_with_a_version_is_refused(t):
    rel = {"type": "relationship", "column": "id", "to": "sales.customers@0", "to_column": "id"}
    e = error(check(t, rules=[rel]))
    assert e.code == "INVALID_RULES" and "sales.customers@0" in e.message
    assert "current version" in e.hint


def test_a_sql_rule_may_end_in_a_line_comment(t):
    rule = {"type": "sql", "sql": "SELECT * FROM data WHERE id < 0 -- negatives"}
    (v,) = verdicts(ok(check(t, rules=[rule])))
    assert v["passed"] is True and v["violations"] == 0
    rule = {"type": "sql", "sql": "SELECT * FROM data WHERE id > 1 -- all but the first"}
    bad = check(t, rules=[rule])
    (v,) = verdicts(bad)
    assert bad.status is Status.FAILED and v["violations"] == 2 and len(v["sample"]) == 2


def test_expect_compares_with_none_as_null_not_as_equality(t):
    ok(check(t, rules=[{"type": "expect", "expr": "id != None"}]))  # no id is null
    bad = check(t, rules=[{"type": "expect", "expr": "note != None"}])
    (v,) = verdicts(bad)
    assert bad.status is Status.FAILED and v["violations"] == 1  # only the null note
    assert v["sample"] == [{"id": 2, "note": None}]
    ok(check(t, rules=[{"type": "expect", "expr": "note == None or id > 0"}]))


def test_expect_takes_in_and_the_language_s_functions_as_the_readme_says(t):
    ok(check(t, rules=[{"type": "expect", "expr": "id in (1, 2) and between(id, 0, 100)"}]))
    bad = check(t, rules=[{"type": "expect", "expr": "note in ('a', 'b') or length(note) > 9"}])
    (v,) = verdicts(bad)  # c fails both tests; the null note's test is null, which fails too
    assert bad.status is Status.FAILED and v["violations"] == 2


def test_a_failed_row_count_says_the_rows_and_its_verdict_the_bound(t):
    res = check(t, rules=[{"type": "row_count", "min": 5}])
    (e,) = res.errors
    assert e.message == "1 rule failed: rule 1 (row_count): 3 rows"  # its bound: the report
    assert verdicts(res)[0]["violations"] == 1 and verdicts(res)[0]["detail"] == "3 rows, min 5"


def test_samples_are_capped_at_sample_rows():
    rule = {"type": "range", "column": "id", "max": -1}
    for tenant, rows, shown in (("u", 2, 2), ("v", 0, 0)):
        config = DatasetConfig(sample_rows=rows)
        with inline_session(tenant, modules=(toft_dataset.MODULE,), dataset=config) as s:
            ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
            ok(write(s, "sales.big", pa.table({"id": list(range(10))})))
            (v,) = verdicts(check(s, "sales.big", rules=[rule]))
            assert v["violations"] == 10 and len(v["sample"]) == shown  # counted in full


def test_samples_are_json_safe(s):
    rows = pa.table(
        {
            "d": pa.array([Decimal("1.50")], pa.decimal128(10, 2)),
            "day": pa.array([dt.date(2026, 1, 2)], pa.date32()),
            "b": pa.array([b"\x01\xff"], pa.binary()),
        }
    )
    ok(write(s, "sales.odd", rows))
    (v,) = verdicts(check(s, "sales.odd", rules=[{"type": "not_null", "column": "d"}]))
    assert v["passed"] is True
    res = check(s, "sales.odd", rules=[{"type": "sql", "sql": "SELECT * FROM data"}])
    (v,) = verdicts(res)
    assert v["sample"] == [{"d": "1.50", "day": "2026-01-02", "b": "01ff"}]
    json.dumps(res.to_dict())


# -- check: what a rule may read -----------------------------------------------------------


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM data WHERE false); CREATE OR REPLACE VIEW data AS "
        "SELECT 666 AS id; SELECT * FROM (SELECT 1 WHERE false",
        "CREATE TABLE x AS SELECT 1",
    ],
)
def test_a_sql_rule_that_is_not_one_select_is_refused(t, query):
    assert error(check(t, rules=[{"type": "sql", "sql": query}])).code == "INVALID_RULES"
    ok(check(t, rules=[{"type": "row_count", "min": 3, "max": 3}]))  # the table is as it was


@pytest.mark.parametrize(
    ("query", "word"),
    [
        ("WITH t AS (INSERT INTO data VALUES (9, 'z') RETURNING *) SELECT * FROM t", "INSERT"),
        (
            "SELECT * FROM data WHERE id IN (WITH q AS (DELETE FROM data RETURNING id) FROM q)",
            "DELETE",
        ),
    ],
)
def test_a_sql_rule_whose_with_changes_data_is_refused_before_it_runs(t, query, word):
    """It parses as a SELECT; refused from the query's parts, before DuckDB runs it."""
    e = error(check(t, rules=[{"type": "sql", "sql": query}]))
    assert e.code == "INVALID_RULES" and "rule 1 (sql): a WITH that holds a" in e.message
    assert word in e.message


@pytest.mark.parametrize("sql", ['SELECT * FROM "sales"."other"', "SELECT * FROM sales.other"])
def test_a_sql_rule_sees_the_table_as_data_and_no_other_table(t, sql):
    ok(write(t, "sales.other", people()))
    e = error(check(t, rules=[{"type": "sql", "sql": sql}]))
    assert e.code == "INVALID_RULES" and "rule 1 (sql)" in e.message  # the rule is named


def test_a_sql_rule_reads_no_file(t, tmp_path):
    secret = tmp_path / "secret.csv"
    secret.write_text(f"x\n{SENTINEL}\n", encoding="utf-8")
    where = str(secret).replace("'", "''")
    e = error(check(t, rules=[{"type": "sql", "sql": f"SELECT * FROM read_csv('{where}')"}]))
    assert e.code in ("SQL_SANDBOX_REFUSED", "INVALID_RULES")
    assert SENTINEL not in as_json(check(t, rules=[{"type": "row_count", "min": 1}]))
    assert SENTINEL not in e.message + e.hint


def test_no_duckdb_setting_shows_a_folder_outside_toft_home():
    """A sql rule can read every setting (duckdb_settings()): none may show the user's own
    folders (DuckDB's default secret folder is ~/.duckdb/stored_secrets)."""
    with inline_session(
        "u", modules=(toft_dataset.MODULE,), dataset=DatasetConfig(sample_rows=1000)
    ) as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
        ok(write(s, "sales.one", pa.table({"id": [1]})))
        rule = {"type": "sql", "sql": "SELECT s.name, s.value FROM data, duckdb_settings() s"}
        (v,) = verdicts(check(s, "sales.one", rules=[rule]))
    settings = {row["name"]: row["value"] or "" for row in v["sample"]}
    assert v["violations"] == len(settings) > 50  # every setting was read
    home = toft_home()
    inside = sorted({str(home), str(home.resolve())}, key=len, reverse=True)
    for name, value in settings.items():
        for folder in inside:  # TOFT_HOME may lie in the user's folder: it is allowed
            value = value.replace(folder, "<TOFT_HOME>")
        assert str(Path.home()) not in value and ".duckdb" not in value, name
    assert settings["secret_directory"].startswith(str(home)) or settings[
        "secret_directory"
    ].startswith(str(home.resolve()))


def test_a_sql_rule_sees_its_relationship_targets(t):
    ok(write(t, "sales.customers", pa.table({"id": [1]})))
    rel = {"type": "relationship", "column": "id", "to": "sales.customers", "to_column": "id"}
    sql = {"type": "sql", "sql": "SELECT * FROM data WHERE id NOT IN (SELECT id FROM __to_0)"}
    res = check(t, rules=[rel, sql])
    assert [v["violations"] for v in verdicts(res)] == [2, 2]


def test_check_classification_is_the_strictest_of_the_table_and_its_targets(t):
    ok(t.dispatch("storage.create", scope="work/hr", kind="lake", classification="restricted"))
    ok(write(t, "hr.staff", pa.table({"id": [1, 2]}), allow_classification="restricted"))
    rel = {"type": "relationship", "column": "id", "to": "hr.staff", "to_column": "id"}
    assert ok(check(t, rules=[rel])).classification == "restricted"
    plain = ok(check(t, rules=[{"type": "row_count", "min": 1}]))
    assert plain.classification == "internal"
    sql = ok(check(t, rules=[{"type": "sql", "sql": "SELECT * FROM data WHERE false"}]))
    assert sql.classification == "internal"  # a sql rule sees only `data`: no widening
    inverse = {"type": "relationship", "column": "id", "to": "sales.people", "to_column": "id"}
    assert ok(check(t, "hr.staff", rules=[inverse])).classification == "restricted"


# -- check: bad rules ----------------------------------------------------------------------


def test_bad_rule_shapes(t):
    relationship = {"type": "relationship", "column": "id", "to": ["x"], "to_column": "id"}
    for rules, code in (
        ([{"type": "nope"}], "INVALID_RULES"),
        ([{"type": "not_null"}], "INVALID_RULES"),
        ([relationship], "INVALID_RULES"),
        ([{"type": "expect", "expr": "evil(id) > 1"}], "EXPRESSION_INVALID"),
        ([{"type": "expect", "expr": "nope > 1"}], "EXPRESSION_INVALID"),
        ([], "INVALID_RULES"),  # an empty list is a rule set with no rules, not "no rules given"
    ):
        assert error(check(t, rules=rules)).code == code, rules
    # a column the table does not have is the rule's error, with a close name
    e = error(check(t, rules=[{"type": "not_null", "column": "nte"}]))
    assert e.code == "INVALID_RULES" and "note" in (e.hint + e.message)
    column = error(check(t, rules=[{"type": "expect", "expr": "nte != None"}]))
    assert column.message.startswith("rule 1 (expect): ") and "note" in column.hint
    function = error(check(t, rules=[{"type": "expect", "expr": "evil(id) > 1"}]))
    assert "rule 1 (expect)" in function.message and "coalesce" in function.hint


def test_an_expect_expression_calculates_and_a_division_by_zero_is_the_rule_s_error(t):
    ok(write(t, "sales.sums", pa.table({"net": [80, 90], "tax": [20, 10], "gross": [100, 101]})))
    rules = [{"type": "expect", "expr": "net + tax == gross"}]
    assert verdicts(check(t, "sales.sums", rules=rules))[0]["sample"] == [
        {"net": 90, "tax": 10, "gross": 101}
    ]
    e = error(check(t, "sales.sums", rules=[{"type": "expect", "expr": "net / (tax - 10) > 1"}]))
    assert (e.code, e.message) == ("DIVISION_BY_ZERO", "rule 1 (expect): a division by zero")


def test_an_expect_expression_reads_json_and_says_how_many_rows_have_none(t):
    texts = ['{"no": "A-1"}', "{broken", '{"no": "A-2"}', ""]
    ok(write(t, "sales.sent", pa.table({"body": texts})))
    read = "json_get(body, '$.no') != 'A-9'"
    e = error(check(t, "sales.sent", rules=[{"type": "expect", "expr": read}]))
    said = "rule 1 (expect): json_get takes JSON, and a text in `body` is none (2 of 4 rows)"
    assert (e.code, e.message) == ("JSON_INVALID", said) and "json_valid(body)" in e.hint
    found = check(t, "sales.sent", rules=[{"type": "expect", "expr": "json_valid(body)"}])
    assert [row["body"] for row in verdicts(found)[0]["sample"]] == ["{broken", ""]
    guarded = [{"type": "expect", "expr": f"case(json_valid(body), {read}, body != None)"}]
    assert verdicts(check(t, "sales.sent", rules=guarded))[0]["passed"]


def test_check_without_rules_says_how_to_give_them(t):
    e = error(check(t))
    assert (e.code, e.category) == ("RULES_REQUIRED", ErrorCategory.INVALID_INPUT)
    assert "--rules-file" in e.hint and "--rules " in e.hint


def test_check_refuses_rules_and_a_file_together(t):
    rules = [{"type": "row_count", "min": 1}]
    both = check(t, rules=rules, rules_scope="work/x", rules_file="a.toml")
    assert error(both).code == "INVALID_PARAMS"


def test_check_refuses_half_the_file_pair_naming_the_other(t):
    scope_only = error(check(t, rules_scope="work/rules"))
    assert scope_only.code == "INVALID_PARAMS" and "rules_file" in scope_only.hint
    file_only = error(check(t, rules_file="a.toml"))
    assert file_only.code == "INVALID_PARAMS" and "rules_scope" in file_only.hint


# -- check: the outcome --------------------------------------------------------------------


def test_a_failed_check_returns_its_verdicts_with_failed_status(t):
    ok(write(t, "sales.p2", pa.table({"id": [1], "note": [SENTINEL]})))
    rules = [
        {"type": "not_null", "column": "id", "name": "ids"},
        {"type": "accepted_values", "column": "note", "values": ["ok"], "name": "notes"},
    ]
    res = check(t, "sales.p2", rules=rules)
    assert res.status is Status.FAILED and not res.ok
    assert res.report["table"] == "sales.p2" and res.report["version"] == 0
    assert [v["passed"] for v in verdicts(res)] == [True, False]
    assert verdicts(res)[1]["sample"] == [{"id": 1, "note": SENTINEL}]  # in the report
    (e,) = res.errors
    assert (e.code, e.category) == ("RULE_FAILED", ErrorCategory.CONFLICT)
    assert e.message == "1 rule failed: rule 2 (accepted_values): 1 violation"
    assert [v["name"] for v in verdicts(res)] == ["ids", "notes"]
    assert SENTINEL not in e.message and SENTINEL not in (e.hint or "")
    assert "verdicts" in e.hint and "sample" in e.hint
    assert (res.metrics["rules"], res.metrics["failed"], res.metrics["warned"]) == (2, 1, 0)


def test_a_failed_warn_rule_is_a_warning_and_the_call_succeeds(t):
    res = check(t, rules=[{"type": "not_null", "column": "note", "level": "warn"}])
    assert res.status is Status.SUCCESS and res.errors == ()
    (w,) = res.warnings
    assert w.code == "RULE_WARNING" and "rule 1 (not_null): 1 violation" in w.message
    assert verdicts(res)[0]["passed"] is False and verdicts(res)[0]["level"] == "warn"
    assert (res.metrics["failed"], res.metrics["warned"]) == (0, 1)


def test_a_failed_check_keeps_no_value_in_run_history(t):
    ok(write(t, "sales.p2", pa.table({"id": [1], "note": [SENTINEL]})))
    rule = {"type": "accepted_values", "column": "note", "values": ["ok"]}
    check(t, "sales.p2", rules=[rule])
    runs = ok(t.dispatch("runs.list", operation="dataset.check"))
    assert runs.report["runs"] and SENTINEL not in as_json(runs)


def test_run_history_keeps_which_contract_a_check_was_of_and_at_which_version(t):
    """It is how a page that shows the table finds the newest check of what it shows."""
    few, many = {"type": "row_count", "min": 1}, {"type": "row_count", "min": 9}
    trial = check(t, rules=[many])
    assert trial.report["checked_as"] is None  # other rules than the table's own
    for rule, passes in ((few, True), (many, False)):
        ok(t.dispatch("dataset.contract", table="sales.people", rules=[rule]))
        now = ok(t.read("dataset.show", table="sales.people")).report["contract"]["checked_as"]
        res = t.dispatch("dataset.check", table="sales.people")
        assert (res.ok, res.report["checked_as"]) == (passes, now)
        found = ok(t.read("runs.latest", operations=["dataset.check"], key="checked_as")).report
        newest = found["latest"][0]
        assert (newest["value"], newest["run_id"]) == (now, res.run_id)
    ok(write(t, "sales.people", pa.concat_tables([people()] * 3), mode="overwrite"))
    later = ok(t.read("dataset.show", table="sales.people")).report["contract"]["checked_as"]
    contract_id = now.partition("@")[0]
    assert [x.partition(".")[0] for x in (now, later)] == [f"{contract_id}@0", f"{contract_id}@1"]


def test_run_history_keeps_each_rule_s_kind_column_and_level_not_what_it_binds(t):
    """Every bind value is dropped (the design): a rule's values, bounds, expression and SQL
    are kept as how many, never as given; and so is its name, which may hold one."""
    rules = [
        {"type": "accepted_values", "column": "note", "values": [SENTINEL, "b", "c"]},
        {"type": "range", "column": "note", "min": SENTINEL, "level": "warn"},
        {"type": "expect", "expr": f"note != '{SENTINEL}'"},
        {"type": "sql", "sql": f"SELECT * FROM data WHERE note = '{SENTINEL}'"},
        {"type": "accepted_values", "column": "note", "values": ["z"], "name": SENTINEL},
        {"type": "sql", "sql": "SELECT * FROM nowhere", "name": SENTINEL},
    ]
    assert SENTINEL not in as_json(check(t, rules=rules))  # the last one can't run
    res = check(t, rules=rules[:-1])
    shown = ok(t.dispatch("runs.show", run_id=res.run_id))
    assert SENTINEL not in as_json(shown) + history(t)
    kept = shown.report["params"]["rules"]
    assert [dict(r) for r in kept] == [
        {"type": "accepted_values", "column": "note", "values": "<3 values>"},
        {"type": "range", "column": "note", "min": "<1 value>", "level": "warn"},
        {"type": "expect", "expr": "<1 value>"},
        {"type": "sql", "sql": "<1 value>"},
        {"type": "accepted_values", "column": "note", "values": "<1 value>", "name": "<1 value>"},
    ]


# -- the facade ------------------------------------------------------------------------------


def test_the_facade_gives_stats_and_check_as_rows_with_the_result(t):
    import inspect

    from toft.api import OperationError, Rows

    columns = t.dataset.stats(table="sales.people")
    assert isinstance(columns, Rows) and len(columns) == 2
    assert columns.result.report["table"] == "sales.people"
    assert columns.to_arrow().column("count").to_pylist() == [3, 3]
    assert list(inspect.signature(t.dataset.check).parameters) == [
        "table",
        "rules",
        "rules_scope",
        "rules_file",
    ]
    assert "OperationError" in t.dataset.check.__doc__
    passed = t.dataset.check(table="sales.people", rules=[{"type": "row_count", "min": 1}])
    assert isinstance(passed, Rows) and passed[0]["passed"] is True
    assert passed.result.report["version"] == 0
    assert passed.to_arrow().column("violations").to_pylist() == [0]
    with pytest.raises(OperationError) as e:
        t.dataset.check(table="sales.people", rules=[{"type": "unique", "columns": ["id"]}])
    failed = e.value.result
    assert failed.report["verdicts"][0]["violations"] == 1 and failed.status is Status.FAILED
    assert e.value.code == "RULE_FAILED"


def test_without_duckdb_stats_check_and_reconcile_say_how_to_get_it(s, monkeypatch):
    ok(write(s, "sales.orders", orders()))
    monkeypatch.setitem(sys.modules, "duckdb", None)  # importing it raises ModuleNotFoundError
    for res in (
        stats(s, "sales.orders"),
        check(s, "sales.orders", rules=[{"type": "not_null", "column": "id"}]),
        s.dispatch("dataset.reconcile", left="sales.orders", right="sales.orders", keys=["id"]),
    ):
        e = error(res)
        assert (e.code, e.category) == ("NOT_INSTALLED", ErrorCategory.UNSUPPORTED)
        assert "duckdb is not installed" in e.message
        assert "toft runtimes install RUNTIME dataset" in e.hint
