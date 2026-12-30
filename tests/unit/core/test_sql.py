"""`toft.core.sql`: one SELECT only, errors safe to keep, and the DuckDB sandbox's settings.

Core imports no driver, so these tests drive it with a fake connection and with exceptions
named like DuckDB's: `sql_error` judges an exception by its class name.
"""

from __future__ import annotations

import contextlib
import gc
import itertools
import json
import subprocess
import sys
import threading
from collections.abc import Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from types import FrameType
from typing import Any

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import stopped_by
from toft.core.sql import (
    RaisedError,
    Stoppable,
    Value,
    among,
    compared,
    data_of,
    fitted,
    ident,
    in_one_type,
    item_of,
    literal,
    loses_digits,
    names_written,
    number_value,
    one_type,
    reads_only_named,
    sandbox_statements,
    sandboxed,
    single_select,
    sql_error,
    tables_read,
    wide_type,
    words_of,
)
from toft.testing import ctrl_c, ctrl_c_at

from .conftest import (
    BinderException,
    CatalogException,
    ConversionException,
    FakeCursor,
    FakeStatement,
    InvalidInputException,
    OutOfMemoryException,
    ParserException,
    PermissionException,
    statements,
)

SENTINEL = "ROW-SENTINEL-5e1d"


class FakeConnection:
    """What `single_select` needs of a DuckDB connection: `extract_statements`, and `execute`
    for `json_serialize_sql`, which answers with a tree of `nodes` (its query parts) or, with
    `unreadable`, DuckDB's refusal to serialize."""

    def __init__(
        self,
        *types: str,
        raises: BaseException | None = None,
        nodes: Sequence[str] = ("SELECT_NODE",),
        unreadable: bool = False,
    ) -> None:
        self.types = types
        self.raises = raises
        self.nodes, self.unreadable = nodes, unreadable
        self.parsed: list[str] = []
        self.executed: list[tuple[str, tuple[Any, ...]]] = []

    def extract_statements(self, sql: str) -> Sequence[FakeStatement]:
        self.parsed.append(sql)
        if self.raises is not None:
            raise self.raises
        return statements(*self.types)

    def execute(self, sql: str, parameters: Sequence[Any] = (), /) -> FakeCursor:
        self.executed.append((sql, tuple(parameters)))
        if self.unreadable:
            tree: dict[str, Any] = {"error": True, "error_message": "Only SELECT statements"}
        else:  # each node nested in the one before, as a CTE's body sits in its query
            node: dict[str, Any] = {}
            for kind in reversed(self.nodes):
                node = {"type": kind, "cte_map": {"map": [{"value": {"query_node": node}}]}}
            tree = {"error": False, "statements": [{"node": node}]}
        return FakeCursor([(json.dumps(tree),)], ["json"])


def refused(con: FakeConnection, sql: str, **kw: str) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        single_select(con, sql, **kw)
    assert e.value.hint, e.value.code
    return e.value


def test_one_select_passes():
    con = FakeConnection("SELECT")
    assert single_select(con, "SELECT 1") is None
    assert con.parsed == ["SELECT 1"]


@pytest.mark.parametrize(
    "types",
    [
        ("INSERT",),
        ("CREATE",),
        ("COPY",),
        ("ATTACH",),
        ("LOAD",),
        ("SET",),
        ("PRAGMA",),
        ("CALL",),
        ("SELECT", "SELECT"),
        # the multi-statement exploit (#104): a SELECT, a view replaced, a SELECT
        ("SELECT", "CREATE", "SELECT"),
        (),  # a comment or a lone `;` parses to no statement
    ],
)
def test_single_select_refuses_other_statements(types):
    sql = f"SELECT '{SENTINEL}'"  # the fake parses it as `types`; the text is never quoted
    e = refused(FakeConnection(*types), sql)
    assert (e.code, e.category) == ("READ_ONLY_SQL", ErrorCategory.INVALID_INPUT)
    assert "one SELECT" in e.hint and ";" in e.hint
    for name in types:
        assert name in e.message
    assert SENTINEL not in e.message and SENTINEL not in e.hint


@pytest.mark.parametrize(
    ("kind", "says"),
    [
        ("EXPLAIN", "an EXPLAIN statement cannot run here"),
        ("INSERT", "an INSERT statement cannot run here"),
        ("CREATE", "a CREATE statement cannot run here"),
    ],
)
def test_one_other_statement_is_named_in_plain_english(kind, says):
    assert refused(FakeConnection(kind), "x").message == f"{says}: only one SELECT may"


@pytest.mark.parametrize(
    ("node", "word"),
    [
        ("INSERT_QUERY_NODE", "INSERT"),
        ("UPDATE_QUERY_NODE", "UPDATE"),
        ("DELETE_QUERY_NODE", "DELETE"),
        ("MERGE_INTO_QUERY_NODE", "MERGE_INTO"),  # any part no SELECT is made of
    ],
)
def test_a_select_whose_with_changes_data_is_refused(node, word):
    """`WITH t AS (INSERT INTO tt VALUES (7) RETURNING *) SELECT * FROM t` parses as a SELECT,
    and the INSERT runs: the parts of the query, as DuckDB serializes it, show it."""
    con = FakeConnection("SELECT", nodes=("SELECT_NODE", "SELECT_NODE", node))
    e = refused(con, f"WITH t AS (... '{SENTINEL}' ...) SELECT * FROM t", code="INVALID_RULES")
    assert (e.code, e.category) == ("INVALID_RULES", ErrorCategory.INVALID_INPUT)
    assert e.message == f"a WITH that holds an {word} cannot run here: only one SELECT may" or (
        e.message == f"a WITH that holds a {word} cannot run here: only one SELECT may"
    )
    assert "changes" in e.hint and SENTINEL not in e.message + e.hint
    (asked,) = con.executed
    assert asked == ("SELECT json_serialize_sql(?)", (con.parsed[0],))  # bound, never spliced


@pytest.mark.parametrize(
    "nodes",
    [
        ("SELECT_NODE",),
        ("SET_OPERATION_NODE", "SELECT_NODE"),  # a UNION
        ("RECURSIVE_CTE_NODE", "SELECT_NODE"),  # WITH RECURSIVE
        ("CTE_NODE", "SELECT_NODE"),  # WITH ... AS MATERIALIZED
    ],
)
def test_a_select_made_only_of_select_parts_passes(nodes):
    single_select(FakeConnection("SELECT", nodes=nodes), "WITH t AS (SELECT 1) SELECT * FROM t")


