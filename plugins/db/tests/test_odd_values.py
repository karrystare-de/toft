"""Values and types that a real database holds and Python, Arrow or a lake has no room for: what is
read, and what a query that meets one says. The stand-ins answer here as the servers did on
2026-12-30; `test_integration.py` asks the servers themselves."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pyarrow as pa
import pyarrow.compute as pc
import pytest

from toft.testing import failed, ok

from .fakes import ORACLE_TYPES, OracleDatabaseError, PgColumn, PgError, Result, Unread

NUMBER, DATE = ORACLE_TYPES["DB_TYPE_NUMBER"], ORACLE_TYPES["DB_TYPE_DATE"]
VARCHAR = ORACLE_TYPES["DB_TYPE_VARCHAR"]
TIMESTAMP, TIMESTAMPTZ, DAY, TIME, NUMERIC, INT = 1114, 1184, 1082, 1083, 1700, 23
SQL = "SELECT * FROM prices"


def fetched(s, profile: str):
    return s.dispatch("db.fetch_all", profile=profile, sql=SQL)


@pytest.mark.parametrize("oid", [TIMESTAMP, TIMESTAMPTZ, DAY, TIME])
def test_a_date_that_python_has_not_names_its_column_and_how_to_read_it(s, shop, postgres, oid):
    """`infinity`, a day before the year 1 or after 9999, 24:00: psycopg gives up on the rows, and
    names no column. It said to ask the database's administrator."""
    postgres.queries[SQL] = Result(
        [PgColumn("id", INT), PgColumn("valid_from", oid), PgColumn("valid_to", oid)],
        [(1, None, None), (2, None, Unread("0044-03-15 BC"))],
    )
    error = failed(fetched(s, shop), "VALUE_DOES_NOT_FIT")
    assert "'valid_to'" in error.message and "valid_from" not in error.message
    assert "0044" not in error.message + error.hint  # the value never
    assert "::text" in error.hint and "NULLIF" in error.hint


def test_what_the_server_says_of_a_row_is_told_as_ever(s, shop, postgres):
    """It is a DataError of psycopg's too, with the server's own code."""
    postgres.queries[SQL] = Result([PgColumn("a", TIMESTAMP)], [(None,)])
    postgres.fail[f"fetch:{SQL}"] = postgres.data_error("division by zero", "22012")
    assert "22012" in failed(fetched(s, shop), "SQL_ERROR").message


def test_a_date_before_the_year_1_in_oracle_is_no_bug_of_toft_s(s, erp, oracle):
    """The driver raises a plain ValueError, for its first rows as the query begins."""
    dates = [("ID", NUMBER, 11, None, 10, 0, False), ("BORN", DATE, 23, None, None, None, True)]
    oracle.queries[SQL] = Result(dates, [(Decimal(1), datetime(2026, 1, 1))])
    for where in (f"fetch:{SQL}", SQL):
        oracle.fail = {where: ValueError("year -4712 is out of range")}
        error = failed(fetched(s, erp), "VALUE_DOES_NOT_FIT")
        assert "4712" not in error.message and "TO_CHAR" in error.hint
        assert "'BORN'" in error.message and "'ID'" not in error.message


def test_a_text_of_another_encoding_in_oracle_is_no_date(s, erp, oracle):
    """Letters that an old program put there as they were: the driver raises a UnicodeDecodeError,
    which is a ValueError as well."""
    columns = [
        ("ID", NUMBER, 11, None, 10, 0, False),
        ("NAME", VARCHAR, 40, 40, None, None, True),
        ("BORN", DATE, 23, None, None, None, True),
    ]
    oracle.queries[SQL] = Result(columns, [(Decimal(1), "Mueller", datetime(2026, 1, 1))])
    for where in (f"fetch:{SQL}", SQL):
        oracle.fail = {where: UnicodeDecodeError("utf-8", b"M\xfcller", 1, 2, "invalid start byte")}
        error = failed(fetched(s, erp), "COLUMN_NOT_UTF8")
        assert "'NAME'" in error.message
        assert "'BORN'" not in error.message and "'ID'" not in error.message
        assert "ller" not in error.message + error.hint  # the value never
        assert "CONVERT(name" in error.hint and "CAST_TO_RAW(name)" in error.hint


