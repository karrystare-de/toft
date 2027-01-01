"""The values of a query over the lakes (`dataset.fetch_*(sql=..., binds=...)`): bound by DuckDB,
never put into the text, and in no run, log, error or file."""

from __future__ import annotations

import json
import logging
import tracemalloc
from datetime import date

import pyarrow as pa
import pytest

from toft.contracts import Status
from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog

from .conftest import as_json, error, history, lake_folder, ok, orders, write

BOUND = "bound-4e1c-Value"
DAYS = [date(2026, 10, 31), date(2026, 11, 1), date(2026, 11, 30), date(2026, 12, 1)]


@pytest.fixture
def paid(s):
    """`sales.paid`: a payment on each of four days, each in a region."""
    rows = pa.table(
        {
            "id": pa.array([1, 2, 3, 4], pa.int64()),
            "region": ["EU", "US", "EU", None],
            "day": pa.array(DAYS, pa.date32()),
            "amount": pa.array([1.5, 2.5, 3.5, 4.5]).cast(pa.float64()),
            "open": [True, False, True, False],
        }
    )
    ok(write(s, "sales.paid", rows))
    return s


def fetch(s, sql: str, verb: str = "fetch_all", **params):
    return s.dispatch(f"dataset.{verb}", sql=sql, **params)


def ids(res) -> list[int]:
    ok(res)
    return res.value["id"].to_pylist()


@pytest.mark.parametrize(
    ("where", "binds", "found"),
    [
        ("region = $region", {"region": "EU"}, [1, 3]),
        ("region = $Region OR region = $REGION", {"region": "EU"}, [1, 3]),  # in any case
        ("id >= $least AND id < $most", {"least": 2, "most": 4}, [2, 3]),
        ("amount > $least", {"least": 2.5}, [3, 4]),
        ("open = $open", {"open": True}, [1, 3]),
        ("region IS NOT DISTINCT FROM $region", {"region": None}, [4]),
        ("day = $day", {"day": "2026-11-30"}, [3]),  # a text is read as what it stands beside
        ("day < CAST($day AS date) - 1", {"day": "2026-11-30"}, [1, 2]),
        ("region = '$region' OR id = $id -- $no", {"id": 2}, [2]),  # a text's is none
        ("region = $region", {"region": "EU' OR 'a' = 'a"}, []),  # never read as SQL
    ],
)
def test_a_value_is_bound_by_its_name(paid, where, binds, found):
    sql = f"SELECT id FROM sales.paid WHERE {where} ORDER BY id"
    assert ids(fetch(paid, sql, binds=binds)) == found


def test_each_verb_binds_and_a_cursor_keeps_its_values(paid):
    asked = {"sql": "SELECT id FROM sales.paid WHERE id > $n ORDER BY id", "binds": {"n": 1}}
    assert ids(paid.dispatch("dataset.fetch_one", **asked)) == [2]
    first = paid.dispatch("dataset.fetch_many", size=2, **asked)
    assert ids(first) == [2, 3]
    assert ids(paid.next_batch(first.run_id)) == [4]


def test_the_rows_come_as_they_are_asked_for_and_are_not_all_made_first(s):
    """A cursor over two billion rows with a value in it: the first ones are there at once."""
    tracemalloc.start()
    sql = "SELECT range AS id FROM range(2000000000) WHERE range >= $least"
    first = fetch(s, sql, "fetch_many", binds={"least": 7}, size=3)
    assert ids(first) == [7, 8, 9]
    ok(s.close_cursor(first.run_id))
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 50 * 2**20


@pytest.mark.parametrize(
    ("sql", "binds", "code", "said"),
    [
        ("SELECT $region", {}, "BIND_MISMATCH", "no value is given for `region`"),
        ("SELECT 1", {"region": BOUND}, "BIND_MISMATCH", "bind `region` is not in its SQL"),
        ("SELECT $a", {"a": 1, "A": BOUND}, "BIND_MISMATCH", "bind `A` is given twice"),
        ("SELECT ?", {}, "SQL_UNREADABLE", "a bind with no plain name"),
        ("SELECT $ region", {"region": BOUND}, "SQL_UNREADABLE", "right after its $"),
        ("SELECT $a\u00a0AS a", {"a": BOUND}, "SQL_UNREADABLE", "no-break space (U+00A0)"),
        ("SELECT $1", {"1": BOUND}, "INVALID_PARAMS", "bind 1 is not named with letters"),
        ("SELECT $a", {"a": [BOUND]}, "INVALID_PARAMS", "bind `a` is a list"),
        ("SELECT $a; SELECT 1", {"a": BOUND}, "READ_ONLY_SQL", ""),
    ],
)
def test_binds_that_do_not_fit_the_query_are_refused(paid, sql, binds, code, said):
    res = fetch(paid, sql, binds=binds)
    e = error(res)
    assert e.code == code and said in e.message
    assert BOUND not in as_json(res)


