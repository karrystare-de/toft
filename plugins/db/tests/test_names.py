"""The names of a profile's tables and columns, kept for what an editor offers: `db.load_names`,
`db.load_columns`, `db.names` and `db.forget_names`, and their catalog."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from contextlib import closing
from typing import Any

import pytest

import toft_db
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import HandlerContext
from toft.runs.catalog import RunCatalog
from toft.testing import (
    add_profile,
    failed,
    finish_left_jobs,
    inline_session,
    killed_mid_job,
    make_tenants,
    ok,
    tenant_command,
)
from toft_db import names
from toft_db.catalog import Columns, Load, Named, NamesCatalog, Whose

from .fakes import OracleDatabaseError


def kept(s, profile: str, **params: Any) -> dict[str, Any]:
    return dict(ok(s.dispatch("db.names", profile=profile, **params)).report)


def offered(report: dict[str, Any]) -> list[tuple[str | None, str, str]]:
    return [(t["schema"], t["name"], t["type"]) for t in report["tables"]]


def number_of(s, profile: str, name: str) -> int:
    (found,) = [t["number"] for t in kept(s, profile)["tables"] if t["name"] == name]
    return found


def catalog_file(tenant: str = "t"):
    return TenantContext.at(toft_home(), tenant).catalog_path("db")


# -- loading and reading ----------------------------------------------------------------------


def test_nothing_is_kept_until_it_is_asked_for(s, local):
    report = kept(s, local)
    assert (report["state"], report["count"], report["loaded_at"]) == ("none", 0, None)
    assert report["tables"] == [] and "toft db load-names local" in report["note"]
    assert not catalog_file().exists()  # a read makes nothing


def test_a_load_keeps_the_names_of_tables_and_views_with_their_date(s, local):
    done = ok(s.dispatch("db.load_names", profile=local)).report
    assert (done["tables"], done["more"]) == (2, False)
    report = kept(s, local)
    assert (report["state"], report["count"], report["more"]) == ("kept", 2, False)
    assert report["loaded_at"].endswith("+00:00")
    # no trigger, no index: what a FROM can name, and no column that nobody asked for
    assert offered(report) == [("main", "big", "view"), ("main", "orders", "table")]
    assert [(t["own"], t["columns"]) for t in report["tables"]] == [(True, None)] * 2


def test_a_table_s_columns_are_read_by_themselves_and_only_its_own(s, local):
    ok(s.dispatch("db.load_names", profile=local))
    ok(s.dispatch("db.load_columns", profile=local, table=number_of(s, local, "orders")))
    by_name = {t["name"]: t["columns"] for t in kept(s, local)["tables"]}
    assert by_name["big"] is None
    assert by_name["orders"] == [
        {"name": "id", "type": "INTEGER"},
        {"name": "amount", "type": "REAL"},
        {"name": "note", "type": "TEXT"},
    ]


def test_one_table_is_told_alone_by_its_number(s, local):
    assert kept(s, local, table=1)["state"] == "none"
    ok(s.dispatch("db.load_names", profile=local))
    number = number_of(s, local, "orders")
    one = kept(s, local, table=number)
    assert (offered(one), one["count"], one["whole"]) == ([("main", "orders", "table")], 2, False)
    for other in (number + 50, 0, -1, 2**63, 2**70):
        failed(s.dispatch("db.names", profile=local, table=other), "NAMES_CHANGED")
        failed(s.dispatch("db.load_columns", profile=local, table=other), "NAMES_CHANGED")


def test_a_number_is_of_the_profile_s_own_list_alone(s, local, shop):
    ok(s.dispatch("db.load_names", profile=local))
    ok(s.dispatch("db.load_names", profile=shop))
    theirs = number_of(s, shop, "orders")
    failed(s.dispatch("db.names", profile=local, table=theirs), "NAMES_CHANGED")
    failed(s.dispatch("db.load_columns", profile=local, table=theirs), "NAMES_CHANGED")


def test_a_new_load_takes_the_place_of_the_old_one_with_its_columns(s, local, app_db):
    ok(s.dispatch("db.load_names", profile=local))
    old = number_of(s, local, "orders")
    ok(s.dispatch("db.load_columns", profile=local, table=old))
    with sqlite3.connect(app_db) as conn:
        conn.execute("DROP VIEW big")
        conn.execute("CREATE TABLE lines (id INTEGER)")
    conn.close()
    ok(s.dispatch("db.load_names", profile=local))
    report = kept(s, local)
    assert [(t["name"], t["columns"]) for t in report["tables"]] == [
        ("lines", None), ("orders", None),
    ]  # fmt: skip
    # a number is never another table's: what a page still holds of the old list names nothing
    assert old not in [t["number"] for t in report["tables"]]
    failed(s.dispatch("db.load_columns", profile=local, table=old), "NAMES_CHANGED")


def test_an_answer_that_is_known_is_not_given_again(s, local):
    ok(s.dispatch("db.load_names", profile=local))
    first = kept(s, local)
    assert first["whole"] is True
    again = kept(s, local, since=first["mark"])
    assert (again["whole"], again["tables"], again["mark"]) == (False, [], first["mark"])
    number = number_of(s, local, "orders")
    ok(s.dispatch("db.load_columns", profile=local, table=number))
    more = kept(s, local, since=first["mark"])
    assert more["whole"] is False and more["mark"] != first["mark"]
    assert [t["number"] for t in more["tables"]] == [number] and more["tables"][0]["columns"]
    ok(s.dispatch("db.load_names", profile=local))
    assert kept(s, local, since=more["mark"])["whole"] is True  # another list
    assert kept(s, local, since="no mark")["whole"] is True
    list_id = kept(s, local)["mark"].partition(".")[0]
    assert kept(s, local, since=f"{list_id}.{2**70}")["whole"] is True  # of no answer it gave


def test_oracle_gives_its_own_tables_first_and_names_no_user(s, erp, oracle):
    ok(s.dispatch("db.load_names", profile=erp))
    report = kept(s, erp)
    # the login's own schema is its user, which is a setting of the profile: it is not kept
    assert offered(report) == [
        (None, "DEPT", "table"), (None, "EMP", "table"), (None, "EMP_V", "view"),
        ("SALES", "ORDERS", "table"),
    ]  # fmt: skip
    assert [t["own"] for t in report["tables"]] == [True, True, True, False]
    ok(s.dispatch("db.load_columns", profile=erp, table=number_of(s, erp, "EMP")))
    (emp,) = [t for t in kept(s, erp)["tables"] if t["name"] == "EMP"]
    assert emp["columns"] == [
        {"name": "EMPNO", "type": "NUMBER(4)"}, {"name": "ENAME", "type": "VARCHAR2(10 CHAR)"},
        {"name": "SAL", "type": "NUMBER(7,2)"}, {"name": "HIRED", "type": "DATE"},
    ]  # fmt: skip
    assert "SCOTT" not in catalog_file().read_bytes().decode("latin-1")


def test_postgres_gives_its_own_schema_by_name(s, shop, postgres):
    ok(s.dispatch("db.load_names", profile=shop))
    report = kept(s, shop)
    assert offered(report) == [
        ("public", "order_totals", "view"), ("public", "orders", "table"),
        ("sales", "Leads", "table"),
    ]  # fmt: skip
    assert [t["own"] for t in report["tables"]] == [True, True, False]
    ok(s.dispatch("db.load_columns", profile=shop, table=number_of(s, shop, "orders")))
    (orders,) = [t for t in kept(s, shop)["tables"] if t["name"] == "orders"]
    assert [c["name"] for c in orders["columns"]] == ["id", "amount", "order"]


def for_tab(s, profile: str, typed: str = "") -> list[str]:
    found = s.read("db.object_names", profile=profile, typed=typed)
    return [one["name"] for one in ok(found).report["objects"]]


def test_tab_offers_the_names_that_are_kept_as_a_call_takes_them(s, erp, shop, oracle, postgres):
    ok(s.dispatch("db.load_names", profile=erp))
    ok(s.dispatch("db.load_names", profile=shop))
    assert for_tab(s, erp) == ["DEPT", "EMP", "EMP_V", "SALES.ORDERS"]
    # Oracle reads a name without quotes as upper case, so it is offered as it is typed
    assert for_tab(s, erp, "em") == ["emp", "emp_v"] and for_tab(s, erp, "EM") == ["EMP", "EMP_V"]
    assert for_tab(s, erp, "sales.o") == ["sales.orders"]
    assert for_tab(s, shop) == ["order_totals", "orders", 'sales."Leads"']
    assert for_tab(s, shop, 'sales."Le') == ['sales."Leads"'] and for_tab(s, shop, "x_") == []
    for profile, name in ((erp, "emp"), (shop, "orders"), (shop, 'sales."Leads"')):
        ok(s.dispatch("db.show", profile=profile, object=name))


def test_a_quote_in_a_name_is_doubled_and_the_own_schema_comes_first(s, local, app_db):
    odd = '"sizes 5"""'  # as SQL writes the name `sizes 5"`
    with closing(sqlite3.connect(app_db)) as conn:
        conn.execute(f"CREATE TABLE {odd} (id INTEGER)")
    ok(s.dispatch("db.load_names", profile=local))
    assert for_tab(s, local, "sizes") == [odd]
    assert ok(s.dispatch("db.show", profile=local, object=odd)).report["name"] == 'sizes 5"'
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute("UPDATE tables SET own = 0, schema = 'audit' WHERE name = 'big'")
    assert for_tab(s, local) == ["orders", odd, "audit.big"]


