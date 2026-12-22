"""Who the console answers (ticket 46, criteria 1, 2 and 9): only the browser that opened its
link, on its own address. Everything else is refused before anything is dispatched."""

from __future__ import annotations

import contextlib
import http.client
import socket
import time

import pytest

from toft.console.screens import Route
from toft.console.server import Limits

from .conftest import Browser

RUNS = "/api/levels/acme/runs"
ASSET = "/assets/app-1.js"
TARGETS = ["/", RUNS, "/api/start", ASSET, "/l/acme/runs"]


def refused_change(browser: Browser, **changed) -> bool:
    """Whether a change is refused. It is before its body is read, so the console may have
    closed the connection by the time the answer is looked for."""
    try:
        return browser.post(f"{RUNS}/R1/cancel", **changed).status in (400, 403)
    except ConnectionError:
        return True


# -- the link and the cookie ----------------------------------------------------------------------


def token_of(link: str) -> str:
    return link.partition("token=")[2]


def test_the_link_sets_a_cookie_and_goes_to_an_address_without_the_token(start):
    up = start(enter=False)
    token = token_of(up.console.link)
    assert len(token) >= 43  # 32 random bytes
    reply = up.browser.enter()
    assert reply.status == 303 and reply.headers["Location"] == "/"
    cookie, *flags = reply.headers["Set-Cookie"].split("; ")
    name, _, value = cookie.partition("=")
    assert name == f"toft_console_{up.console.port}" and len(value) >= 43
    assert value != token  # what the browser's history keeps is not what lets it in
    assert {f.lower() for f in flags} == {"httponly", "samesite=strict", "path=/"}
    assert token not in reply.text and value not in reply.text
    assert up.browser.get("/").status == 200


def test_the_link_works_once_and_another_takes_its_place(start):
    """A browser keeps it in its history, its favicons and its session files."""
    up = start(enter=False)
    used = up.console.link
    path = used.removeprefix(up.console.origin)
    assert up.browser.enter().status == 303
    for _ in range(2):
        reply = up.browser.get(path, cookie=None)
        assert reply.status == 403 and reply.headers["Set-Cookie"] is None
        assert "terminal" in reply.text and "fresh" in reply.text  # where to find one that works
    stolen = up.browser.cookie.partition("=")[0] + "=" + token_of(used)
    assert up.browser.get("/", cookie=stolen).status == 403  # nor is it the cookie
    fresh = up.console.link
    assert fresh != used
    another = Browser(up.console)
    assert another.enter().status == 303 and another.get("/").status == 200
    assert up.console.link not in (used, fresh)
    assert up.browser.get("/").status == 200  # the first is still in


def test_a_browser_that_is_in_opens_any_link_and_uses_up_one_that_worked(start):
    up = start(enter=False)
    path = up.console.link.removeprefix(up.console.origin)
    up.browser.enter()
    reply = up.browser.get(path)  # from its history, or the terminal's older line
    assert reply.status == 303 and reply.headers["Location"] == "/"
    fresh = up.console.link
    assert up.browser.get(fresh.removeprefix(up.console.origin)).status == 303
    assert up.console.link != fresh  # it is in the history now
    assert Browser(up.console).get(fresh.removeprefix(up.console.origin)).status == 403


def test_each_console_has_a_token_and_a_cookie_of_its_own(start):
    """Cookies ignore ports: the browser sends each console the other's cookie too."""
    one, other = start(), start()
    assert one.browser.cookie.partition("=")[2] != other.browser.cookie.partition("=")[2]
    assert token_of(one.console.link) != token_of(other.console.link)
    both = f"{other.browser.cookie}; {one.browser.cookie}"
    assert one.browser.get("/", cookie=both).status == 200
    assert other.browser.get("/", cookie=both).status == 200
    assert one.browser.get("/", cookie=other.browser.cookie).status == 403
    renamed = other.browser.cookie.replace(str(other.console.port), str(one.console.port))
    assert one.browser.get("/", cookie=renamed).status == 403


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("cookie", [None, "toft_console=x", "bad;;=", "toft_console_{port}=x"])
def test_a_request_without_the_token_is_refused(start, target, cookie):
    up = start()
    cookie = cookie and cookie.replace("{port}", str(up.console.port))
    reply = up.browser.get(target, cookie=cookie)
    assert reply.status == 403
    assert b"export" not in reply.body and up.opened == []


