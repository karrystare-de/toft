"""What every request goes through: how it logs in, which redirects it follows, what is tried
again, and how much of an answer is read."""

from __future__ import annotations

import base64
import gzip
import itertools
import zlib
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest

import toft_httpapi
from toft.core.redact import forms
from toft.dispatch.http import Failure
from toft.testing import FakeAnswer, failed, inline_session, ok
from toft.testing import http_answer as answer
from toft.testing import http_broken as broken
from toft_httpapi.configs import HttpApiConfig

from .conftest import LOGINS, SECRET, add_http

ROW = [{"id": 1}]


def packed(data: bytes) -> bytes:
    """`data` as gzip, with no time in it: a test's id holds these bytes, the same each run."""
    return gzip.compress(data, mtime=0)


def fetch(s, profile: str = "crm", **params):
    return s.dispatch("httpapi.fetch_all", profile=profile, **{"path": "/o", **params})


# -- the login -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("settings", "header", "value"),
    [
        ({"login": "bearer"}, "authorization", f"Bearer {SECRET}"),
        ({"login": "api_key_header"}, "x-api-key", SECRET),
        ({"login": "api_key_header", "login_header": "X-Token"}, "x-token", SECRET),
        (
            {"login": "basic", "user": "ann"},
            "authorization",
            "Basic " + base64.b64encode(f"ann:{SECRET}".encode()).decode(),
        ),
    ],
)
def test_a_header_logs_in(s, server, settings, header, value):
    add_http(s, "api", secret=SECRET, header_accept_language="en", **settings)
    server.on("/base/o", answer(ROW))
    ok(fetch(s, "api"))
    assert server.headers()[header] == value and server.headers()["accept-language"] == "en"
    assert SECRET not in server.sent[0].target


def test_a_secret_is_never_sent_in_the_address(s, server):
    """Owner, 2026-12-22: in headers only, so there is no login that puts it there."""
    for name in LOGINS:
        add_http(s, name, secret=SECRET, **LOGINS[name])
        server.on("/base/o", answer(ROW))
        server.on("/token", answer({"access_token": "t"}))
        ok(fetch(s, name))
        assert not any(form in target for target in server.targets for form in forms(SECRET))
    s.dispatch("vault.edit", name="bearer", settings={"login": "api_key_query"}).raise_for_error()
    error = failed(fetch(s, "bearer"), "SETTINGS_INVALID")
    assert "api_key_header" in error.message and "api_key_query" not in error.message


def test_a_login_url_that_can_t_be_reached_is_the_one_named(s, server):
    oauth(s)
    server.on("/oauth/token", broken())
    assert "login_url" in failed(fetch(s, "api"), "HTTP_UNREACHABLE").hint


def oauth(s) -> None:
    add_http(s, "api", secret=SECRET, login="oauth_client", client_id="me", scope="read",
             login_url="https://login.test/oauth/token")  # fmt: skip


def test_an_oauth_client_s_secret_goes_to_its_login_url_only(s, server):
    oauth(s)
    server.on("/oauth/token", answer({"access_token": "tkn-one", "expires_in": 60}))
    server.on("/base/o", answer(ROW, link='</base/o?p=2>; rel="next"'), answer(ROW))
    ok(fetch(s, "api", paginate={"style": "link_header"}))
    token, first, second = server.sent  # one token for every page
    assert (token.site.origin, token.method) == ("https://login.test", "POST")
    assert token.body.startswith(b"grant_type=client_credentials&client_id=me&client_secret=tok-")
    assert first.site.origin == second.site.origin == "https://api.test"
    assert server.headers(1)["authorization"] == "Bearer tkn-one"
    assert SECRET not in str(server.headers(1)) + first.target


def test_a_token_that_runs_out_is_replaced_once(s, server):
    oauth(s)
    server.on("/oauth/token", answer({"access_token": "one"}), answer({"access_token": "two"}))
    server.on("/base/o", answer(ROW, link='</base/o?p=2>; rel="next"'), answer(b"", 401),
              answer(ROW))  # fmt: skip
    ok(fetch(s, "api", paginate={"style": "link_header"}))
    assert [server.headers(i).get("authorization") for i in range(5)] == [
        None, "Bearer one", "Bearer one", None, "Bearer two",
    ]  # fmt: skip
    server.on("/base/o", answer(b"", 401))
    failed(fetch(s, "api"), "ACCESS_DENIED")  # a token that never worked is not replaced


