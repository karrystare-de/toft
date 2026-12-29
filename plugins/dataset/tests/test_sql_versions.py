"""A statement that names an older version of a lake table (ticket 124): `sales."orders@3"`, in
`dataset.fetch_*(sql=...)`, which the console's Scratch page runs too.

What must never happen: a statement that says version 3 reads another one. So the version is a part
of the name that the statement writes, a view of that name reads that version alone, and one that
can't be read refuses the statement and is no warning.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import deltalake
import duckdb
import pyarrow as pa
import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import HISTORY_TEXT_MAX
from toft.testing import folder_link
from toft_dataset.handlers import History
from toft_dataset.types.delta import commits, tables

from .conftest import error, lake_folder, ok, orders, with_ids, write
from .test_sql import sql, with_lakes

WINDOWS = sys.platform == "win32"


@pytest.fixture
def lakes(s):
    """sales.orders with ids 0 and 1 in version 0, one more in 1, and three others in 2."""
    with_lakes(s)
    ok(write(s, "sales.orders", with_ids(2), mode="append"))
    ok(write(s, "sales.orders", with_ids(7, 8, 9), mode="overwrite"))
    return s


def ids(s, query: str) -> list[int]:
    return sorted(row["id"] for row in ok(sql(s, query)).value.to_pylist())


def test_a_statement_reads_the_version_it_names(lakes):
    for query, found in (
        ('SELECT id FROM sales."orders@0"', [0, 1]),
        ('SELECT id FROM "sales"."orders@1" WHERE id > 0', [1, 2]),
        ('SELECT id FROM sales."orders@2"', [7, 8, 9]),
        ('FROM sales."orders@1" SELECT id', [0, 1, 2]),
        ('SELECT id FROM sales."orders"', [7, 8, 9]),
        # a name is found in any case, as DuckDB finds every other
        ('SELECT id FROM SALES."Orders@0"', [0, 1]),
        # as in `toft dataset fetch-all sales.orders@01`
        ('SELECT id FROM sales."orders@01"', [0, 1, 2]),
        ('WITH old AS (SELECT id FROM sales."orders@0") SELECT id FROM old', [0, 1]),
        ('SELECT id FROM (SELECT 1 AS id) WHERE id IN (SELECT id FROM sales."orders@0")', [1]),
        ('SELECT o.id FROM crm.customer c JOIN sales."orders@0" o USING (id)', [0, 1]),
    ):
        assert ids(lakes, query) == found, query


def test_the_report_says_which_versions_were_read(lakes):
    res = ok(sql(lakes, 'SELECT id FROM sales."orders@1" EXCEPT SELECT id FROM sales."orders@0"'))
    assert res.value.to_pylist() == [{"id": 2}]
    assert res.report["versions"] == {"sales.orders@0": 0, "sales.orders@1": 1}
    assert res.report["strictest_lake"] == "crm"  # as strict as without a version
    newest = {"crm.customer": 0, "sales.orders": 2}
    assert ok(sql(lakes, "SHOW TABLES")).report["versions"] == newest
    assert ok(sql(lakes, "SELECT 1")).report["versions"] == {}
    written = ok(sql(lakes, 'SELECT 1 FROM "SALES"."Orders@01"')).report["versions"]
    assert written == {"sales.orders@1": 1}


def test_the_report_and_the_run_say_what_the_statement_read(lakes):
    """`sales.orders` is another version tomorrow, and the statement doesn't say which it was."""

    def run_of(res) -> dict:
        return dict(ok(lakes.dispatch("runs.show", run_id=res.run_id)).report["result"]["report"])

    query = 'SELECT id FROM Sales."orders@01" EXCEPT SELECT id FROM sales.ORDERS'
    res = ok(sql(lakes, query))
    assert res.report["read"] == "sales.orders@2 (the newest then), sales.orders@1"
    assert run_of(res) == {"read": res.report["read"]}
    for query, read in (
        ("SELECT 1", None),
        ("WITH orders AS (SELECT 1 AS id) SELECT * FROM orders", None),
        ("SELECT 1 FROM crm.customer, crm.customer c", "crm.customer@0 (the newest then)"),
        ('FROM sales."orders@2"', "sales.orders@2"),
    ):
        assert ok(sql(lakes, query)).report.get("read") == read, query


