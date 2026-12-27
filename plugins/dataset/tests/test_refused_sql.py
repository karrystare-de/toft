"""What a refused query of the lakes says (ticket 121): the line and the word, from the place that
DuckDB gives as data or the name it does not know, and a sentence in plain words. DuckDB's own
message is kept nowhere."""

from __future__ import annotations

import contextlib
import subprocess
import sys

import duckdb
import pytest

from toft.core import sql_text
from toft.core.errors import ErrorCategory, Place
from toft_dataset.types.duckdb import engine
from toft_dataset.types.duckdb import refused as refused_words

from .conftest import as_json, error, ok, orders, write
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
        ("SELECT id,\n b.nope\nFROM sales.orders b", "NO_SUCH_COLUMN", "2: b.nope: ", (2, 2)),
        ("SELECT id\nFROM sales.orderz", "NO_SUCH_TABLE", "2: sales.orderz: there", (2, 6)),
        ("SELECT id\nFROM sale.orders", "NO_SUCH_TABLE", "2: sale.orders: there", (2, 6)),
        (f"SELECT 1,\n x.id {SALES}", "NO_SUCH_TABLE", "2: x.id: the query reads no", (2, 2)),
        (f"SELECT 1,\n sales.orderz.id {SALES}", "NO_SUCH_TABLE", "2: sales.orderz.id: ", (2, 2)),
        ("SELECT 1,\n lenght('abc')", "NO_SUCH_FUNCTION", "2: lenght: there is no", (2, 2)),
        (f"SELECT\nid {SALES}, crm.customer", "COLUMN_AMBIGUOUS", "2: id: more than", (2, 1)),
        (f"SELECT\nnote, count(*) {SALES}", "NOT_GROUPED", "2: note: it is", (2, 1)),
        (f"SELECT id {SALES}\nWHERE sum(id) > 1", "AGGREGATE_MISPLACED", "2: sum: a sum", (2, 7)),
        (f"SELECT (\nSELECT id, note {SALES})", "COLUMNS_DO_NOT_FIT", "1: `(`: ", (1, 8)),
        (f"SELECT\nsum(note) {SALES}", "TYPES_DO_NOT_FIT", "2: sum: the types", (2, 1)),
        (f"SELECT 1,\nnote - 1 {SALES}", "TYPES_DO_NOT_FIT", "2: `-`: the types", (2, 6)),
        (f"SELECT\nabs() {SALES}", "TYPES_DO_NOT_FIT", "2: abs: ", (2, 1)),
        (f"SELECT id\n% note {SALES}", "TYPES_DO_NOT_FIT", "2: `%`: the types", (2, 1)),
        (f"SELECT id\nLIKE 'a' {SALES}", "TYPES_DO_NOT_FIT", "2: LIKE: the types", (2, 1)),
        ("SELECT\nunnest(1)", "SQL_ERROR", "2: unnest: DuckDB cannot run it", (2, 1)),
        ("SELECT CAST(1 AS\nfoo)", "NO_SUCH_TYPE", "2: foo: there is no such type", (2, 1)),
        ("SELECT id FORM\nsales.orders o", "SQL_NOT_READ", "2: sales.orders: the SQL", (2, 1)),
        (f"SELECT count(id\n{SALES}", "BRACKET_MISSING", "2: FROM: a closing", (2, 1)),
        ("SELECT 1,\n 'abc", "SQL_NOT_READ", "2: a quote never ends", (2, 2)),
        (f"SELECT id\n{SALES} UNION SELECT 1, 2", "COLUMNS_DO_NOT_FIT", None, None),
    ],
)  # fmt: skip
def test_a_query_says_the_line_and_the_word(lakes, query, code, said, place):
    e = refused(lakes, query, code)
    if said is None:  # DuckDB gives no place
        assert e.at is None and e.message.startswith("the SQL was refused: ")
    else:
        assert e.message.startswith(f"line {said}") and (e.at.line, e.at.column) == place, e


def test_the_place_is_right_after_tabs_and_letters_of_more_than_a_byte(lakes):
    before = "SELECT id, 'Hà Nội, tiếng Việt \U0001f600' AS n,\r\n\t'Đà Nẵng' AS đà,\u00a0\r\n\t\t"
    e = refused(lakes, f"{before}regin\r\n{SALES}", "NO_SUCH_COLUMN")
    assert e.message.startswith("line 3: regin: ") and e.at == Place(3, 3, 5)
    e = refused(lakes, f"{before}id x FORM\r\n\t{SALES} o", "SQL_NOT_READ")
    assert e.message.startswith("line 3: FORM: ") and e.at == Place(3, 8, 4)