def test_tab_asks_no_server_and_makes_no_catalog(s, erp, oracle, app_db):
    assert for_tab(s, erp) == [] and not catalog_file().exists()
    ok(s.dispatch("db.load_names", profile=erp))
    asked = len(oracle.connections)
    with closing(sqlite3.connect(catalog_file())) as con:
        before = list(con.iterdump())
    assert for_tab(s, erp, "EMP") == ["EMP", "EMP_V"]
    assert len(oracle.connections) == asked > 0
    ok(s.dispatch("vault.edit", name=erp, settings={"dsn": "db2:1521/ORCL"}))
    assert for_tab(s, erp) == []  # they are of the place it pointed at then
    with closing(sqlite3.connect(catalog_file())) as con:
        assert list(con.iterdump()) == before


def test_a_run_of_it_keeps_neither_what_was_typed_nor_a_name(s, erp, oracle):
    ok(s.dispatch("db.load_names", profile=erp))
    ran = s.dispatch("db.object_names", profile=erp, typed="EMP_")
    assert [one["name"] for one in ok(ran).report["objects"]] == ["EMP_V"]
    told = str(ok(s.dispatch("runs.show", run_id=ran.run_id)).to_dict())
    assert "db.object_names" in told and "EMP_" not in told


def test_a_schema_named_as_the_login_is_not_kept(s, shop, postgres):
    postgres.schema = "app"
    postgres.relations = [("app", "mine", "r"), ("sales", "Leads", "r")]
    ok(s.dispatch("db.load_names", profile=shop))
    assert offered(kept(s, shop)) == [(None, "mine", "table"), ("sales", "Leads", "table")]


