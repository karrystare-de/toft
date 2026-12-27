"""`db.list` and `db.show` (criteria 5 and 6): reports, not data, of what is at a profile's
source, `to_arrow()` on their tables, the refusals with their close names, and connector
values layered default < profile < call on each engine."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from toft.api import Rows
from toft.core.scoped_paths import OutsidePath
from toft.core.tenant import toft_home
from toft.testing import add_profile, failed, ok
from toft_db import reports

from .conftest import SECRET


def test_an_oracle_list_gives_each_objects_schema_name_and_type(s, erp, oracle):
    res = ok(s.dispatch("db.list", profile=erp))
    assert res.report["objects"] == [
        {"schema": "SALES", "name": "ORDERS", "type": "table"},
        {"schema": "SALES", "name": "RAISE_SALARY", "type": "procedure"},
        {"schema": "SCOTT", "name": "DEPT", "type": "table"},
        {"schema": "SCOTT", "name": "EMP", "type": "table"},
        {"schema": "SCOTT", "name": "EMP_SEQ", "type": "sequence"},
        {"schema": "SCOTT", "name": "EMP_V", "type": "view"},
    ]
    assert res.metrics["objects"] == 6
    rows = s.db.list(profile=erp)  # a notebook's: the declared table, as Rows
    assert isinstance(rows, Rows)
    table = rows.to_arrow()
    assert table.column_names == ["schema", "name", "type"] and table.num_rows == 6


def test_a_list_takes_one_schema_and_a_pattern_in_any_case(s, erp, oracle):
    res = ok(s.dispatch("db.list", profile=erp, schema="scott", pattern="emp*"))
    assert [o["name"] for o in res.report["objects"]] == ["EMP", "EMP_SEQ", "EMP_V"]
    bound = [c for c in oracle.cursors if "FROM all_objects" in c["sql"]]
    assert bound and ":owner" in bound[-1]["sql"]  # the schema is bound, never spliced in


def test_an_unknown_schema_is_refused_with_its_close_name(s, erp, oracle):
    error = failed(s.dispatch("db.list", profile=erp, schema="SALEZ"), "SCHEMA_NOT_FOUND")
    assert "`SALES`" in error.hint and "toft db list erp" in error.hint


def test_an_oracle_show_gives_columns_and_ddl(s, erp, oracle):
    res = ok(s.dispatch("db.show", profile=erp, object="emp"))
    report = res.report
    assert (report["object"], report["type"]) == ("SCOTT.EMP", "table")
    assert report["ddl"] == 'CREATE TABLE "SCOTT"."EMP" ("EMPNO" NUMBER(4,0));\n'
    assert report["columns"] == [
        {"position": 1, "name": "EMPNO", "type": "NUMBER(4)", "nullable": False, "default": None},
        {
            "position": 2,
            "name": "ENAME",
            "type": "VARCHAR2(10 CHAR)",
            "nullable": True,
            "default": None,
        },
        {"position": 3, "name": "SAL", "type": "NUMBER(7,2)", "nullable": True, "default": "0"},
        {"position": 4, "name": "HIRED", "type": "DATE", "nullable": True, "default": "SYSDATE"},
    ]
    table = s.db.show(profile=erp, object="emp")["columns"].to_arrow()
    assert table.column_names == ["position", "name", "type", "nullable", "default"]
    assert table.column("nullable").to_pylist() == [False, True, True, True]
    conn = oracle.connections[0]
    assert conn.calls == [("DBMS_METADATA.SET_TRANSFORM_PARAM", [-1, "SQLTERMINATOR", True])]


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (("NUMBER", 22, 0, None, 10, 0), "NUMBER(10)"),
        (("NUMBER", 22, 0, None, 18, 2), "NUMBER(18,2)"),
        (("NUMBER", 22, 0, None, None, None), "NUMBER"),
        (("NUMBER", 22, 0, None, None, 0), "NUMBER(*,0)"),
        (("VARCHAR2", 800, 200, "C", None, None), "VARCHAR2(200 CHAR)"),
        (("VARCHAR2", 200, 200, "B", None, None), "VARCHAR2(200 BYTE)"),
        (("NVARCHAR2", 400, 200, "C", None, None), "NVARCHAR2(200)"),
        (("RAW", 16, 0, None, None, None), "RAW(16)"),
        (("TIMESTAMP(6) WITH TIME ZONE", 13, 0, None, None, 6), "TIMESTAMP(6) WITH TIME ZONE"),
        (("FLOAT", 22, 0, None, 126, None), "FLOAT(126)"),
    ],
)
def test_an_oracle_column_type_is_spelt_as_ddl_spells_it(args, expected):
    """Ported from debox (dc3289409f21, tests/unit/oracle/test_catalog_types.py,
    test_native_type_spells_ddl), with FLOAT's precision, which its code spells too."""
    from toft_db.types.oracle import native_type

    assert native_type(*args) == expected