def test_an_open_cursor_says_what_it_reads(lakes):
    opened = ok(lakes.dispatch("dataset.fetch_many", sql="SELECT id FROM sales.orders", size=1))
    assert opened.report["done"] is False
    assert opened.report["read"] == "sales.orders@2 (the newest then)"
    ok(write(lakes, "sales.orders", with_ids(1), mode="overwrite"))
    assert ok(lakes.close_cursor(opened.run_id)).report["read"] == opened.report["read"]


def test_what_was_read_is_never_too_long_for_a_run_s_history(lakes):
    names = [f"sales.a_table_with_a_long_name_{n}" for n in range(12)]
    for name in names:
        ok(write(lakes, name, with_ids(1)))
    read = ok(sql(lakes, f"SELECT 1 FROM {', '.join(names)}")).report["read"]
    assert len(read) <= HISTORY_TEXT_MAX
    assert read.startswith(f"{names[0]}@0 (the newest then), ") and read.endswith("and 9 more")


def test_what_two_versions_differ_in(lakes):
    ok(write(lakes, "sales.orders", with_ids(0, 1, 2, 3), mode="overwrite"))  # version 3
    assert ids(lakes, 'SELECT id FROM sales.orders EXCEPT SELECT id FROM sales."orders@1"') == [3]
    assert ids(lakes, 'SELECT id FROM sales."orders@1" EXCEPT SELECT id FROM sales.orders') == []


@pytest.mark.parametrize(
    ("query", "code", "category", "says", "hint", "place"),
    [
        (
            'SELECT id\nFROM sales."orders@9"',
            "TABLE_VERSION_NOT_FOUND",
            ErrorCategory.NOT_FOUND,
            "line 2: sales.orders has no version 9: its newest is 2",
            'Read "sales"."orders@2" or an older one',
            (2, 6, 16),
        ),
        (  # as any other unknown table: a name in quotes is not said, which may be a value
            'SELECT 1,\n(SELECT count(*) FROM sales."ordes@1")',
            "NO_SUCH_TABLE",
            ErrorCategory.INVALID_INPUT,
            "line 2: there is no such table or view",
            'Did you mean "sales"."orders@1"?',
            (2, 23, 15),
        ),
        (
            'SELECT id FROM sales."orders@x"',
            "TABLE_VERSION_INVALID",
            ErrorCategory.INVALID_INPUT,
            "line 1: the version after @ in 'sales.orders' is not a whole number",
            '"sales"."orders@3"',
            (1, 16, 16),
        ),
        (
            'SELECT id FROM sales."orders@"',
            "TABLE_VERSION_INVALID",
            ErrorCategory.INVALID_INPUT,
            "line 1: the version after @",
            '"sales"."orders@3"',
            (1, 16, 15),
        ),
    ],
)
def test_a_version_that_is_not_there_refuses_the_statement(
    lakes, query, code, category, says, hint, place
):
    res = sql(lakes, query)
    e = error(res)
    assert (e.code, e.category) == (code, category), e
    assert e.message.startswith(says) and hint in e.hint, e
    assert (e.at.line, e.at.column, e.at.length) == place
    assert res.value is None and not res.warnings  # it is no table that is left out


def test_a_version_whose_files_or_log_are_gone_refuses_the_statement(lakes):
    for data in _files(lakes, 0):  # as a vacuum leaves it
        data.unlink()
    for version in (0, 1):  # version 1 is made of them too
        res = sql(lakes, f'SELECT id\nFROM sales."orders@{version}"')
        e = error(res)
        assert e.code == "TABLE_UNREADABLE" and e.message.startswith("line 2: "), e
        assert not res.warnings
    log = lake_folder(lakes) / "orders" / "_delta_log" / "00000000000000000001.json"
    log.rename(log.with_suffix(".gone"))
    e = error(sql(lakes, 'SELECT id\nFROM sales."orders@1"'))
    assert e.message.startswith("line 2: ") and e.code.startswith("TABLE_"), e


def test_a_damaged_file_of_a_version_is_told_as_that_table_s(lakes):
    """It has the size that its log says, so only the read finds out: DuckDB says a name of its own
    for what it reads, and not whose it is."""
    for data in _files(lakes, 0):
        data.write_bytes(b"x" * data.stat().st_size)
    e = error(sql(lakes, 'SELECT sum(id) FROM sales."orders@0"'))
    assert e.code == "TABLE_UNREADABLE" and "sales.orders (version 0)" in e.message, e
    assert ids(lakes, "SELECT id FROM sales.orders") == [7, 8, 9]