@pytest.mark.parametrize("platform", ["oracle", "postgres"])
def test_a_large_schema_comes_in_batches_and_says_how_far_it_is(
    s, oracle, postgres, platform, monkeypatch
):
    told: list[int] = []
    write = names.write_progress
    monkeypatch.setattr(
        names, "write_progress", lambda r, p: (told.append(p["tables"]), write(r, p))
    )
    if platform == "oracle":
        settings = {"dsn": "db1:1521/ORCL", "user": "scott"}
        oracle.objects = [("SCOTT", f"T{i:05}", "TABLE") for i in range(2_500)]
        server = oracle
    else:
        settings = {"host": "db2", "database": "shop", "user": "app"}
        postgres.relations = [("public", f"t{i:05}", "r") for i in range(2_500)]
        server = postgres
    add_profile(s, "large", platform, secret=server.password, settings=settings)
    done = ok(s.dispatch("db.load_names", profile="large"))
    assert done.report["tables"] == 2_500 and done.metrics["tables"] == 2_500
    assert told == [1_000, 2_000, 2_500]
    assert kept(s, "large")["count"] == 2_500
    assert all(c.closed for conn in server.connections for c in conn.cursors)
    assert all(conn.closed for conn in server.connections)


def test_a_schema_past_the_most_is_kept_so_far_and_says_so(s, erp, oracle, monkeypatch):
    monkeypatch.setattr(names, "MOST_TABLES", 1_500)
    oracle.objects = [("SCOTT", f"T{i:05}", "TABLE") for i in range(2_500)]
    done = ok(s.dispatch("db.load_names", profile=erp)).report
    assert (done["tables"], done["more"]) == (1_500, True)
    report = kept(s, erp)
    assert (report["count"], report["more"]) == (1_500, True)


def test_a_name_nobody_can_type_is_left_out_and_counted(s, erp, oracle):
    oracle.objects = [("SCOTT", "N" * 201, "TABLE"), ("SCOTT", "A\nB", "TABLE"),
                      ("SCOTT", "FINE", "TABLE"), ("A\u202eB", "X", "TABLE")]  # fmt: skip
    done = ok(s.dispatch("db.load_names", profile=erp)).report
    assert (done["tables"], done["left_out"], done["more"]) == (1, 3, False)
    report = kept(s, erp)
    assert [t["name"] for t in report["tables"]] == ["FINE"]
    assert (report["count"], report["left_out"], report["more"]) == (1, 3, False)


def test_a_column_nobody_can_type_is_left_out_and_counted(s, shop, postgres):
    long = "enum(" + "x" * 300 + ")"
    postgres.columns = {
        ("public", "orders"): [(1, "id", long, True, None), (2, "a\xa0b", "text", True, None)],
        ("sales", "Leads"): [(1, "\t", "a\nb", True, None)],
    }
    ok(s.dispatch("db.load_names", profile=shop))
    of = {}
    for name in ("orders", "Leads"):
        done = ok(s.dispatch("db.load_columns", profile=shop, table=number_of(s, shop, name)))
        of[name] = (done.report["columns"], done.report["left_out"])
    by_name = {t["name"]: t for t in kept(s, shop)["tables"]}
    assert of == {"orders": (1, 1), "Leads": (0, 1)}
    (column,) = by_name["orders"]["columns"]
    assert column["name"] == "id" and column["type"] == long[:100]  # a type is shown, never typed
    assert (by_name["Leads"]["columns"], by_name["Leads"]["left_out"]) == ([], 1)  # it is there


