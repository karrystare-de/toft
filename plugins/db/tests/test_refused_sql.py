"""What a refused SQL text says (ticket 121): the line and the word, from the place that the driver
gives, and a sentence in plain words. No driver's message is kept: each error here holds a marker
as a real one may hold a value, and `clean` looks for it everywhere."""

from __future__ import annotations

import logging
import sqlite3
from types import SimpleNamespace

import pytest

from toft.core.errors import Place
from toft.core.sql_text import psycopg_at
from toft.testing import failed, ok
from toft_db.types import oracle as oracle_engine
from toft_db.types import postgres as postgres_engine
from toft_db.types import sqlite as sqlite_engine
from toft_db.types.postgres import cursor_text
from toft_db.types.sqlite import faults

from .fakes import OracleDatabaseError, OracleFault, PgError, refused_at, sent
from .test_no_leak import every_byte

SAID = "said-by-the-driver-MARKER"
VIETNAMESE = (
    "SELECT id, 'Hà Nội, tiếng Việt \U0001f600' AS nơi,\r\n\t'Đà Nẵng',\r\n\t\tregin\r\nFROM orders"
)


@pytest.fixture(autouse=True)
def clean(caplog, capfd):
    """No word of the driver's is in a log, an output or a file, whatever a test does."""
    caplog.set_level(logging.DEBUG)
    yield
    out, err = capfd.readouterr()
    assert SAID not in out + err + caplog.text
    assert SAID.encode() not in every_byte()


def test_oracle_says_the_line_and_the_word(s, erp, oracle):
    sql = "SELECT id\nFROM orders\nWHERE region = :region\n\tAND REGIN = 1"
    oracle.fail[sql] = refused_at(f'ORA-00904: "{SAID}": invalid identifier', sql, "REGIN")
    e = failed(
        s.dispatch("db.fetch_all", profile=erp, sql=sql, binds={"region": "EU"}), "NO_SUCH_COLUMN"
    )
    assert e.message == "line 4: REGIN: there is no such column (ORA-00904)"
    assert e.at == Place(4, 6, 5) and "toft db show" in e.hint
    (run,) = ok(s.dispatch("runs.list", operation="db.fetch_all")).report["runs"]
    (kept,) = ok(s.dispatch("runs.show", run_id=run["run_id"])).report["result"]["errors"]
    assert kept["message"] == e.message and kept["at"] == {"line": 4, "column": 6, "length": 5}


def test_a_table_that_is_not_there_says_how_to_find_one(s, erp, oracle):
    sql = "SELECT id FROM ordrs"
    oracle.fail[sql] = refused_at(f"ORA-00942: {SAID}", sql, "ordrs")
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "NO_SUCH_TABLE")
    assert "toft db list --profile erp --pattern" in e.hint


def test_postgres_says_the_line_and_the_word_as_they_were_typed(s, shop, postgres):
    """psycopg sends another text: DECLARE before it, `$1` for each bind and `%` for `%%`."""
    sql = (
        "SELECT id\nFROM orders\nWHERE region = %(region)s OR land = %(region)s "
        "OR name LIKE 'A%%' AND day > %(since)s AND regin = 1"
    )
    postgres.fail[sql] = PgError(SAID, "42703", word="regin")
    binds = {"region": "EU", "since": "2026-01-01"}
    e = failed(s.dispatch("db.fetch_all", profile=shop, sql=sql, binds=binds), "NO_SUCH_COLUMN")
    assert e.message == "line 3: regin: there is no such column (SQLSTATE 42703)"
    assert e.at == Place(3, sql.splitlines()[2].index("regin") + 1, 5)


@pytest.mark.parametrize("platform", ["oracle", "postgres", "sqlite"])
def test_the_place_is_right_after_tabs_and_letters_of_more_than_a_byte(
    s, erp, shop, local, oracle, postgres, platform
):
    oracle.fail[VIETNAMESE] = refused_at(f"ORA-00904: {SAID}", VIETNAMESE, "regin")
    postgres.fail[VIETNAMESE] = PgError(SAID, "42703", word="regin")
    profile = {"oracle": erp, "postgres": shop, "sqlite": local}[platform]
    e = failed(s.dispatch("db.fetch_all", profile=profile, sql=VIETNAMESE), "NO_SUCH_COLUMN")
    assert e.message.startswith("line 3: regin: ") and e.at == Place(3, 3, 5)


