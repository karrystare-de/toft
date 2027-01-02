"""query.save: a text under a name, its revisions, what it refuses, and what is on disk after a
save that fails or a file changed by hand."""

from __future__ import annotations

import errno
import hashlib
import json
from typing import get_args

import pytest

import toft_query
from toft.contracts import Status
from toft.core.errors import HandlerError
from toft.core.paths import LONG_PATHS_HINT
from toft.core.sql_text import LAKES
from toft.testing import (
    act_before,
    fill_disk,
    inline_session,
    on_each_move,
    scope_not_registered,
)
from toft_db.platforms import PLATFORMS
from toft_query.catalog import QueryCatalog
from toft_query.configs import QueriesConfig
from toft_query.params import Engine

from .conftest import MODULES, ORDERS, files, folder, names, ok, refused, save

MARKER = "hunter2-Marker"


def shown(s, name: str = "orders", **params) -> dict:
    return ok(s.dispatch("query.show", name=name, **params))


def artifact(s, name: str = "orders") -> dict:
    found = ok(s.dispatch("artifacts.find", type="query", name=name, exact=True))["artifacts"]
    assert len(found) == 1, found
    return found[0]


def test_the_module_keeps_a_scope_and_artifacts_and_runs_in_main():
    spec = toft_query.MODULE
    assert (spec.name, spec.owns_scope, spec.scope) == ("query", True, "query")
    assert spec.artifact_types == ("query",)
    assert {h.runs_in for h in spec.handlers} == {"main"}
    assert spec.config_cls().max_text_bytes == 1_000_000


def test_a_query_is_written_for_a_platform_db_runs_sql_on_or_for_the_lakes():
    assert set(get_args(Engine)) == {*PLATFORMS, LAKES}


def test_the_first_save_tells_that_the_folders_scope_has_no_artifact(s, monkeypatch):
    told = scope_not_registered(monkeypatch)
    done = s.dispatch("query.save", name="orders", sql=ORDERS, engine="sqlite")
    assert done.ok and [*files().values()] == [ORDERS.encode()]
    told(done, "query")
    save(s, "other")  # which tells nothing: its folder is there by now


def test_a_first_save_makes_the_query_its_artifact_and_its_file(s):
    made = save(s, description="What each region ordered")
    digest = hashlib.sha256(ORDERS.encode()).hexdigest()
    assert made == {
        "name": "orders",
        "id": made["id"],
        "engine": "sqlite",
        "rev": 1,
        "latest": 1,
        "new": True,
        "changed": True,
        "restored": False,
        "sha256": digest,
        "bytes": len(ORDERS),
        "binds": ["region"],
        "secret_binds": [],
        "saved_at": made["saved_at"],
    }
    line = artifact(s)
    assert (line["id"], line["type"]) == (made["id"], "query")
    assert line["description"] == "What each region ordered"
    assert files() == {f"{made['id']}/1.sql": ORDERS.encode()}


def test_a_dry_run_says_what_a_save_would_keep_and_keeps_nothing(s):
    said = ok(s.dispatch("query.save", name="orders", sql=ORDERS, engine="sqlite", dry_run=True))
    assert (said["id"], said["rev"], said["new"], said["binds"]) == (None, 1, True, ["region"])
    assert said["dry_run"] is True and files() == {}
    assert names(s.dispatch("query.list")) == []
    made = save(s)
    for sql, rev, new in ((ORDERS, 1, False), ("SELECT 2", 2, True)):
        asked = {"name": "orders", "sql": sql, "engine": "sqlite"}
        said = ok(s.dispatch("query.save", dry_run=True, **asked))
        assert (said["id"], said["rev"], said["new"]) == (made["id"], rev, new)
    assert list(files()) == [f"{made['id']}/1.sql"]


@pytest.mark.parametrize(
    "asked",
    [
        {"after": 0},
        {"after": 7},
        {"engine": "postgres"},
        {"name": "Orders"},
        {"name": "other", "sql": " "},
        {"name": "other", "sql": "a\ud800b"},
        {"name": "other", "sql": f"SELECT 'postgresql://app:{MARKER}@db2/shop'"},
        {"name": "other", "description": "x" * 2001},
        {"name": "other", "after": 1},
    ],
)
def test_a_dry_run_refuses_what_the_save_does(s, asked):
    save(s)
    before = files()
    asked = {"name": "orders", "sql": "SELECT 2", "engine": "sqlite", **asked}
    dry = s.dispatch("query.save", dry_run=True, **asked)
    assert files() == before
    real = s.dispatch("query.save", **asked)
    assert [(e.code, e.message) for e in dry.errors] == [(e.code, e.message) for e in real.errors]
    assert real.errors