def test_a_wrong_token_in_the_link_is_refused(start):
    up = start(enter=False)
    for token in ("", "x", "x" * 43, "é"):
        reply = up.browser.get(f"/?token={token.encode().hex() if token == 'é' else token}")
        assert reply.status == 403 and reply.headers["Set-Cookie"] is None


def secret(up, which: str) -> str:
    """What lets a browser in: the cookie's value, or the token of the link not used yet."""
    cookie = up.browser.cookie.partition("=")[2]
    return cookie if which == "cookie" else token_of(up.console.link)


SECRETS = pytest.mark.parametrize("which", ["cookie", "link"])


@SECRETS
def test_a_token_is_taken_from_its_own_place_only(start, which):
    """In any other place it would be kept: in an address, a run's params, an answer."""
    up = start()
    token = secret(up, which)
    for target in (f"{RUNS}?find={token}", f"/{token}", f"/l/acme?token={token}",
                   f"/?token={token}&x=1", f"{RUNS}?token={token}",
                   f"{RUNS}?find=%{ord(token[0]):x}{token[1:]}"):  # fmt: skip
        reply = up.browser.get(target)
        assert reply.status in (400, 403) and token not in reply.text, target
    reply = up.browser.post("/api/levels/acme/runs/R1/cancel", {"x": token})
    assert reply.status == 400 and token not in reply.text
    assert up.calls == []


@SECRETS
def test_a_token_a_body_spells_in_another_way_is_refused_too(start, which):
    """JSON can write any letter as its number: the field would hold the token all the same."""

    def describe(asked):
        return asked.do("artifacts.describe", id="A1", **asked.given)

    up = start({}, routes=(Route("POST", "notes", describe, ("text",)),))
    token = secret(up, which)
    escaped = f"\\u{ord(token[0]):04x}{token[1:]}"
    for value in (f'"{escaped}"', f'["see {escaped}"]', f'{{"{escaped}": 1}}'):
        reply = up.browser.ask("POST", "/api/levels/acme/notes", f'{{"text": {value}}}'.encode())
        assert reply.status == 400 and reply.error["code"] == "INVALID_REQUEST", value
        assert token not in reply.text
    assert up.calls == []
    assert up.browser.post("/api/levels/acme/notes", {"text": "hello"}).status == 200


@SECRETS
def test_an_answer_never_holds_a_token(start, which):
    """Were the owner to paste the link somewhere a run keeps, a page would show it."""
    kept = []
    up = start({"runs.list": lambda s, **p: {"runs": [{"about": kept[0], kept[0]: 1}]}})
    kept.append(f"see {secret(up, which)}")
    reply = up.browser.get(RUNS)
    assert reply.status == 200 and "<redacted>" in reply.text
    assert secret(up, which) not in reply.text


# -- the address ----------------------------------------------------------------------------------


def test_it_listens_on_this_machine_only_on_a_port_the_system_chose(start):
    one, other = start(), start()
    assert one.console.address == ("127.0.0.1", one.console.port)
    assert one.console.port != other.console.port and one.console.port > 1023


@pytest.mark.parametrize(
    "host",
    [
        None,
        "",
        "localhost:{port}",  # a name, which DNS rebinding could point here
        "evil.example:{port}",
        "127.0.0.1",
        "127.0.0.1:1",
        "127.0.0.2:{port}",
        "[::1]:{port}",
        "127.0.0.1:{port}.evil.example",
        "user@127.0.0.1:{port}",
        ["127.0.0.1:{port}", "127.0.0.1:{port}"],
        ["127.0.0.1:{port}", "evil.example"],
        "127.0.0.1:{port},127.0.0.1:{port}",
    ],
)
def test_a_host_that_is_not_the_consoles_own_is_refused(start, host):
    up = start()
    port = str(up.console.port)
    if isinstance(host, list):
        host = [h.replace("{port}", port) for h in host]
    elif host:
        host = host.replace("{port}", port)
    for target in TARGETS:
        reply = up.browser.get(target, host=host)
        assert reply.status in (400, 403) and b"export" not in reply.body
    assert refused_change(up.browser, host=host)
    link = up.console.link.removeprefix(up.console.origin)
    assert up.browser.get(link, host=host).headers["Set-Cookie"] is None
    assert up.opened == []