def test_a_show_in_another_schema_and_a_routine(s, erp, oracle):
    report = ok(s.dispatch("db.show", profile=erp, object="sales.raise_salary")).report
    assert (report["object"], report["type"], report["columns"]) == (
        "SALES.RAISE_SALARY",
        "procedure",
        [],
    )
    assert report["ddl"] == "CREATE PROCEDURE ...;\n"  # DDL text ends with a newline


@pytest.mark.parametrize(
    ("named", "code", "said"),
    [
        ("EMPP", "OBJECT_NOT_FOUND", "Did you mean `EMP`?"),
        ('"emp"', "OBJECT_NOT_FOUND", "toft db list erp --schema SCOTT"),  # quoted: its case
        ("NOPE.EMP", "SCHEMA_NOT_FOUND", "toft db list erp"),
        ("A.B.C", "OBJECT_NAME_INVALID", "SALES.ORDERS"),
        ('"EMP', "OBJECT_NAME_INVALID", "SALES.ORDERS"),
        ("SCOTT.", "OBJECT_NAME_INVALID", "SALES.ORDERS"),
    ],
)
def test_an_object_it_cannot_find_is_refused_with_a_hint(s, erp, oracle, named, code, said):
    error = failed(s.dispatch("db.show", profile=erp, object=named), code)
    assert said in error.hint


def test_a_postgres_list_and_show(s, shop, postgres):
    objects = ok(s.dispatch("db.list", profile=shop)).report["objects"]
    assert {"schema": "sales", "name": "Leads", "type": "table"} in objects
    assert {"schema": "public", "name": "add_order", "type": "function"} in objects
    assert ok(s.dispatch("db.list", profile=shop, pattern="ORDER_*")).report["objects"] == [
        {"schema": "public", "name": "order_seq", "type": "sequence"},
        {"schema": "public", "name": "order_totals", "type": "view"},
    ]
    report = ok(s.dispatch("db.show", profile=shop, object="Orders")).report
    assert (report["object"], report["type"]) == ("public.orders", "table")
    assert [c["name"] for c in report["columns"]] == ["id", "amount", "order"]
    assert report["ddl"].startswith("CREATE TABLE public.orders (")
    assert "CONSTRAINT orders_pkey PRIMARY KEY (id)" in report["ddl"]
    assert "PARTITION BY RANGE (id)" in report["ddl"]
    assert "CREATE INDEX orders_amount" in report["ddl"]
    view = ok(s.dispatch("db.show", profile=shop, object="order_totals")).report
    assert view["ddl"].startswith("CREATE VIEW public.order_totals AS\nSELECT sum")
    seq = ok(s.dispatch("db.show", profile=shop, object="public.order_seq")).report
    assert seq["ddl"].startswith("CREATE SEQUENCE public.order_seq AS bigint")
    leads = ok(s.dispatch("db.show", profile=shop, object='sales."Leads"')).report
    assert leads["object"] == "sales.Leads"
    overloads = ok(s.dispatch("db.show", profile=shop, object="add_order")).report
    assert overloads["ddl"].count("CREATE FUNCTION") == 2  # each overload