def test_a_type_is_one_line_that_can_be_shown(s, tmp_path):
    path = tmp_path / "odd.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE t (a DECIMAL(10,\n\t2), b)")
    conn.close()
    add_profile(s, "odd", "sqlite", settings={"path": str(path)})
    ok(s.dispatch("db.load_names", profile="odd"))
    ok(s.dispatch("db.load_columns", profile="odd", table=number_of(s, "odd", "t")))
    (table,) = kept(s, "odd")["tables"]
    assert [c["type"] for c in table["columns"]] == ["DECIMAL(10, 2)", ""]


# -- what stays whole -------------------------------------------------------------------------


def test_a_load_that_fails_half_way_leaves_the_old_list_whole(s, erp, oracle):
    ok(s.dispatch("db.load_names", profile=erp))
    before = kept(s, erp)
    oracle.objects = [("SCOTT", f"T{i:05}", "TABLE") for i in range(2_500)]
    oracle.fail["fetch:FROM all_objects"] = OracleDatabaseError("DPY-4011: gone")
    assert not s.dispatch("db.load_names", profile=erp).ok
    assert kept(s, erp) == before


def test_the_next_session_keeps_what_a_killed_kernel_s_load_read(s, local, app_db):
    run_id = killed_mid_job(s, "db.load_names", profile=local)
    assert kept(s, local)["state"] == "none"
    app_db.unlink()  # so nothing can be read from the database again
    (done,) = finish_left_jobs(s)
    assert (done["run_id"], done["status"]) == (run_id, "success")
    assert [t["name"] for t in kept(s, local)["tables"]] == ["big", "orders"]
    assert list(toft_home().rglob("temp/scopes/*")) == []


def test_columns_that_come_after_a_new_load_are_not_kept(s, local, app_db):
    ok(s.dispatch("db.load_names", profile=local))
    killed_mid_job(s, "db.load_columns", profile=local, table=number_of(s, local, "orders"))
    ok(s.dispatch("db.load_names", profile=local))
    (done,) = finish_left_jobs(s)
    assert done["status"] == "success"
    assert [t["columns"] for t in kept(s, local)["tables"]] == [None, None]


def test_columns_that_another_read_brought_meanwhile_stay(s, local, app_db):
    ok(s.dispatch("db.load_names", profile=local))
    number = number_of(s, local, "orders")
    killed_mid_job(s, "db.load_columns", profile=local, table=number)
    with sqlite3.connect(app_db) as conn:
        conn.execute("ALTER TABLE orders ADD COLUMN later TEXT")
    conn.close()
    ok(s.dispatch("db.load_columns", profile=local, table=number))
    now = kept(s, local)
    finish_left_jobs(s)
    assert kept(s, local) == now
    assert "later" in [c["name"] for t in now["tables"] for c in t["columns"] or ()]


@pytest.fixture
def said(monkeypatch) -> list[str]:
    """What each late job was told, by the order it ended: `finish_left_jobs` keeps no result."""
    told: list[str] = []
    not_kept = names._not_kept
    monkeypatch.setattr(names, "_not_kept", lambda why: (told.append(why), not_kept(why))[1])
    return told


def test_a_load_that_ends_after_a_newer_one_keeps_nothing(s, local, app_db, said):
    killed_mid_job(s, "db.load_names", profile=local)
    with sqlite3.connect(app_db) as conn:
        conn.execute("CREATE TABLE newer (id INTEGER)")
    conn.close()
    ok(s.dispatch("db.load_names", profile=local))
    ok(s.dispatch("db.load_columns", profile=local, table=number_of(s, local, "newer")))
    now = kept(s, local)
    (done,) = finish_left_jobs(s)
    assert done["status"] == "success"  # it did what it was asked for, too late
    assert kept(s, local) == now and said == ["newer"]


def test_of_two_loads_at_once_the_one_that_began_later_is_kept(s, local, app_db):
    killed_mid_job(s, "db.load_names", profile=local)
    with sqlite3.connect(app_db) as conn:
        conn.execute("CREATE TABLE newer (id INTEGER)")
    conn.close()
    killed_mid_job(s, "db.load_names", profile=local)
    assert len(finish_left_jobs(s)) == 2
    assert "newer" in [t["name"] for t in kept(s, local)["tables"]]


def test_a_clock_that_was_set_back_keeps_no_load_out(s, local):
    ok(s.dispatch("db.load_names", profile=local))
    with NamesCatalog.for_tenant(s.context) as cat:
        cat.execute("UPDATE lists SET loaded_at = '2099-01-01T00:00:00.000+00:00'")
    ok(s.dispatch("db.load_names", profile=local))
    assert not kept(s, local)["loaded_at"].startswith("2099")


def test_a_load_that_was_running_as_they_were_forgotten_keeps_nothing(s, local, said):
    ok(s.dispatch("db.load_names", profile=local))
    killed_mid_job(s, "db.load_names", profile=local)
    ok(s.dispatch("db.forget_names", profile=local))
    finish_left_jobs(s)
    assert kept(s, local)["state"] == "none" and said == ["forgotten"]