@pytest.mark.parametrize(
    ("ora", "word", "code", "why"),
    [
        ("00904", "regin", "NO_SUCH_COLUMN", "regin: there is no such column"),
        ("00904", "foo", "NO_SUCH_FUNCTION", "foo: there is no such function"),
        ("00942", "orders", "NO_SUCH_TABLE", "orders: there is no such table or view, or this"),
        ("00918", "regin", "COLUMN_AMBIGUOUS", "regin: more than one table has such a column"),
        ("00979", "regin", "NOT_GROUPED", "regin: it is neither in GROUP BY nor inside"),
        ("00937", "regin", "NOT_GROUPED", "regin: it is neither in GROUP BY nor inside"),
        ("00934", "foo", "AGGREGATE_MISPLACED", "foo: a sum, a count or the like cannot stand"),
        ("00932", "regin", "TYPES_DO_NOT_FIT", "regin: the types of these values do not fit"),
        ("00909", "foo", "ARGUMENTS_DO_NOT_FIT", "foo: the function takes another number of"),
        ("00933", "orders", "SQL_NOT_READ", "orders: the SQL cannot be read on from here"),
        ("00936", "FROM", "SQL_NOT_READ", "FROM: a value or a column is missing before this"),
        ("00923", "orders", "SQL_NOT_READ", "orders: FROM is missing, or stands in the wrong"),
        ("00911", ",", "SQL_NOT_READ", "`,`: the SQL cannot be read on from here"),
        ("00907", "orders", "BRACKET_MISSING", "orders: a closing bracket is missing"),
        ("00906", "regin", "BRACKET_MISSING", "regin: an opening bracket is missing"),
        ("00900", "SELECT", "SQL_NOT_READ", "SELECT: the SQL cannot be read on from here"),
        ("00905", "regin", "SQL_NOT_READ", "regin: a keyword is missing before this"),
        ("00920", "FROM", "SQL_NOT_READ", "FROM: a comparison is missing before this"),
        ("00921", "orders", "SQL_NOT_READ", "orders: the SQL ends too early"),
        ("03048", "regin", "SQL_NOT_READ", "regin: the SQL cannot be read on from here"),
        ("03049", "FROM", "SQL_NOT_READ", "FROM: the SQL cannot be read on from here"),
        ("03405", "orders", "SQL_NOT_READ", "orders: the SQL cannot be read on from here"),
        ("01756", "regin", "SQL_NOT_READ", "regin: a text in single quotes never ends"),
        # a code toft has no sentence for says what it always said, and where
        ("00998", "regin", "DB_FAILED", "regin: the database of profile 'erp' failed the call"),
    ],
)
def test_oracle_s_commonest_codes_in_plain_words(s, erp, oracle, ora, word, code, why):
    sql = "-- why\nSELECT foo(id),\n regin\nFROM orders"
    oracle.fail[sql] = refused_at(f"ORA-{ora}: {SAID}", sql, word)
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), code)
    line = sql[: sql.rindex(word)].count("\n") + 1
    assert e.message.startswith(f"line {line}: {why}") and e.message.endswith(f"(ORA-{ora})")
    assert e.at.line == line and e.hint


@pytest.mark.parametrize(
    ("state", "word", "code", "why"),
    [
        ("42703", "regin", "NO_SUCH_COLUMN", "regin: there is no such column"),
        ("42P01", "orders", "NO_SUCH_TABLE", "orders: there is no such table or view"),
        ("3F000", "orders", "NO_SUCH_TABLE", "orders: there is no such schema"),
        ("42883", "foo", "NO_SUCH_FUNCTION", "foo: there is no such function"),
        ("42883", "=", "TYPES_DO_NOT_FIT", "`=`: the types of these values do not fit"),
        ("42702", "regin", "COLUMN_AMBIGUOUS", "regin: more than one table has such a column"),
        ("42803", "regin", "NOT_GROUPED", "regin: it is neither in GROUP BY nor inside"),
        ("42803", "foo", "AGGREGATE_MISPLACED", "foo: a sum, a count or the like cannot stand"),
        ("42804", "regin", "TYPES_DO_NOT_FIT", "regin: the types of these values do not fit"),
        ("42601", "orders", "SQL_NOT_READ", "orders: the SQL cannot be read on from here"),
        ("42P18", "orders", "DB_FAILED", "orders: the database of profile 'shop' failed the call"),
    ],
)
def test_postgres_s_commonest_codes_in_plain_words(s, shop, postgres, state, word, code, why):
    sql = "SELECT foo(id)\nFROM orders\nWHERE = regin"
    postgres.fail[sql] = PgError(SAID, state, word=word)
    e = failed(s.dispatch("db.fetch_all", profile=shop, sql=sql), code)
    line = sql[: sql.rindex(word)].count("\n") + 1
    assert e.message.startswith(f"line {line}: {why}")
    assert e.message.endswith(f"(SQLSTATE {state})") and e.at.line == line and e.hint


