"""What a refused query of the lakes says (ticket 121): the line and the word, from the place that
DuckDB gives as data or the name it does not know, and a sentence in plain words. DuckDB's own
message is kept nowhere."""

from __future__ import annotations

import pytest

from toft.core.errors import ErrorCategory, Place

from .conftest import as_json, error, ok
from .test_sql import with_lakes

SALES = "FROM sales.orders"


@pytest.fixture
def lakes(s):
    return with_lakes(s)


def refused(s, query: str, code: str):
    e = error(s.dispatch("dataset.fetch_all", sql=query))
    assert (e.code, e.category) == (code, ErrorCategory.INVALID_INPUT), e
    assert e.hint and "Error:" not in e.message and "LINE" not in e.message
    return e


@pytest.mark.parametrize(
    ("query", "code", "said", "place"),
    [
        (f"SELECT id,\n regin {SALES}", "NO_SUCH_COLUMN", "2: regin: there is no", (2, 2)),
        (f"SELECT id,\n o.regin {SALES} o", "NO_SUCH_COLUMN", "2: o.regin: there", (2, 2)),
        (f"SELECT id,\n COALESCE(nope, 1) {SALES}", "NO_SUCH_COLUMN", "2: nope: ", (2, 11)),
        (f"SELECT *\nEXCLUDE (nope) {SALES}", "NO_SUCH_COLUMN", "2: nope: ", (2, 10)),
        (f"SELECT 1 {SALES}\nJOIN crm.customer USING (d)", "NO_SUCH_COLUMN", "2: d: ", (2, 26)),
        ("SELECT id\nFROM sales.orderz", "NO_SUCH_TABLE", "2: sales.orderz: there", (2, 6)),
        ("SELECT id\nFROM sale.orders", "NO_SUCH_TABLE", "2: sale.orders: there", (2, 6)),
        (f"SELECT 1,\n x.id {SALES}", "NO_SUCH_TABLE", "2: x.id: the query reads no", (2, 2)),
        (f"SELECT 1,\n sales.orderz.id {SALES}", "NO_SUCH_TABLE", "2: sales.orderz.id: ", (2, 2)),
        ("SELECT 1,\n lenght('abc')", "NO_SUCH_FUNCTION", "2: lenght: there is no", (2, 2)),
        ("SELECT *\nFROM delta_scan('x')", "NO_SUCH_FUNCTION", "2: delta_scan: ", (2, 6)),
        (f"SELECT\nid {SALES}, crm.customer", "COLUMN_AMBIGUOUS", "2: id: more than", (2, 1)),
        (f"SELECT\nnote, count(*) {SALES}", "NOT_GROUPED", "2: note: it is", (2, 1)),
        (f"SELECT id {SALES}\nWHERE sum(id) > 1", "AGGREGATE_MISPLACED", None, None),
        (f"SELECT\nsum(note) {SALES}", "TYPES_DO_NOT_FIT", "2: sum: the types", (2, 1)),
        (f"SELECT 1,\nnote - 1 {SALES}", "TYPES_DO_NOT_FIT", "2: `-`: the types", (2, 6)),
        (f"SELECT\nabs() {SALES}", "TYPES_DO_NOT_FIT", "2: abs: ", (2, 1)),
        ("SELECT CAST(1 AS\nfoo)", "NO_SUCH_TYPE", "2: foo: there is no such type", (2, 1)),
        ("SELECT id FORM\nsales.orders o", "SQL_NOT_READ", "2: sales.orders: the SQL", (2, 1)),
        (f"SELECT count(id\n{SALES}", "BRACKET_MISSING", "2: FROM: a closing", (2, 1)),
        ("SELECT 1,\n 'abc", "SQL_NOT_READ", "2: a quote never ends", (2, 2)),
        (f"SELECT id\n{SALES} UNION SELECT 1, 2", "COLUMNS_DO_NOT_FIT", None, None),
    ],
)  # fmt: skip
def test_a_query_says_the_line_and_the_word(lakes, query, code, said, place):
    e = refused(lakes, query, code)
    if said is None:  # DuckDB names nothing to look for
        assert e.at is None and e.message.startswith("the SQL was refused: ")
    else:
        assert e.message.startswith(f"line {said}") and e.at == Place(*place), e


def test_the_place_is_right_after_tabs_and_letters_of_more_than_a_byte(lakes):
    before = "SELECT id, 'Hà Nội, tiếng Việt \U0001f600' AS n,\r\n\t'Đà Nẵng' AS đà,\u00a0\r\n\t\t"
    e = refused(lakes, f"{before}regin\r\n{SALES}", "NO_SUCH_COLUMN")
    assert e.message.startswith("line 3: regin: ") and e.at == Place(3, 3)
    e = refused(lakes, f"{before}id x FORM\r\n\t{SALES} o", "SQL_NOT_READ")
    assert e.message.startswith("line 3: FORM: ") and e.at == Place(3, 8)


def test_a_column_that_is_right_elsewhere_is_marked_where_it_is_wrong(lakes):
    query = (
        "SELECT x.n, (SELECT max(note) FROM sales.orders)\n"
        "FROM (SELECT count(note) AS n FROM sales.orders) x\nWHERE note = '1'"
    )
    e = refused(lakes, query, "NO_SUCH_COLUMN")
    assert e.message.startswith("line 3: note: ") and e.at == Place(3, 7)


def test_a_close_column_is_offered(lakes):
    e = refused(lakes, f"SELECT nte {SALES}", "NO_SUCH_COLUMN")
    assert "Did you mean `note`?" in e.hint and "toft dataset show" in e.hint
    e = refused(lakes, "SELECT c.nme FROM crm.customer c", "NO_SUCH_COLUMN")
    assert "Did you mean `name`?" in e.hint
    e = refused(lakes, f"SELECT zzz {SALES}", "NO_SUCH_COLUMN")
    assert "Did you mean" not in e.hint


def test_the_place_is_kept_with_the_run(lakes):
    res = lakes.dispatch("dataset.fetch_all", sql=f"SELECT id,\n regin {SALES}")
    kept = ok(lakes.dispatch("runs.show", run_id=res.run_id)).report["result"]["errors"][0]
    assert kept["at"] == {"line": 2, "column": 2} and kept["message"] == error(res).message


def test_what_a_query_quotes_is_marked_and_never_said(lakes):
    res = lakes.dispatch("dataset.fetch_all", sql=f'SELECT id {SALES} WHERE note = "Marker7"')
    e = error(res)
    assert e.message == "line 1: there is no such column" and e.at == Place(1, 42)
    assert "Marker7" not in as_json(res)


def test_what_toft_has_no_sentence_for_names_its_kind_alone(lakes):
    e = refused(lakes, f"SELECT id {SALES} QUALIFY 'Marker7' = 'x'", "SQL_ERROR")
    assert e.message == "the SQL was refused: DuckDB cannot run it as it is written (Binder Error)"
    assert e.at is None


def test_a_name_that_is_wrong_at_several_places_is_marked_at_the_first(lakes):
    e = refused(lakes, f"SELECT id, id AS x {SALES} WHERE nope = 1 AND nope = 2", "NO_SUCH_COLUMN")
    assert e.at == Place(1, 44)