def test_a_load_of_a_profile_that_is_gone_since_keeps_nothing(s, local, app_db, said):
    killed_mid_job(s, "db.load_names", profile=local)
    ok(s.dispatch("vault.archive", name=local))
    add_profile(s, local, "sqlite", settings={"path": str(app_db)})  # another one of its name
    finish_left_jobs(s)
    assert kept(s, local)["state"] == "none" and said == ["gone"]
    killed_mid_job(s, "db.load_names", profile=local)
    ok(s.dispatch("vault.archive", name=local))
    finish_left_jobs(s)
    assert said == ["gone", "gone"] and ok(s.dispatch("db.doctor")).warnings == ()


@pytest.mark.parametrize("operation", ["db.load_names", "db.load_columns"])
def test_a_vault_that_can_t_be_read_is_no_profile_that_is_gone(s, local, said, operation):
    ok(s.dispatch("db.load_names", profile=local))
    given = {} if operation == "db.load_names" else {"table": number_of(s, local, "orders")}
    before = kept(s, local)
    run = killed_mid_job(s, operation, profile=local, **given)
    vault = TenantContext.at(toft_home(), "t").catalog_path("vault")
    with closing(sqlite3.connect(vault)) as newer:  # a newer toft was here meanwhile
        (version,) = newer.execute("PRAGMA user_version").fetchone()
        newer.execute("PRAGMA user_version = 999")
        (done,) = finish_left_jobs(s)
        newer.execute(f"PRAGMA user_version = {version}")
    assert done["status"] != "success" and said == []
    (error,) = ok(s.dispatch("runs.show", run_id=run)).report["result"]["errors"]
    assert error["code"] == "CATALOG_TOO_NEW"
    assert kept(s, local) == before


@pytest.mark.parametrize(
    "written",
    [
        "", "{}", "[]", "not json", '{"tables": 1}',
        '[["main", true, "a", "table"]]',  # with no end: it was cut off
        '[["main", true, "a", "table"]]\n{"tables": 2, "more": false, "left_out": 0}',
        '[["main", true, "a", "table"]]\n{"tables": 1, "more": false}',
        '[["main", true, "a"]]\n{"tables": 1, "more": false, "left_out": 0}',
        '[["main", true, "a\\ud800", "table"]]\n{"tables": 1, "more": false, "left_out": 0}',
        '[["main", true, "a\\nb", "table"]]\n{"tables": 1, "more": false, "left_out": 0}',
        '[["main", true, "' + "a" * 201 + '", "table"]]\n{"tables":1,"more":false,"left_out":0}',
        '[["main", true, "a", "' + "t" * 101 + '"]]\n{"tables":1,"more":false,"left_out":0}',
        '[["main", true, "a", "t\\ud800"]]\n{"tables": 1, "more": false, "left_out": 0}',
        '[["main", true, "a", 7]]\n{"tables": 1, "more": false, "left_out": 0}',
        '[["main", true, "a", "table"]]\n{"tables": 1, "more": false, "left_out": -1}',
        '[["main", true, "a", "table"]]\n{"tables":1,"more":false,"left_out":9223372036854775808}',
    ],
)  # fmt: skip
def test_what_a_runtime_wrote_is_taken_whole_and_plain_or_not_at_all(s, local, written):
    """Another toft's, say: main believes nothing of a runtime's that it can test."""
    ok(s.dispatch("db.load_names", profile=local))
    before = kept(s, local)
    killed_mid_job(s, "db.load_names", profile=local)
    (file,) = toft_home().rglob(names.NAMES_FILE)
    file.write_text(written, encoding="utf-8")
    (done,) = finish_left_jobs(s)
    assert done["status"] != "success"
    assert kept(s, local) == before
    with RunCatalog.for_tenant(s.context) as cat:
        assert "NAMES_NOT_WHOLE" in json.dumps(cat.query("SELECT * FROM runs"), default=str)


def test_main_keeps_no_more_tables_than_a_job_may_bring(s, local, monkeypatch):
    killed_mid_job(s, "db.load_names", profile=local)
    monkeypatch.setattr(names, "MOST_TABLES", 1)
    (done,) = finish_left_jobs(s)
    assert done["status"] != "success" and kept(s, local)["state"] == "none"


@pytest.mark.parametrize(
    "written",
    ["", "[]", '{"columns": []}', '{"columns": [["a\\ud800", "x"]], "left_out": 0}',
     '{"columns": [["a", "x\\ny"]], "left_out": 0}', '{"columns": [["a"]], "left_out": 0}',
     '{"columns": [], "left_out": 0}'],
)  # fmt: skip
def test_columns_are_taken_whole_and_plain_or_not_at_all(s, local, written):
    ok(s.dispatch("db.load_names", profile=local))
    killed_mid_job(s, "db.load_columns", profile=local, table=number_of(s, local, "orders"))
    (file,) = toft_home().rglob(names.COLUMNS_FILE)
    file.write_text(written, encoding="utf-8")
    (done,) = finish_left_jobs(s)
    assert done["status"] != "success"
    assert [t["columns"] for t in kept(s, local)["tables"]] == [None, None]


