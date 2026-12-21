"""No password, connection string or bound value reaches a report, an error, run history, a
log or a file (criterion 7). A marker password sits in each profile, and the fake drivers
plant it, with a connection string and a bound value, in their errors; then every result,
every run and log row, everything logged or written to fd 1 and 2, and every byte under
TOFT_HOME is searched for each one."""

from __future__ import annotations

import json
import logging

import toft_db
from toft.contracts import ExecutionResult
from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog
from toft.testing import add_profile, inline_session
from toft_db.configs import OracleConfig
from toft_db.engines import Login

from .conftest import SECRET
from .fakes import OracleDatabaseError, PgError, PgOperationalError

DSN = f"scott/{SECRET}@db1.example:1521/ORCL"  # a connection string with its password
BOUND = "bound-4e1c-value"  # what a driver may echo of a bound value
MARKERS = (SECRET, DSN, BOUND, "db1.example")


def text_of(res: ExecutionResult) -> str:
    issues = " ".join(f"{i.message} {i.hint}" for i in (*res.errors, *res.warnings))
    return json.dumps(res.to_dict(), default=str) + repr(res) + issues


def run_rows(s) -> str:
    with RunCatalog.for_tenant(s.context) as cat:
        rows = cat.query("SELECT * FROM runs") + cat.query("SELECT * FROM logs")
    return json.dumps(rows, default=str)


def every_byte() -> bytes:
    return b"".join(p.read_bytes() for p in sorted(toft_home().rglob("*")) if p.is_file())


def test_no_db_operation_writes_a_password_anywhere(oracle, postgres, app_db, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    with inline_session(modules=(toft_db.MODULE,)) as s:
        oracle_at = {"dsn": "db1:1521/ORCL", "user": "scott"}
        add_profile(s, "erp", "oracle", secret=SECRET, settings=oracle_at)
        pg_at = {"host": "db2", "database": "shop", "user": "app"}
        add_profile(s, "shop", "postgres", secret=SECRET, settings=pg_at)
        add_profile(s, "local", "sqlite", settings={"path": str(app_db)})
        results, rows = _everything(s, oracle, postgres)
    assert oracle.logins[0]["password"] == SECRET  # the driver got it, and nothing else did
    assert results["query-error-pg"].errors[0].code == "DB_TIMEOUT"
    for what, res in results.items():
        assert not [m for m in MARKERS if m in text_of(res)], what
    assert not [m for m in MARKERS if m in rows]
    assert not [m for m in MARKERS if m in caplog.text]
    out, err = capfd.readouterr()
    assert not [m for m in MARKERS if m in out + err]
    written = every_byte()  # the session closed: its catalogs, logs and temp scopes
    assert not [m for m in MARKERS if m.encode() in written]


def _everything(s, oracle, postgres) -> tuple[dict[str, ExecutionResult], str]:
    """Each db operation, succeeding and refused, with the markers planted; then the
    tenant's runs and logs."""
    erp, shop, local = "erp", "shop", "local"
    said = f"connect {DSN} failed with :1 = {BOUND}"
    results = {
        "probe": s.dispatch("db.probe", profile=erp),
        "probe-pg": s.dispatch("db.probe", profile=shop),
        "probe-sqlite": s.dispatch("db.probe", profile=local),
        "test": s.dispatch("vault.test", name=erp),
        "list": s.dispatch("db.list", profile=erp, oracle={"arraysize": 50}),
        "show": s.dispatch("db.show", profile=shop, object="orders"),
        "schema-bad-value": s.dispatch(
            "db.connector_schema", platform="oracle", values={"arraysize": SECRET}
        ),
        "call-bad-value": s.dispatch("db.list", profile=erp, oracle={"arraysize": SECRET}),
        "call-bad-key": s.dispatch("db.list", profile=erp, oracle={SECRET: 1}),
    }
    login_in_dsn = {"dsn": DSN, "user": "x"}  # the vault's own refusal: it keeps nothing
    results["dsn-with-login"] = s.dispatch(
        "vault.add", name="indsn", platform="oracle", secret=SECRET, settings=login_in_dsn
    )
    user_in_dsn = {"dsn": "loginname@dbx/ORCL", "user": "x"}
    add_profile(s, "userindsn", "oracle", secret=SECRET, settings=user_in_dsn)
    results["user-in-dsn"] = s.dispatch("db.probe", profile="userindsn")
    assert "loginname" not in text_of(results["user-in-dsn"])
    oracle.fail["FROM all_objects"] = OracleDatabaseError(f"ORA-00942: {said}")
    results["query-error"] = s.dispatch("db.list", profile=erp)
    oracle.fail["FROM all_objects"] = RuntimeError(said)  # no driver error: a bug's
    results["unexpected"] = s.dispatch("db.list", profile=erp)
    postgres.fail["pg_get_indexdef"] = PgError(said, sqlstate="57014")
    results["query-error-pg"] = s.dispatch("db.show", profile=shop, object="orders")
    oracle.login_error = OracleDatabaseError(f"ORA-01017: {said}")
    results["login-refused"] = s.dispatch("db.probe", profile=erp)
    postgres.login_error = PgOperationalError(f"FATAL:  password authentication failed {said}")
    results["login-refused-pg"] = s.dispatch("vault.test", name=shop)

    refused = {w for w, res in results.items() if not res.ok}
    assert refused == {
        "schema-bad-value", "call-bad-value", "call-bad-key", "dsn-with-login", "user-in-dsn",
        "query-error", "unexpected", "query-error-pg", "login-refused", "login-refused-pg",
    }  # fmt: skip
    return results, run_rows(s)


def test_a_login_never_shows_its_secret():
    login = Login(profile="erp", settings={}, secret=SECRET, config=OracleConfig())
    assert SECRET not in repr(login) and SECRET not in str(login)