@pytest.mark.parametrize(
    ("sql", "code", "said", "place"),
    [
        ("SELECT id,\n regin FROM orders", "NO_SUCH_COLUMN", "line 2: regin: there", (2, 2)),
        ("SELECT id,\n o.regin FROM orders o", "NO_SUCH_COLUMN", "line 2: o.regin: ", (2, 2)),
        ("SELECT id\nFROM ordrs", "NO_SUCH_TABLE", "line 2: ordrs: there", (2, 6)),
        ("SELECT id\nFROM main.ordrs", "NO_SUCH_TABLE", "line 2: main.ordrs: ", (2, 6)),
        ("SELECT id,\n foo(id) FROM orders", "NO_SUCH_FUNCTION", "line 2: foo: ", (2, 2)),
        ("SELECT id\nFROM orders, big", "COLUMN_AMBIGUOUS", "line 1: id: more", (1, 8)),
        ("SELECT id FROM orders\nWHERE sum(id) > 1", "AGGREGATE_MISPLACED", "line 2: sum:", (2, 7)),
        ("SELECT id,\n abs() FROM orders", "ARGUMENTS_DO_NOT_FIT", "line 2: abs: ", (2, 2)),
        ("SELECT id FORM\norders", "SQL_NOT_READ", "line 2: orders: the SQL", (2, 1)),
        ("SELECT id, id id id\nFROM orders", "SQL_NOT_READ", "line 1: id: the SQL", (1, 18)),
        ("SELECT id FROM orders\nWHERE", "SQL_NOT_READ", "line 2, at the end: the SQL", (2, 1)),
        ("SELECT count(id\nFROM orders", "BRACKET_MISSING", "line 2: FROM: a closing", (2, 1)),
        ("SELECT id\nFROM orders)", "BRACKET_MISSING", "line 2: `)`: an opening", (2, 12)),
        ("SELECT id\nFROM orders WHERE note = :a #", "SQL_NOT_READ", "line 2: `#`: ", (2, 29)),
        ("SELECT id\nFROM orders WHERE note ! 1", "SQL_NOT_READ", "line 2: `!`: ", (2, 24)),
    ],
)  # fmt: skip
def test_sqlite_says_the_line_and_the_word_though_python_gives_no_place(
    s, local, sql, code, said, place
):
    binds = {"a": "x"} if ":a" in sql else {}
    e = failed(s.dispatch("db.fetch_all", profile=local, sql=sql, binds=binds), code)
    assert e.message.startswith(said) and (e.at.line, e.at.column) == place and e.hint


@pytest.mark.parametrize(
    ("sql", "code", "said", "place"),
    [
        (
            "SELECT note,\n id\nFROM orders\nJOIN note USING (id)",
            "NO_SUCH_TABLE", "line 4: note: there", (4, 6),
        ),
        (
            "SELECT o.note,\n id\nFROM orders o\nJOIN note USING (id)",
            "NO_SUCH_TABLE", "line 4: note: there", (4, 6),
        ),
        (
            "SELECT sum(id) FROM orders\nWHERE sum(id) > 1",
            "AGGREGATE_MISPLACED", "line 2: sum: a sum", (2, 7),
        ),
        (
            "SELECT abs(id), 1 AS abs,\n Abs() FROM orders",
            "ARGUMENTS_DO_NOT_FIT", "line 2: Abs: ", (2, 2),
        ),
        (
            "SELECT id, note AS regin FROM orders\nWHERE id = 1\n AND orders.regin = 1",
            "NO_SUCH_COLUMN", "line 3: orders.regin: ", (3, 6),
        ),
        (
            "SELECT regin, count(*)\nFROM orders\nGROUP BY regin",
            "NO_SUCH_COLUMN", "line 1: regin: ", (1, 8),
        ),
    ],
)  # fmt: skip
def test_of_several_places_sqlite_s_own_is_marked(s, local, sql, code, said, place):
    e = failed(s.dispatch("db.fetch_all", profile=local, sql=sql), code)
    assert e.message.startswith(said) and (e.at.line, e.at.column) == place