@pytest.mark.parametrize(
    ("query", "code", "said", "place"),
    [
        (
            "SELECT customer,\n id\nFROM sales.orders\nJOIN customer USING (id)",
            "NO_SUCH_TABLE", "line 4: customer: there", (4, 6),
        ),
        (
            f"SELECT (SELECT max(o.id) {SALES} o),\n o.id\n{SALES}",
            "NO_SUCH_TABLE", "line 2: o.id: the query", (2, 2),
        ),
        (
            f"SELECT x.id {SALES} x\nWHERE EXISTS (SELECT 1 {SALES} y\n"
            " WHERE y.note = x.note\n AND y.id = x.r)",
            "NO_SUCH_COLUMN", "line 4: x.r: there", (4, 13),
        ),
        (
            f"SELECT id,\n summ(id), sum(id) AS summ {SALES}",
            "NO_SUCH_FUNCTION", "line 2: summ: there", (2, 2),
        ),
        (
            f"SELECT sum(id) AS a\n, sum(note) {SALES}",
            "TYPES_DO_NOT_FIT", "line 2: sum: the types", (2, 3),
        ),
        (
            f"SELECT 1 - id\n, 2 - (note\n - 1) {SALES}",
            "TYPES_DO_NOT_FIT", "line 3: `-`: the types", (3, 2),
        ),
    ],
)  # fmt: skip
def test_a_name_that_stands_at_several_places_is_marked_at_the_wrong_one(
    lakes, query, code, said, place
):
    """The first of them would be another one: the place is DuckDB's own."""
    e = refused(lakes, query, code)
    assert e.message.startswith(said) and (e.at.line, e.at.column) == place, e


@pytest.mark.parametrize(
    ("query", "code", "said"),
    [
        # what stands in brackets here has no place in DuckDB's answer
        (f"SELECT *\nEXCLUDE (nope) {SALES}", "NO_SUCH_COLUMN", "nope: there is no such"),
        (f"SELECT id {SALES}\nJOIN crm.customer USING (d)", "NO_SUCH_COLUMN", "d: there is no"),
        (f"SELECT\nx.* {SALES}", "NO_SUCH_TABLE", "x: the query reads no table"),
        ("SELECT *\nFROM delta_scan('x')", "NO_SUCH_FUNCTION", "delta_scan: there is no such"),
        # DuckDB writes these functions with others, and its place is one in its own text
        (f"SELECT id,\n  id,\n list_max(note) {SALES}", "TYPES_DO_NOT_FIT", "the SQL was"),
        (f"SELECT id {SALES}\n\nWHERE weighted_avg(id, id) > 1", "AGGREGATE_MISPLACED", "the S"),
        (f"SELECT id {SALES}\nGROUP BY 7", "SQL_ERROR", "the SQL was refused: DuckDB"),
    ],
)  # fmt: skip
def test_a_place_that_duckdb_does_not_give_is_not_guessed(lakes, query, code, said):
    e = refused(lakes, query, code)
    assert e.at is None and e.message.startswith(said) and "line" not in e.message, e


def test_a_place_in_what_duckdb_writes_itself_is_never_said(lakes):
    """`weighted_avg` is one of DuckDB's own macros: the place it gives is one in the macro's
    text, and here a whole call stands at that place of the query too."""
    query = f"SELECT id, id, id, id,           sum(id) {SALES} WHERE weighted_avg(id, id) > 1"
    e = refused(lakes, query, "AGGREGATE_MISPLACED")
    assert e.at is None, e


@pytest.mark.parametrize(
    "query",
    [
        "SELECT\n" + " + ".join(["1"] * 3000),
        "SELECT\n" + "(" * 1200 + "1" + ")" * 1200,
        "WITH c0 AS (SELECT 1 AS a), "
        + ", ".join(f"c{i} AS (SELECT * FROM c{i - 1})" for i in range(1, 1200))
        + " SELECT * FROM c1199",
    ],
    ids=["terms", "brackets", "names"],
)
def test_a_query_that_is_too_deep_for_duckdb_is_not_called_misspelled(lakes, query):
    e = refused(lakes, query, "SQL_ERROR")
    assert e.at is None and "spelled" not in e.hint
    assert e.message.startswith("the SQL was refused: it is nested deeper than the 1,000 levels")
    assert "fewer" in e.hint