def test_an_sqlite_list_and_show_read_the_file_itself(s, local, app_db):
    objects = ok(s.dispatch("db.list", profile=local)).report["objects"]
    assert objects == [
        {"schema": "main", "name": "big", "type": "view"},
        {"schema": "main", "name": "orders", "type": "table"},
        {"schema": "main", "name": "orders_note", "type": "trigger"},
    ]
    res = ok(s.dispatch("db.show", profile=local, object="ORDERS"))
    assert [c["name"] for c in res.report["columns"]] == ["id", "amount", "note"]
    assert res.report["columns"][1] == {
        "position": 2,
        "name": "amount",
        "type": "REAL",
        "nullable": False,
        "default": "0",
    }
    ddl = res.report["ddl"]
    assert ddl.startswith("CREATE TABLE orders (") and "CREATE INDEX orders_amount" in ddl
    assert "CREATE TRIGGER orders_note" in ddl
    assert s.db.show(profile=local, object="orders").columns.to_arrow().num_rows == 3
    assert ok(s.dispatch("db.list", profile=local, schema="MAIN")).report["objects"] == objects
    failed(s.dispatch("db.list", profile=local, schema="temp"), "SCHEMA_NOT_FOUND")


def test_an_sqlite_file_in_toft_home_is_refused(s, tmp_path):
    inside = tmp_path / "home.db"
    stolen = str(toft_home() / "tenants.sqlite")
    add_profile(s, "sneaky", "sqlite", settings={"path": stolen})
    error = failed(s.dispatch("db.list", profile="sneaky"), "INSIDE_TOFT_HOME")
    assert stolen not in error.message + error.hint
    add_profile(s, "gone", "sqlite", settings={"path": str(inside)})
    error = failed(s.dispatch("db.probe", profile="gone"), "FILE_NOT_FOUND")
    assert "toft vault edit gone --settings path=FILE" in error.hint
    assert not inside.exists()  # a read never makes the file


def test_a_relative_file_is_refused_while_planning(s):
    """A profile is used from any folder: a relative path would name a different file in
    each."""
    add_profile(s, "near", "sqlite", settings={"path": "here/shop.db"})
    error = failed(s.dispatch("db.probe", profile="near"), "SETTINGS_INVALID")
    assert "full path" in error.message and "toft vault edit near --settings path=" in error.hint
    assert "here/shop.db" not in error.message + error.hint