def test_another_text_is_a_revision_and_the_same_one_is_not(s):
    first = save(s)
    again = save(s)
    assert (again["rev"], again["new"], again["saved_at"]) == (1, False, first["saved_at"])
    second = save(s, sql="SELECT 2")
    assert (second["id"], second["rev"], second["new"]) == (first["id"], 2, True)
    assert sorted(files()) == [f"{first['id']}/1.sql", f"{first['id']}/2.sql"]
    # a text kept before is that revision again, and the latest one from now on
    back = save(s)
    assert (back["rev"], back["new"]) == (1, False)
    assert (shown(s)["rev"], shown(s)["sql"]) == (1, ORDERS)
    assert save(s, sql="SELECT 3")["rev"] == 3  # a number never comes to mean another text


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 FROM users WHERE password = :password AND token = :token",
        "SELECT 1\r\n-- trailing \n\n",
        "SELECT 'Đơn hàng' AS n",
        "SELECT\t1",
    ],
)
def test_a_text_is_kept_byte_for_byte(s, sql):
    save(s, sql=sql)
    assert shown(s)["sql"] == sql
    assert list(files().values()) == [sql.encode("utf-8")]


def test_the_description_is_kept_unless_given_and_cleared_with_an_empty_one(s):
    save(s, description="Weekly")
    save(s, sql="SELECT 2")
    assert shown(s)["description"] == "Weekly"
    save(s, sql="SELECT 2", description="Daily")
    assert shown(s)["description"] == "Daily"
    save(s, sql="SELECT 2", description="")
    assert shown(s)["description"] is None


@pytest.mark.parametrize(
    "name", ["Orders", "", ".orders", "a b", "a/b", "../x", "x" * 101, "pérez", "personal:"]
)
def test_a_name_that_breaks_the_rule_is_refused_with_the_rule(s, name):
    e = refused(s.dispatch("query.save", name=name, sql=ORDERS, engine="sqlite"), "BAD_QUERY_NAME")
    assert "lower-case letters" in e.hint
    assert name == "" or name not in e.message
    assert files() == {}


@pytest.mark.parametrize("name", ["con", "nul.txt", "orders.", "com1"])
def test_a_name_no_file_could_have_is_a_query_like_any_other(s, name):
    """Files are named by the query's id, so two names one file system takes for one, or
    refuses, are two queries here."""
    save(s, name="orders", sql="SELECT 1")
    save(s, name=name, sql="SELECT 2")
    assert (shown(s, "orders")["sql"], shown(s, name)["sql"]) == ("SELECT 1", "SELECT 2")
    assert not any(name in path for path in files())


def test_a_text_of_exactly_the_limit_is_kept_and_one_byte_more_is_not():
    with inline_session(modules=MODULES, query=QueriesConfig(max_text_bytes=20)) as s:
        most = "SELECT 'é' -- 5678 "  # 19 characters, 20 bytes
        assert len(most.encode("utf-8")) == 20
        assert save(s, sql=most)["bytes"] == 20
        res = s.dispatch("query.save", name="orders", sql=most + "9", engine="sqlite")
        e = refused(res, "QUERY_TOO_LARGE")
        assert "21 bytes" in e.message and "20" in e.message
        assert "toft.init(query=QueriesConfig(max_text_bytes=" in e.hint
        assert len(files()) == 1


def test_a_config_that_lets_nothing_in_is_refused():
    with pytest.raises(HandlerError) as e:
        QueriesConfig(max_text_bytes=0)
    assert e.value.code == "INVALID_CONFIG"


@pytest.mark.parametrize("sql", ["", "  \n\t", "SELECT '\ud800'"])
def test_a_text_that_is_none_is_refused(s, sql):
    refused(s.dispatch("query.save", name="orders", sql=sql, engine="sqlite"), "INVALID_PARAMS")
    assert files() == {} and names(s.dispatch("query.list")) == []


