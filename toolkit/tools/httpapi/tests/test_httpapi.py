"""HTTP API tool tests."""

from __future__ import annotations

import json
import types

import pytest

from tool_checks import (
    SECRET,
    assert_no_part,
    error_rule_case,
    items,
    leak_case,
    leaky_errors,
    run,
    steps,
    straddling,
    untried_codes,
)
from tool_harness import FakeRequests, FakeResponse, load_script

httpapi = load_script("httpapi")
API_ENV = {"API_URL": "https://api.example/health"}


def api_driver(routes=None, **attrs):
    fake = FakeRequests(
        routes
        or {"/health": FakeResponse(200, {"status": "up"}, {"Content-Type": "application/json"})}
    )
    fake.auth = types.SimpleNamespace(HTTPDigestAuth=lambda u, p: ("digest", u))
    fake.certificate = attrs.get("certificate")
    return fake


def last_call(fake, method="GET"):
    return [c for c in fake.calls if c[0] == method][-1]


def test_api_get_with_info(monkeypatch, tmp_path):
    cert = {
        "subject": "CN=api.example",
        "expires": "2030-01-01",
        "days_left": 900,
        "tls_version": "TLSv1.3",
        "cipher": "X",
        "issuer": "CN=CA",
        "names": ["api.example"],
    }
    fake = api_driver(certificate=cert)
    got, data = run(httpapi, API_ENV, fake, monkeypatch, tmp_path, "--info")
    assert got == 0, data
    assert steps(data)["response"].startswith("HTTP 200")
    info = items(data, "info")
    assert info["json_keys"] == ["status"] and info["certificate_issuer"] == "CN=CA"


def test_api_certificate_expiry_warning(monkeypatch, tmp_path):
    cert = {"subject": "CN=api", "expires": "2026-12-10", "days_left": 5}
    got, data = run(httpapi, API_ENV, api_driver(certificate=cert), monkeypatch, tmp_path)
    assert got == 0 and any("expires in 5 days" in w for w in data["warnings"])


@pytest.mark.parametrize(
    ("env", "check"),
    [
        (
            {"API_AUTH": "bearer", "API_TOKEN": SECRET},
            lambda c: c[2]["headers"]["Authorization"] == f"Bearer {SECRET}",
        ),
        (
            {"API_AUTH": "apikey", "API_KEY": SECRET},
            lambda c: c[2]["headers"]["X-API-Key"] == SECRET,
        ),
        (
            {"API_AUTH": "apikey", "API_KEY": SECRET, "API_KEY_IN": "query", "API_KEY_NAME": "k"},
            lambda c: c[2]["params"] == {"k": SECRET},
        ),
        (
            {"API_AUTH": "basic", "API_USER": "kit", "API_PASSWORD": SECRET},
            lambda c: c[2]["auth"] == ("kit", SECRET),
        ),
        (
            {"API_AUTH": "digest", "API_USER": "kit", "API_PASSWORD": SECRET},
            lambda c: c[2]["auth"] == ("digest", "kit"),
        ),
    ],
)
def test_api_auth_schemes(env, check, monkeypatch, tmp_path):
    fake = api_driver()
    got, data = run(httpapi, API_ENV | env, fake, monkeypatch, tmp_path)
    assert got == 0, data
    assert check(last_call(fake))


def test_api_oauth2_client_credentials(monkeypatch, tmp_path):
    routes = {
        "/health": FakeResponse(200, {"ok": True}),
        "/token": FakeResponse(
            200, {"access_token": "at-1", "token_type": "Bearer", "expires_in": 3600}
        ),
    }
    fake = api_driver(routes)
    env = API_ENV | {
        "API_AUTH": "oauth2",
        "API_TOKEN_URL": "https://login.example/token",
        "API_CLIENT_ID": "app",
        "API_CLIENT_SECRET": SECRET,
        "API_SCOPE": "read",
    }
    got, data = run(httpapi, env, fake, monkeypatch, tmp_path)
    assert got == 0, data
    post = last_call(fake, "POST")
    assert post[2]["data"] == {"grant_type": "client_credentials", "scope": "read"}
    assert post[2]["auth"] == ("app", SECRET)
    assert last_call(fake)[2]["headers"]["Authorization"] == "Bearer at-1"
    assert "at-1" not in json.dumps(data)
    assert "expires in 3600s" in steps(data)["token"]