@pytest.mark.parametrize(
    "origin",
    [
        "http://evil.example",
        "null",
        "",
        "http://localhost:{port}",
        "https://127.0.0.1:{port}",
        "http://127.0.0.1:1",
        "http://127.0.0.1",
        ["http://127.0.0.1:{port}", "http://evil.example"],
    ],
)
def test_an_origin_of_another_site_is_refused(start, origin):
    up = start()
    port = str(up.console.port)
    if isinstance(origin, list):
        origin = [o.replace("{port}", port) for o in origin]
    else:
        origin = origin.replace("{port}", port)
    for target in TARGETS:
        assert up.browser.get(target, origin=origin).status == 403
    assert refused_change(up.browser, origin=origin)
    # a web socket asks with GET, and only its Origin tells which page opened it
    socket_ = {"upgrade": "websocket", "connection": "Upgrade", "sec_websocket_version": "13",
               "sec_websocket_key": "dGhlIHNhbXBsZSBub25jZQ=="}  # fmt: skip
    assert up.browser.get(RUNS, origin=origin, **socket_).status == 403
    assert up.opened == []


def test_a_change_without_an_origin_is_refused(start):
    up = start()
    assert refused_change(up.browser, origin=None)
    assert up.opened == []


@pytest.mark.parametrize("site", ["cross-site", "same-site", "other"])
def test_a_request_another_site_made_is_refused(start, site):
    """`same-site` is a page on another port of this machine: no page of the console's."""
    up = start()
    assert up.browser.get(RUNS, sec_fetch_site=site).status == 403
    assert up.opened == []
    for own in ("same-origin", "none"):
        assert up.browser.get("/", sec_fetch_site=own).status == 200


def test_a_change_that_is_not_json_is_refused(start):
    """What a form of another site can send without asking the browser first."""
    up = start()
    for kind in ("text/plain", "application/x-www-form-urlencoded", None):
        assert up.browser.post(f"{RUNS}/R1/cancel", content_type=kind).status == 400
    assert up.calls == []


# -- hostile requests -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "target",
    [
        "/../pyproject.toml",
        "/assets/../../server.py",
        "/assets/%2e%2e/%2e%2e/server.py",
        "/assets/..%5c..%5cserver.py",
        "/assets/app-1.js%00",
        "/assets/app-1.js/",
        "/ASSETS/APP-1.JS",
        "//evil.example/",
        "/C:/Windows/win.ini",
        "/assets/",
        "/index.html.map",
        "/api",
        "/api/levels/acme/nothing",
        "/api/levels/acme/%ff",
    ],
)
def test_only_the_built_files_are_served(start, target):
    up = start()
    reply = up.browser.get(target)
    assert reply.status == 404 and b"import" not in reply.body
    assert up.calls == []


def test_a_large_body_is_refused_before_it_is_read(start):
    up = start(limits=Limits(body=1000))
    cancel = f"{RUNS}/R1/cancel"
    reply = up.browser.ask("POST", cancel, b"", content_length=str(10**12))
    assert reply.status == 413
    with pytest.raises((OSError, AssertionError)):  # as it comes, its length never said
        reply = up.browser.ask("POST", cancel, b"5dc\r\n" + b" " * 1500 + b"\r\n0\r\n\r\n",
                               transfer_encoding="chunked", content_length=None)  # fmt: skip
        assert reply.status == 200
    assert up.calls == []
    assert up.browser.get("/").status == 200  # it still answers


def _raw(browser: Browser, sent: bytes) -> tuple[bytes, float]:
    """What comes back on a connection that sends only `sent`, until the console closes it."""
    began = time.monotonic()
    with socket.create_connection(("127.0.0.1", browser.console.port), timeout=30) as con:
        con.sendall(sent)
        got = b""
        while chunk := con.recv(65536):
            got += chunk
    return got, time.monotonic() - began


def test_a_client_that_stops_half_way_is_let_go(start):
    up = start(limits=Limits(wait_s=0.3))
    host = f"Host: {up.console.host}\r\nCookie: {up.browser.cookie}\r\n".encode()
    sent = [
        b"",
        b"GET /api/start HTTP/1.1\r\n" + host,  # its headers never end
        b"POST /api/levels/acme/runs/R1/cancel HTTP/1.1\r\n" + host
        + f"Origin: {up.console.origin}\r\n".encode()
        + b"Content-Type: application/json\r\nContent-Length: 10\r\n\r\n{",  # nor its body
    ]  # fmt: skip
    for half in sent:
        got, took = _raw(up.browser, half)
        assert b"200 OK" not in got and took < 20
    assert up.calls == []


