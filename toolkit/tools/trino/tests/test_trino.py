"""Trino tool tests."""

from __future__ import annotations

import pytest

from tool_checks import SECRET, assert_scrubbed, engine_driver, leaky_errors, untried_codes
from tool_harness import isolate, load_script, run_json

trino = load_script("trino")


@pytest.mark.parametrize(("module", "prefix"), [(trino, "TRINO")])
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


RULE_CASES = [
    ("HTTP error 401: Unauthorized", "AUTH_FAILED", 3),
    (
        "TrinoUserError(type=USER_ERROR, name=CATALOG_NOT_FOUND, message=\"Catalog 'x' "
        'does not exist")',
        "NO_CATALOG",
        2,
    ),
    ("Access Denied: Cannot access catalog x", "ACCESS_DENIED", 3),
    ("HTTPConnectionPool(host='h', port=8080): Max retries exceeded", "CANNOT_CONNECT", 1),
    ("error 503: SERVER_STARTING_UP", "NOT_READY", 1),
    (
        "TrinoUserError(type=USER_ERROR, name=SCHEMA_NOT_FOUND, message=\"Schema 'x' does not "
        'exist")',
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
]


@pytest.mark.parametrize(
    ("text", "code", "exit_code"),
    RULE_CASES,
)
def test_trino_rules(text, code, exit_code, monkeypatch, tmp_path):
    isolate(monkeypatch, trino, tmp_path)
    env = {"TRINO_HOST": "h", "TRINO_USER": "u"}
    got, data = run_json(trino, env, engine_driver(error=RuntimeError(text)))
    assert (data["error"]["code"], got) == (code, exit_code)


def test_every_rule_code_is_tried():
    assert untried_codes(trino, RULE_CASES) == []


def test_trino_cert_auth(monkeypatch, tmp_path):
    isolate(monkeypatch, trino, tmp_path)
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    cert.write_text("c")
    key.write_text("k")
    env = {
        "TRINO_HOST": "h",
        "TRINO_USER": "u",
        "TRINO_AUTH": "cert",
        "TRINO_HTTPS": "1",
        "TRINO_CERT": str(cert),
        "TRINO_KEY": str(key),
        "TRINO_VERIFY": "0",
    }
    driver = engine_driver()
    code, data = run_json(trino, env, driver)
    assert driver.dbapi.calls[0][1]["auth"] == ("cert", str(cert), str(key))
    assert driver.dbapi.calls[0][1]["verify"] is False and data["warnings"]


TRINO_PASSWORD_ENV = {
    "TRINO_HOST": "h",
    "TRINO_USER": "u",
    "TRINO_AUTH": "password",
    "TRINO_PASSWORD": SECRET,
    "TRINO_HTTPS": "1",
}


@pytest.mark.parametrize("text", leaky_errors())
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(text, monkeypatch, tmp_path):
    isolate(monkeypatch, trino, tmp_path)
    got, data = run_json(trino, TRINO_PASSWORD_ENV, engine_driver(error=RuntimeError(text)))
    assert got != 0
    assert_scrubbed(data)


def test_trino_missing_settings_exit_2(monkeypatch, tmp_path):
    isolate(monkeypatch, trino, tmp_path)
    got, data = run_json(trino, {"TRINO_HOST": "h"}, engine_driver())
    assert (got, data["error"]["code"]) == (2, "MISSING_SETTING")
    assert "TRINO_USER" in data["error"]["message"]
