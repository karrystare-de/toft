"""An http profile's settings, refused while a call is planned with the setting's name and the
command that fixes it, never its value."""

from __future__ import annotations

import pytest

from toft.testing import failed, ok, older_settings
from toft.testing import http_answer as answer

from .conftest import BASE, SECRET, add_http

HTTPS = "https://api.test/base"


def refused(s, server, settings: dict, secret: str | None = None, code="SETTINGS_INVALID"):
    add_http(s, "api", secret=secret)
    older_settings(s, "api", {"base_url": BASE, **settings})
    error = failed(s.dispatch("httpapi.fetch_all", profile="api", path="/o"), code)
    assert "toft vault edit api " in error.hint and server.sent == []
    failed(s.dispatch("httpapi.probe", profile="api"), code)
    failed(s.dispatch("httpapi.download", profile="api", path="/o", to_scope="x"), code)
    return f"{error.message} {error.hint}"


@pytest.mark.parametrize(
    "url",
    [
        "api.test/base", "ftp://api.test", "file:///etc/passwd", "https://", "https:///base",
        "https://api.test?hunter2=1", "https://api.test#hunter2",
        "https://api.test/a b", "https://api.test\\hunter2", "https://api.test/\r\nX: 1",
        "https://api.test:99999", "https://api.test:0", "https://api.test:x", "https://[::1",
        "https://đ.test", "https://api.test/a/../b", "https://api.test//b", "  ", 7, True,
        "https://-a.test", "https://a%2eb.test",
    ],
)  # fmt: skip
def test_a_base_url_that_names_no_place_is_refused(s, server, url):
    said = refused(s, server, {"base_url": url})
    assert "base_url" in said and "hunter2" not in said


def test_parameters_in_a_base_url_are_told_where_they_go(s, server):
    assert "parameters go in each call's `params`" in refused(
        s, server, {"base_url": "https://api.test/v1?per_page=5"}
    )


@pytest.mark.parametrize(
    ("settings", "secret", "word"),
    [
        ({"login": "digest"}, SECRET, "bearer"),
        ({"login": "bearer", "user": "x"}, SECRET, "`user`"),
        ({"login": "basic"}, SECRET, "`user`"),
        ({"login": "basic", "user": "a:b"}, SECRET, "colon"),
        ({"login": "api_key_header", "login_header": "X Key"}, SECRET, "`login_header`"),
        ({"login": "api_key_header", "login_header": "Host"}, SECRET, "`login_header`"),
        ({"login": "api_key_header", "login_header": "X\r\nY"}, SECRET, "`login_header`"),
        ({"login": "oauth_client", "client_id": "a"}, SECRET, "`login_url`"),
        ({"login": "oauth_client", "login_url": HTTPS}, SECRET, "`client_id`"),
        (
            {"login": "oauth_client", "client_id": "a", "login_url": "http://api.test/t"},
            SECRET,
            "https",
        ),
        ({"baseurl": "x"}, None, "base_url"),
        ({}, SECRET, "login=bearer"),  # a secret that would never be sent
        ({"header_host": "evil.test"}, None, "`header_host`"),
        ({"header_cookie": "a=b"}, None, "`header_cookie`"),
        ({"header_x_a": "a\r\nX-Evil: 1"}, None, "`header_x_a`"),
        ({"header_x_a": "đ"}, None, "`header_x_a`"),
        ({"header_": "a"}, None, "`header_`"),
    ],
)
def test_a_login_or_a_header_that_can_t_be_sent_is_refused(s, server, settings, secret, word):
    said = refused(s, server, settings, secret)
    assert word in said and "evil" not in said.lower() and SECRET not in said


def test_a_login_with_no_secret_says_how_to_give_one(s, server):
    assert "--secret -" in refused(s, server, {"login": "bearer"}, None, "NO_SECRET")


@pytest.mark.parametrize(
    "settings",
    [{"header_authorization": "Bearer x"}, {"header_x_auth_token": "x"}, {"token": "x"},
     {"base_url": "https://ann:hunter2@api.test"}, {"base_url": "https://ann@api.test"}],
)  # fmt: skip
def test_the_vault_keeps_no_credential_in_a_setting(s, settings):
    res = s.dispatch("vault.add", name="x", platform="http",
                     settings={"base_url": HTTPS, **settings})  # fmt: skip
    failed(res, "SECRET_IN_SETTINGS")


def test_a_profile_s_own_headers_go_with_every_request(s, server):
    add_http(s, "api", header_x_tenant=7, header_accept="application/vnd.api+json",
             header_x_flag=True, header_user_agent="acme/1")  # fmt: skip
    server.on("/base/o", answer([]))
    ok(s.dispatch("httpapi.fetch_all", profile="api", path="/o"))
    sent = server.headers()
    assert (sent["x-tenant"], sent["accept"], sent["x-flag"], sent["user-agent"]) == (
        "7", "application/vnd.api+json", "true", "acme/1",
    )  # fmt: skip
    assert len(server.sent[0].headers) == len(sent)  # none twice


@pytest.mark.parametrize(
    ("base", "target", "origin"),
    [
        ("https://api.test", "/o", "https://api.test"),
        ("https://api.test/", "/o", "https://api.test"),
        ("https://API.test:443/a/b/", "/a/b/o", "https://API.test"),
        ("https://api.test:8443/a%20b", "/a%20b/o", "https://api.test:8443"),
        ("http://[::1]:8080", "/o", "http://[::1]:8080"),
    ],
)
def test_a_base_url_is_the_host_and_the_path_before_every_call_s(s, server, base, target, origin):
    add_http(s, "api", base_url=base)
    server.on(target, answer([]))
    ok(s.dispatch("httpapi.fetch_all", profile="api", path="/o"))
    assert server.targets == [target] and server.hosts == {origin}