def test_another_engine_is_refused_and_says_what_to_do(s):
    made = save(s)
    res = s.dispatch("query.save", name="orders", sql="SELECT 2", engine="postgres")
    e = refused(res, "ENGINE_MISMATCH")
    assert "sqlite" in e.message and "postgres" in e.message
    assert "another name" in e.hint and f"toft artifacts set_status {made['id']} archived" in e.hint
    assert shown(s)["sql"] == ORDERS
    # what the hint says works: the name is free then, for a query of its own
    ok(s.dispatch("artifacts.set_status", id=made["id"], status="archived"))
    other = save(s, sql="SELECT 2", engine="postgres")
    assert (other["rev"], other["engine"]) == (1, "postgres") and other["id"] != made["id"]


def test_an_unknown_engine_is_refused_with_those_there_are(s):
    res = s.dispatch("query.save", name="orders", sql=ORDERS, engine="mysql")
    e = refused(res, "INVALID_PARAMS")
    assert "oracle" in (e.hint or "") + e.message and "sqlite" in (e.hint or "") + e.message


@pytest.mark.parametrize(
    "engine, bind",
    [("sqlite", "?"), ("oracle", ":1"), ("oracle", ":_a"), ("postgres", "%s"),
     ("postgres", "%(vùng)s"), ("postgres", "%(order-id)s")],
)  # fmt: skip
def test_a_text_whose_binds_cannot_be_read_is_refused_before_it_is_kept(s, engine, bind):
    res = s.dispatch("query.save", name="orders", sql=f"SELECT 1 WHERE a = {bind}", engine=engine)
    refused(res, "SQL_UNREADABLE")
    assert files() == {} and names(s.dispatch("query.list")) == []


def test_a_text_with_a_credential_in_it_is_refused_and_never_repeated(s):
    sql = f"SELECT * FROM dblink('postgresql://app:{MARKER}@db2/shop', 'SELECT 1')"
    res = s.dispatch("query.save", name="orders", sql=sql, engine="postgres")
    e = refused(res, "SECRET_IN_TEXT")
    assert MARKER not in e.message + (e.hint or "")
    assert files() == {} and names(s.dispatch("query.list")) == []


def test_a_failed_first_save_takes_back_no_artifact_another_save_completed(s, monkeypatch):
    """The write lock is let go between the failure and the undoing: another process's save of
    the name finds the artifact there, and gives it its first revision."""
    others: list[dict] = []
    with inline_session(modules=MODULES) as other, monkeypatch.context() as disk:

        def later() -> None:  # before the failed save takes the lock again
            disk.undo()  # there is room again
            others.append(save(other, sql="SELECT 'theirs'"))

        fill_disk(disk, ends=".sql")
        act_before(
            monkeypatch, QueryCatalog, "transaction",
            lambda: act_before(monkeypatch, QueryCatalog, "transaction", later),
        )  # fmt: skip
        refused(s.dispatch("query.save", name="orders", sql=ORDERS, engine="sqlite"), "DISK_FULL")
    kept = ok(s.dispatch("query.show", name="orders"))
    assert (kept["id"], kept["sql"]) == (others[0]["id"], "SELECT 'theirs'")


@pytest.mark.parametrize(
    "engine, sql",
    [
        ("oracle", f"CREATE USER app IDENTIFIED BY {MARKER}"),
        ("oracle", f'ALTER USER app\n  identified by "{MARKER}!"'),
        ("oracle", f"CREATE DATABASE LINK x CONNECT TO app IDENTIFIED BY {MARKER} USING 'db2'"),
        ("oracle", f"SELECT 1 FROM dual -- alter user app identified by {MARKER}"),
        ("postgres", f"ALTER ROLE app WITH PASSWORD '{MARKER}'"),
        ("postgres", f"SELECT 1 -- ALTER ROLE app PASSWORD '{MARKER}'"),
        ("postgres", f"SELECT dblink_exec('db2', 'ALTER ROLE app PASSWORD ''{MARKER}''')"),
        ("oracle", f"SELECT 1 FROM dual -- alter role app identified by {MARKER}"),
        ("oracle", f"SELECT pkg.copy('app/{MARKER}@db2') FROM dual"),
        ("oracle", f"SELECT pkg.copy(q'[app/{MARKER}@db2:1521/shop]') FROM dual"),
        ("oracle", f"/* sqlplus -s app/{MARKER}@db2 */ SELECT 1 FROM dual"),
        ("oracle", f"-- app/{MARKER}@db2.corp.com:1521/shop\nSELECT 1 FROM dual"),
        ("postgres", f"SELECT * FROM dblink('password={MARKER}', $$SELECT 1$$) AS t(a int)"),
        ("postgres", f"SELECT * FROM dblink($$PASSWORD={MARKER} port=5432$$, 'SELECT 1')"),
        ("sqlite", f"SELECT 'db_pwd={MARKER};timeout=3'"),
    ],
)
def test_a_password_is_refused_where_sql_can_hold_one(s, engine, sql):
    e = refused(s.dispatch("query.save", name="orders", sql=sql, engine=engine), "SECRET_IN_TEXT")
    assert MARKER not in e.message + (e.hint or "")
    assert files() == {} and names(s.dispatch("query.list")) == []