@pytest.mark.parametrize(
    "reply",
    [
        answer({"error": "bad"}, 400),
        answer(b"not json"),
        answer({"access_token": 7}),
        answer({"access_token": "a\r\nX-Evil: 1"}),
        answer(b"", 302, location="https://evil.test/token"),
    ],
)
def test_a_token_request_that_gives_no_token_says_so(s, server, reply):
    oauth(s)
    server.on("/oauth/token", reply)
    failed(fetch(s, "api"), "TOKEN_REFUSED")
    assert len(server.sent) == 1  # no redirect followed, no call made


@pytest.mark.parametrize("secret", ["tok\n", "a\r\nX-Evil: 1", " tok", "tök", "a\x00b"])
def test_a_secret_no_header_can_carry_is_refused(s, server, secret):
    add_http(s, "api", secret=secret, login="bearer")
    error = failed(fetch(s, "api"), "SECRET_INVALID")
    assert secret.strip() not in f"{error.message}{error.hint}" and server.sent == []


# -- redirects -----------------------------------------------------------------------------------


def test_a_redirect_on_the_profile_s_own_host_is_followed(s, server, crm):
    server.on("/base/o", answer(b"", 302, location="/v2/o?since=1"))
    server.on("/v2/o", answer(b"", 307, location="https://API.test/v2/o/"))
    server.on("/v2/o/", answer(ROW))
    ok(fetch(s))
    assert server.targets == ["/base/o", "/v2/o?since=1", "/v2/o/"]
    assert all(SECRET in server.headers(i)["authorization"] for i in range(3))
    assert all(a.closed for a in server.answers)


@pytest.mark.parametrize(
    ("status", "location"),
    [
        (301, "https://evil.test/o"),
        (302, "http://api.test/base/o"),  # from https to http
        (303, "//evil.test/o"),
        (307, "https://evil.test/o"),
        (308, "https://evil.test/o"),
    ],
)
def test_a_redirect_elsewhere_is_not_followed(s, server, crm, status, location):
    """Every kind of redirect asks the rule a next page's link does (test_paging.py has the
    links that try to get around it)."""
    server.on("/base/o", answer(b"", status, location=location))
    error = failed(fetch(s), "OFF_SITE_URL")
    assert "evil" not in f"{error.message}{error.hint}"
    assert len(server.sent) == 1 and server.hosts == {"https://api.test"}


def test_a_circle_of_redirects_ends(s, server, crm):
    server.on("/base/o", answer(b"", 302, location="/base/o"))
    error = failed(fetch(s), "TOO_MANY_REDIRECTS")
    assert len(server.sent) == 6 and "check `path`" in error.hint


def test_a_post_is_not_sent_on(s, server, crm):
    server.on("/base/o", answer(b"", 307, location="/base/o/"))
    failed(fetch(s, method="POST", body={"a": 1}), "REDIRECTED")
    assert len(server.sent) == 1


# -- refusals and second tries -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "code", "tries"),
    [
        (400, "HTTP_ERROR", 1),
        (401, "ACCESS_DENIED", 1),
        (403, "ACCESS_DENIED", 1),
        (404, "HTTP_NOT_FOUND", 1),
        (302, "HTTP_ERROR", 1),  # and no Location
        (304, "HTTP_ERROR", 1),
        (799, "HTTP_ERROR", 3),
        (429, "RATE_LIMITED", 3),
        (500, "HTTP_ERROR", 3),
        (503, "HTTP_ERROR", 3),
    ],
)
def test_an_error_names_the_status_and_never_the_server_s_words(
    s, server, crm, status, code, tries
):
    server.on("/base/o", answer({"error": "hunter2"}, status))
    error = failed(fetch(s), code)
    assert f"status {status}" in error.message and "page 1" in error.message
    assert "hunter2" not in f"{error.message}{error.hint}"
    assert len(server.sent) == tries and len(server.pauses) == tries - 1
    assert ("tried 3 times" in error.message) == (tries == 3)


def test_a_get_is_tried_again_and_waits_longer_each_time(s, server):
    add_http(s, "api", connector={"retries": 8})
    server.on("/base/o", *[answer(b"", 503)] * 8, answer(ROW))
    ok(fetch(s, "api"))
    assert server.pauses == [1, 2, 4, 8, 16, 32, 60, 60]