@pytest.mark.parametrize("operation", ["db.keep_names", "db.keep_columns", "db.whose_names"])
def test_only_a_job_of_this_module_may_keep_names(s, local, operation):
    (cls,) = (h for h in names.NAME_HANDLERS if h.name == operation)
    given = {"list": 1, "table": 1, "folder": None, "profile_id": "x", "points_at": "y",
             "loaded_at": "2099-01-01T00:00:00.000+00:00", "seen": None, "filled": 0}  # fmt: skip
    fields = {f.name for f in dataclasses.fields(cls.params_cls)}
    params = {"profile": local} | {k: v for k, v in given.items() if k in fields}
    failed(s.dispatch(operation, **params), "CHILD_ONLY")


def test_a_table_that_went_is_told_without_its_name(s, local, app_db):
    ok(s.dispatch("db.load_names", profile=local))
    number = number_of(s, local, "orders")
    with sqlite3.connect(app_db) as conn:
        conn.execute("DROP TABLE orders")
    conn.close()
    error = failed(s.dispatch("db.load_columns", profile=local, table=number), "NO_COLUMNS")
    assert "orders" not in error.message + error.hint
    assert "toft db load-names local" in error.hint


# -- whose names they are ---------------------------------------------------------------------


def test_a_profile_that_points_elsewhere_offers_nothing_of_the_old_place(s, erp, oracle):
    ok(s.dispatch("db.load_names", profile=erp))
    number = number_of(s, erp, "EMP")
    ok(s.dispatch("vault.edit", name=erp, settings={"dsn": "db9:1521/OTHER"}))
    report = kept(s, erp)
    assert (report["state"], report["tables"], report["count"]) == ("elsewhere", [], 4)
    assert "points somewhere else" in report["note"]
    failed(s.dispatch("db.load_columns", profile=erp, table=number), "NAMES_CHANGED")
    ok(s.dispatch("vault.edit", name=erp, settings={"dsn": "db1:1521/ORCL"}))
    assert kept(s, erp)["state"] == "kept"  # back where they are from


def test_a_new_secret_or_a_test_of_the_profile_changes_nothing(s, erp, oracle):
    ok(s.dispatch("db.load_names", profile=erp))
    before = kept(s, erp)
    ok(s.dispatch("vault.edit", name=erp, secret=oracle.password, classification="restricted"))
    ok(s.dispatch("vault.edit", name=erp, connector={"arraysize": 50}))
    ok(s.dispatch("vault.test", name=erp))
    assert kept(s, erp) == before


def test_a_profile_edited_while_its_names_were_read_does_not_get_them(s, erp, oracle, said):
    killed_mid_job(s, "db.load_names", profile=erp)
    ok(s.dispatch("vault.edit", name=erp, settings={"dsn": "db9:1521/OTHER"}))
    finish_left_jobs(s)
    assert kept(s, erp)["state"] == "none" and said == ["elsewhere"]


def test_a_load_of_the_old_place_takes_nothing_from_the_new_one_s(s, erp, oracle, said):
    killed_mid_job(s, "db.load_names", profile=erp)
    ok(s.dispatch("vault.edit", name=erp, settings={"dsn": "db9:1521/OTHER"}))
    ok(s.dispatch("db.load_names", profile=erp))
    now = kept(s, erp)
    finish_left_jobs(s)
    assert kept(s, erp) == now and now["state"] == "kept" and said == ["elsewhere"]


def test_columns_of_a_profile_that_was_edited_meanwhile_are_not_kept(s, erp, oracle):
    ok(s.dispatch("db.load_names", profile=erp))
    killed_mid_job(s, "db.load_columns", profile=erp, table=number_of(s, erp, "EMP"))
    ok(s.dispatch("vault.edit", name=erp, settings={"dsn": "db9:1521/OTHER"}))
    finish_left_jobs(s)
    ok(s.dispatch("vault.edit", name=erp, settings={"dsn": "db1:1521/ORCL"}))
    assert [t["columns"] for t in kept(s, erp)["tables"]] == [None] * 4


def test_a_load_that_keeps_nothing_ends_well_and_says_why(s, local, app_db, monkeypatch):
    """The names are forgotten while the job runs: its own answer, as a page gets it."""
    ok(s.dispatch("db.load_names", profile=local))
    write = names.write_progress

    def forgets(request, progress):
        write(request, progress)
        with NamesCatalog.for_tenant(s.context) as cat:
            cat.forget(cat.profiles()[0])

    monkeypatch.setattr(names, "write_progress", forgets)
    done = ok(s.dispatch("db.load_names", profile=local))
    (warning,) = done.warnings
    assert warning.code == "NAMES_NOT_KEPT" and "forgotten" in warning.message
    assert kept(s, local)["state"] == "none"


@pytest.mark.parametrize("operation", ["db.names", "db.load_names", "db.forget_names"])
def test_a_profile_of_no_database_has_none_and_is_told_so(s, operation):
    add_profile(s, "files", "sftp", settings={"host": "h", "user": "u"})
    error = failed(s.dispatch(operation, profile="files"), "NOT_A_DATABASE_PROFILE")
    assert "load-names" not in error.hint