@pytest.mark.parametrize(
    ("declared", "given", "of", "kept"),
    [
        ((5, -2), "1.23E+4", pa.decimal128(7, 0), "12300"),  # whole hundreds
        ((3, 5), "0.00012", pa.decimal128(5, 5), "0.00012"),  # more places than digits
        ((40, 2), "1.50", pa.decimal256(40, 2), "1.50"),
        ((100, 2), "1.50", pa.decimal256(76, 2), "1.50"),  # Arrow has no more digits
    ],
)
def test_postgres_decimals_of_every_kind_are_read(s, shop, postgres, declared, given, of, kept):
    postgres.queries[SQL] = Result([PgColumn("a", NUMERIC, *declared)], [(Decimal(given),)])
    table = ok(fetched(s, shop)).value
    assert table.schema.field("a").type == of
    assert table.column("a").to_pylist() == [Decimal(kept)]


@pytest.mark.parametrize(
    ("declared", "given", "of"),
    [
        ((5, -2), "12300", pa.decimal128(7, 0)),
        ((38, -2), "12300", pa.decimal128(38, 0)),  # a lake table has no more than 38 digits
        ((3, 5), "0.00012", pa.decimal128(5, 5)),
        ((5, 62), "1E-60", pa.decimal256(62, 62)),
    ],
)
def test_oracle_decimals_of_every_kind_are_read(s, erp, oracle, declared, given, of):
    oracle.queries[SQL] = Result([("A", NUMBER, 11, None, *declared, True)], [(Decimal(given),)])
    table = ok(fetched(s, erp)).value
    assert table.schema.field("A").type == of
    assert pc.equal(table.column("A"), pa.scalar(Decimal(given), of)).to_pylist() == [True]


def test_a_nan_in_a_number_says_how_to_read_it(s, shop, postgres):
    postgres.queries[SQL] = Result([PgColumn("a", NUMERIC, 10, 2)], [(Decimal("NaN"),)])
    error = failed(fetched(s, shop), "VALUE_DOES_NOT_FIT")
    assert "NaN" not in error.message and "float8" in error.hint


@pytest.mark.parametrize("kind", ["DB_TYPE_LONG_NVARCHAR", "DB_TYPE_UROWID"])
def test_oracle_s_nclob_and_the_rowid_of_an_index_organized_table_are_texts(s, erp, oracle, kind):
    """An NCLOB comes as the first, as LOBs are fetched as texts."""
    oracle.queries[SQL] = Result([("A", ORACLE_TYPES[kind], 40, None, None, None, True)], [("Hà",)])
    table = ok(fetched(s, erp)).value
    assert table.schema.field("A").type == pa.large_string()
    assert table.column("A").to_pylist() == ["Hà"]


def test_a_moment_of_nine_digits_holds_the_last_day_and_says_what_is_lost(s, erp, oracle):
    """The driver gives six of them, so nanoseconds would only take the years after 2262 away."""
    columns = [
        ("A", ORACLE_TYPES["DB_TYPE_TIMESTAMP"], 23, None, 0, 9, True),
        ("B", ORACLE_TYPES["DB_TYPE_TIMESTAMP"], 23, None, 0, 6, True),
    ]
    last = datetime(9999, 12, 31, 23, 59, 59)
    oracle.queries[SQL] = Result(columns, [(last, last)])
    res = ok(fetched(s, erp))
    assert [f.type for f in res.value.schema] == [pa.timestamp("us")] * 2
    assert res.value.to_pylist() == [{"A": last, "B": last}]
    (warning,) = res.warnings
    assert warning.code == "FRACTION_DROPPED" and warning.message.startswith("A: ")


