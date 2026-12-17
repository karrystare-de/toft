"""Presto tool tests."""

from __future__ import annotations

import pytest

from tool_checks import SECRET, assert_scrubbed, engine_driver, leaky_errors, untried_codes
from tool_harness import isolate, load_script, run_json

presto = load_script("presto")


@pytest.mark.parametrize(("module", "prefix"), [(presto, "PRESTO")])
def test_engine_ok_and_password_needs_https(module, prefix, monkeypatch, tmp_path):
    isolate(monkeypatch, module, tmp_path)
    env = {f"{prefix}_HOST": "h", f"{prefix}_USER": "u", f"{prefix}_CATALOG": "hive"}
    driver = engine_driver()
    code, data = run_json(module, env, driver, "--all")
    assert code == 0 and driver.dbapi.calls[0][1]["catalog"] == "hive"
    env |= {f"{prefix}_AUTH": "password", f"{prefix}_PASSWORD": SECRET}
    assert run_json(module, env, engine_driver())[1]["error"]["code"] == "NEEDS_HTTPS"
    env[f"{prefix}_HTTPS"] = "1"
    driver = engine_driver()
    code, data = run_json(module, env, driver)
    kwargs = driver.dbapi.calls[0][1]
    assert code == 0 and kwargs["auth"] == ("basic", "u") and kwargs["port"] == 443


def test_presto_has_no_jwt(monkeypatch, tmp_path):
    isolate(monkeypatch, presto, tmp_path)
    env = {"PRESTO_HOST": "h", "PRESTO_USER": "u", "PRESTO_AUTH": "jwt"}
    assert run_json(presto, env, engine_driver())[1]["error"]["code"] == "BAD_SETTING"


RULE_CASES = [
    ("HTTP error 401: Unauthorized", "AUTH_FAILED", 3),
    ("Access Denied: Cannot access catalog x", "ACCESS_DENIED", 3),
    (
        "PrestoUserError(type=USER_ERROR, name=CATALOG_NOT_FOUND, message=\"Catalog 'x' does "
        'not exist")',
        "NO_CATALOG",
        2,
    ),
    (
        "PrestoUserError(type=USER_ERROR, name=SCHEMA_NOT_FOUND, message=\"Schema 'x' does "
        'not exist")',
        "NO_SCHEMA",
        2,
    ),
    ("error 400: Authentication over HTTP is not enabled", "NEEDS_HTTPS", 2),
    (
        "HTTPSConnectionPool(host='h', port=8443): Max retries exceeded (Caused by "
        "SSLError(SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED]')))",
        "TLS_FAILED",
        2,
    ),
    ("error 503: SERVER_STARTING_UP", "NOT_READY", 1),
    ("HTTPConnectionPool(host='h', port=8080): Max retries exceeded", "CANNOT_CONNECT", 1),
]


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_presto_rules(text, code, exit_code, monkeypatch, tmp_path):
    isolate(monkeypatch, presto, tmp_path)
    env = {"PRESTO_HOST": "h", "PRESTO_USER": "u"}
    got, data = run_json(presto, env, engine_driver(error=RuntimeError(text)))
    assert (data["error"]["code"], got) == (code, exit_code) and data["error"]["hint"]


def test_every_rule_code_is_tried():
    assert untried_codes(presto, RULE_CASES) == []


PRESTO_PASSWORD_ENV = {
    "PRESTO_HOST": "h",
    "PRESTO_USER": "u",
    "PRESTO_AUTH": "password",
    "PRESTO_PASSWORD": SECRET,
    "PRESTO_HTTPS": "1",
}


@pytest.mark.parametrize("text", leaky_errors())
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(text, monkeypatch, tmp_path):
    isolate(monkeypatch, presto, tmp_path)
    got, data = run_json(presto, PRESTO_PASSWORD_ENV, engine_driver(error=RuntimeError(text)))
    assert got != 0
    assert_scrubbed(data)


def test_presto_missing_settings_exit_2(monkeypatch, tmp_path):
    isolate(monkeypatch, presto, tmp_path)
    got, data = run_json(presto, {"PRESTO_HOST": "h"}, engine_driver())
    assert (got, data["error"]["code"]) == (2, "MISSING_SETTING")
    assert "PRESTO_USER" in data["error"]["message"]