def _files(s, version: int) -> list[Path]:
    folder = lake_folder(s) / "orders"
    return [Path(f) for f in deltalake.DeltaTable(folder, version=version).file_uris()]


def test_an_older_version_is_read_when_the_newest_is_damaged(lakes):
    for data in _files(lakes, 2):
        data.unlink()
    res = ok(sql(lakes, 'SELECT id FROM sales."orders@0"'))
    assert res.warnings == () and res.report["versions"] == {"sales.orders@0": 0}
    newest = sql(lakes, "SELECT id FROM sales.orders")
    assert error(newest).code == "NO_SUCH_TABLE"
    assert [w.code for w in newest.warnings] == ["TABLE_SKIPPED"]


@pytest.fixture
def opened(monkeypatch) -> list[tuple[str, int | None]]:
    """Each table that is opened, and at which version, as it happens."""
    opened, real = [], tables.open_table

    def noted(found):
        opened.append((found.ref.name, found.ref.version))
        return real(found)

    monkeypatch.setattr(tables, "open_table", noted)
    return opened


def test_a_version_that_can_not_be_read_is_told_before_any_other_table_is_opened(lakes, opened):
    """A level may have a thousand tables, and to open them all takes many seconds."""
    assert error(sql(lakes, 'SELECT id FROM sales."orders@9"')).code == "TABLE_VERSION_NOT_FOUND"
    assert opened == [("sales.orders", 9)]


ORDERS, CUSTOMER = ("sales.orders", None), ("crm.customer", None)


@pytest.mark.parametrize(
    ("query", "read"),
    [
        ("SELECT id FROM sales.orders", [ORDERS]),
        ('SELECT id FROM "SALES".Orders o JOIN crm.customer c USING (id)', [CUSTOMER, ORDERS]),
        ("SELECT (SELECT count(*) FROM crm.customer) AS n", [CUSTOMER]),
        ("DESCRIBE sales.orders", [ORDERS]),
        ("SUMMARIZE SELECT id FROM sales.orders", [ORDERS]),
        ("PIVOT sales.orders ON id IN (1, 2) USING count(*)", [ORDERS]),
        ("SELECT 1 AS id", []),
        ("SELECT * FROM range(3), unnest([1, 2]), generate_series(1, 2)", []),
        ('SELECT \'sales."orders@0"\' AS "orders@0" -- sales."orders@1"', []),
        # one of its own: a query's own names come first, as for any other table
        ('WITH "orders@9" AS (SELECT 1 AS id) SELECT id FROM "orders@9"', []),
        ("WITH a AS (SELECT 1 AS id), b AS (FROM a) SELECT * FROM b, sales.orders", [ORDERS]),
        ('SELECT sales."orders@9" FROM (SELECT 1 AS "orders@9") sales', []),
        (
            'SELECT a.id FROM sales."orders@1" a, SALES."ORDERS@1" b, sales."orders@01" c',
            [("sales.orders", 1)] * 2,  # by the name it is written with
        ),
    ],
)
def test_only_the_tables_that_a_statement_names_are_opened(lakes, opened, query, read):
    """A level may have a thousand tables, and each takes some 10 ms to open."""
    versions = ok(sql(lakes, query)).report["versions"]
    assert sorted(opened, key=str) == read, query
    assert set(versions) == {n if at is None else f"{n}@{at}" for n, at in read}, query


@pytest.mark.parametrize(
    "query",
    [
        "SHOW TABLES",
        "SHOW ALL TABLES",
        "SELECT view_name FROM duckdb_views()",
        "SELECT * FROM duckdb_columns",
        "SELECT table_name FROM information_schema.tables",
        "SELECT name FROM sqlite_master",
        "SELECT count(*) AS n FROM query_table('sales.orders')",
        "SELECT * FROM query('SELECT count(*) AS n FROM sales.orders')",
    ],
)
def test_what_may_look_at_any_table_opens_every_one(lakes, opened, query):
    """What DuckDB lists, or reads by a name in a text: toft can't tell which tables it needs."""
    done = sql(lakes, query)
    assert sorted(opened) == [CUSTOMER, ORDERS], done
    if done.status == "success":
        assert set(done.report["versions"]) == {"crm.customer", "sales.orders"}