@pytest.mark.parametrize(
    ("kind", "with_"),
    [
        ("DB_TYPE_JSON", "JSON_SERIALIZE"),
        ("DB_TYPE_XMLTYPE", "XMLSERIALIZE"),
        ("DB_TYPE_VECTOR", "FROM_VECTOR"),
        ("DB_TYPE_INTERVAL_DS", "TO_CHAR"),
    ],
)
def test_a_type_that_is_not_read_names_what_casts_it(s, erp, oracle, kind, with_):
    """TO_CHAR takes no JSON, no XML and no vector."""
    oracle.queries[SQL] = Result([("DOC", ORACLE_TYPES[kind], 20, None, 2, 6, True)], [])
    assert with_ in failed(fetched(s, erp), "COLUMN_TYPE_UNSUPPORTED").hint


@pytest.mark.parametrize(
    ("code", "says"),
    [
        ("22012", "a division by zero"),
        ("22P02", "a text that is not of the type it is cast to"),
        ("22003", "a number too large for its type"),
        ("22008", "a date or a time that there is not"),
    ],
)
def test_postgres_s_word_on_a_row_is_said_in_words(s, shop, postgres, code, says):
    """It said to look the code up in the database's documentation."""
    postgres.queries[SQL] = Result([PgColumn("a", INT)], [])
    postgres.fail[SQL] = PgError("invalid input syntax for type integer: secretword", code)
    error = failed(fetched(s, shop), "SQL_ERROR")
    assert f"{says} (SQLSTATE {code})" in error.message and "NULLIF" in error.hint
    assert "secretword" not in error.message + error.hint


@pytest.mark.parametrize(
    ("code", "says"),
    [
        ("ORA-01476", "a division by zero"),
        ("ORA-01722", "a text that is no number"),
        ("ORA-01843", "a text that is no date in the format it is read with"),
        ("ORA-01861", "a text that is no date in the format it is read with"),
    ],
)
def test_oracle_s_word_on_a_row_is_said_in_words(s, erp, oracle, code, says):
    oracle.queries[SQL] = Result([("A", NUMBER, 11, None, 10, 0, True)], [])
    oracle.fail[f"fetch:{SQL}"] = OracleDatabaseError(f"{code}: unable to convert secretword")
    error = failed(fetched(s, erp), "SQL_ERROR")
    assert f"{says} ({code})" in error.message and "secretword" not in error.message + error.hint


def test_a_connection_that_the_server_ended_is_no_code_to_look_up(s, erp, shop, oracle, postgres):
    postgres.queries[SQL] = Result([PgColumn("a", INT)], [])
    postgres.fail[SQL] = PgError("terminating connection", "57P01")
    assert "the server ended the connection" in failed(fetched(s, shop), "DB_UNREACHABLE").message
    oracle.queries[SQL] = Result([("A", NUMBER, 11, None, 10, 0, True)], [])
    oracle.fail[SQL] = OracleDatabaseError("ORA-00028: your session has been killed")
    assert "the server ended the connection" in failed(fetched(s, erp), "DB_UNREACHABLE").message


@pytest.mark.parametrize("version", ["new", "before 14"])
def test_postgres_is_asked_to_stop_a_query_whose_caller_is_gone(s, shop, postgres, version):
    """Ctrl-C ends the job, and nobody is left to tell the server: the query ran on there."""
    if version == "before 14":  # it has no such setting; a server on Windows refuses it as well
        postgres.fail["client_connection_check_interval"] = PgError("no such setting", "42704")
    postgres.queries[SQL] = Result([PgColumn("a", INT)], [(1,)])
    assert ok(fetched(s, shop)).value.num_rows == 1
    (conn,) = postgres.connections
    asked = [sql for sql, _ in conn.queries]
    assert asked[0].startswith("SET client_connection_check_interval = ")
    assert all(cursor.closed for cursor in conn.cursors)