def test_a_bind_of_another_platform_is_told_how_one_is_written_here(paid):
    e = error(fetch(paid, "SELECT id FROM sales.paid\nWHERE region = :region", binds={}))
    assert e.code == "SQL_NOT_READ" and e.message.startswith("line 2: `:`: ")
    assert "$region" in e.hint


@pytest.mark.parametrize(
    ("binds", "how"),
    [({"the region": BOUND}, "$region over the lakes"), ({"day": DAYS}, "CAST($day AS date)")],
)
def test_a_bind_that_cannot_be_one_is_told_how_it_is_done_here(paid, binds, how):
    res = fetch(paid, "SELECT 1", binds=binds)
    e = error(res)
    assert e.code == "INVALID_PARAMS" and how in e.hint
    assert BOUND not in as_json(res)


def test_a_table_has_no_binds(paid):
    e = error(paid.dispatch("dataset.fetch_all", table="sales.paid", binds={"region": BOUND}))
    assert e.code == "INVALID_PARAMS" and "sql" in e.hint
    assert BOUND not in history(paid)


def test_a_date_word_is_its_day_and_the_report_says_which(paid):
    sql = "SELECT id FROM sales.paid WHERE day >= $first AND day < $next ORDER BY id"
    words = {"first": "@last-month", "next": "@month"}
    res = fetch(paid, sql, binds=words, today="2026-12-29")
    assert ids(res) == [2, 3]
    assert res.report["dates"] == [
        {"name": "first", "word": "@last-month", "day": "2026-11-01"},
        {"name": "next", "word": "@month", "day": "2026-12-01"},
    ]
    kept = ok(paid.dispatch("runs.show", run_id=res.run_id)).report
    assert kept["params"]["binds"] == words and kept["params"]["today"] == "2026-12-29"
    assert error(fetch(paid, "SELECT $a", binds={"a": "@tody"})).code == "INVALID_PARAMS"
    assert fetch(paid, "SELECT $a AS a", binds={"a": "@@bob"}).value.to_pylist() == [{"a": "@bob"}]


def test_a_file_of_a_querys_rows_takes_them_too_and_is_named_by_their_day(paid):
    ok(paid.dispatch("storage.create", scope="out"))
    sql = "SELECT id FROM sales.paid WHERE day >= $first ORDER BY id"
    res = paid.dispatch("dataset.download", sql=sql, binds={"first": "@month"}, today="2026-12-29",
                        to_scope="out", to_name="paid_{date}.csv", format="csv")  # fmt: skip
    report = ok(res).report
    assert report["rows"] == 1 and report["files"][0]["to_name"] == "paid_2026-12-29.csv"
    assert report["dates"] == [
        {"name": "first", "word": "@month", "day": "2026-12-01"},
        {"name": "to_name", "word": "{date}", "day": "2026-12-29"},
    ]


# what a value could be read as, were it put into the text or taken for a name of something
REACHES = {
    "a file": ("SELECT * FROM read_text($v)", "{secret}"),
    "a pattern of files": ("SELECT * FROM glob($v)", "{folder}/*"),
    "a file by its name": ("SELECT * FROM query_table($v)", "{secret}"),
    "a query of its own": ("SELECT * FROM query($v)", "SELECT * FROM read_text('{secret}')"),
    "a setting": ("SELECT * FROM query($v)", "SET lock_configuration = false"),
    "a table that is made": ("SELECT * FROM query($v)", "CREATE TABLE t AS SELECT 1"),
    "a lake's folder": ("SELECT * FROM read_parquet($v)", "{lake}/**/*.parquet"),
    "the network": ("SELECT * FROM read_csv($v)", "http://127.0.0.1:9/x.csv"),
}


@pytest.mark.parametrize("what", REACHES)
def test_no_value_reaches_outside_the_lakes(paid, tmp_path, what):
    secret = tmp_path / "secret.txt"
    secret.write_text("what-no-query-may-read", encoding="utf-8")
    sql, value = REACHES[what]
    of = {"secret": secret, "folder": tmp_path, "lake": lake_folder(paid)}
    value = value.format(**{name: path.as_posix() for name, path in of.items()})
    res = fetch(paid, sql, binds={"v": value})
    assert res.status is Status.FAILED, res.value
    assert error(res).code in ("SQL_SANDBOX_REFUSED", "SQL_ERROR", "NO_SUCH_TABLE")
    assert "secret.txt" not in as_json(res) and "no-query" not in as_json(res)
    assert ids(fetch(paid, "SELECT id FROM sales.paid WHERE id = $n", binds={"n": 1})) == [1]