@pytest.mark.parametrize(
    ("query", "code"),
    [
        ("SELECT id\nFROM sales.orders@1", "SQL_NOT_READ"),
        ('SELECT id\nFROM "sales"."orders"@1', "SQL_NOT_READ"),
        ("SELECT id\nFROM orders@1", "SQL_NOT_READ"),
        ('SELECT id\nFROM "sales.orders@1"', "NO_SUCH_TABLE"),
        ('SELECT id\nFROM "orders@1"', "NO_SUCH_TABLE"),
        ('SELECT id\nFROM sale."orders@1"', "NO_SUCH_TABLE"),
        ("SELECT id\nFROM query_table('sales.orders@1')", "NO_SUCH_TABLE"),
    ],
)
def test_a_version_written_another_way_says_how_it_is_written(lakes, query, code):
    """The other ways a person may try, the CLI's own name of a version above all, never read
    the newest: they are refused, and the hint has the name to write."""
    e = error(sql(lakes, query))
    assert e.code == code and '"orders@1"' in e.hint and "sales" in e.hint, e


def test_what_a_shell_that_drops_the_quotes_sent_says_how_to_keep_them(lakes):
    """Windows PowerShell 5.1 sends `'... sales."orders@1"'` without its inner quotes: a hint that
    has only the name as it was typed sends its reader round in a circle."""
    e = error(sql(lakes, "select * from sales.orders@1 where id = 7"))
    assert '"sales"."orders@1"' in e.hint and "Windows PowerShell 5.1" in e.hint
    assert '\\"sales\\".\\"orders@1\\"' in e.hint


@pytest.mark.parametrize(
    ("written", "meant"),
    [
        ('sales."orders @0"', '"sales"."orders@0"'),
        ("sales.ordes", '"sales"."orders"'),
        ('sale."orders@1"', '"sales"."orders@1"'),
        ('SALES."Ordes@1"', '"sales"."orders@1"'),
        ("sales.customer", '"crm"."customer"'),  # there is none like it in sales
        ("ordes", '"crm"."orders"'),  # no lake is written: the first, by alias
    ],
)
def test_the_hint_stays_in_the_lake_that_was_typed(lakes, written, meant):
    ok(write(lakes, "crm.orders", with_ids(1)))
    e = error(sql(lakes, f"SELECT id FROM {written}"))
    assert e.code == "NO_SUCH_TABLE" and e.hint.startswith(f"Did you mean {meant}? "), e


def test_the_at_of_other_databases_is_refused_with_the_name_to_write(lakes):
    for travel in ("VERSION => 1", "TIMESTAMP => now()"):
        e = error(sql(lakes, f"SELECT id FROM sales.orders AT ({travel})"))
        assert e.code == "SQL_ERROR" and "`AT`" in e.message, e
        assert '"sales"."orders@3"' in e.hint


def test_no_value_is_said_of_a_name_that_holds_one(lakes):
    """What stands in quotes may be a value that a person put there by mistake."""
    for query in (
        'SELECT id FROM sales."Bình ROW-1@3"',
        'SELECT id FROM "Bình ROW-1"@3',
        'SELECT id FROM sales."orders@Bình ROW-1"',
        "SELECT id FROM sales.orders@3 WHERE note = 'Bình ROW-1'",
    ):
        e = error(sql(lakes, query))
        assert "ROW-1" not in e.message + e.hint, (query, e)
    token = "ghp_" + "aB3" * 12  # it is a plain word, and no name
    e = error(sql(lakes, f"SELECT id FROM sales.{token}@3"))
    assert token.casefold() not in f"{e.message}{e.hint}".casefold(), e


def test_a_table_whose_name_is_a_word_of_sql_or_has_a_dash(s):
    for name in ("order", "web-orders"):
        ok(write(s, f"sales.{name}", orders(1)))
        ok(write(s, f"sales.{name}", orders(2)))
        assert ids(s, f'SELECT id FROM sales."{name}@0"') == [0]


def test_a_link_to_a_table_has_no_versions(lakes):
    from toft.testing import folder_link

    folder_link(lake_folder(lakes) / "copy", lake_folder(lakes) / "orders")
    e = error(sql(lakes, 'SELECT id FROM sales."copy@0"'))
    assert e.code == "TABLE_IS_LINK"