class Pending:
    """A result as DuckDB 2 keeps it: until it is read to its end, the connection refuses
    other work (ResourceInUseException), so a fetch's query could not run after the test."""

    def __init__(self, rows: Sequence[Sequence[Any]]) -> None:
        self.rows = list(rows)
        self.finished = False

    def fetchall(self) -> Sequence[Sequence[Any]]:
        rows, self.rows, self.finished = self.rows, [], True
        return rows

    def fetchone(self) -> Sequence[Any] | None:
        row = self.rows.pop(0) if self.rows else None
        self.finished = row is None  # done once a fetch comes back empty
        return row


def test_the_statement_test_reads_its_answer_to_the_end():
    class Connection(FakeConnection):
        def execute(self, sql: str, parameters: Sequence[Any] = (), /) -> Pending:
            self.result = Pending(super().execute(sql, parameters).fetchall())
            return self.result

    con = Connection("SELECT")
    single_select(con, "SELECT 1")
    assert con.result.finished


def test_a_select_duckdb_cannot_serialize_is_refused():
    """What can't be read can't be shown to change nothing: refused, failing closed."""
    e = refused(FakeConnection("SELECT", unreadable=True), "SELECT 1")
    assert e.code == "READ_ONLY_SQL" and "could not be read" in e.message


def test_the_names_a_query_writes_are_its_own_and_none_of_its_constants():
    def fake(sql: str) -> Any:
        entry = {
            "class": "FUNCTION",
            "alias": "",
            "function_name": "concat",
            "children": [
                {"class": "COLUMN_REF", "alias": "", "column_names": ["o", "Status"]},
                {
                    "class": "CONSTANT",
                    "alias": "",
                    "value": {"type": {"id": "VARCHAR"}, "value": SENTINEL},
                },
            ],
        }
        named = {"class": "CONSTANT", "alias": "Fixed", "value": {"value": SENTINEL}}
        node = {"type": "SELECT_NODE", "select_list": [entry, named]}
        return FakeCursor(
            [(json.dumps({"error": False, "statements": [{"node": node}]}),)], ["json"]
        )

    con = FakeConnection("SELECT")
    con.execute = lambda sql, parameters=(): fake(sql)
    names = names_written(con, "SELECT ...")
    assert {"o", "status", "concat", "fixed"} <= names and SENTINEL.casefold() not in names


def test_the_tables_a_query_reads_are_told_as_they_are_written_and_as_often():
    def table(name: str, schema: str | None = None) -> dict[str, Any]:
        return {"type": "BASE_TABLE", "alias": "x", "table_name": name, "schema_name": schema}

    text = {"class": "CONSTANT", "value": {"value": "sales.orders"}}
    call = {
        "type": "TABLE_FUNCTION",
        "function": {"function_name": "query_table", "children": [text]},
    }
    inner = {"type": "SUBQUERY", "subquery": {"node": {"from_table": table("orders@3", "Sales")}}}
    join = {"type": "JOIN", "left": inner, "right": table("Orders", "sales"), "condition": call}
    node = {"type": "SELECT_NODE", "from_table": join, "where_clause": {"child": table("old", "")}}
    tree = {"error": False, "statements": [{"node": node}, {"node": {"from_table": table("old")}}]}
    con = FakeConnection("SELECT")
    con.execute = lambda sql, parameters=(): FakeCursor([(json.dumps(tree),)], ["json"])
    read = [("", "old"), ("", "old"), ("Sales", "orders@3"), ("sales", "Orders")]
    assert sorted(tables_read(con, "SELECT ...")) == read


def _ref(type_: str, **more: Any) -> dict[str, Any]:
    return {"type": type_, "table_name": "", "schema_name": "", **more}


def _function(name: str) -> dict[str, Any]:
    return _ref("TABLE_FUNCTION", function={"class": "FUNCTION", "function_name": name})


@pytest.mark.parametrize(
    ("ref", "only"),
    [
        (_ref("BASE_TABLE", table_name="orders", schema_name="SALES"), True),
        (_ref("BASE_TABLE", table_name="Mine"), True),  # the WITH's own
        (_ref("BASE_TABLE", table_name="orders"), False),
        (_ref("BASE_TABLE", table_name="tables", schema_name="information_schema"), False),
        (_function("range"), True),
        (_function("UNNEST"), True),
        (_function("query_table"), False),
        (_function("duckdb_views"), False),
        (_function("a_new_one"), False),
        (_ref("SHOW_REF"), True),  # DESCRIBE, of what stands in it
        (_ref("SHOW_REF", table_name='"tables"'), False),
    ],
)
def test_a_query_is_known_to_read_only_what_it_names_or_is_not(ref, only):
    ctes = {"map": [{"key": "mine", "value": {"query": {"node": {"from_table": {}}}}}]}
    node = {"type": "SELECT_NODE", "cte_map": ctes, "from_table": {"type": "JOIN", "left": ref}}
    tree = {"error": False, "statements": [{"node": node}]}
    con = FakeConnection("SELECT")
    con.execute = lambda sql, parameters=(): FakeCursor([(json.dumps(tree),)], ["json"])
    assert reads_only_named(con, "SELECT ...", {"sales"}) is only


def test_a_dynamic_pivot_is_told_to_list_its_values():
    """DuckDB runs a PIVOT whose values it must find first as several statements (MULTI);
    one that lists them is a SELECT."""
    e = refused(FakeConnection("MULTI"), "PIVOT t ON c USING sum(x)")
    assert "PIVOT" in e.hint and "IN (" in e.hint and "one SELECT" in e.hint


def test_the_caller_names_the_refusal_code():
    e = refused(FakeConnection("SELECT", "DROP"), "SELECT 1; DROP VIEW v", code="INVALID_RULES")
    assert e.code == "INVALID_RULES" and "2 statements" in e.message


@pytest.mark.parametrize("sql", ["", "   ", "\n\t "])
def test_blank_sql_is_refused_before_it_is_parsed(sql):
    con = FakeConnection("SELECT")
    e = refused(con, sql, code="INVALID_RULES")
    assert e.code == "INVALID_RULES" and "empty" in e.message
    assert con.parsed == []


