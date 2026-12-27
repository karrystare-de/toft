"""The names of a profile's tables and columns, kept for what an editor offers: `db.load_names`,
`db.load_columns`, `db.names` and `db.forget_names`, and their catalog."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest

import toft_db
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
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
from toft_db.catalog import NamesCatalog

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
    failed(s.dispatch("db.names", profile=local, table=number + 50), "NAMES_CHANGED")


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


def test_a_name_nobody_would_type_is_left_out(s, erp, oracle):
    oracle.objects = [("SCOTT", "N" * 201, "TABLE"), ("SCOTT", "A\nB", "TABLE"),
                      ("SCOTT", "FINE", "TABLE")]  # fmt: skip
    done = ok(s.dispatch("db.load_names", profile=erp)).report
    assert (done["tables"], done["more"]) == (1, True)
    assert [t["name"] for t in kept(s, erp)["tables"]] == ["FINE"]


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


def test_a_profile_edited_while_its_names_were_read_does_not_get_them(s, erp, oracle):
    killed_mid_job(s, "db.load_names", profile=erp)
    ok(s.dispatch("vault.edit", name=erp, settings={"dsn": "db9:1521/OTHER"}))
    finish_left_jobs(s)
    assert kept(s, erp)["state"] == "elsewhere"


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


def test_what_is_kept_holds_no_default_no_setting_and_no_user(s, shop, postgres):
    ok(s.dispatch("db.load_names", profile=shop))
    ok(s.dispatch("db.load_columns", profile=shop, table=number_of(s, shop, "orders")))
    s.close()
    held = b"".join(p.read_bytes() for p in catalog_file().parent.glob("db.sqlite*"))
    for word in (b"nextval", b"db2", postgres.password.encode(), b"add_order", b"order_seq"):
        assert word not in held, word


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


# -- the catalog ------------------------------------------------------------------------------


def test_a_list_goes_in_whole_or_not_at_all(s):
    whose = names.Whose(new_id(), "here")

    def broken():
        yield [names.Named("s", False, "a", "table")]
        raise HandlerError(ErrorCategory.INTERNAL, "HALF", "half way", "nothing")

    with NamesCatalog.for_tenant(s.context) as cat:
        cat.keep(whose, "2026-12-28T10:00:00+00:00", False,
                 [[names.Named("s", False, "old", "table")]])  # fmt: skip
        with pytest.raises(HandlerError):
            cat.keep(whose, "2026-12-29T10:00:00+00:00", False, broken())
        assert [t.name for t in cat.tables(cat.of(whose.profile).id)] == ["old"]
