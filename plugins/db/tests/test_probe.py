"""`db.probe` (criterion 4): it logs in, runs one trivial call and says what the login may do;
it plans the profile's engine feature (`db[oracle]` for an oracle profile); `toft vault test
NAME` reaches it; and a refused login is LOGIN_FAILED with a hint. Every call runs through
the inline executor (the whole ticket path) with a fake driver."""

from __future__ import annotations

import json

import pytest

from toft.core.errors import HandlerError
from toft.core.packages import download_command
from toft.testing import add_profile, failed, ok, older_settings, plan_of
from toft_db.configs import OracleConfig, PostgresConfig
from toft_db.engines import Login, engine
from toft_db.platforms import PLATFORMS

from .conftest import SECRET
from .fakes import OracleDatabaseError, PgError, PgOperationalError

DRIVER_WORDS = "db1.example:1521/ORCL as scott"  # what a driver's message may say


def test_probe_plans_the_profiles_engine_feature(s, erp, shop, local):
    assert plan_of(s, "db.probe", profile=erp).features == ("db", "db[oracle]")
    assert plan_of(s, "db.probe", profile=shop).features == ("db", "db[postgres]")
    plan = plan_of(s, "db.probe", profile=local)
    assert plan.features == ("db", "db[sqlite]")
    assert [c.operation for c in plan.children] == ["db.sqlite"]  # its file, an outside path


def test_offline_every_hint_names_the_one_command_to_download(s, erp, cli, no_drivers):
    """A runtime without oracledb, as one built while offline: `toft db probe` says the
    command to run, the one the runtimes module names when the package store lacks the
    plan's features (`download_command`, which merges `db` into `db[oracle]`)."""
    assert download_command(plan_of(s, "db.probe", profile=erp).features) == (
        'toft runtimes download "db[oracle]"'
    )
    login = ("--settings", "dsn=db1:1521/ORCL", "--settings", "user=scott", "--secret", SECRET)
    code, out, err = cli("vault", "add", "erp", "--platform", "oracle", *login)
    assert code == 0, out + err
    code, out, _ = cli("--json", "db", "probe", "erp")
    (error,) = json.loads(out)["errors"]
    assert code != 0 and error["code"] == "DRIVER_MISSING"
    assert error["hint"].startswith(
        'A runtime gets "db[oracle]" for a profile on oracle: download it while online '
        '(toft --tenant acme runtimes download "db[oracle]") and run the call again.'
    )


def test_an_oracle_probe_says_what_the_login_may_do(s, erp, oracle):
    oracle.roles = ["CONNECT", "SELECT_CATALOG_ROLE"]
    oracle.privileges = ["CREATE SESSION", "CREATE TABLE", "SELECT ANY TABLE"]
    report = ok(s.dispatch("db.probe", profile=erp)).report
    assert report == {
        "platform": "oracle",
        "ok": True,
        "server": "19.3.0.0.0",
        "user": "SCOTT",
        "schema": "SCOTT",
        "may": ["connect", "create table", "read any table", "read the dictionary"],
        "roles": ["CONNECT", "SELECT_CATALOG_ROLE"],
        "privileges": ["CREATE SESSION", "CREATE TABLE", "SELECT ANY TABLE"],
    }
    (login,) = oracle.logins
    assert (login["user"], login["dsn"], login["password"]) == ("scott", "db1:1521/ORCL", SECRET)
    assert oracle.cursors[0]["sql"] == "SELECT 1 FROM dual"  # the trivial call first
    assert all(c.closed for c in oracle.connections)


def test_a_postgres_probe_says_what_the_login_may_do(s, shop, postgres):
    report = ok(s.dispatch("db.probe", profile=shop)).report
    assert report["may"] == [
        "connect",
        "create databases",
        "create in schema public",
        "read any table",
    ]
    assert (report["server"], report["user"], report["schema"]) == ("16.2", "app", "public")
    assert report["roles"] == ["pg_read_all_data", "readers"]
    assert report["privileges"] == ["CREATEDB"]
    (login,) = postgres.logins
    assert (login["host"], login["port"], login["dbname"]) == ("db2", 5432, "shop")
    assert "default_transaction_read_only=on" in login["options"]  # nothing here writes
    asked = [sql for sql, _ in postgres.connections[0].queries if not sql.startswith("SET ")]
    assert asked[0] == "SELECT 1"
    assert all(c.closed for c in postgres.connections)