def test_a_parse_error_is_mapped_and_keeps_duckdbs_words():
    text = 'Parser Error: syntax error at or near "SELEC"\n\nLINE 1: SELEC 1\n        ^^^^^'
    e = refused(FakeConnection(raises=ParserException(text)), "SELEC 1")
    assert (e.code, e.category) == ("SQL_ERROR", ErrorCategory.INVALID_INPUT)
    assert e.message == 'Parser Error: syntax error at or near "SELEC"'


def test_any_other_error_while_parsing_names_only_its_type():
    exc = ConversionException(f"Conversion Error: '{SENTINEL}'")
    e = refused(FakeConnection(raises=exc), "SELECT 1")
    assert e.code == "SQL_ERROR" and "ConversionException" in e.message
    assert SENTINEL not in e.message


@pytest.mark.parametrize("bug", [AttributeError("no extract_statements"), TypeError("1 arg")])
def test_a_callers_bug_is_not_an_sql_error(bug):
    """A connection without extract_statements, or one called wrongly, is the caller's bug:
    it propagates as it is, never dressed up as an error in the SQL."""
    with pytest.raises(type(bug)) as e:
        single_select(FakeConnection(raises=bug), "SELECT 1")
    assert e.value is bug


@pytest.mark.parametrize(
    ("exc", "kept"),
    [
        (
            ParserException('Parser Error: syntax error at or near "FORM"\n\nLINE 1: ...'),
            'Parser Error: syntax error at or near "FORM"',
        ),
        (
            BinderException(
                'Binder Error: Referenced column "nme" not found in FROM clause!\n'
                'Candidate bindings: "name"'
            ),
            'Binder Error: Referenced column "nme" not found in FROM clause! '
            'Candidate bindings: "name"',
        ),
        (
            CatalogException(
                'Catalog Error: Table with name orderz does not exist!\nDid you mean "orders"?'
            ),
            'Catalog Error: Table with name orderz does not exist! Did you mean "orders"?',
        ),
    ],
)
def test_errors_about_the_sql_text_keep_their_message(exc, kept):
    e = sql_error(exc, "SELECT 1")
    assert (e.code, e.category) == ("SQL_ERROR", ErrorCategory.INVALID_INPUT)
    assert e.message == kept and e.hint


def test_an_error_toft_s_own_sql_raises_keeps_its_words_and_no_other_does():
    own = RaisedError("BY_ZERO", "`x`: it's a division by zero", "Write safe_divide(a, b).")
    assert own.sql == "error('`x`: it''s a division by zero')"
    e = sql_error(InvalidInputException(f"Invalid Input Error: {own.message}"), "", raises=[own])
    assert (e.code, e.message, e.hint) == (own.code, own.message, own.hint)
    for words in (f"{own.message} {SENTINEL}", SENTINEL):
        other = sql_error(InvalidInputException(f"Invalid Input Error: {words}"), "", raises=[own])
        assert other.code == "SQL_ERROR" and SENTINEL not in other.message


def test_duckdb_s_words_stay_where_an_error_of_toft_s_has_the_same_ones():
    """A text of the query is not kept, and toft's own errors stand in the SQL as texts too."""
    own = RaisedError("NO_JSON", "this is a text of type DATE, and an explicit cast is none", "-")
    words = "Binder Error: Cannot compare values of type DATE and type INTEGER, an explicit cast is"
    sql = f"SELECT CASE WHEN a THEN {own.sql} END, b = 'INTEGER'"
    assert "Cannot compare values of type DATE and type ..., an explicit cast is (" in (
        sql_error(BinderException(words), sql, raises=[own]).message
    )


def test_an_error_says_of_how_many_rows_it_is_when_that_can_be_asked():
    own = RaisedError("NO_JSON", "a text is none", "Mend it.", count="SELECT 3, 1200")
    exc = InvalidInputException(f"Invalid Input Error: {own.message}")
    asked = []

    def look(sql):
        asked.append(sql)
        return [(3, 1200)]

    assert sql_error(exc, "", raises=[own], look=look).message == "a text is none (3 of 1,200 rows)"
    assert asked == [own.count]
    assert sql_error(exc, "", raises=[own]).message == own.message

    def fails(sql):
        raise RuntimeError(SENTINEL)

    e = sql_error(exc, "", raises=[own], look=fails)
    assert (e.code, e.message, e.hint) == (own.code, own.message, own.hint)
    uncounted = replace(own, count="")
    assert sql_error(exc, "", raises=[uncounted], look=fails).message == own.message


def test_types_a_calculation_does_not_take_are_said_without_every_type_it_does():
    exc = BinderException(
        "Binder Error: No function matches the given name and argument types '+(VARCHAR, DATE)'. "
        'You might need to add explicit type casts.\n\tCandidate functions:\n\t"+"(x TINYINT, /)'
    )
    e = sql_error(exc, "SELECT a + b")
    assert "'+(VARCHAR, DATE)'" in e.message and "TINYINT" not in e.message
    assert "concat" in e.hint


def test_the_sandbox_refusal_is_hinted_and_quotes_nothing():
    exc = PermissionException(f'Permission Error: Cannot access file "C:/{SENTINEL}/x.csv"')
    e = sql_error(exc, "SELECT 1")
    assert (e.code, e.category) == ("SQL_SANDBOX_REFUSED", ErrorCategory.PERMISSION)
    assert SENTINEL not in e.message and SENTINEL not in e.hint
    assert "the tables and views the query is given" in e.hint  # a step has no lake tables
    for word in ("files", "extensions", "attached databases"):
        assert word in e.hint


@pytest.mark.parametrize(
    "exc",
    [
        ConversionException(f"Conversion Error: Could not convert string '{SENTINEL}' to INT32"),
        OSError(f"Mystery Error: {SENTINEL}"),  # not a kind on the allowlist
        OSError(f"Detail: Conversion Error: {SENTINEL}"),  # a kind only at the start counts
        RuntimeError(""),
    ],
)
def test_any_other_error_names_only_its_type(exc):
    e = sql_error(exc, "SELECT 1")
    assert (e.code, e.category) == ("SQL_ERROR", ErrorCategory.INVALID_INPUT)
    assert type(exc).__name__ in e.message
    assert SENTINEL not in e.message and SENTINEL not in e.hint
    assert "row values" in e.message and e.hint