AS_DEEP_AS_IT_GOES = """if True:
    import duckdb
    from toft.core.sql import sandboxed

    con = sandboxed(duckdb.connect, None)
    nots = "not " * 990 + "true"
    ctes = ", ".join(f"c{i} AS (SELECT * FROM c{i - 1})" for i in range(1, 990))
    for sql in (f"SELECT {nots}", f"WITH c0 AS (SELECT 1 AS a), {ctes} SELECT * FROM c989"):
        print(con.execute(sql).fetchall())
    con.close()
"""


def test_a_query_that_is_nearly_too_deep_runs_and_does_not_end_the_process():
    """In a process of its own: where a thread has the 2 MB that Windows gives one, DuckDB ran out
    of it some 840 levels down, before the 1,000 at which it refuses a query."""
    python = [sys.executable, "-I", "-c", AS_DEEP_AS_IT_GOES]
    ended = subprocess.run(python, capture_output=True, text=True, timeout=120)
    assert (ended.returncode, ended.stdout.split()) == (0, ["[(True,)]", "[(1,)]"]), ended.stderr


def test_what_duckdb_cannot_read_and_gives_no_place_of_is_not_called_misspelled(lakes):
    e = refused(lakes, f"SELECT sum(id) OVER\nw {SALES}", "SQL_ERROR")
    assert e.at is None and "DuckDB cannot run it" in e.message and "spelled" not in e.hint


def test_the_other_readers_of_duckdbs_words_read_what_they_read_before(lakes):
    """An error of this connection comes as data; what is kept of it is the same."""
    e = refused(lakes, f"SELECT CAST(note AS INT) {SALES}", "SQL_ERROR")
    assert "(ConversionException)" in e.message and e.at is None
    e = refused(lakes, f"SELECT 9000000000000000000 * (id + 5) {SALES}", "NUMBER_OVERFLOW")
    assert "too large" in e.message
    third = "1.1234567890123456789012345::DECIMAL(38, 25)"
    e = refused(lakes, f"SELECT {third} * {third}", "NUMBER_OVERFLOW")
    assert "two decimals" in e.message
    e = error(lakes.dispatch("dataset.fetch_all", sql="SELECT * FROM read_csv('C:/x.csv')"))
    assert e.code == "SQL_SANDBOX_REFUSED"


def test_only_the_connection_that_runs_a_persons_query_gives_errors_as_data(tmp_path):
    from toft.core import sql as core_sql

    def setting(**asked):
        with contextlib.closing(core_sql.sandboxed(duckdb.connect, tmp_path, **asked)) as con:
            return con.execute("SELECT current_setting('errors_as_json')").fetchone()[0]

    assert setting() is False and setting(errors_as_data=True) is True


def test_a_column_that_is_right_elsewhere_is_marked_where_it_is_wrong(lakes):
    query = (
        "SELECT x.n, (SELECT max(note) FROM sales.orders)\n"
        "FROM (SELECT count(note) AS n FROM sales.orders) x\nWHERE note = '1'"
    )
    e = refused(lakes, query, "NO_SUCH_COLUMN")
    assert e.message.startswith("line 3: note: ") and e.at == Place(3, 7, 4)


def test_a_close_column_is_offered(lakes):
    e = refused(lakes, f"SELECT nte {SALES}", "NO_SUCH_COLUMN")
    assert "Did you mean `note`?" in e.hint and "toft dataset show" in e.hint
    e = refused(lakes, "SELECT c.nme FROM crm.customer c", "NO_SUCH_COLUMN")
    assert "Did you mean `name`?" in e.hint
    e = refused(lakes, f"SELECT zzz {SALES}", "NO_SUCH_COLUMN")
    assert "Did you mean" not in e.hint


def test_the_columns_offered_are_those_of_the_tables_the_query_names(lakes):
    e = refused(lakes, f"SELECT nme {SALES}", "NO_SUCH_COLUMN")
    assert "Did you mean" not in e.hint  # `name` is crm.customer's, and the query reads none of it
    e = refused(lakes, 'SELECT nme FROM crm."Customer"', "NO_SUCH_COLUMN")
    assert "Did you mean `name`?" in e.hint