def test_a_postgres_probe_of_a_superuser_warns_that_fetches_refuse_it(s, shop, postgres):
    res = ok(s.dispatch("db.probe", profile=shop))
    assert not res.warnings
    postgres.superuser = True
    res = ok(s.dispatch("db.probe", profile=shop))
    assert "SUPERUSER" in res.report["privileges"]
    (warning,) = res.warnings
    assert warning.code == "SUPERUSER_LOGIN" and "pg_read_all_data" in warning.hint


def test_an_sqlite_probe_opens_its_file_read_only(s, local, app_db):
    before = sorted(p.name for p in app_db.parent.iterdir())
    report = ok(s.dispatch("db.probe", profile=local)).report
    assert report["platform"] == "sqlite" and report["ok"] is True
    assert report["server"].startswith("SQLite 3.") and report["may"] == ["read"]
    assert sorted(p.name for p in app_db.parent.iterdir()) == before  # no journal beside it


def test_vault_test_reaches_the_probe(s, erp, local):
    report = ok(s.dispatch("vault.test", name=erp)).report
    assert (report["name"], report["platform"], report["ok"]) == ("erp", "oracle", True)
    assert report["user"] == "SCOTT"
    assert ok(s.dispatch("vault.test", name=local)).report["platform"] == "sqlite"


def test_vault_test_on_the_command_line(cli, oracle):
    assert (
        cli(
            "vault",
            "add",
            "erp",
            "--platform",
            "oracle",
            "--settings",
            "dsn=db1/ORCL",
            "--settings",
            "user=scott",
        )[0]
        == 0
    )
    code, out, err = cli("--json", "vault", "test", "erp")
    error = json.loads(out)["errors"][0]
    assert code != 0 and error["code"] == "NO_SECRET", out + err  # added without one
    assert "toft --tenant acme vault edit erp --secret -" in error["hint"]


@pytest.mark.parametrize(
    ("platform", "settings"),
    [
        ("oracle", {"dsn": "db1:1521/ORCL", "user": "scott"}),
        ("postgres", {"host": "db2", "database": "shop", "user": "app"}),
    ],
)
def test_a_server_profile_without_a_secret_is_refused_while_planning(s, platform, settings):
    """Refused in main, before any runtime is chosen or built: offline, NO_SECRET comes
    before PACKAGES_UNAVAILABLE, and explaining the call says it too."""
    add_profile(s, "bare", platform, settings=settings)
    with pytest.raises(HandlerError) as caught:
        plan_of(s, "db.probe", profile="bare")
    assert caught.value.code == "NO_SECRET"
    assert caught.value.hint == "Give it one: toft vault edit bare --secret -"
    explained = s.dispatch("runtimes.explain", operation="db.list", params={"profile": "bare"})
    assert [e.code for e in explained.errors] == ["NO_SECRET"]


def _all_closed(connections) -> bool:
    cursors = [cur for conn in connections for cur in conn.cursors]
    return bool(connections and cursors) and all(x.closed for x in [*connections, *cursors])


@pytest.mark.parametrize(
    ("operation", "failing"),
    [("db.probe", "SELECT 1 FROM dual"), ("db.list", "FROM all_objects")],
    ids=["the first call", "a later query"],
)
def test_an_oracle_failure_closes_every_cursor_and_the_connection(
    s, erp, oracle, operation, failing
):
    oracle.fail[failing] = OracleDatabaseError("ORA-00942: table or view does not exist")
    failed(s.dispatch(operation, profile=erp), "NOT_PERMITTED")
    assert _all_closed(oracle.connections)


@pytest.mark.parametrize(
    ("operation", "failing"),
    [("db.probe", "SELECT 1"), ("db.list", "FROM pg_class")],
    ids=["the first call", "a later query"],
)
def test_a_postgres_failure_closes_every_cursor_and_the_connection(
    s, shop, postgres, operation, failing
):
    postgres.fail[failing] = PgError("permission denied", sqlstate="42501")
    failed(s.dispatch(operation, profile=shop), "NOT_PERMITTED")
    assert _all_closed(postgres.connections)


def test_every_cursor_is_closed_after_a_call_that_succeeds(s, erp, shop, oracle, postgres):
    ok(s.dispatch("db.show", profile=erp, object="SCOTT.EMP"))
    ok(s.dispatch("db.show", profile=shop, object="public.orders"))
    assert _all_closed(oracle.connections) and _all_closed(postgres.connections)