def test_a_value_is_in_no_run_no_log_no_error_and_no_file(paid, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    ok(write(paid, "sales.orders", orders(2)))
    cases = {
        "good": "SELECT id FROM sales.paid WHERE region = $v OR $v IS NOT NULL",
        "no cast": "SELECT CAST($v AS integer) AS n",
        "no day": "SELECT id FROM sales.paid WHERE day = $v",
        "no number": "SELECT id FROM sales.paid WHERE id = $v",
        "as it streams": "SELECT CAST($v || region AS integer) AS n FROM sales.paid",
        "raised": "SELECT error($v)",
        "a table's name": "SELECT * FROM query_table($v)",
        "a wrong query": "SELECT * FROM query($v)",
        "no column": "SELECT regin FROM sales.paid WHERE region = $v",
        "no table": "SELECT id FROM sales.pade WHERE region = $v",
        "no function": "SELECT nofunction($v)",
        "no pattern": "SELECT regexp_matches(region, '(' || $v) FROM sales.paid",
        "no json": "SELECT json_extract('{', $v)",
        "ordered by it": "SELECT id FROM sales.paid ORDER BY $v",
        "a format": "SELECT strptime($v, '%d')",
        "in brackets": "SELECT {'a': 1}[$v]",
    }
    results = {}
    for what, sql in cases.items():
        for verb in ("fetch_one", "fetch_all", "fetch_many"):
            size = {"size": 1} if verb == "fetch_many" else {}
            res = results[f"{what} {verb}"] = fetch(paid, sql, verb, binds={"v": BOUND}, **size)
            if verb == "fetch_many" and res.ok:
                results["next"] = paid.next_batch(res.run_id)
    assert {what for what, res in results.items() if res.ok} >= {"good fetch_all", "next"}
    assert sum(not res.ok for res in results.values()) >= 36
    for what, res in results.items():
        assert BOUND not in as_json(res) + repr(res), what
        assert BOUND not in str(getattr(res.value, "schema", "")), what
    with RunCatalog.for_tenant(paid.context) as cat:
        rows = cat.query("SELECT * FROM runs") + cat.query("SELECT * FROM logs")
    assert BOUND not in json.dumps(rows, default=str) and BOUND not in caplog.text
    out, err = capfd.readouterr()
    assert BOUND not in out + err
    # a lock of the session's, which has no text, can't be read while it is held
    files = (p for p in toft_home().rglob("*") if p.is_file() and p.suffix != ".lock")
    assert [str(p) for p in files if BOUND.encode() in p.read_bytes()] == []


@pytest.mark.parametrize(
    ("sql", "value"),
    [
        ("SELECT * FROM query($it)", "SELECT 1 FRM {} here"),
        ("SELECT * FROM query($it)", "SELECT {}"),
        ("SELECT * FROM query($it)", "SELECT 1::{}"),
        ("SELECT * FROM query_table($it)", "{}"),
        ("SELECT * FROM query_table($it)", '"{}'),
        ("SELECT list_aggregate([1], $it)", "{}"),
        ("SELECT current_setting($it)", "{}"),
        ("SELECT struct_extract({'a': 1}, $it)", "{}"),
    ],
)
def test_duckdb_s_own_words_are_told_without_the_part_of_a_value_they_repeat(paid, sql, value):
    res = fetch(paid, sql, binds={"it": value.format("zxq58213")})
    assert res.status == Status.FAILED
    assert "zxq58213" not in as_json(res) + history(paid)


def test_a_wrong_word_keeps_its_place_in_a_query_with_values(paid):
    e = error(fetch(paid, "SELECT id,\n regin FROM sales.paid WHERE id > $n", binds={"n": 1}))
    assert (e.code, e.message) == ("NO_SUCH_COLUMN", "line 2: regin: there is no such column")
    assert "`region`" in e.hint
    e = error(fetch(paid, "SELECT id\nFROM sales.pade WHERE id > $n", binds={"n": 1}))
    assert e.code == "NO_SUCH_TABLE" and e.message.startswith("line 2: sales.pade: ")
    assert 'Did you mean "sales"."paid"?' in e.hint