def _wal_database(path: Path) -> Path:
    path.parent.mkdir(parents=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t (a)")
    conn.commit()
    conn.close()
    return path


def _write(file: Path, *statements: str) -> None:
    """What another program does to the database `file`: `statements`, and it closes it."""
    writer = sqlite3.connect(file, isolation_level=None)
    for statement in statements:
        writer.execute(statement)
    writer.close()


def _meanwhile(monkeypatch, act: Callable[[], Any]) -> None:
    """`act` runs while the next `db.list` has the file open."""
    listed = reports.list_report

    def then(*args: Any, **kwargs: Any) -> Any:
        act()
        return listed(*args, **kwargs)

    monkeypatch.setattr(reports, "list_report", then)


def _folder(path: Path) -> list[tuple[str, int, int]]:
    """What is in `path`'s folder: each file's name, size and last change."""
    return sorted((f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in path.parent.iterdir())


def test_a_read_leaves_nothing_beside_the_owners_file_and_changes_nothing(s, tmp_path):
    """The file is the owner's, read only: probe, list and show on one in WAL mode make no
    -wal or -shm file beside it and change nothing in its folder."""
    wal = _wal_database(tmp_path / "theirs" / "w.db")
    before = _folder(wal)
    add_profile(s, "wal", "sqlite", settings={"path": str(wal)})
    ok(s.dispatch("db.probe", profile="wal"))
    assert ok(s.dispatch("db.list", profile="wal")).report["objects"] == [
        {"schema": "main", "name": "t", "type": "table"}
    ]
    assert ok(s.dispatch("db.show", profile="wal", object="t")).warnings == ()
    assert _folder(wal) == before


def test_writes_still_beside_the_file_are_said_not_read(s, tmp_path):
    """Another program's writes that SQLite keeps in the -wal file until it copies them into
    the file (a checkpoint) are not read, and the warning says so."""
    wal = _wal_database(tmp_path / "theirs" / "w.db")
    writer = sqlite3.connect(wal)
    writer.execute("PRAGMA wal_autocheckpoint = 0")  # its writes stay in the -wal file
    writer.execute("CREATE TABLE u (b)")
    writer.commit()
    try:
        before = _folder(wal)
        add_profile(s, "wal", "sqlite", settings={"path": str(wal)})
        res = ok(s.dispatch("db.list", profile="wal"))
        assert [o["name"] for o in res.report["objects"]] == ["t"]  # u is in the -wal only
        (warning,) = res.warnings
        assert warning.code == "DB_WRITES_NOT_READ" and str(wal) not in warning.message
        assert _folder(wal) == before
    finally:
        writer.close()


def test_a_file_changed_while_it_is_read_is_refused(s, tmp_path, monkeypatch):
    """Read without locks, a file another program writes meanwhile could give a mix of old
    and new: the read is refused, to run again."""
    wal = _wal_database(tmp_path / "theirs" / "w.db")
    add_profile(s, "wal", "sqlite", settings={"path": str(wal)})
    _meanwhile(monkeypatch, lambda: _write(wal, "CREATE TABLE later (c)"))
    error = failed(s.dispatch("db.list", profile="wal"), "DB_CHANGED")
    assert str(wal) not in error.message + error.hint


@pytest.mark.parametrize("mode", ["DELETE", "WAL"])
def test_a_change_within_a_step_of_the_disk_s_clock_is_refused(
    s, tmp_path, monkeypatch, coarse_disk, mode
):
    """The file has the size and the time it had, on a disk that keeps times in whole seconds."""
    file = _wal_database(tmp_path / "theirs" / "w.db")
    _write(file, f"PRAGMA journal_mode={mode}", "INSERT INTO t VALUES ('old')")
    coarse_disk.keep_time(file)
    add_profile(s, "theirs", "sqlite", settings={"path": str(file)})
    _meanwhile(monkeypatch, lambda: (_write(file, "UPDATE t SET a = 'new'"),
                                     coarse_disk.keep_time(file)))  # fmt: skip
    failed(s.dispatch("db.list", profile="theirs"), "DB_CHANGED")
    assert coarse_disk.waited == [1.5]


def test_a_change_with_the_time_put_back_is_refused(s, tmp_path, monkeypatch):
    """SQLite counts its writes in the file itself, but for one in WAL mode."""
    file = _wal_database(tmp_path / "theirs" / "w.db")
    _write(file, "PRAGMA journal_mode=DELETE", "INSERT INTO t VALUES ('old')")
    was = file.stat()
    add_profile(s, "theirs", "sqlite", settings={"path": str(file)})

    def put_back() -> None:
        _write(file, "UPDATE t SET a = 'new'")
        os.utime(file, ns=(was.st_atime_ns, was.st_mtime_ns))
        assert file.stat().st_size == was.st_size

    _meanwhile(monkeypatch, put_back)
    failed(s.dispatch("db.list", profile="theirs"), "DB_CHANGED")


@pytest.mark.parametrize(
    "sql",
    [
        "PRAGMA query_only = OFF",  # what read-only rests on, turned off by the SQL it guards
        "ATTACH DATABASE 'file:{victim}?mode=rwc' AS w",  # another file, opened to write
        "VACUUM INTO '{victim}'",  # a copy written elsewhere: an ATTACH to SQLite
        "INSERT INTO orders (amount) VALUES (1)",
        "UPDATE orders SET note = 'x'",
        "DELETE FROM orders",
        "CREATE TABLE more (a)",
        "CREATE TEMP TABLE scratch (a)",
        "DROP VIEW big",
        "ALTER TABLE orders ADD COLUMN extra",
        "CREATE INDEX more_amount ON orders (note)",
        "ANALYZE",
        "REINDEX",
        "PRAGMA journal_mode = WAL",
        "PRAGMA user_version = 3",
        "PRAGMA wal_checkpoint",  # a pragma that acts, with no value
        "PRAGMA optimize",
    ],
)
def test_the_sqlite_connection_itself_refuses_every_change(tmp_path, app_db, sql):
    """The connection a caller's SQL will run on (ticket 71's fetch) refuses every change
    itself: `query_only` alone is turned off by a plain PRAGMA, and an ATTACH opens another
    file to write. The engine is driven directly: no operation takes SQL yet."""
    from toft_db.types import sqlite as engine

    victim = (tmp_path / "made.db").as_posix()
    database = OutsidePath(app_db).bound(toft_home(), "acme", "database")
    before = _folder(app_db)
    with engine.opened(database, "local") as db:
        # the authorizer's refusal, in SQLite's words (an ATTACH: "authorization denied")
        with pytest.raises(sqlite3.DatabaseError, match="not authorized|authorization denied"):
            db.connection.execute(sql.format(victim=victim))
        assert db.connection.execute("PRAGMA query_only").fetchone() == (1,)
    assert _folder(app_db) == before and not (tmp_path / "made.db").exists()


def test_the_sqlite_connection_still_reads(app_db):
    from toft_db.types import sqlite as engine

    database = OutsidePath(app_db).bound(toft_home(), "acme", "database")
    with engine.opened(database, "local") as db:
        run = db.connection.execute
        assert run("SELECT count(*) FROM orders JOIN big USING (id)").fetchone() == (0,)
        assert [r[1] for r in run("PRAGMA main.table_xinfo('orders')")] == ["id", "amount", "note"]
        assert [r[1] for r in run("SELECT * FROM pragma_table_info('orders')")][0] == "id"
        assert run("PRAGMA user_version").fetchone() == (0,)
        assert run(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 3) "
            "SELECT max(i) FROM n"
        ).fetchone() == (3,)
        run("SAVEPOINT a")
        run("RELEASE a")


def test_a_file_that_is_no_database_is_refused(s, tmp_path):
    text = tmp_path / "notes.db"
    text.write_text("not a database at all, just some text " * 40, encoding="utf-8")
    add_profile(s, "notes", "sqlite", settings={"path": str(text)})
    failed(s.dispatch("db.list", profile="notes"), "NOT_A_DATABASE")


def test_oracle_connector_values_layer_default_then_profile_then_call(s, oracle):
    add_profile(s, "plain", "oracle", secret=SECRET, settings={"dsn": "db1/ORCL", "user": "scott"})
    add_profile(
        s,
        "tuned",
        "oracle",
        secret=SECRET,
        settings={"dsn": "db1/ORCL", "user": "scott"},
        connector={"arraysize": 500, "prefetchrows": 7, "call_timeout_ms": 900},
    )

    def used(**params) -> tuple[int, int, int]:
        oracle.cursors.clear()
        ok(s.dispatch("db.list", **params))
        last = oracle.cursors[-1]
        return last["arraysize"], last["prefetchrows"], last["call_timeout"]

    assert used(profile="plain") == (10_000, 10_001, 0)  # the class's defaults
    assert used(profile="tuned") == (500, 7, 900)  # the profile's own
    assert used(profile="tuned", oracle={"arraysize": 50}) == (50, 7, 900)  # the call's
    assert used(profile="tuned", postgres={"itersize": 3}) == (500, 7, 900)  # another's


def test_postgres_connector_values_layer_default_then_profile_then_call(s, postgres):
    add_profile(
        s,
        "plain",
        "postgres",
        secret=SECRET,
        settings={"host": "db2", "database": "shop", "user": "app"},
    )
    add_profile(
        s,
        "tuned",
        "postgres",
        secret=SECRET,
        settings={"host": "db2", "database": "shop", "user": "app"},
        connector={"statement_timeout_ms": 4000},
    )

    def timeout(**params) -> str:
        postgres.logins.clear()
        ok(s.dispatch("db.probe" if "postgres" not in params else "db.list", **params))
        return postgres.logins[-1]["options"]

    assert "statement_timeout" not in timeout(profile="plain")  # the default: none
    assert "-c statement_timeout=4000" in timeout(profile="tuned")
    assert "-c statement_timeout=250" in timeout(
        profile="tuned", postgres={"statement_timeout_ms": 250}
    )


def test_a_bad_call_value_is_refused_before_any_login(s, erp, oracle):
    error = failed(s.dispatch("db.list", profile=erp, oracle={"arraysiz": 1}), "INVALID_CONFIG")
    assert "Did you mean `arraysize`?" in error.hint
    failed(s.dispatch("db.list", profile=erp, postgres={"itersize": 0}), "INVALID_CONFIG")
    assert oracle.logins == []