@pytest.mark.parametrize(
    ("platform", "settings", "other"),
    [
        ("oracle", {"dsn": "db1:1521/ORCL", "user": "scott"}, PostgresConfig()),
        ("postgres", {"host": "db2", "database": "shop", "user": "app"}, OracleConfig()),
    ],
)
def test_an_engine_given_another_platforms_config_refuses_it_before_it_connects(
    oracle, postgres, platform, settings, other
):
    login = Login(profile="erp", settings=settings, secret=SECRET, config=other)
    with pytest.raises(HandlerError) as caught, engine(PLATFORMS[platform]).opened(login):
        pass
    assert caught.value.code == "WRONG_CONNECTOR_CONFIG"
    assert caught.value.hint and type(other).__name__ in caught.value.message
    assert not oracle.logins and not postgres.logins


def test_a_probes_run_history_keeps_no_login_name(s, erp, shop):
    """Probe reports who the database says is logged in; run history keeps the platform,
    whether it answered and its server, never the login (a login is sensitive, as in a
    dsn)."""
    for profile in (erp, shop):
        ok(s.dispatch("db.probe", profile=profile))
    runs = ok(s.dispatch("runs.list", limit=10)).report["runs"]
    shown = [ok(s.dispatch("runs.show", run_id=r["run_id"])).report for r in runs]
    probes = [r for r in shown if r["operation"] == "db.probe"]
    assert len(probes) == 2
    for run in probes:
        assert set(run["result"]["report"]) == {"platform", "ok", "server"}
    held = json.dumps(shown, default=str)
    assert "SCOTT" not in held and '"app"' not in held


def test_a_refused_login_is_login_failed_with_a_hint(s, erp, oracle):
    oracle.password = "another"
    error = failed(s.dispatch("db.probe", profile=erp), "LOGIN_FAILED")
    assert "ORA-01017" in error.message and "user name or password" in error.message
    assert "toft vault edit erp --secret -" in error.hint
    tested = failed(s.dispatch("vault.test", name=erp), "LOGIN_FAILED")  # the probe's own
    assert "toft vault edit erp --secret -" in tested.hint


def test_a_refused_postgres_login_is_login_failed(s, shop, postgres):
    postgres.password = "another"
    error = failed(s.dispatch("db.probe", profile=shop), "LOGIN_FAILED")
    assert "SQLSTATE 28P01" in error.message and "db2" not in error.message


@pytest.mark.parametrize(
    ("words", "code", "named"),
    [
        ("ORA-28000: the account is locked", "LOGIN_FAILED", "ORA-28000"),
        ("DPY-6005: cannot connect\nORA-12514: no service", "DB_SETTINGS_WRONG", "ORA-12514"),
        ("DPY-6005: cannot connect to", "DB_UNREACHABLE", "DPY-6005"),
        ("ORA-12541: TNS:no listener", "DB_UNREACHABLE", "ORA-12541"),
        ("ORA-99999: something odd", "DB_FAILED", "ORA-99999"),
    ],
)
def test_each_oracle_refusal_has_its_own_code(s, erp, oracle, words, code, named):
    oracle.login_error = OracleDatabaseError(f"{words} {DRIVER_WORDS}")
    error = failed(s.dispatch("db.probe", profile=erp), code)
    said = error.message + error.hint
    assert named in said and DRIVER_WORDS not in said  # its code, never its words


AT = f'connection to server at "{DRIVER_WORDS}", port 5432 failed:'  # libpq's words first


@pytest.mark.parametrize(
    ("words", "code", "named"),
    [
        (f"{AT} Connection refused", "DB_UNREACHABLE", None),  # this side's: no SQLSTATE
        (f"server closed the connection {DRIVER_WORDS}", "DB_UNREACHABLE", None),
        (f'FATAL:  database "{DRIVER_WORDS}" does not exist', "DB_SETTINGS_WRONG", "3D000"),
        (f'FATAL:  role "{DRIVER_WORDS}" does not exist', "LOGIN_FAILED", "28000"),
        (
            f'{AT} FATAL:  no pg_hba.conf entry for host "{DRIVER_WORDS}", SSL off',
            "LOGIN_FAILED",  # the server's refusal, though it names SSL
            "28000",
        ),
        (f"{AT} SSL error: certificate verify failed", "DB_SSL_FAILED", None),
        (f"{AT} server does not support SSL, but SSL was required", "DB_SSL_FAILED", None),
        (f"{AT} GSSAPI continuation error: Unspecified GSS failure", "DB_GSSAPI_FAILED", None),
        (f"{AT} SSPI continuation error: {DRIVER_WORDS}", "DB_GSSAPI_FAILED", None),
        (f"something odd {DRIVER_WORDS}", "DB_FAILED", None),
    ],
)
def test_each_postgres_refusal_has_its_own_code(s, shop, postgres, words, code, named):
    """A server's refusal names its SQLSTATE; a failure on this side (no route, SSL,
    Kerberos) has none, so none is named, and each hint is about its own failure."""
    postgres.login_error = PgOperationalError(words)
    error = failed(s.dispatch("db.probe", profile=shop), code)
    said = error.message + error.hint
    assert DRIVER_WORDS not in said
    assert (f"SQLSTATE {named}" in said) if named else ("SQLSTATE" not in said)
    if code in ("DB_SSL_FAILED", "DB_GSSAPI_FAILED"):
        assert "VPN" not in error.hint
    if named is None:
        assert "Look the code up" not in error.hint