def test_a_refused_query_is_split_as_often_however_many_tables_the_lakes_have(lakes, monkeypatch):
    split, tokens = [], sql_text._tokens

    def counted(sql, platform):
        split.append(platform)
        return tokens(sql, platform)

    monkeypatch.setattr(sql_text, "_tokens", counted)
    refused(lakes, f"SELECT regin {SALES}", "NO_SUCH_COLUMN")
    few = len(split)
    for n in range(4):
        ok(write(lakes, f"sales.t{n}", orders(1)))
    split.clear()
    refused(lakes, f"SELECT regin {SALES}", "NO_SUCH_COLUMN")
    assert len(split) == few


@pytest.mark.parametrize("looks", ["_asked", "_place"])
def test_ctrl_c_while_the_wrong_word_is_looked_for_leaves_nothing_open(lakes, monkeypatch, looks):
    made, sandboxed = [], engine.sandboxed

    def kept(*args, **kwargs):
        made.append(sandboxed(*args, **kwargs))
        return made[-1]

    def pressed(*args):
        raise KeyboardInterrupt

    with monkeypatch.context() as during:
        during.setattr(engine, "sandboxed", kept)
        refused(lakes, f"SELECT regin {SALES}", "NO_SUCH_COLUMN")
        during.setattr(engine.refused, looks, pressed)
        with pytest.raises(KeyboardInterrupt):
            lakes.dispatch("dataset.fetch_all", sql=f"SELECT regin {SALES}")
    assert len(made) == 2
    for con in made:
        with pytest.raises(duckdb.ConnectionException):
            con.execute("SELECT 1")


@pytest.mark.parametrize("end", [";", ";\n-- select 2;", ";;\n/* c */;\n"])
def test_what_follows_the_last_semicolon_is_no_statement(lakes, end):
    assert ok(lakes.dispatch("dataset.fetch_all", sql=f"SELECT id {SALES}{end}")).value.num_rows
    e = refused(lakes, f"SELECT id,\n regin {SALES}{end}", "NO_SUCH_COLUMN")
    assert e.at == Place(2, 2, 5)


def test_a_calculation_with_a_text_says_what_one_takes(lakes):
    e = refused(lakes, f"SELECT id,\n note + note {SALES}", "TYPES_DO_NOT_FIT")
    assert e.message.startswith("line 2: `+`: ") and "Cast text to a number first" in e.hint
    e = refused(lakes, f"SELECT sum(note) {SALES}", "TYPES_DO_NOT_FIT")
    assert e.hint == sql_text.OTHER_TYPES.hint


def test_the_place_is_kept_with_the_run(lakes):
    res = lakes.dispatch("dataset.fetch_all", sql=f"SELECT id,\n regin {SALES}")
    kept = ok(lakes.dispatch("runs.show", run_id=res.run_id)).report["result"]["errors"][0]
    assert kept["at"] == {"line": 2, "column": 2, "length": 5}
    assert kept["message"] == error(res).message


def test_what_a_query_quotes_is_marked_and_never_said(lakes):
    res = lakes.dispatch("dataset.fetch_all", sql=f'SELECT id {SALES} WHERE note = "Marker7"')
    e = error(res)
    assert e.message == "line 1: there is no such column" and e.at == Place(1, 42, 9)
    assert "Marker7" not in as_json(res)


def test_what_toft_has_no_sentence_for_names_its_kind_alone(lakes):
    e = refused(lakes, f"SELECT id {SALES} QUALIFY 'Marker7' = 'x'", "SQL_ERROR")
    assert e.message == "the SQL was refused: DuckDB cannot run it as it is written (Binder Error)"
    assert e.at is None


def test_a_name_that_is_wrong_at_several_places_is_marked_at_the_first(lakes):
    e = refused(lakes, f"SELECT id, id AS x {SALES} WHERE nope = 1 AND nope = 2", "NO_SUCH_COLUMN")
    assert e.at == Place(1, 44, 4)


def test_a_sign_is_found_in_what_it_joins_when_there_is_one_of_it():
    sql = "SELECT O.\"Regin\", 'x' - 1 - (a // b) FROM t -- a - b"
    first, second = sql.index("- 1"), sql.index("- (")
    assert refused_words._sign(sql, "-", first, first) == first
    assert refused_words._sign(sql, "-", second, len(sql)) == second
    assert refused_words._sign(sql, "//", second, len(sql)) == sql.index("//")
    assert refused_words._sign(sql, "-", 7, len(sql)) is None  # two of them: which one is not known
    assert refused_words._sign(sql, "-", sql.index("//"), len(sql)) is None  # in a comment