@pytest.mark.parametrize(
    ("body", "code", "exit_code"),
    [
        ({"error": "invalid_client", "error_description": "bad secret"}, "TOKEN_REFUSED", 3),
        ({"error": "invalid_scope"}, "TOKEN_REQUEST_INVALID", 2),
    ],
)
def test_api_oauth2_errors(body, code, exit_code, monkeypatch, tmp_path):
    fake = api_driver({"/token": FakeResponse(400, body)})
    env = API_ENV | {
        "API_AUTH": "oauth2",
        "API_TOKEN_URL": "https://login.example/token",
        "API_CLIENT_ID": "app",
        "API_CLIENT_SECRET": SECRET,
    }
    got, data = run(httpapi, env, fake, monkeypatch, tmp_path)
    assert (data["error"]["code"], got) == (code, exit_code), data


@pytest.mark.parametrize(
    ("response", "code", "exit_code", "hint"),
    [
        (FakeResponse(401, {}, {"WWW-Authenticate": "Negotiate"}), "AUTH_FAILED", 3, "negotiate"),
        (FakeResponse(403, {}), "ACCESS_DENIED", 3, "role"),
        (FakeResponse(404, {}), "NOT_FOUND", 2, "API_URL"),
        (FakeResponse(429, {}, {"Retry-After": "30"}), "RATE_LIMITED", 1, "30s"),
        (FakeResponse(502, {}), "SERVER_ERROR", 1, "gateway"),
    ],
)
def test_api_status_errors(response, code, exit_code, hint, monkeypatch, tmp_path):
    env = API_ENV | {"API_AUTH": "bearer", "API_TOKEN": SECRET}
    got, data = run(httpapi, env, api_driver({"/health": response}), monkeypatch, tmp_path)
    assert (data["error"]["code"], got) == (code, exit_code), data
    assert hint in data["error"]["hint"]


def test_api_expected_status(monkeypatch, tmp_path):
    fake = api_driver({"/health": FakeResponse(401, {})})
    env = API_ENV | {"API_EXPECT_STATUS": "401"}
    got, data = run(httpapi, env, fake, monkeypatch, tmp_path)
    assert got == 0, data


def test_api_write_methods_need_opt_in(monkeypatch, tmp_path):
    env = API_ENV | {"API_METHOD": "POST"}
    got, data = run(httpapi, env, api_driver(), monkeypatch, tmp_path)
    assert (data["error"]["code"], got) == ("WRITE_NOT_ALLOWED", 2)
    fake = api_driver()
    env |= {"API_ALLOW_WRITE": "1", "API_BODY": '{"a": 1}'}
    got, data = run(httpapi, env, fake, monkeypatch, tmp_path)
    assert got == 0, data
    assert last_call(fake, "POST")[2]["headers"]["Content-Type"] == "application/json"


@pytest.mark.parametrize(
    "env",
    [
        {"API_URL": "ftp://x"},
        {"API_URL": "https://u:p@api.example/"},
        {"API_AUTH": "bearer"},
        {"API_AUTH": "ntlm", "API_USER": "kit", "API_PASSWORD": "x"},
        {"API_CLIENT_KEY": "/nonexistent"},
    ],
)
def test_api_settings(env, monkeypatch, tmp_path):
    got, data = run(httpapi, API_ENV | env, api_driver(), monkeypatch, tmp_path)
    assert got == 2, data


def test_api_allowed_methods(monkeypatch, tmp_path):
    fake = api_driver()

    original = fake.Session

    def session():
        http = original()
        plain = http.request

        def request(method, url, **kwargs):
            if method == "OPTIONS":
                fake.calls.append((method, url, kwargs))
                return FakeResponse(204, None, {"Allow": "GET, HEAD, OPTIONS"})
            return plain(method, url, **kwargs)

        http.request = request
        return http

    fake.Session = session
    got, data = run(httpapi, API_ENV, fake, monkeypatch, tmp_path, "--all")
    assert got == 0, data
    assert items(data, "permissions")["allowed_methods"] == "GET, HEAD, OPTIONS"
    assert items(data, "info")["final_url"] == "https://api.example/health"