@pytest.mark.parametrize(
    ("settings", "said"),
    [
        ({"user": "scott"}, "neither `dsn` nor `host`"),
        ({"dsn": "db1/ORCL"}, "no `user`"),
        ({"dsn": "scott@db1/ORCL", "user": "scott"}, "holds a login"),
        ({"dsn": "db1/ORCL", "host": "db1", "user": "scott"}, "both `dsn` and `host`"),
        ({"host": "db1", "service": "ORCL", "port": "x", "user": "scott"}, "`port`"),
    ],
)
def test_settings_that_cannot_connect_are_refused_while_planning(s, oracle, settings, said):
    add_profile(s, "bad", "oracle", secret=SECRET)
    older_settings(s, "bad", settings)  # `vault.add` refuses a port that is no number
    error = failed(s.dispatch("db.probe", profile="bad"), "SETTINGS_INVALID")
    assert said in error.message and "toft vault edit bad" in error.hint
    assert "scott@" not in error.message + error.hint
    assert oracle.logins == []  # before any runtime starts


@pytest.mark.parametrize(
    ("platform", "settings", "close"),
    [
        ("oracle", {"host": "db1", "sevice": "ORCL", "user": "scott"}, "service"),
        ("oracle", {"dsn": "db1/ORCL", "usr": "scott"}, "user"),
        ("postgres", {"host": "db2", "databse": "shop", "user": "app"}, "database"),
        ("sqlite", {"pth": "C:/data/app.db"}, "path"),
    ],
)
def test_an_unknown_setting_is_refused_with_its_close_name(s, platform, settings, close):
    (unknown,) = set(settings) - {"host", "dsn", "user"}
    made = {"platform": platform, "secret": None if platform == "sqlite" else SECRET}
    refused = failed(
        s.dispatch("vault.add", name="x", settings=settings, **made), "SETTINGS_INVALID"
    )
    assert f"`{unknown}`" in refused.message and f"Did you mean `{close}`?" in refused.hint
    add_profile(s, "bad", **made)
    older_settings(s, "bad", settings)
    error = failed(s.dispatch("db.probe", profile="bad"), "SETTINGS_INVALID")
    assert f"`{unknown}`" in error.message and f"Did you mean `{close}`?" in error.message
    assert "ORCL" not in error.message + error.hint  # the setting, never its value


@pytest.mark.parametrize(
    ("platform", "settings", "missing", "value"),
    [
        ("oracle", {"host": "db1", "user": "scott"}, "service", "ORCL"),
        ("oracle", {"dsn": "db1:1521/ORCL"}, "user", "scott"),
        ("postgres", {"host": "db2", "user": "app"}, "database", "shop"),
    ],
)
def test_the_hint_for_a_missing_setting_gives_that_setting_alone(
    s, oracle, postgres, platform, settings, missing, value
):
    """Following the hint fixes the profile: it never adds a setting the profile's own
    form rules out (a dsn beside a host)."""
    add_profile(s, "bad", platform, secret=SECRET, settings=settings)
    error = failed(s.dispatch("db.probe", profile="bad"), "SETTINGS_INVALID")
    assert error.hint == f"Give it: toft vault edit bad --settings {missing}={missing.upper()}"
    ok(s.dispatch("vault.edit", name="bad", settings={missing: value}))
    ok(s.dispatch("db.probe", profile="bad"))


def test_a_profile_no_database_owns_is_refused():
    import toft_echo
    from toft.testing import inline_session

    with inline_session(modules=(toft_echo.MODULE,)) as both:
        add_profile(both, "hello", "echo")
        error = failed(both.dispatch("db.probe", profile="hello"), "NOT_A_DATABASE_PROFILE")
    assert "oracle, postgres, sqlite" in error.hint
