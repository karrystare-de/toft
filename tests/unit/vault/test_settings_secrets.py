"""The owner's rule for a profile's settings: credentials live only in the vault's secret, so a
setting whose name or value looks like a credential is SECRET_IN_SETTINGS, by every route a
setting comes in (vault.add, vault.edit, vault.import), and never reaches a report, run
history or the catalog (ticket 19's review)."""

from __future__ import annotations

import json

import pytest

from toft.testing import add_profile

from .conftest import PASSPHRASE, SECRET, failed, ok, run_rows, session, under_home
from .test_imports import entry, export

pytestmark = pytest.mark.usefixtures("fast_kdf")

CREDENTIAL_NAMES = (
    *("pw", "db_pw", "PWD", "pass", "passcode", "pass_phrase", "PassWord2", "userpass"),
    *("key", "ssh_key", "apiKey", "apikey", "my_secret_sauce", "SECRETS"),
    *("token_url", "tokens_per_call", "refreshToken", "credential", "auth", "auth_mode"),
    *("authHeader", "PGPASSWORD"),
)
# a token core knows by its shape (ticket 38's rule): GitHub's, with the marker inside
TOKEN = "ghp_" + SECRET.replace("-", "") + "x" * 16
CREDENTIAL_VALUES = {
    "url-login": f"postgres://app:{SECRET}@db1/sales",
    "url-user-only": "postgres://app@db1/sales",
    "token": TOKEN,
    "oracle": f"scott/{SECRET}@db1:1521/orcl",
    "pairs": f"host=db1 user=app password={SECRET}",
    "pair": f"password={SECRET}",
    "bearer": f"Bearer {SECRET}",
}


def add_route(s, settings):
    return s.dispatch("vault.add", name="erp", platform="echo", settings=settings)


def edit_route(s, settings):
    add_profile(s, "erp", "echo")
    return s.dispatch("vault.edit", name="erp", settings=settings)


def import_route(s, settings, tmp_path):
    path = export(tmp_path, entry("erp", settings=settings))
    return s.dispatch("vault.import", path=str(path), passphrase=PASSPHRASE)


def refused(route, settings, tmp_path):
    """The one SECRET_IN_SETTINGS of `settings` by `route`, and that nothing kept the value."""
    with session() as s:
        if route == "import":
            res = import_route(s, settings, tmp_path)
            (e,) = res.warnings  # an import refuses each profile on its own
            assert res.report["refused"] == [{"name": "erp", "code": "SECRET_IN_SETTINGS"}]
        else:
            res = (add_route if route == "add" else edit_route)(s, settings)
            e = failed(res, "SECRET_IN_SETTINGS")
        shown = json.dumps(res.to_dict(), default=str) + repr(res) + run_rows(s)
        assert SECRET not in shown and TOKEN not in shown
        assert "--secret -" in e.hint
    kept = under_home()  # the catalogs too, once the session has closed them
    assert SECRET.encode() not in kept and TOKEN.encode() not in kept
    return e


ROUTES = ("add", "edit", "import")


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("key", CREDENTIAL_NAMES)
def test_a_credential_name_is_refused_by_every_route(tmp_path, route, key):
    e = refused(route, {key: SECRET}, tmp_path)
    assert f"`{key}`" in e.message


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("value", CREDENTIAL_VALUES.values(), ids=CREDENTIAL_VALUES.keys())
def test_a_credential_value_is_refused_by_every_route(tmp_path, route, value):
    e = refused(route, {"dsn": value}, tmp_path)
    assert "`dsn`" in e.message and "settings" in e.hint


@pytest.mark.parametrize("route", ROUTES)
def test_a_setting_name_that_looks_like_a_secret_is_never_named(tmp_path, route):
    """A token typed where a name goes: refused, and the name not repeated."""
    refused(route, {TOKEN: "x"}, tmp_path)


def test_names_and_values_that_hold_no_credential_are_settings(s):
    settings = {
        "keyspace": "ks1",
        "service_name": "orcl",
        "keystore_path": "/etc/pki",
        "url": "https://idp.example/oauth2",
        "host": "db1",
        "user": "app",
    }
    assert (
        ok(s.dispatch("vault.add", name="api", platform="echo", settings=settings))["settings"]
        == settings
    )