def test_a_connection_that_fails_is_tried_again(s, server, crm):
    server.on("/base/o", broken(), broken(Failure.TIMEOUT, "TimeoutError"), answer(ROW))
    ok(fetch(s))
    server.on("/base/o", FakeAnswer(200, {}, [b'[{"id"', broken(Failure.BROKEN)]), answer(ROW))
    ok(fetch(s))  # one that breaks off in the middle too, from its start


@pytest.mark.parametrize(
    ("kind", "code", "tries"),
    [
        (Failure.UNREACHABLE, "HTTP_UNREACHABLE", 3),
        (Failure.TIMEOUT, "HTTP_TIMEOUT", 3),
        (Failure.BROKEN, "RESPONSE_INCOMPLETE", 3),
        (Failure.TLS, "TLS_FAILED", 1),  # a second try makes no certificate good
    ],
)
def test_a_connection_that_keeps_failing_says_how(s, server, crm, kind, code, tries):
    server.on("/base/o", broken(kind, "SomeError"))
    failed(fetch(s), code)
    assert len(server.sent) == tries


def test_a_post_is_tried_again_only_when_the_call_says_so(s, server, crm):
    server.on("/base/o", answer(b"", 503), answer(ROW))
    failed(fetch(s, method="POST"), "HTTP_ERROR")
    assert len(server.sent) == 1
    server.on("/base/o", answer(b"", 503), answer(ROW))
    ok(fetch(s, method="POST", repeat_post=True))
    assert len(server.sent) == 3


def test_retries_can_be_turned_off(s, server):
    add_http(s, "api", connector={"retries": 0})
    server.on("/base/o", answer(b"", 503))
    failed(fetch(s, "api"), "HTTP_ERROR")
    assert len(server.sent) == 1


def _in(seconds: float) -> str:
    return format_datetime(datetime.now(UTC) + timedelta(seconds=seconds))


@pytest.mark.parametrize(
    ("asked", "wait"),
    [
        ("7", 7),
        ("0", 0),
        ("86400", 60),
        pytest.param("9" * 5000, 60, id="5000 digits"),
        pytest.param(_in(86400), 60, id="a day from now"),
        pytest.param(_in(-60), 0, id="a minute ago"),
        ("Wed, 99 Foo 2026 99:99:99 GMT", 1),  # what can't be read is not asked
        ("-5", 1),
        ("nan", 1),
        ("inf", 1),
        ("\u0667", 1),
        ("", 1),
    ],
)
def test_retry_after_is_kept_to_a_minute_at_most(s, server, crm, asked, wait):
    server.on("/base/o", answer(b"", 429, retry_after=asked), answer(ROW))
    ok(fetch(s))
    assert server.pauses == [wait]


# -- how much is read ----------------------------------------------------------------------------


@pytest.fixture
def small(server):
    """A session whose pages hold 1000 bytes at most, and whose files 2000."""
    config = HttpApiConfig(max_page_bytes=1000, max_download_bytes=2000)
    with inline_session(modules=(toft_httpapi.MODULE,), httpapi=config) as s:
        add_http(s, "crm", connector={"retries": 0})
        s.dispatch("storage.create", scope="pub").raise_for_error()
        yield s


def endless():
    """A body with no end in sight, a kilobyte at a time: 200 MB, so a limit that fails is a
    test that fails, never one that hangs."""
    return itertools.repeat(b" " * 1024, 200_000)


def bomb(size: int) -> bytes:
    return packed(b" " * size)


BODIES = {
    "no end": lambda: FakeAnswer(200, {}, endless()),
    "said too long": lambda: FakeAnswer(200, {"Content-Length": "5000"}, endless()),
    "a bomb": lambda: answer(bomb(50_000_000), content_encoding="gzip"),
    "a deflate bomb": lambda: answer(zlib.compress(b" " * 50_000_000), content_encoding="deflate"),
    "packing with no end": lambda: FakeAnswer(
        200, {"Content-Encoding": "gzip"}, itertools.repeat(bomb(0), 200_000)
    ),
}


@pytest.mark.parametrize("body", BODIES)
def test_an_answer_too_large_is_given_up_at_the_limit(small, server, body):
    for operation, more, limit in (
        ("fetch_all", {}, 1000),
        ("download", {"to_scope": "pub", "to_name": "x.bin"}, 2000),
    ):
        server.on("/base/o", lambda _: BODIES[body]())
        error = failed(
            small.dispatch(f"httpapi.{operation}", profile="crm", path="/o", **more),
            "RESPONSE_TOO_LARGE",
        )
        assert f"{limit:_} bytes" in error.message
        assert server.answers[-1].read_bytes <= 70_000 and server.answers[-1].closed