@pytest.mark.parametrize(
    ("text", "kind", "fix", "no_fix"),
    [
        (f"Conversion Error: no '{SENTINEL}' to INT32", "Conversion", "casts", "memory"),
        (f"Invalid Input Error: {SENTINEL}", "Invalid Input", "casts", "memory"),
        (f"Out of Range Error: {SENTINEL} is out of range", "Out of Range", "casts", "disk"),
        (f"Out of Memory Error: no ({SENTINEL})", "Out of Memory", "fewer rows", "casts"),
        (f"IO Error: could not write {SENTINEL}", "IO", "free disk space", "casts"),
    ],
)
def test_a_failure_while_rows_stream_names_duckdbs_kind_only(text, kind, fix, no_fix):
    """Arrow hands a failure while a result streams over as an OSError whose text starts
    with DuckDB's kind: the kind is kept when it is on the allowlist, nothing after it. The
    hint is for that kind: no disk space helps a value that can't be converted."""
    e = sql_error(OSError(f"{text}\n\nLINE 1: SELECT '{SENTINEL}'"), "SELECT 1")
    assert (e.code, e.category) == ("SQL_ERROR", ErrorCategory.INVALID_INPUT)
    assert f"({kind} Error)" in e.message and "OSError" not in e.message
    assert SENTINEL not in e.message and SENTINEL not in e.hint
    assert fix in e.hint and no_fix not in e.hint


@pytest.mark.parametrize(
    "words",
    [
        "Overflow in SUM of DECIMAL: the result does not fit in DECIMAL(38)",
        f"Overflow in HUGEINT addition: {SENTINEL} + 1",
        f"Overflow in multiplication of INT64 ({SENTINEL} * 3)!",
    ],
)
def test_a_number_that_grew_too_large_is_said_to_be_so_without_it(words):
    """DuckDB's message has the two numbers in it, whether it raises or a result streams."""
    for exc in (type("OutOfRangeException", (Exception,), {}), OSError):
        e = sql_error(exc(f"Out of Range Error: {words}"), "SELECT sum(a) FROM t")
        assert (e.code, e.category) == ("NUMBER_OVERFLOW", ErrorCategory.INVALID_INPUT)
        assert SENTINEL not in e.message + str(e.hint) and "decimal" in str(e.hint)


def test_a_value_that_says_so_is_no_number_that_grew_too_large():
    words = "Conversion Error: Could not convert string 'Out of Range Error: Overflow in ' to INT32"
    assert sql_error(ConversionException(words), "SELECT 1").code == "SQL_ERROR"


@pytest.mark.parametrize(
    ("exc", "fixes"),
    [
        (ConversionException("x"), ("casts",)),
        (OutOfMemoryException("x"), ("fewer rows",)),
        (RuntimeError("x"), ("casts", "fewer rows")),  # it may be either
    ],
)
def test_the_hint_of_a_failed_query_is_for_what_failed(exc, fixes):
    hint = sql_error(exc, "SELECT 1").hint
    assert [f for f in ("casts", "fewer rows") if f in hint] == list(fixes)


def test_sandbox_statements_lock_duckdb_into_its_folders(tmp_path):
    temp = tmp_path / "temp"
    got = sandbox_statements([temp, tmp_path / "other"], temp, [tmp_path / "it's.parquet"])
    assert got == [
        "SET TimeZone = 'UTC'",
        "SET autoinstall_known_extensions = false",
        "SET autoload_known_extensions = false",
        f"SET temp_directory = '{temp / 'duckdb'}'",
        # else the user's own folders: ~/.duckdb/stored_secrets, and `~` in a path
        f"SET secret_directory = '{temp / 'duckdb' / 'secrets'}'",
        f"SET home_directory = '{temp / 'duckdb'}'",
        f"SET allowed_directories = ['{temp}', '{tmp_path / 'other'}']",
        f"SET allowed_paths = ['{tmp_path / "it''s.parquet"}']",
        # off, it locks only temp_directory, allowed_directories and itself
        "SET enable_external_access = false",
        # last: DuckDB then refuses to change any setting, the ones above included
        "SET lock_configuration = true",
    ]


def test_sandbox_statements_quote_a_path_with_a_quote():
    temp = Path("/data/O'Brien's temp")
    got = sandbox_statements([temp], temp)
    assert "SET temp_directory = '/data/O''Brien''s temp/duckdb'" in [
        s.replace("\\", "/") for s in got
    ]
    assert "SET allowed_directories = ['/data/O''Brien''s temp']" in [
        s.replace("\\", "/") for s in got
    ]


# DuckDB is asked whether it would draw its progress bar, and told not to
NO_BAR = ["SELECT current_setting('enable_progress_bar')", "SET enable_progress_bar = false"]


class Opened:
    """A connection as a driver's `connect` gives it: `fails` is the statement it refuses, and
    `slow` the one that goes on until it is interrupted."""

    def __init__(self, fails: str | None = None, slow: str | None = None) -> None:
        self.fails, self.slow, self.ran, self.closed = fails, slow, [], False
        self.on: set[str] = {threading.current_thread().name}
        self.waits, self.asked = threading.Event(), threading.Event()

    def execute(self, sql: str, parameters: Sequence[Any] = (), /) -> FakeCursor:
        self.on.add(threading.current_thread().name)
        if self.fails is not None and self.fails in sql:
            raise RuntimeError("no such setting")
        if self.slow is not None and self.slow in sql:
            self.waits.set()
            assert self.asked.wait(30)
            raise RuntimeError("Query interrupted")
        self.ran.append(sql)
        return FakeCursor([], [])

    def interrupt(self) -> None:
        self.asked.set()

    def close(self) -> None:
        self.on.add(threading.current_thread().name)
        self.closed = True


def test_a_sandboxed_connection_is_locked_in_before_the_caller_has_it(tmp_path):
    con = Opened()
    with contextlib.closing(sandboxed(lambda: con, tmp_path, [tmp_path])) as held:
        assert con.ran == [*NO_BAR, *sandbox_statements([tmp_path], tmp_path)] and not con.closed
        held.execute("SELECT 1")
        assert con.ran[-1] == "SELECT 1"
    assert con.closed and not query_threads()


def test_a_connection_gives_its_errors_as_data_only_when_that_is_asked_for(tmp_path):
    con = Opened()
    with contextlib.closing(sandboxed(lambda: con, tmp_path, errors_as_data=True)):
        locks = sandbox_statements([], tmp_path)
        assert con.ran == ["SET errors_as_json = true", *NO_BAR, *locks]