@pytest.mark.parametrize(
    "engine, sql",
    [
        ("oracle", "SELECT sql_text FROM v$sql WHERE sql_text LIKE '%IDENTIFIED BY %'"),
        ("oracle", "SELECT 1 FROM dual -- rows identified by customer, sales/bi@corp.com knows"),
        ("oracle", "SELECT 'customers identified by region' FROM dual WHERE password = 'x'"),
        ("oracle", "SELECT 'ALTER USER ' || u || ' IDENTIFIED BY ' || :pw FROM dual"),
        ("oracle", "SELECT 1 FROM dual -- then ALTER USER app IDENTIFIED BY &pw"),
        ("postgres", "SELECT 'ALTER ROLE app PASSWORD ' || quote_literal(%(pw)s)"),
        ("sqlite", "SELECT a/b, 'https://corp.com/a/b@2x', 'orders/2026/q3@v2' FROM t"),
        ("sqlite", "SELECT * FROM logs WHERE line LIKE '%password=%' OR line = 'password=' || :p"),
        ("sqlite", "SELECT 'password=***', 'app/***@db2', 'password=:pw', 'app/&pw@db2'"),
        ("postgres", "SELECT password, 'x' AS pwd FROM users WHERE password IS NULL"),
    ],
)
def test_a_text_that_only_speaks_of_passwords_is_saved(s, engine, sql):
    assert save(s, sql=sql, engine=engine)["rev"] == 1


def test_only_this_module_writes_the_sql_files(s):
    made = save(s)
    path = f"{made['id']}/1.sql"
    other = b"SELECT 'other'"
    refused(s.dispatch("storage.write_file", other, scope="query", path=path), "SCOPE_OWNED")
    refused(s.dispatch("storage.trash", scope="query"), "SCOPE_OWNED")
    refused(s.dispatch("storage.rename", scope="query", new="mine"), "SCOPE_OWNED")
    refused(s.dispatch("storage.path", scope="query", relative=path, write=True), "SCOPE_OWNED")
    assert files() == {f"{made['id']}/1.sql": ORDERS.encode()}


def test_history_keeps_what_was_saved_but_never_its_text(s):
    res = s.dispatch("query.save", name="orders", sql=f"SELECT '{MARKER}'", engine="sqlite",
                     description="Weekly")  # fmt: skip
    ok(res)
    run = ok(s.dispatch("runs.show", run_id=res.run_id))
    kept = json.dumps(run, default=str)
    assert MARKER not in kept and "Weekly" not in kept
    assert run["params"]["sql"] == "<23 not recorded>"
    kept = run["result"]["report"]
    assert (kept["name"], kept["rev"], kept["new"]) == ("orders", 1, True)


def test_a_first_save_whose_file_cannot_be_written_leaves_its_name_for_the_next(s, monkeypatch):
    with monkeypatch.context() as m:
        fill_disk(m, ends=".sql")
        res = s.dispatch("query.save", name="orders", sql=ORDERS, engine="sqlite")
    e = refused(res, "DISK_FULL")
    left = artifact(s)["id"]
    assert e.hint.startswith("Free space")
    assert f"The query `orders` is registered all the same, as artifact {left}" in e.hint
    assert files() == {}
    listed = s.dispatch("query.list")
    assert [(q["name"], q["rev"]) for q in listed.report["queries"]] == [("orders", None)]
    assert ["its first save has not finished" in w.message for w in listed.warnings] == [True]
    made = save(s)
    assert (made["id"], made["rev"], made["new"]) == (left, 1, True)