def test_a_token_answer_too_large_says_what_to_check(s, server):
    """Its limit is toft's own, so no config raises it."""
    oauth(s)
    server.on("/oauth/token", FakeAnswer(200, {}, endless()))
    error = failed(fetch(s, "api"), "RESPONSE_TOO_LARGE")
    assert "its token request" in error.message and "login_url" in error.hint
    assert "max_page_bytes" not in error.hint


def test_a_page_that_drips_is_given_up(s, server):
    add_http(s, "api", connector={"retries": 0})

    def drip():
        for _ in range(10_000):
            server.now += 29  # each read within the timeout
            yield b" "

    server.on("/base/o", FakeAnswer(200, {}, drip()))
    failed(fetch(s, "api"), "HTTP_TIMEOUT")


@pytest.mark.parametrize(
    "reply",
    [
        FakeAnswer(200, {"Content-Length": "100"}, [b'[{"id": 1}]']),
        FakeAnswer(200, {"Content-Encoding": "gzip"}, [packed(b'[{"id": 1}]')[:-4]]),
    ],
)
def test_an_answer_cut_short_is_no_whole_one(s, server, crm, reply):
    server.on("/base/o", reply)
    error = failed(fetch(s), "RESPONSE_INCOMPLETE")
    assert "tried 3 times" in error.message


@pytest.mark.parametrize(
    ("body", "coding"),
    [
        (packed(b'[{"id": 1}]'), "gzip"),
        (packed(b'[{"id"') + packed(b": 1}]") + b"\0" * 9, "GZIP"),
        (zlib.compress(b'[{"id": 1}]'), "deflate"),
        (b'[{"id": 1}]', "identity"),
    ],
)
def test_a_packed_answer_is_unpacked(s, server, crm, body, coding):
    server.on("/base/o", FakeAnswer(200, {"Content-Encoding": coding}, [body[:9], body[9:]]))
    assert ok(fetch(s)).value.to_pylist() == ROW
    assert server.headers()["accept-encoding"] == "gzip"


@pytest.mark.parametrize(
    ("body", "coding", "code"),
    [
        (b"not gzip", "gzip", "RESPONSE_UNREADABLE"),
        (b"[]", "br", "ENCODING_NOT_SUPPORTED"),
        (b"[]", "gzip, gzip", "ENCODING_NOT_SUPPORTED"),
    ],
)
def test_a_packing_that_can_t_be_undone_is_refused(s, server, crm, body, coding, code):
    server.on("/base/o", answer(body, content_encoding=coding))
    failed(fetch(s), code)


def test_plain_http_is_said_once_with_the_fix(s, server):
    add_http(s, "api", base_url="http://api.test", secret=SECRET, login="bearer")
    server.on("/o", answer(ROW))
    (warning,) = ok(fetch(s, "api")).warnings
    assert warning.code == "SECRET_NOT_ENCRYPTED" and "https" in warning.hint
    add_http(s, "open", base_url="http://api.test")
    add_http(s, "here", base_url="http://127.0.0.1:8080", secret=SECRET, login="bearer")
    assert ok(fetch(s, "open")).warnings == ok(fetch(s, "here")).warnings == ()


def test_a_name_that_only_looks_like_this_computer_is_another_one(s, server):
    add_http(s, "api", base_url="http://127.0.0.1.evil.test", secret=SECRET, login="bearer")
    server.on("/o", answer(ROW))
    assert [w.code for w in ok(fetch(s, "api")).warnings] == ["SECRET_NOT_ENCRYPTED"]


def test_a_client_secret_sent_over_plain_http_is_said_too(s, server):
    """The API is on this computer, and what gives its tokens is not."""
    add_http(s, "api", base_url="http://localhost:8080", secret=SECRET, login="oauth_client",
             client_id="me", login_url="http://login.test/token")  # fmt: skip
    server.on("/token", answer({"access_token": "t"}))
    server.on("/o", answer(ROW))
    (warning,) = ok(fetch(s, "api")).warnings
    assert warning.code == "SECRET_NOT_ENCRYPTED" and "login_url=https://" in warning.hint