def test_an_error_that_comes_as_data_is_read_as_one_that_comes_in_words():
    words = 'Referenced column "a\\"b" not found in FROM clause!\n\nLINE 1: SELECT 7777'
    data = {"exception_message": words, "position": "7", "name": 'a"b'}
    as_data = BinderException(f"Binder Error: {json.dumps(data)}")
    in_words = BinderException(f"Binder Error: {words}")
    assert data_of(as_data) == data and data_of(in_words) == {}
    assert words_of(as_data) == words_of(in_words) == str(in_words)
    assert str(sql_error(as_data, "")) == str(sql_error(in_words, ""))
    for no_data in ("Binder Error: {not json", "Binder Error: {}", "", "Binder Error: [1]"):
        exc = BinderException(no_data)
        assert data_of(exc) == {} and words_of(exc) == no_data
    streamed = OSError(
        f"Out of Range Error: {json.dumps({'exception_message': 'Overflow in a sum'})}"
    )
    assert sql_error(streamed, "").code == "NUMBER_OVERFLOW"


def test_a_connection_that_cannot_be_locked_in_is_closed(tmp_path):
    con = Opened(fails="enable_external_access")
    with pytest.raises(RuntimeError, match="no such setting"):
        sandboxed(lambda: con, tmp_path)
    assert con.closed and not query_threads()


def test_a_connection_that_cannot_be_opened_leaves_no_thread(tmp_path):
    def refuses() -> Opened:
        raise RuntimeError("no memory")

    with pytest.raises(RuntimeError, match="no memory"):
        sandboxed(refuses, tmp_path)
    assert not query_threads()


def test_a_connection_is_opened_locked_in_and_closed_off_the_main_thread(tmp_path):
    """DuckDB runs Python there (it looks for modules), and a Ctrl-C raised in it is dropped,
    or comes out as DuckDB's own error."""
    made: list[Opened] = []
    sandboxed(lambda: made.append(Opened()) or made[0], tmp_path).close()
    assert made[0].on == {"toft-duckdb"}


@pytest.mark.parametrize("statement", ["TimeZone", "lock_configuration"])
def test_ctrl_c_while_a_connection_is_locked_in_closes_it(tmp_path, statement):
    con = Opened(slow=statement)
    with ctrl_c(con.waits.is_set):
        sandboxed(lambda: con, tmp_path)
    assert con.closed and not query_threads()


def test_ctrl_c_while_a_connection_is_opened_closes_it(tmp_path):
    """There is nothing to interrupt yet: it is waited for, and closed."""
    con, begun = Opened(), threading.Event()

    def slowly() -> Opened:
        begun.set()
        assert not threading.Event().wait(0.3)
        return con

    with ctrl_c(begun.is_set):
        sandboxed(slowly, tmp_path)
    assert con.closed and not query_threads()


class Long:
    """A connection whose query goes on until it was asked to stop `stubborn` times."""

    def __init__(self, stubborn: int = 1) -> None:
        self.left, self.running, self.closed = stubborn, False, False
        self.asked = threading.Semaphore(0)

    def execute(self, sql: str, /, *parameters: Any) -> Long:
        self.running = True
        while self.left:
            self.asked.acquire()
            self.left -= 1
        self.running = False
        raise RuntimeError("INTERRUPT Error: Interrupted!")

    def interrupt(self) -> None:
        self.asked.release()

    def close(self) -> None:
        assert not self.running  # DuckDB frees what the query is at
        self.closed = True


def query_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name.startswith("toft-duckdb") and t.is_alive()]


@pytest.mark.parametrize(("presses", "apart"), [(1, 0), (3, 0.02), (100, 0.001)])
def test_ctrl_c_stops_a_query_however_often_it_is_pressed(presses, apart):
    con = Long(stubborn=6)
    with contextlib.closing(Stoppable(con)) as stoppable:
        with ctrl_c(lambda: con.running, presses, apart):
            stoppable.execute("SELECT 1")
        assert not con.running  # nothing is left at work, whatever comes next
    assert con.closed and not query_threads()  # its own has ended, not only been told to


def test_a_query_is_over_before_a_call_that_is_told_to_stop_ends():
    """From another thread, as a page's Cancel comes: no signal reaches the one that waits."""
    con, told, ended = Long(stubborn=6), threading.Event(), []

    def call() -> None:
        with stopped_by(told), contextlib.closing(Stoppable(con)) as stoppable:
            try:
                stoppable.execute("SELECT 1")
            except KeyboardInterrupt:
                ended.append(con.running)

    asks = threading.Thread(target=call, daemon=True)
    asks.start()
    while not con.running:
        assert asks.is_alive()
    told.set()
    asks.join(30)
    assert ended == [False] and con.closed and not query_threads()


PRESSED_AT_EVERY_STEP = """
import faulthandler, itertools, sys, threading
from toft.core import sql
from toft.testing import ctrl_c_at

faulthandler.dump_traceback_later(100, exit=True)  # when it hangs, say where

class Long:
    def __init__(self):
        self.running, self.asked = False, threading.Semaphore(0)

    def execute(self, sql):
        self.running = True
        self.asked.acquire()  # until it is interrupted
        self.running = False
        raise RuntimeError("INTERRUPT Error: Interrupted!")

    def interrupt(self):
        self.asked.release()

    def close(self):
        assert not self.running

sql._LOOK_S = 0.01  # so that one wait after another begins soon
again, places = sys.argv[1] == "again", []
for step in range(70):  # more than one wait has
    con, left = Long(), itertools.count()
    held = sql.Stoppable(con)

    def at():
        if not con.running:
            return False
        taken = next(left)
        return taken >= step if again else taken == step

    with ctrl_c_at(at, threading) as got:
        held.execute("SELECT 1")
    assert got.stopped and not con.running, got.pressed
    held.close()
    places.append(got.pressed[0])
print(*{place.split()[-1] for place in places if place.startswith("threading.py:")})
"""