def test_a_name_without_letters_to_tell_its_places_by_is_said_without_a_line(s, local):
    """SQLite reads only the letters a to z in any case."""
    sql = "SELECT id,\n ơđ FROM orders"
    e = failed(s.dispatch("db.fetch_all", profile=local, sql=sql), "NO_SUCH_COLUMN")
    assert e.at is None and e.message == "ơđ: there is no such column"


def test_a_name_that_is_right_in_a_subquery_is_marked_where_it_is_wrong(s, local):
    sql = (
        "SELECT x.n, (SELECT max(note) FROM orders)\n"
        "FROM (SELECT count(note) AS n FROM orders) x\n"
        "WHERE note = 1"
    )
    e = failed(s.dispatch("db.fetch_all", profile=local, sql=sql), "NO_SUCH_COLUMN")
    assert e.message.startswith("line 3: note: ") and e.at == Place(3, 7, 4)


def test_an_error_inside_a_view_is_none_of_this_text(s, local, app_db):
    with sqlite3.connect(app_db) as conn:
        conn.execute("CREATE TABLE gone (id)")
        conn.execute("CREATE VIEW broken AS SELECT id FROM gone")
        conn.execute("PRAGMA legacy_alter_table = ON")
        conn.execute("DROP TABLE gone")
    conn.close()
    e = failed(
        s.dispatch("db.fetch_all", profile=local, sql="SELECT id FROM broken"), "NO_SUCH_TABLE"
    )
    assert e.at is None and e.message == "the SQL was refused: there is no such table or view"
    sql = "SELECT id AS gone\nFROM broken"  # and none of a word that is as the view's
    e = failed(s.dispatch("db.fetch_all", profile=local, sql=sql), "NO_SUCH_TABLE")
    assert e.at is None and "line" not in e.message


def test_what_a_text_quotes_is_marked_and_never_said(s, erp, shop, oracle, postgres):
    """A value typed in double quotes is a name to the database, and a number is a number."""
    sql = 'SELECT id FROM orders WHERE region = "Marker7"'
    oracle.fail[sql] = refused_at(f"ORA-00904: {SAID}", sql, '"Marker7"')
    postgres.fail[sql] = PgError(SAID, "42703", word='"Marker7"')
    for profile, code in ((erp, "ORA-00904"), (shop, "SQLSTATE 42703")):
        e = failed(s.dispatch("db.fetch_all", profile=profile, sql=sql), "NO_SUCH_COLUMN")
        assert e.message == f"line 1: there is no such column ({code})"
        assert e.at == Place(1, 38, 9) and "Marker7" not in e.hint and "single quotes" in e.hint


@pytest.mark.parametrize(
    "error",
    [
        OracleDatabaseError(f"ORA-00904: {SAID}"),  # a driver that gives no place
        OracleDatabaseError(OracleFault(f"ORA-00904: {SAID}", 0)),
        OracleDatabaseError(OracleFault(f"ORA-00904: {SAID}", -30000)),  # past two bytes
        OracleDatabaseError(OracleFault(f"ORA-00904: {SAID}", 4000)),  # past its end
    ],
)
def test_oracle_without_a_place_says_none(s, erp, oracle, error):
    sql = "SELECT regin FROM orders"
    oracle.fail[sql] = error
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "NO_SUCH_COLUMN")
    assert e.at is None and e.message == "the SQL was refused: there is no such column (ORA-00904)"


def test_an_oracle_error_of_the_rows_has_no_place(s, erp, oracle):
    """The driver gives the rows it read where it has no place: 8 of them are no letter."""
    sql = "SELECT regin FROM orders"
    oracle.fail[sql] = OracleDatabaseError(OracleFault(f"ORA-01722: {SAID}", 8))
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "SQL_ERROR")
    assert e.at is None and e.message.startswith("the database of profile 'erp'")