def test_the_names_of_a_profile_that_is_archived_are_found_by_the_doctor(s, local, app_db):
    ok(s.dispatch("db.load_names", profile=local))
    assert ok(s.dispatch("db.doctor")).warnings == ()
    ok(s.dispatch("vault.archive", name=local))
    failed(s.dispatch("db.names", profile=local), "PROFILE_ARCHIVED")
    add_profile(s, local, "sqlite", settings={"path": str(app_db)})
    assert kept(s, local)["state"] == "none"  # another profile, though it has the name
    found = s.dispatch("db.doctor")
    (warning,) = found.warnings
    assert warning.code == "NAMES_LEFT" and "2 tables" in warning.message
    assert warning.hint == "toft db doctor --repair"
    done = ok(s.dispatch("db.doctor", repair=True))
    assert done.report["repaired"] == [{"code": "NAMES_LEFT", "outcome": "fixed", "hint": None}]
    assert ok(s.dispatch("db.doctor")).warnings == ()


def test_the_doctor_looks_at_each_profile_once(s, local, app_db, monkeypatch):
    for i in range(3):
        add_profile(s, f"p{i}", "sqlite", settings={"path": str(app_db)})
        ok(s.dispatch("db.load_names", profile=f"p{i}"))
    asked: list[str] = []
    read = HandlerContext.read
    monkeypatch.setattr(
        HandlerContext, "read", lambda c, op, **p: (asked.append(op), read(c, op, **p))[1]
    )
    ok(s.dispatch("db.doctor"))
    assert sorted(asked) == ["vault.list", *["vault.show"] * 4]


def test_a_level_that_never_loaded_a_name_has_nothing_to_find(s):
    assert ok(s.dispatch("db.doctor", repair=True)).report["found"] == 0
    assert not catalog_file().exists()


def test_personal_keeps_no_name(app_db):
    make_tenants("acme")  # Personal comes with the first
    with inline_session(modules=(toft_db.MODULE,), tenant="personal") as s:
        add_profile(s, "local", "sqlite", settings={"path": str(app_db)})
        for operation in ("db.load_names", "db.names", "db.forget_names"):
            error = failed(s.dispatch(operation, profile="local"), "NAMES_NOT_AT_PERSONAL")
            assert "toft db list local" in error.hint
    assert not catalog_file("personal").exists()


# -- forgetting -------------------------------------------------------------------------------


def test_one_call_forgets_them_and_the_file_has_none_of_them_left(s, local, shop):
    ok(s.dispatch("db.load_names", profile=local))
    ok(s.dispatch("db.load_columns", profile=local, table=number_of(s, local, "orders")))
    ok(s.dispatch("db.load_names", profile=shop))
    assert ok(s.dispatch("db.forget_names", profile=local)).report["forgotten"] == 2
    assert kept(s, local)["state"] == "none" and kept(s, shop)["state"] == "kept"
    left = b"".join(p.read_bytes() for p in catalog_file().parent.glob("db.sqlite*"))
    assert b"amount" not in left and b"Leads" in left
    assert ok(s.dispatch("db.forget_names", profile=local)).report["forgotten"] == 0


def test_nothing_is_left_of_them_in_the_log_either_while_a_page_is_open(s, local):
    ok(s.dispatch("db.load_names", profile=local))
    with closing(sqlite3.connect(catalog_file())) as page:  # so the file's log is not closed
        assert page.execute("SELECT count(*) FROM tables").fetchall() == [(2,)]
        ok(s.dispatch("db.forget_names", profile=local))
        log = catalog_file().with_name("db.sqlite-wal")
        assert log.exists() and b"orders" not in log.read_bytes() + catalog_file().read_bytes()


def test_nothing_is_left_of_the_old_ones_after_a_new_load_while_a_page_is_open(s, local, app_db):
    with closing(sqlite3.connect(app_db)) as conn:
        conn.execute("CREATE TABLE zq_gone (id INTEGER)")
        ok(s.dispatch("db.load_names", profile=local))
        assert "zq_gone" in [t["name"] for t in kept(s, local)["tables"]]
        conn.execute("DROP TABLE zq_gone")
    with closing(sqlite3.connect(catalog_file())) as page:  # so the file's log is not closed
        assert page.execute("SELECT count(*) FROM tables").fetchall() == [(3,)]
        ok(s.dispatch("db.load_names", profile=local))
        log = catalog_file().with_name("db.sqlite-wal")
        left = log.read_bytes() + catalog_file().read_bytes()
        assert log.exists() and b"zq_gone" not in left and b"orders" in left


def test_forgetting_what_was_never_loaded_makes_no_catalog(s, local):
    assert ok(s.dispatch("db.forget_names", profile=local)).report["forgotten"] == 0
    assert not catalog_file().exists()


# -- what nobody may read of them -------------------------------------------------------------