def test_a_query_of_a_version_streams_and_describes(lakes):
    query = 'SELECT id FROM sales."orders@1" ORDER BY id'
    opened = ok(lakes.dispatch("dataset.fetch_many", sql=query, size=2))
    assert opened.value.to_pylist() == [{"id": 0}, {"id": 1}]
    # what is written meanwhile is of no version that the statement names
    ok(write(lakes, "sales.orders", with_ids(50), mode="overwrite"))
    assert lakes.next_batch(opened.run_id).value.to_pylist() == [{"id": 2}]
    lakes.close_cursor(opened.run_id)
    described = ok(sql(lakes, 'DESCRIBE sales."orders@0"')).value.to_pylist()
    assert "id" in [row["column_name"] for row in described]


def test_the_help_names_the_form():
    from toft.core.params import describe

    from .test_sql import fetch_all_params

    help_ = {f.name: f.help for f in describe(fetch_all_params())}["sql"]
    assert 'sales."orders@3"' in help_


# -- which versions can still be read ----------------------------------------------------------


def readable(s, limit: int = 50) -> dict[int, bool | None]:
    listed = ok(s.dispatch("dataset.history", table="sales.orders", limit=limit)).report["versions"]
    return {one["version"]: one["readable"] for one in listed}


def test_history_says_which_versions_a_vacuum_left(lakes):
    assert readable(lakes) == {2: True, 1: True, 0: True}
    ok(write(lakes, "sales.orders", with_ids(10), mode="append"))  # version 3
    ok(write(lakes, "sales.orders", with_ids(11), mode="overwrite"))  # version 4
    deltalake.DeltaTable(lake_folder(lakes) / "orders").vacuum(
        retention_hours=0, enforce_retention_duration=False, dry_run=False
    )
    told = readable(lakes)
    assert told.pop(max(told)) is True  # a vacuum may add versions of its own, which change no row
    for version, whole in told.items():
        res = sql(lakes, f'SELECT id FROM sales."orders@{version}"')
        assert (not res.errors) is whole, (version, res.errors)
    assert told[0] is told[1] is told[2] is told[3] is False


def test_a_version_is_lost_with_a_file_that_a_later_one_let_go(lakes):
    (added,) = {*_files(lakes, 1)} - {*_files(lakes, 0)}
    added.unlink()
    assert readable(lakes) == {2: True, 1: False, 0: True}
    assert readable(lakes, limit=2) == {2: True, 1: False}
    assert ids(lakes, 'SELECT id FROM sales."orders@0"') == [0, 1]


def test_a_partition_whose_folder_is_written_otherwise_in_the_log_is_found(lakes):
    """A log writes a path as a URL has it: `p=H%C3%A0%20N%E1%BB%99i%201` is a folder's name."""
    folder = lake_folder(lakes) / "orders"
    shutil.rmtree(folder)
    for n in range(2):
        rows = pa.table({"p": ["Hà Nội 1", "a%20b", "x y"], "id": [n, n + 1, n + 2]})
        deltalake.write_deltalake(str(folder), rows, mode="overwrite", partition_by=["p"])
    assert "%" in (folder / "_delta_log" / "00000000000000000000.json").read_text("utf-8")
    assert readable(lakes) == {1: True, 0: True}
    assert ids(lakes, 'SELECT id FROM sales."orders@0"') == [0, 1, 2]
    for data in _files(lakes, 0):
        data.unlink()
    assert readable(lakes) == {1: True, 0: False}


def test_a_version_whose_folder_is_a_link_out_of_the_table_is_not_readable(lakes, tmp_path):
    """toft reads nothing there, so no page offers its rows."""
    folder = lake_folder(lakes) / "orders"
    shutil.rmtree(folder)
    for p in ("a", "b"):
        rows = pa.table({"p": [p], "id": [1]})
        deltalake.write_deltalake(str(folder), rows, mode="overwrite", partition_by=["p"])
    shutil.move(folder / "p=a", tmp_path / "away")
    folder_link(folder / "p=a", tmp_path / "away", "junction" if WINDOWS else "symlink")
    assert readable(lakes) == {1: True, 0: False}
    assert error(sql(lakes, 'SELECT id FROM sales."orders@0"')).code == "TABLE_UNREADABLE"