def test_a_place_that_oracle_can_not_say_in_two_bytes_is_none(s, erp, oracle):
    """Its offset is the rest of a division then: another place."""
    sql = f"SELECT '{'x' * 65_600}',\n regin FROM orders"
    oracle.fail[sql] = OracleDatabaseError(OracleFault(f"ORA-00904: {SAID}", 12))
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "NO_SUCH_COLUMN")
    assert e.at is None and "line" not in e.message


@pytest.mark.parametrize("position", ["3", "0", "", "x", None])
def test_a_place_before_the_query_that_postgres_was_sent_is_none(s, shop, postgres, position):
    """In the DECLARE ... CURSOR FOR that psycopg puts there."""
    sql = "SELECT regin\nFROM orders"
    postgres.fail[sql] = PgError(SAID, "42703")
    postgres.fail[sql].diag.statement_position = position
    e = failed(s.dispatch("db.fetch_all", profile=shop, sql=sql), "NO_SUCH_COLUMN")
    assert e.at is None and "line" not in e.message


def test_a_place_past_the_end_is_the_end(s, shop, postgres):
    sql = "SELECT regin\nFROM"
    postgres.fail[sql] = PgError(SAID, "42601")
    postgres.fail[sql].diag.statement_position = "999"
    e = failed(s.dispatch("db.fetch_all", profile=shop, sql=sql), "SQL_NOT_READ")
    assert e.at == Place(2, 1, 4) and e.message.startswith("line 2, at the end: ")


def test_an_oracle_offset_in_letters_is_read_too(s, erp, oracle):
    """A database that does not keep UTF-8 may count other bytes: what stands at no word's
    start in one count, and at one in the other, is that."""
    sql = "SELECT 'Hà Nội', regin FROM orders"
    offset = sql.index("regin")
    oracle.fail[sql] = OracleDatabaseError(OracleFault(f"ORA-00904: {SAID}", offset))
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "NO_SUCH_COLUMN")
    assert e.at == Place(1, offset + 1, 5) and e.message.startswith("line 1: regin: ")


@pytest.mark.parametrize(
    ("sql", "message", "place"),
    [
        ("SELECT id\nFROM orders WHERE x = 'Marker7", "line 2: the SQL holds a quote", (2, 23)),
        ("SELECT id\nFROM orders /* Marker7", "line 2: the SQL holds a comment", (2, 13)),
        ('SELECT id\n, "Marker7 FROM orders', "line 2: the SQL holds a quoted name", (2, 3)),
        ("-- why\nMarker7 id FROM orders", "line 2: the SQL is not a query", (2, 1)),
        ("\n(UPDATE orders SET id = 1)", "line 2: the SQL starts with UPDATE", (2, 2)),
        ("SELECT\n s.nextval FROM orders", "line 2: the SQL reads a sequence", (2, 4)),
    ],
)
def test_what_main_refuses_says_the_line_too(s, erp, oracle, sql, message, place):
    """And never the word: what stands where a query should start may be a value."""
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "READ_ONLY_SQL")
    assert (e.at.line, e.at.column) == place
    assert e.message.startswith(message) and "Marker7" not in e.message
    assert not oracle.connections


@pytest.mark.parametrize("ora", ["00933", "03405"])  # Oracle 19's code, and Oracle 23's
@pytest.mark.parametrize("word", [";", "DELETE"])
def test_two_statements_in_one_text_say_so_on_oracle(s, erp, oracle, ora, word):
    sql = "SELECT id FROM orders;\nDELETE FROM orders"
    oracle.fail[sql] = refused_at(f"ORA-{ora}: {SAID}", sql, word)
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "SQL_NOT_READ")
    said = {";": "line 1: `;`: ", "DELETE": "line 2: DELETE: "}[word]
    assert e.message == f"{said}only one statement runs at a time (ORA-{ora})"
    assert "Take out the `;`" in e.hint


def test_two_statements_in_one_text_say_so_on_postgres(s, shop, postgres):
    sql = "SELECT id FROM orders;\nSELECT 1"
    postgres.fail[sql] = PgError(SAID, "42601")  # it gives no place
    e = failed(s.dispatch("db.fetch_all", profile=shop, sql=sql), "SQL_NOT_READ")
    assert "only one statement runs at a time" in e.message and e.at.line in (1, 2)