def test_a_later_save_whose_file_cannot_be_written_changes_nothing(s, monkeypatch):
    save(s, description="Weekly")
    with monkeypatch.context() as m:
        fill_disk(m, ends=".sql")
        res = s.dispatch("query.save", name="orders", sql="SELECT 2", engine="sqlite",
                         description="Daily")  # fmt: skip
    refused(res, "DISK_FULL")
    now = shown(s)
    assert (now["rev"], now["sql"], now["description"]) == (1, ORDERS, "Weekly")
    assert save(s, sql="SELECT 2")["rev"] == 2


def test_a_description_artifacts_refuses_keeps_no_revision(s):
    save(s)
    res = s.dispatch("query.save", name="orders", sql="SELECT 2", engine="sqlite",
                     description="x" * 2001)  # fmt: skip
    assert res.status is Status.FAILED
    now = shown(s)
    assert (now["rev"], now["sql"]) == (1, ORDERS)
    refused(
        s.dispatch("query.save", name="new", sql=ORDERS, engine="sqlite", description="x" * 2001),
        res.errors[0].code,
    )
    assert names(s.dispatch("query.list")) == ["orders"]


def test_a_file_whose_path_is_too_long_says_so_and_nothing_is_saved(s, monkeypatch):
    def too_long(source, target):
        if target.endswith(".sql"):
            raise OSError(errno.ENAMETOOLONG, "File name too long")

    with monkeypatch.context() as patched:
        on_each_move(patched, too_long)
        e = refused(
            s.dispatch("query.save", name="orders", sql=ORDERS, engine="sqlite"), "PATH_TOO_LONG"
        )
    assert "revision 1" in e.message and e.hint.startswith(LONG_PATHS_HINT)
    assert files() == {}


@pytest.mark.parametrize("damage", ["changed", "longer", "gone", "folder"])
def test_saving_a_text_again_puts_back_a_file_changed_by_hand(s, damage):
    made = save(s)
    path = next(p for p in _paths() if p.name == "1.sql")
    if damage in ("gone", "folder"):
        path.unlink()
    if damage == "folder":
        path.mkdir()
    if damage == "changed":
        path.write_bytes(ORDERS.replace("id", "ix").encode())
    if damage == "longer":
        path.write_bytes(ORDERS.encode() + b" ")
    if damage == "folder":
        res = s.dispatch("query.save", name="orders", sql=ORDERS, engine="sqlite")
        e = refused(res, "WRITE_FAILED")  # a folder in its place is a person's to remove
        assert "revision 1" in e.message
        return
    again = save(s)
    assert (again["rev"], again["new"], again["saved_at"]) == (1, False, made["saved_at"])
    assert files() == {f"{made['id']}/1.sql": ORDERS.encode()}


def test_a_damaged_earlier_revision_is_put_back_and_the_latest_stays(s):
    """The hint of QUERY_CORRUPT: what it says to do must not change which SQL runs."""
    made = save(s, sql="SELECT 1")
    save(s, sql="SELECT 2")
    path = folder() / made["id"] / "1.sql"
    path.write_bytes(b"SELECT 9")
    (told,) = s.dispatch("query.show", name="orders", rev=1).warnings
    assert told.code == "QUERY_CORRUPT" and "revision 2 stays the latest" in told.hint
    res = s.dispatch("query.save", name="orders", sql="SELECT 1", engine="sqlite")
    report = res.report
    assert (report["rev"], report["latest"]) == (1, 2)
    assert (report["new"], report["restored"]) == (False, True)
    (w,) = res.warnings
    assert w.code == "LATEST_KEPT" and "revision 2 stays the latest" in w.message
    assert path.read_bytes() == b"SELECT 1"
    assert (shown(s)["rev"], shown(s)["sql"]) == (2, "SELECT 2")
    assert names(s.dispatch("query.search", text="2")) == ["orders"]
    again = save(s, sql="SELECT 1")  # and once more, as the warning says
    assert (again["latest"], again["restored"], shown(s)["sql"]) == (1, False, "SELECT 1")


def test_list_says_when_a_query_last_changed(s):
    save(s, sql="SELECT 1")
    second = save(s, sql="SELECT 2")

    def updated() -> str:
        (line,) = ok(s.dispatch("query.list"))["queries"]
        return line["updated"]

    before = updated()
    assert before >= second["saved_at"]
    save(s, sql="SELECT 2")
    assert updated() == before  # nothing changed
    save(s, sql="SELECT 1")
    assert updated() > before  # an earlier text is the latest again


def _paths():
    return list(folder().rglob("*"))