@pytest.mark.parametrize("presses", ["one", "again"])
def test_ctrl_c_at_any_step_of_the_wait_for_a_query_stops_it(presses):
    """Also in Python's own `threading`, whose locks it must not leave taken: then the query's
    thread and the main one wait for each other for good, and hear no Ctrl-C. So this is a
    process of its own, which can be ended."""
    done = subprocess.run(
        [sys.executable, "-c", PRESSED_AT_EVERY_STEP, presses],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert {"__enter__", "_release_save", "wait"} <= set(done.stdout.split())


class Answers(FakeCursor):
    """A connection that is its own cursor, as DuckDB's is."""

    def __init__(self) -> None:
        super().__init__([(1,), (2,)], ["n"])
        self.ran: list[tuple[Any, ...]] = []
        self.closed = False

    def execute(self, sql: str, /, *parameters: Any) -> Answers:
        if self.closed:
            raise ValueError("the connection is closed")
        self.ran.append((sql, *parameters))
        return self

    def close(self) -> None:
        self.closed = True


def test_a_stoppable_connection_answers_as_its_own_does():
    con = Answers()

    def fails(raw: Any) -> None:
        raise ValueError(f"{raw is con}: its own error")

    with contextlib.closing(Stoppable(con)) as stoppable:
        cursor = stoppable.execute("SELECT ?", [2])
        assert [column[0] for column in cursor.description] == ["n"]
        assert cursor.fetchall() == [(1,), (2,)]
        with pytest.raises(ValueError, match="True: its own error"):
            stoppable.run(fails)
        stoppable.execute("SELECT 1")  # which goes on after it
    assert con.ran == [("SELECT ?", [2]), ("SELECT 1",)] and con.closed
    with pytest.raises(ValueError, match="closed"):  # as its own does, and at once
        stoppable.execute("SELECT 1")
    stoppable.close()  # again: nothing


def test_the_thread_of_a_closed_connection_is_over():
    """Else a caller that looks right after finds DuckDB still there, now and then."""
    before = query_threads()
    for _ in range(500):  # a thread that nobody waits for is seen in some of them
        Stoppable(Answers()).close()
        assert query_threads() == before


@contextlib.contextmanager
def threads_end_slowly(until: threading.Event) -> Iterator[None]:
    """A thread that begins in the block is held when its work is done, until `until` is set or
    for a second: as on a machine that has better things to do."""

    def at(frame: FrameType, event: str, _arg: Any) -> None:
        if event == "return" and frame.f_code is threading.Thread.run.__code__:
            until.wait(1)

    threading.setprofile(at)
    try:
        yield
    finally:
        threading.setprofile(None)


def test_a_connection_that_is_closed_leaves_no_thread():
    with threads_end_slowly(threading.Event()):
        stoppable = Stoppable(Answers())
        stoppable.close()
        assert not query_threads()


def test_ctrl_c_as_a_connection_s_thread_starts_leaves_no_thread(monkeypatch):
    """Nobody has the connection yet, so nobody else can end its thread or wait for that."""
    start = threading.Thread.start

    def pressed(thread: threading.Thread) -> None:
        start(thread)
        raise KeyboardInterrupt

    before = query_threads()
    monkeypatch.setattr(threading.Thread, "start", pressed)
    with threads_end_slowly(threading.Event()):
        with pytest.raises(KeyboardInterrupt):
            Stoppable(Answers())
        assert query_threads() == before


@pytest.mark.parametrize(
    ("platform", "sizes"), [("win32", [8 * 2**20, 0]), ("linux", [8 * 2**20, 0]), ("darwin", [])]
)
def test_a_connection_s_thread_has_8_mb_and_on_macos_the_16_that_python_gives(
    monkeypatch, platform, sizes
):
    """And the threads of others start as they did."""
    asked: list[int] = []

    def stack_size(size: int = 0) -> int:
        asked.append(size)
        return 0

    monkeypatch.setattr(threading, "stack_size", stack_size)
    monkeypatch.setattr(sys, "platform", platform)
    Stoppable(Answers()).close()
    assert asked == sizes


def test_a_connection_whose_thread_can_t_start_says_so(monkeypatch):
    """Not that it can't wait for a thread that never began."""

    def fails(_thread: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", fails)
    with pytest.raises(RuntimeError, match="can't start new thread"):
        Stoppable(Answers())


@pytest.mark.parametrize("presses", [1, 2])
def test_ctrl_c_at_any_step_of_opening_a_connection_leaves_no_thread_for_good(presses, tmp_path):
    """Also before whoever opens it could keep it: nobody can close it then, so its thread ends
    when it is dropped."""
    for step in itertools.count():
        steps = itertools.count()
        with ctrl_c_at(lambda steps=steps, step=step: 0 <= next(steps) - step < presses) as got:
            sandboxed(Opened, tmp_path).close()
        if query_threads():
            gc.collect()  # what the press raised can hold it in a cycle
        for thread in query_threads():
            thread.join(10)
        assert not query_threads(), got.pressed
        if not got.pressed:
            break
    assert step > 20


def test_ctrl_c_while_it_closes_leaves_no_thread_and_no_open_connection():
    """At each step of it, and at all that come after: it has not begun, or it is done."""
    done: list[bool] = []
    for step in itertools.count():
        steps, con = itertools.count(), Answers()
        stoppable = Stoppable(con)
        with ctrl_c_at(lambda steps=steps, step=step: next(steps) >= step) as got:
            stoppable.close()
        assert got.stopped == bool(got.pressed)
        done.append(not query_threads())
        assert con.closed == done[-1], got.pressed
        stoppable.close()
        if not got.pressed:
            break
    assert done.count(True) > 5 and done == sorted(done)


def test_a_connection_is_closed_on_its_own_thread_too():
    """Where Python drops it: the thread can't wait for itself."""
    con = Answers()
    stoppable = Stoppable(con)
    stoppable.run(lambda _: stoppable.close())
    assert con.closed
    for thread in query_threads():
        thread.join(10)
    assert not query_threads()


def test_what_a_stoppable_connection_runs_may_use_it(tmp_path):
    """DuckDB's thread can be where Python drops a query nobody reads on: it is closed there."""
    with contextlib.closing(Stoppable(Answers())) as stoppable:
        assert stoppable.run(lambda _: stoppable.execute("SELECT ?", [2]).fetchall()) == [
            (1,),
            (2,),
        ]


def test_a_json_path_error_keeps_no_part_of_the_path():
    """DuckDB gives the path from where it can't read it."""
    exc = BinderException(f"Binder Error: JSON path error near '.[{SENTINEL}'")
    e = sql_error(exc, f"SELECT json_extract(note, '$.[{SENTINEL}')")
    assert e.message == "Binder Error: JSON path error" and SENTINEL not in e.hint


LEFT_OUT = " (... is a text of the query's, which is not kept)"


@pytest.mark.parametrize(
    ("sql", "said", "kept"),
    [
        ("SELECT s['p w!d'] FROM t", 'find key "p w!d" in struct', 'find key "..." in struct'),
        ("SELECT s['O''Brien'] FROM t", "with name O'Brien does", "with name ... does"),
        ("SELECT s[E'O\\'Brien'] FROM t", 'key "O\'Brien" in', 'key "..." in'),
        ("SELECT s[$$it's$$] FROM t", 'key "it\'s" in', 'key "..." in'),
        ("SELECT s[$x$a $$ b$x$] FROM t", 'key "a $$ b" in', 'key "..." in'),
        (
            "SELECT s['Blue'] FROM t",
            "Collation with name blue does",
            "Collation with name ... does",
        ),
        # a part of one, and one with its quotes
        (
            """SELECT f(n, '{"a": "Blue7"}')""",
            "Type with name Blue7 does",
            "Type with name ... does",
        ),
        ("SELECT f('(Blue7')", 'regex "(Blue7": missing ): (Blue7', 'regex "...": missing ): ...'),
        ("SELECT * FROM t SAMPLE 'Blue7'", "near \"'Blue7'\"", "near \"'...'\""),
        ("SELECT * FROM 'Blue7.xyz'", "name Blue7.xyz does", "name ... does"),
        ("SELECT 'Blue7", 'near "\'Blue7"', 'near "\'..."'),  # left open
        # an apostrophe that opens no text: in a comment, one in another, and in a name
        ("SELECT /* it's */ s['Blue7']", 'key "Blue7" in', 'key "..." in'),
        ("SELECT /* a /* b */ it's */ s['Blue7']", 'key "Blue7" in', 'key "..." in'),
        ("SELECT -- it's\n s['Blue7']", 'key "Blue7" in', 'key "..." in'),
        ("""SELECT "it's", s['Blue7']""", 'key "Blue7" in', 'key "..." in'),
        (
            "SELECT row(1, 2)[987654]",
            "index 987654 for a struct of 2",
            "index ... for a struct of 2",
        ),
    ],
)
def test_a_text_of_the_query_s_that_duckdb_repeats_is_left_out(sql, said, kept):
    e = sql_error(BinderException(f"Binder Error: {said}\n\nLINE 1: {sql}"), sql)
    assert e.message == f"Binder Error: {kept}{LEFT_OUT}"


@pytest.mark.parametrize(
    ("sql", "said"),
    [
        # what the query writes as a name, though a text is the same
        ("SELECT amout FROM t WHERE n = 'amout'", 'column "amout" not found'),
        ("SELECT \"am out\" FROM t WHERE n = 'out'", 'column "am out" not found'),
        (
            "SELECT * FROM sales.ordrs",
            'Table with name ordrs does not exist! Did you mean "orders"?',
        ),
        # a word that only holds one, or is held by one
        ("SELECT amt FROM t WHERE n = 'am'", 'column "amt" not found'),
        ("SELECT f(n) FROM t WHERE n = 'a cat'", "f(n) needs an argument"),
        ("SELECT s[1] FROM t LIMIT 20", "expected 20 or 1"),
    ],
)
def test_what_says_what_to_fix_is_kept(sql, said):
    assert sql_error(CatalogException(said), sql).message == said


def test_a_bound_value_that_duckdb_repeats_is_left_out():
    """DuckDB binds a statement again once it has the values."""
    exc = BinderException('Binder Error: could not find "Blue7", 987654 or x1 (NULL, true, 12)')
    e = sql_error(exc, "SELECT s[$a] FROM t", ["Blue7", 987654, ["x1"], None, True, 12])
    assert e.message == 'Binder Error: could not find "...", ... or ... (NULL, true, 12)' + LEFT_OUT


def test_no_allowed_folder_and_no_file_are_empty_lists(tmp_path):
    got = sandbox_statements([], tmp_path)
    assert "SET allowed_directories = []" in got and "SET allowed_paths = []" in got


def test_no_temp_folder_is_no_spill_file_and_no_home():
    """What a DuckDB that may write no file is given: with none of these set, it would spill
    beside the user's work and read their own folders."""
    got = sandbox_statements([], None)
    for setting in ("temp_directory", "secret_directory", "home_directory"):
        assert f"SET {setting} = ''" in got
    assert got[-2:] == sandbox_statements([], Path("/t"))[-2:]  # and locked in as ever


def test_ident_and_literal_quote_a_name_and_text_doubling_their_quote():
    """The one quoting of each: dsl, the rule engine and dataset's DuckDB all use them."""
    assert ident('my "col"') == '"my ""col"""'
    assert literal("O'Brien's") == "'O''Brien''s'"


LEFT_OPEN = """
from toft.core.sql import Stoppable

class Answers:
    def execute(self, sql):
        return self

    def fetchone(self):
        return 1

    def interrupt(self):
        pass

    def close(self):
        print("closed", flush=True)

def rows(con):
    try:
        while True:
            yield con.execute("SELECT 1").fetchone()
    finally:
        print("left", con.fetchone(), flush=True)
        con.close()

held = rows(Stoppable(Answers()))
print("read", next(held), flush=True)
"""


def test_a_script_that_ends_with_a_query_left_open_ends():
    """Python has stopped the connection's thread by the time it drops the query, so what ends
    one is done where it is asked for: nothing would ever answer it."""
    done = subprocess.run(
        [sys.executable, "-c", LEFT_OPEN], capture_output=True, text=True, timeout=60
    )
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.split("\n")[:3] == ["read 1", "left 1", "closed"]


# -- numbers of several types -----------------------------------------------------------------


def fails(one: Value, other: Value | str) -> str:
    return "error('told')"


@pytest.mark.parametrize(
    ("types", "one", "loses"),
    [
        # as many digits before the point as any, and as many after it: 38 hold them or don't
        (["DECIMAL(12,4)", "DECIMAL(18,2)"], "DECIMAL(20,4)", False),
        (["DECIMAL(12,4)", "DECIMAL(38,2)"], "DECIMAL(38,4)", True),
        (["DECIMAL(38,0)", "DECIMAL(10,2)"], "DECIMAL(38,2)", True),
        (["INTEGER", "DECIMAL(12,4)"], "DECIMAL(14,4)", False),
        (["BIGINT", "DECIMAL(38,30)"], "DECIMAL(38,30)", True),
        # a DOUBLE keeps 15 digits for sure, and a FLOAT 6
        (["INTEGER", "DOUBLE"], "DOUBLE", False),
        (["BIGINT", "DOUBLE"], "DOUBLE", True),
        (["DECIMAL(15,2)", "DOUBLE"], "DOUBLE", False),
        (["DECIMAL(16,2)", "DOUBLE"], "DOUBLE", True),
        (["SMALLINT", "FLOAT"], "DOUBLE", False),
        (["INTEGER", "FLOAT"], "DOUBLE", True),
        (["FLOAT", "DOUBLE"], "DOUBLE", False),
        (["DECIMAL(38,2)", "DECIMAL(38,2)"], "DECIMAL(38,2)", False),
    ],
)
def test_the_one_type_of_several_and_whether_duckdb_s_own_may_round(types, one, loses):
    for order in (types, types[::-1]):
        assert one_type(order) == one
        assert loses_digits(Value("x", type_) for type_ in order) is loses


def test_whole_numbers_and_what_is_no_number_lose_nothing():
    for types in (["BIGINT", "UTINYINT"], ["DATE", "TIMESTAMP"], ["VARCHAR", "DATE"], ["BOOLEAN"]):
        assert not loses_digits(Value("x", type_) for type_ in types)
    assert loses_digits([Value("x", "VARCHAR"), Value("y", "INTEGER")])  # '2.5' beside 2


@pytest.mark.parametrize(
    ("number", "type_", "digits"),
    [
        (5, "INTEGER", "DECIMAL(1,0)"),
        (-5000000000, "BIGINT", "DECIMAL(10,0)"),
        (2**63 - 1, "BIGINT", "DECIMAL(19,0)"),
        (-(2**63), "BIGINT", "DECIMAL(19,0)"),  # one more below 0 than above
        (2**63, "HUGEINT", "DECIMAL(19,0)"),
        (2**100, "HUGEINT", "DECIMAL(31,0)"),
        (1.25, "DECIMAL(3,2)", "DECIMAL(3,2)"),
        (0.1, "DECIMAL(2,1)", "DECIMAL(2,1)"),
        (1e-20, "DOUBLE", "DOUBLE"),
        (2**130, "DOUBLE", "DOUBLE"),
    ],
)
def test_a_number_somebody_wrote_has_the_digits_it_is_written_with(number, type_, digits):
    value = number_value("n", number)
    assert (value.type, value.digits, value.given) == (type_, digits, True)


@pytest.mark.parametrize(
    ("number", "type_"),
    [
        (2**63 - 1, None),
        (-(2**63), None),
        (2**63, "DECIMAL(19,0)"),
        (-(2**63) - 1, "DECIMAL(19,0)"),
        (10**38 - 1, "DECIMAL(38,0)"),
        (10**38, None),  # of 39 digits: what DuckDB makes of it stays
        (-(10**38), None),
        (True, None),
        (1e30, None),
    ],
)
def test_a_whole_number_past_64_bits_is_read_as_a_decimal_of_its_digits(number, type_):
    assert wide_type(number) == type_


def test_a_comparison_that_loses_nothing_is_the_plain_one():
    small, wide = Value("a", "DECIMAL(12,4)"), Value("b", "DECIMAL(18,2)")
    assert compared(small, "<", wide, fails) == "a < b"
    assert among(small, [wide, Value("5", "INTEGER")], fails) == "a IN (b, 5)"
    assert in_one_type([small, wide], fails) == ["a", "b"]


def test_values_made_one_type_name_the_one_that_may_not_fit_it():
    price, total = Value("a", "DECIMAL(12,4)"), Value("b", "DECIMAL(38,2)")
    sqls = in_one_type([price, total], lambda value, to: f"error('{value.sql} {to}')")
    assert sqls[0] == "CAST(a AS DECIMAL(38,4))"  # each of them fits
    assert "error('b DECIMAL(38,4)')" in sqls[1]


def test_a_boolean_and_a_null_go_with_numbers_that_may_lose_digits():
    for with_any in ("BOOLEAN", '"NULL"'):
        for of in ("", "[]"):
            types = [f"{with_any}{of}", f"BIGINT{of}", f"DOUBLE{of}"]
            assert loses_digits(Value("x", type_) for type_ in types)
            assert not loses_digits(Value("x", type_) for type_ in types[:2])
    _, whole, _ = in_one_type([Value(n, t) for n, t in zip("abc", types, strict=True)], fails)
    assert "TRY_CAST(CAST(_in0 AS VARCHAR) AS DOUBLE)" in whole and "'told'" in whole
    assert fitted("a", '"NULL"', "DOUBLE", "error('told')") == "CAST(a AS DOUBLE)"


def test_what_a_struct_holds_becomes_one_type_field_by_field():
    one, other = (
        Value("a", "STRUCT(n INTEGER, m BIGINT)"),
        Value("b", 'STRUCT("M" DOUBLE, N BIGINT)'),
    )
    first, second = in_one_type([one, other], fails)
    assert "\"n\" := CAST(TRY_CAST(struct_extract(_in0, 'n') AS BIGINT) AS BIGINT)" in first
    assert second == 'CAST(b AS STRUCT("n" BIGINT, "m" DOUBLE))'  # each number of it fits


def test_types_that_do_not_go_together_are_left_to_duckdb():
    assert not loses_digits([
        Value("a", "MAP(BIGINT, BIGINT)"), Value("b", 'STRUCT("key" DOUBLE, "value" BIGINT)')
    ])  # fmt: skip
    number = Value("a", "DOUBLE")
    for type_ in (
        "BIGINT[]",
        "STRUCT(x BIGINT)",
        "STRUCT(x BIGINT, y BIGINT)",
        "MAP(BIGINT, BIGINT)",
    ):
        assert not loses_digits([Value("b", type_), number])
        assert compared(Value("b", type_), "=", number, fails) == "b = a"
        assert in_one_type([Value("b", type_), number], fails) == ["b", "a"]


def test_the_type_of_a_list_s_items():
    assert item_of("DECIMAL(12,4)[]") == "DECIMAL(12,4)"
    assert item_of("BIGINT[3]") == "BIGINT"
    assert item_of("BIGINT[][]") == "BIGINT[]"
    assert item_of("BIGINT") is None