@pytest.mark.parametrize("name", ["token", "o.Password", "api_key"])
def test_a_column_that_is_called_as_a_secret_is_said_readably(s, local, name):
    """`token: there` is a secret and its value to what takes secrets out of a message."""
    e = failed(
        s.dispatch("db.fetch_all", profile=local, sql=f"SELECT id,\n {name} FROM orders o"),
        "NO_SUCH_COLUMN",
    )
    assert e.message == f"line 2: `{name}`: there is no such column"


@pytest.mark.parametrize("end", [";", ";\n-- select 2;", "; -- all of them", ";;\n/* c */;\n"])
def test_what_follows_the_last_semicolon_is_no_statement(s, local, end):
    got = ok(s.dispatch("db.fetch_all", profile=local, sql=f"SELECT id FROM orders{end}"))
    assert got.value.column_names == ["id"]


def test_what_ends_a_statement_is_no_error_on_oracle(s, erp, oracle):
    from .fakes import ORACLE_TYPES, Result

    number = ("ID", ORACLE_TYPES["DB_TYPE_NUMBER"], 3, None, 3, 0, False)
    oracle.queries["SELECT id FROM orders"] = Result([number], [(1,)])
    for end in (";", " ;\n", "\n", "\n/\n", ";\n/", "; -- all of them", ";\n-- select 2;"):
        got = ok(s.dispatch("db.fetch_all", profile=erp, sql=f"SELECT id FROM orders{end}"))
        assert got.value.num_rows == 1


def _kept(s, operation: str) -> str:
    """The message of the one error that run history keeps of the last `operation`."""
    run = ok(s.dispatch("runs.list", operation=operation)).report["runs"][0]
    (kept,) = ok(s.dispatch("runs.show", run_id=run["run_id"])).report["result"]["errors"]
    return kept["message"]


@pytest.mark.parametrize(
    ("binds", "said"),
    [
        ({"a": 3}, "line 3: regin: there is no such column"),
        ({"a": "3", "b": SAID}, "line 3: regin: there is no such column"),
        # whatever else a value stands in is hidden, and a value that is more than the number
        ({"a": 3, "b": "regin"}, "line 3: <redacted>: there is no such column"),
        ({"a": "line", "b": 3}, "<redacted> 3: regin: there is no such column"),
        ({"a": "line 3"}, "<redacted>: regin: there is no such column"),
        ({"a": "3: regin"}, "line <redacted>: there is no such column"),
    ],
)
def test_the_line_is_said_though_a_bound_value_is_the_same_number(s, local, binds, said):
    """In a job's answer, in run history, and in the answer of a call that is made again."""
    sql = "SELECT id,\n note,\n regin\nFROM orders WHERE note IN (:a, :b)"
    binds = {"b": None, **binds}
    e = failed(s.dispatch("db.fetch_all", profile=local, sql=sql, binds=binds), "NO_SUCH_COLUMN")
    assert e.message == said and e.at == Place(3, 2, 5)
    assert _kept(s, "db.fetch_all") == said
    (run, *_) = ok(s.dispatch("runs.list", operation="db.fetch_all")).report["runs"]
    again = s.dispatch("runs.rerun", run_id=run["run_id"], params={"sql": sql, "binds": binds})
    assert failed(again, "NO_SUCH_COLUMN").message == said
    assert _kept(s, "db.fetch_all") == said


def test_what_main_refuses_keeps_its_line_in_run_history(s, erp, oracle):
    sql = "SELECT :a\nFROM orders WHERE x = 'Marker7"
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql, binds={"a": 2}), "READ_ONLY_SQL")
    assert e.message == "line 2: the SQL holds a quote that never ends"
    assert _kept(s, "db.fetch_all") == e.message and not oracle.connections


def test_the_line_where_a_text_ends_too_early_is_said_as_well(s, local):
    sql = "SELECT id FROM orders\nWHERE id = :a AND"
    e = failed(s.dispatch("db.fetch_all", profile=local, sql=sql, binds={"a": 2}), "SQL_NOT_READ")
    assert e.message.startswith("line 2, at the end: the SQL ends too early")


SENT = [
    ("SELECT 1 % 2", None),
    ("SELECT %(a)s, %(b)s, %(a)s, 'A%%', %(c)b FROM t", {"a": 1, "b": 2, "c": b"3"}),
    ("SELECT 'Hà Nội', %(a)s::text, regin", {"a": 1}),
]