def _answers_again(browser: Browser) -> bool:
    """Whether the console answers within 30 s: until then it closes each connection."""
    until = time.monotonic() + 30
    while time.monotonic() < until:
        with contextlib.suppress(OSError, http.client.HTTPException):
            return browser.get("/").status == 200
        time.sleep(0.02)
    return False


def _unvisited(start, answers=None, **limits):
    """A console no connection came to yet, its browser with the cookie all the same: one that
    was closed a moment ago may still be counted."""
    up = start(answers, limits=Limits(**limits), enter=False)
    up.browser.cookie = up.console.guard.set_cookie.partition(";")[0]
    return up


def test_a_client_that_never_reads_is_let_go(start):
    """What it was sent stays in memory until it reads: only so long."""
    large = {"runs.list": {"runs": ["x" * 20_000_000]}}
    up = _unvisited(start, large, wait_s=0.5, connections=1)
    ask = f"GET {RUNS} HTTP/1.1\r\nHost: {up.console.host}\r\nCookie: {up.browser.cookie}\r\n\r\n"
    with socket.create_connection(("127.0.0.1", up.console.port), timeout=30) as con:
        con.sendall(ask.encode())
        assert con.recv(1) == b"H"  # its answer is on its way, and it reads no more
        assert _answers_again(up.browser)  # so its place is free


def test_only_so_many_connections_at_once(start):
    up = _unvisited(start, connections=3)
    at = ("127.0.0.1", up.console.port)
    held = [socket.create_connection(at, timeout=30) for _ in range(3)]
    try:
        with socket.create_connection(at, timeout=30) as one_more:
            assert one_more.recv(1) == b""  # closed at once
    finally:
        for con in held:
            con.close()
    assert _answers_again(up.browser)


def test_methods_the_console_has_no_use_for_are_refused(start):
    up = start()
    for method in ("PUT", "DELETE", "PATCH", "OPTIONS", "TRACE", "CONNECT", "HEAD", "BREW"):
        assert up.browser.ask(method, RUNS).status in (400, 405), method
    assert up.browser.post(RUNS).status == 405
    assert up.browser.get(f"{RUNS}/R1/cancel").status == 405
    assert up.browser.post("/").status == 405
    assert up.calls == []


# -- what every answer says -----------------------------------------------------------------------


def test_every_answer_has_the_headers_that_keep_a_page_the_consoles_own(start):
    up = start()
    link = up.console.link.removeprefix(up.console.origin)
    replies = [
        up.browser.get(link),
        *(up.browser.get(t) for t in [*TARGETS, "/nothing", "/api/levels/none/runs"]),
        up.browser.get("/", cookie=None),
        up.browser.get("/", host="evil.example"),
        up.browser.post(f"{RUNS}/R1/cancel"),
    ]
    for reply in replies[:-2] + replies[-1:]:
        policy = dict(
            part.strip().partition(" ")[::2]
            for part in reply.headers["Content-Security-Policy"].split(";")
        )
        assert policy["default-src"] == "'none'" and policy["frame-ancestors"] == "'none'"
        assert policy["script-src"] == "'self'" and policy["style-src"] == "'self'"
        assert "unsafe" not in str(policy) and policy["base-uri"] == "'none'"
        assert reply.headers["X-Content-Type-Options"] == "nosniff"
        assert reply.headers["Referrer-Policy"] == "no-referrer"
        assert reply.headers["Cache-Control"] == "no-store"
        assert reply.headers["Cross-Origin-Resource-Policy"] == "same-origin"
        assert reply.headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert reply.headers["Server"] is None and reply.headers["ETag"] is None
        assert "Access-Control-Allow-Origin" not in reply.headers


def test_what_goes_wrong_inside_says_its_kind_only_and_nothing_is_logged(start, capfd, caplog):
    def broken(session, **params):
        raise RuntimeError("password hunter2 in /home/me")

    up = start({"runs.list": broken})
    reply = up.browser.get(RUNS)
    assert reply.status == 500 and reply.error["code"] == "INTERNAL_ERROR"
    assert "RuntimeError" in reply.error["message"] and "hunter2" not in reply.text
    up.browser.get("/", host="evil.example")
    _raw(up.browser, b"nonsense hunter2\r\n\r\n")
    out, err = capfd.readouterr()
    for said in ("hunter2", secret(up, "link"), secret(up, "cookie")):
        assert said not in out + err + caplog.text
