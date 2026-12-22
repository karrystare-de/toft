"""`toft.dispatch.http`, as a plugin of its own uses it: its words in every error, its headers on
every request, and a token's refusal told by OAuth's own word for it. How far a request may go
and what is tried again is tested through httpapi (`plugins/httpapi/tests/test_client.py`), and
the real transport there too (`test_transport.py`)."""

from __future__ import annotations

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.http import (
    Call,
    Connection,
    Failure,
    HttpClient,
    HttpErrors,
    Key,
    NoToken,
    Site,
    TokenAccess,
)
from toft.testing import FakeAnswer, FakeServer, http_answer, http_broken

SITE = Site("https", "box.test", 443, "/v1")
LOGIN = Site("https", "login.test", 443, "/token")
SECRET = "s3cr3t-of-a-test"


class BoxErrors(HttpErrors):
    module = "box"
    server = "the box"
    setting = "box_url"
    less = "Ask for fewer files (filter)"

    def status_refused(self, place: str, status: int, *, login: bool) -> HandlerError:
        return HandlerError(ErrorCategory.EXTERNAL, "BOX_REFUSED", f"{place}: {status}", "-")


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


def client(server: FakeServer, seen: list[NoToken] | None = None, **more) -> HttpClient:
    def refused(answer: NoToken) -> HandlerError:
        if seen is not None:
            seen.append(answer)
        return HandlerError(ErrorCategory.PERMISSION, "NO_TOKEN", answer.why, "-")

    connection = Connection(errors=BoxErrors("b"), transport=server, timeout_s=5)
    key = Key(profile="b", secret=SECRET, connection=connection, mark_secret=lambda text: None)
    access = TokenAccess(LOGIN, [("grant_type", "x"), ("password", SECRET)], key, refused)
    return HttpClient(SITE, connection, access, **more)


def get(c: HttpClient, limit: int = 1000) -> bytes:
    call = Call(method="GET", target=c.target("/files"))
    return c.exchange(call, lambda a, b: b.read(), place="page 1", limit=limit, raised_by="most")


def test_a_module_s_headers_go_with_every_request_of_its_own(server):
    server.on("/token", http_answer({"access_token": "t1"}))
    server.on("/v1/files", http_answer(b"ok"))
    c = client(server, headers=[("Prefer", "x=1")])
    assert get(c) == b"ok"
    asked, sent = server.headers(0), server.headers(1)
    assert "prefer" not in asked and "authorization" not in asked
    assert sent["prefer"] == "x=1" and sent["authorization"] == "Bearer t1"


@pytest.mark.parametrize(
    ("reply", "code", "said"),
    [
        (http_answer(b"x" * 2000), "RESPONSE_TOO_LARGE",
         "Ask for fewer files (filter), or raise the box config's `most`."),
        (http_answer(b"", 302, location="https://evil.test/"), "OFF_SITE_URL", "If the box"),
        (http_answer(b"", 302, location="/v1/files"), "TOO_MANY_REDIRECTS", "The box sends"),
        (http_broken(), "HTTP_UNREACHABLE", "host and port in box_url"),
        (http_broken(Failure.TLS), "TLS_FAILED", "Check box_url's host"),
        (http_answer(b"", 500), "BOX_REFUSED", "-"),
    ],
)  # fmt: skip
def test_an_error_is_told_in_the_module_s_words(server, reply, code, said):
    server.on("/token", http_answer({"access_token": "t1"}))
    server.on("/v1/files", reply)
    with pytest.raises(HandlerError) as caught:
        get(client(server))
    assert caught.value.code == code and said in (caught.value.hint or "")


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (http_answer({"error": "invalid_grant", "error_description": "<b>AADSTS"}, 400),
         "invalid_grant"),
        (http_answer({"error": "invalid_client"}, 401), "invalid_client"),
        (http_answer({"error": "our own words"}, 400), None),
        (http_answer({"error": ["invalid_grant"]}, 400), None),
        (http_answer(b"[" * 100_000, 400), None),
        (http_answer(b"no json", 403), None),
        (http_answer(b"x" * (1024 * 1024 + 1), 400), None),
        (FakeAnswer(400, {}, (b"{", http_broken(Failure.BROKEN))), None),
        (http_answer({"token": "t"}), None),
    ],
)  # fmt: skip
def test_a_refused_token_is_told_by_oauth_s_own_word_and_no_other(server, reply, error):
    server.on("/token", reply)
    seen: list[NoToken] = []
    with pytest.raises(HandlerError) as caught:
        get(client(server, seen))
    assert caught.value.code == "NO_TOKEN" and [n.error for n in seen] == [error]
    assert "AADSTS" not in seen[0].why and "our own" not in seen[0].why
    assert server.hosts == {"https://login.test"}, "nothing was asked of the box without a token"


def test_a_refused_token_is_read_for_a_moment_and_a_few_bytes_only(server):
    """Its answer only says why, so nobody waits for it, or holds it, as for a page."""

    def drip():
        for _ in range(10_000):
            server.now += 4
            yield b" "

    for body in (drip(), [b" " * 1024] * 10_000):
        server.on("/token", FakeAnswer(400, {}, body))
        started, seen = server.now, list[NoToken]()
        with pytest.raises(HandlerError) as caught:
            get(client(server, seen))
        assert caught.value.code == "NO_TOKEN" and seen[0].error is None
        assert server.now - started <= 15
        assert server.answers[-1].read_bytes <= 70_000 and server.answers[-1].closed


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (http_answer(b"", 503), "HTTP_ERROR"),
        (http_answer(b"", 429), "RATE_LIMITED"),
        (http_answer(b"x", 200, content_encoding="br"), "ENCODING_NOT_SUPPORTED"),
        (http_answer(b"no gzip at all", 200, content_encoding="gzip"), "RESPONSE_UNREADABLE"),
        (http_answer(b"x" * (1024 * 1024 + 1)), "RESPONSE_TOO_LARGE"),
        (http_broken(), "HTTP_UNREACHABLE"),
        (FakeAnswer(200, {}, (b"{", http_broken(Failure.TIMEOUT))), "HTTP_TIMEOUT"),
    ],
)
def test_what_goes_wrong_with_a_token_request_is_said_of_the_sign_in_server(server, reply, code):
    server.on("/token", reply)
    with pytest.raises(HandlerError) as caught:
        get(client(server))
    said = f"{caught.value.message} {caught.value.hint}"
    assert caught.value.code == code and "its token request" in caught.value.message
    assert "the box" not in said.lower() and "box_url" not in said
    assert "files (filter)" not in said, "less of a token can't be asked for"