@pytest.mark.parametrize(("sql", "binds"), SENT)
def test_each_letter_of_what_postgres_gets_is_one_of_the_text(sql, binds):
    text = sent("c", sql, binds).removeprefix(cursor_text("c"))
    for at, letter in enumerate(text):
        came_from = psycopg_at(sql, at) if binds else at
        assert sql[came_from] in (letter, "%"), (at, letter)
    assert psycopg_at(sql, len(text)) == len(sql) if binds else True


@pytest.mark.parametrize(("sql", "binds"), SENT)
def test_the_real_psycopg_sends_what_the_place_is_counted_in(sql, binds):
    """No server is needed for that: its own code makes the text."""
    pytest.importorskip("psycopg")
    from psycopg import _queries, _server_cursor_base

    cursor = SimpleNamespace(_name="toft_1", _scrollable=None, _withhold=False, _encoding="utf-8")
    made = _server_cursor_base.ServerCursorMixin._make_declare_statement(cursor, sql)
    text = made.as_bytes(None)
    if binds:
        text = _queries._query2pg_nocache(text, "utf-8")[0]
    assert text.decode() == sent("toft_1", sql, binds)
    assert text.decode().startswith(cursor_text("toft_1"))


@pytest.fixture
def opened_files(monkeypatch):
    """Every connection to an SQLite file that a test opens through toft."""
    made, connect = [], sqlite_engine._connect

    def kept(*args, **kwargs):
        made.append(connect(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(sqlite_engine, "_connect", kept)
    return made


def is_open(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("SELECT 1").close()
    except sqlite3.ProgrammingError:
        return False
    return True


def test_a_refused_query_leaves_nothing_open(s, erp, shop, local, oracle, postgres, opened_files):
    sql = "SELECT regin FROM orders"
    oracle.fail[sql] = refused_at(f"ORA-00904: {SAID}", sql, "regin")
    postgres.fail[sql] = PgError(SAID, "42703", word="regin")
    for profile in (erp, shop, local):
        failed(s.dispatch("db.fetch_all", profile=profile, sql=sql), "NO_SUCH_COLUMN")
    for server in (oracle, postgres):
        assert server.connections and all(c.closed for c in server.connections)
        cursors = [cursor for c in server.connections for cursor in c.cursors]
        assert cursors and all(cursor.closed for cursor in cursors)
    assert opened_files and not any(is_open(conn) for conn in opened_files)


@pytest.mark.parametrize("platform", ["oracle", "postgres", "sqlite"])
def test_ctrl_c_while_the_wrong_word_is_looked_for_leaves_nothing_open(
    s, erp, shop, local, oracle, postgres, opened_files, app_db, monkeypatch, platform
):
    sql = "SELECT regin FROM orders"
    oracle.fail[sql] = refused_at(f"ORA-00904: {SAID}", sql, "regin")
    postgres.fail[sql] = PgError(SAID, "42703", word="regin")
    looks, profile = {
        "oracle": ((oracle_engine, "_place"), erp),
        "postgres": ((postgres_engine, "_place"), shop),
        "sqlite": ((faults, "_said"), local),
    }[platform]

    def pressed(*args, **kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as during:
        during.setattr(*looks, pressed)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("db.fetch_all", profile=profile, sql=sql)
    servers = {"oracle": oracle.connections, "postgres": postgres.connections}
    assert all(c.closed for c in servers.get(platform, []))
    assert not any(is_open(conn) for conn in opened_files)
    app_db.rename(app_db.with_name("moved.db"))  # Windows moves no file that is open


def test_a_file_whose_connection_is_not_made_ready_is_closed(s, local, app_db, monkeypatch):
    """Ctrl-C between the file's opening and the setting that makes it read-only."""

    def pressed(conn, *args):
        raise KeyboardInterrupt

    made, connect = [], sqlite3.connect

    def kept(*args, **kwargs):
        made.append(connect(*args, **kwargs))
        return made[-1]

    with monkeypatch.context() as during:
        during.setattr(sqlite_engine._Whole, "execute", pressed)
        during.setattr(sqlite_engine.sqlite3, "connect", kept)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("db.fetch_all", profile=local, sql="SELECT id FROM orders")
    assert made and not any(is_open(c) for c in made if isinstance(c, sqlite_engine._Whole))