MARK = "zq_secret_7f3a"


def test_no_name_is_in_run_history_a_log_or_a_temp_scope(s, shop, postgres, caplog, capfd):
    caplog.set_level("DEBUG")
    postgres.schemas = ["public", f"s{MARK}"]
    postgres.relations = [("public", f"t{MARK}", "r"), (f"s{MARK}", "x", "r")]
    postgres.columns = {
        ("public", f"t{MARK}"): [(1, f"c{MARK}", f"y{MARK}", True, f"d{MARK}")],
        (f"s{MARK}", "x"): [(1, "n", "integer", True, None)],
    }
    results = [ok(s.dispatch("db.load_names", profile=shop))]
    rows = kept(s, shop)["tables"]
    results += [ok(s.dispatch("db.load_columns", profile=shop, table=t["number"])) for t in rows]
    postgres.columns = {}
    results.append(s.dispatch("db.load_columns", profile=shop, table=rows[0]["number"]))
    assert not results[-1].ok
    postgres.fail["FROM pg_attribute"] = RuntimeError(f"no {MARK}")
    results.append(s.dispatch("db.load_columns", profile=shop, table=rows[0]["number"]))
    results.append(ok(s.dispatch("db.forget_names", profile=shop)))
    for res in results:
        assert MARK not in json.dumps(res.to_dict(), default=str), res.operation
    with RunCatalog.for_tenant(s.context) as cat:
        history = cat.query("SELECT * FROM runs") + cat.query("SELECT * FROM logs")
    assert MARK not in json.dumps(history, default=str)
    assert MARK not in caplog.text and MARK not in "".join(capfd.readouterr())
    s.close()
    for file in toft_home().rglob("*"):
        if file.is_file():
            assert MARK.encode() not in file.read_bytes(), file


def test_what_is_kept_holds_no_default_no_setting_and_no_user(s, postgres):
    # each setting has letters that no digest has: where the profile points is kept as one, and
    # one in seventy held a host named db2 by chance
    settings = {"host": "host-of-shop", "database": "shop-data", "user": "shop-user"}
    postgres.user = settings["user"]
    add_profile(s, "warehouse", "postgres", secret=postgres.password, settings=settings)
    ok(s.dispatch("db.load_names", profile="warehouse"))
    number = number_of(s, "warehouse", "orders")
    ok(s.dispatch("db.load_columns", profile="warehouse", table=number))
    s.close()
    held = b"".join(p.read_bytes() for p in catalog_file().parent.glob("db.sqlite*"))
    assert b"orders" in held
    for word in ("nextval", "add_order", "order_seq", postgres.password, *settings.values()):
        assert word.encode() not in held, word


def test_an_archived_tenant_reads_its_names_and_loads_none(local, s):
    ok(s.dispatch("db.load_names", profile=local))
    number = number_of(s, local, "orders")
    s.close()
    ok(tenant_command("tenant.archive", name="t"))
    with inline_session(modules=(toft_db.MODULE,)) as again:
        assert kept(again, local)["count"] == 2
        failed(again.dispatch("db.load_names", profile=local), "TENANT_ARCHIVED")
        failed(again.dispatch("db.load_columns", profile=local, table=number), "TENANT_ARCHIVED")
        failed(again.dispatch("db.forget_names", profile=local), "TENANT_ARCHIVED")
        failed(again.dispatch("db.doctor", repair=True), "TENANT_ARCHIVED")
        assert ok(again.dispatch("db.doctor")).report["found"] == 0


# -- the catalog ------------------------------------------------------------------------------


def load(profile: str, *tables: str, loaded_at: str = "2026-12-28T10:00:00.000+00:00") -> Load:
    named = [Named("s", False, name, "table") for name in tables]
    return Load(Whose(profile, "here"), loaded_at, None, False, 0, [named])


def test_a_list_goes_in_whole_or_not_at_all(s):
    whose = Whose(new_id(), "here")

    def broken():
        yield [Named("s", False, "a", "table")]
        raise HandlerError(ErrorCategory.INTERNAL, "HALF", "half way", "nothing")

    with NamesCatalog.for_tenant(s.context) as cat:
        cat.keep(load(whose.profile, "old"), whose)
        with pytest.raises(HandlerError):
            half = Load(whose, "2026-12-29T10:00:00.000+00:00", None, False, 0, broken())
            cat.keep(half, whose)
        assert [t.name for t in cat.tables(cat.of(whose.profile).id)] == ["old"]


def test_columns_are_kept_of_a_table_of_the_list_alone(s):
    with NamesCatalog.for_tenant(s.context) as cat:
        for one in "ab":
            cat.keep(load(one, one), Whose(one, "here"))
        a, b = (cat.of(one).id for one in "ab")
        (theirs,) = cat.tables(b)
        read = Columns(a, theirs.id, 0, [("id", "text")], 0)
        assert cat.keep_columns(read, Whose("a", "here")) == "newer"
        assert [t.columns for t in cat.tables(b)] == [None]