def test_api_kerberos_without_gssapi(monkeypatch, tmp_path):
    def missing(name, script):
        raise httpapi.CheckError("DRIVER_MISSING", httpapi.EXIT_DRIVER, "x")

    monkeypatch.setattr(httpapi, "require_driver", missing)
    env = {**API_ENV, "API_AUTH": "kerberos"}
    got, data = run(httpapi, env, api_driver(), monkeypatch, tmp_path)
    assert got == 4 and "uv run --with requests-gssapi httpapi.py" in data["error"]["hint"]


def test_api_goes_through_https_proxy_unless_no_proxy(monkeypatch, tmp_path):
    for name in ("HTTP_PROXY", "http_proxy", "https_proxy", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.corp:3128")
    got, data = run(httpapi, API_ENV, api_driver(), monkeypatch, tmp_path)
    assert got == 0, data
    assert steps(data)["network"] == "via proxy proxy.corp:3128 (direct check skipped)"
    monkeypatch.setenv("NO_PROXY", "api.example")
    got, data = run(httpapi, API_ENV, api_driver(), monkeypatch, tmp_path)
    assert got == 0, data
    assert steps(data)["network"] == "api.example:443 reachable"


BASIC_ENV = API_ENV | {"API_AUTH": "basic", "API_USER": "kit", "API_PASSWORD": SECRET}
RULE_CASES = [
    ("SSLError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed", "TLS_FAILED", 2),
    ("ProxyError: Unable to connect to proxy: Tunnel connection failed", "PROXY_FAILED", 1),
    ("ConnectionError: Max retries exceeded (NewConnectionError)", "CANNOT_CONNECT", 1),
]


def failing(error):
    return FakeRequests({}, error=error)


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_api_rules(text, code, exit_code, monkeypatch, tmp_path):
    error_rule_case(httpapi, BASIC_ENV, failing, text, code, exit_code, monkeypatch, tmp_path)


def test_every_rule_code_is_tried():
    assert untried_codes(httpapi, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
@pytest.mark.parametrize(
    "env",
    [
        BASIC_ENV,
        API_ENV | {"API_AUTH": "apikey", "API_KEY": SECRET, "API_KEY_IN": "query"},
        API_ENV | {"API_AUTH": "bearer", "API_TOKEN": SECRET},
    ],
)
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(env, text, monkeypatch, tmp_path):
    leak_case(httpapi, env, failing, text, monkeypatch, tmp_path)


HEADER_SECRET = "hdrSecret-12345"


@pytest.mark.parametrize("text", [*leaky_errors(HEADER_SECRET), f"bad key {HEADER_SECRET}"])
@pytest.mark.parametrize(
    "value", [f"X-Api-Key: {HEADER_SECRET}", f"x-a: b; authorization: Bearer {HEADER_SECRET}"]
)
def test_every_api_headers_value_is_scrubbed(value, text, monkeypatch, tmp_path):
    env = API_ENV | {"API_HEADERS": value}
    leak_case(httpapi, env, failing, text, monkeypatch, tmp_path, HEADER_SECRET)


def test_a_token_error_is_scrubbed_before_it_is_cut(monkeypatch, tmp_path):
    body = {"error": "invalid_client", "error_description": straddling(200)}
    fake = api_driver({"/token": FakeResponse(400, body)})
    env = API_ENV | {
        "API_AUTH": "oauth2",
        "API_TOKEN_URL": "https://login.example/token",
        "API_CLIENT_ID": "app",
        "API_CLIENT_SECRET": SECRET,
    }
    got, data = run(httpapi, env, fake, monkeypatch, tmp_path)
    assert data["error"]["code"] == "TOKEN_REFUSED"
    assert_no_part(data)