def test_a_version_that_the_log_can_not_make_any_more_is_not_readable(lakes):
    log = lake_folder(lakes) / "orders" / "_delta_log"
    deltalake.DeltaTable(lake_folder(lakes) / "orders").create_checkpoint()
    (log / "00000000000000000000.json").unlink()  # as a cleaned-up log is
    assert readable(lakes) == {2: True, 1: False}
    assert error(sql(lakes, 'SELECT 1 FROM sales."orders@1"')).code == "TABLE_VERSION_NOT_FOUND"


def test_an_entry_of_another_tool_tells_what_it_can(lakes):
    """What toft can't make out leaves a version unsaid, and the list whole."""
    entry = lake_folder(lakes) / "orders" / "_delta_log" / "00000000000000000002.json"
    text = entry.read_text("utf-8")
    entry.write_text(text.rstrip() + '\n{"unheard of":{"path":7}}\n', "utf-8")
    assert readable(lakes) == {2: True, 1: True, 0: True}
    entry.write_text(text.rstrip() + '\n{"remove":{"path"}}\n', "utf-8")
    told = lakes.dispatch("dataset.history", table="sales.orders")
    assert told.errors or {v["readable"] for v in told.report["versions"]} == {None}


@pytest.mark.parametrize(
    "refusal",
    [
        PermissionError(13, "in use"),
        ValueError("not JSON"),
        HandlerError(ErrorCategory.EXTERNAL, "TABLE_UNREADABLE", "an entry of the log", "-"),
    ],
    ids=lambda refusal: type(refusal).__name__,
)
def test_an_entry_that_can_not_be_looked_through_does_not_end_the_history(
    lakes, monkeypatch, refusal
):
    def refuse(entry: Path) -> None:
        raise refusal

    monkeypatch.setattr(commits, "files_changed", refuse)
    assert readable(lakes) == {2: None, 1: None, 0: None}


def test_the_history_declares_all_that_it_says_of_a_version(lakes):
    """The terminal's table has the columns that are declared, and no other."""
    versions = ok(lakes.dispatch("dataset.history", table="sales.orders")).report["versions"]
    assert {frozenset(one) for one in versions} == {frozenset(History.tables["versions"])}


def test_a_log_too_long_to_look_through_leaves_the_rest_unsaid(lakes, monkeypatch):
    from toft_dataset.types.delta import damage

    monkeypatch.setattr(damage, "LOOKED_THROUGH", 1)  # bytes of log entries
    assert readable(lakes) == {2: True, 1: True, 0: None}


# -- the names that the console writes ---------------------------------------------------------


CONSOLE_WORDS = Path(__file__).parents[3] / "console" / "src" / "editor" / "sqlwords.ts"


def console_words(what: str) -> list[str]:
    """DuckDB's `words`, `functions` or `reserved` in the page, with every engine's."""
    text = CONSOLE_WORDS.read_text("utf-8")
    parts = [text.split(at)[1] for at in ("const EVERY = {", "  duckdb: {")]
    said = [part.split(f"{what}: `")[1].split("`")[0] for part in parts[what == "reserved" :]]
    return " ".join(said).replace(",", " ").split()


def test_what_the_console_offers_for_the_lakes_is_duckdb_s():
    """A word that DuckDB has no more would be offered for a statement that can't run."""
    with duckdb.connect() as con:
        known = {
            name
            for (name,) in con.execute(
                "SELECT keyword_name FROM duckdb_keywords() "
                "UNION SELECT function_name FROM duckdb_functions() "
                "UNION SELECT type_name FROM duckdb_types()"
            ).fetchall()
        }
    offered = {*console_words("words"), *console_words("functions")}
    assert len(offered) > 90 and offered - known == set()


def test_the_console_quotes_every_word_that_duckdb_takes_for_no_alias():
    """A page writes `sales.orders` without quotes where that is a name. A word that DuckDB came to
    reserve since would make its first statement one that can't be read."""
    quoted = {*console_words("reserved")}
    with duckdb.connect() as con:
        words = [
            word for (word,) in con.execute("SELECT keyword_name FROM duckdb_keywords()").fetchall()
        ]
        for word in words:
            read = con.execute("SELECT json_serialize_sql(?)", [f'SELECT * FROM {word}."t@3"'])
            if json.loads(read.fetchone()[0])["error"]:
                assert word in quoted, f"add `{word}` to {CONSOLE_WORDS.name}"
            after = con.execute("SELECT json_serialize_sql(?)", [f'SELECT * FROM "a".{word}'])
            assert not json.loads(after.fetchone()[0])["error"], word
