"""A level's JupyterLab inside the console's page (ticket 48, criteria 2, 4 and 9): on an address
of its own, for the browser the console let in and the console's page around it, and with
JupyterLab's token in nothing that the browser gets. `FakeLab` stands in for JupyterLab."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import gc
import http.client
import json
import socket
import struct
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import pytest
from tornado.httpserver import HTTPServer
from tornado.netutil import bind_sockets
from tornado.web import Application, RequestHandler
from tornado.websocket import WebSocketClosedError, WebSocketHandler, websocket_connect

from toft.console import labs
from toft.console.guard import Guard
from toft.console.labs import Lab, Labs
from toft.console.pages import Pages
from toft.console.server import Limits
from toft.core.errors import ErrorCategory
from toft.core.jupyter import Server

from .conftest import START_S, Browser, Reply, failed, result, until

TOKEN = "jupyters-own-token-0123456789abcdefghijklmno"
CONFIG = '<script id="jupyter-config-data" type="application/json">'
BOTH = '<meta name="color-scheme" content="light dark">'
BIG = 3 * 1024 * 1024
# for SO_LINGER: a socket that closes says no farewell. Windows takes shorts, the others ints
NO_FAREWELL = struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0)


@dataclass
class FakeLab:
    """JupyterLab: it answers only who sends its token, and keeps every request. Who does not is
    refused as a real one refuses: 403 for its API and a web socket, and a page moves to `/login`,
    which asks for the token."""

    token: str = TOKEN
    port: int = 0
    page: str | None = None  # what `/lab` answers; None: a page as JupyterLab's
    settings: dict[str, str] = field(default_factory=dict)  # what its settings' addresses answer
    asked: list[dict[str, Any]] = field(default_factory=list)
    messages: list[str | bytes] = field(default_factory=list)
    opened: int = 0  # web sockets, so far
    still_open: int = 0
    left: threading.Event = field(default_factory=threading.Event)  # a web socket was closed
    code: int | None = None  # and with this
    stop: Callable[[], None] = lambda: None

    @property
    def server(self) -> Server:
        return Server(77, self.port, f"http://127.0.0.1:{self.port}/", "/n", self.token)

    @property
    def last(self) -> dict[str, Any]:
        return self.asked[-1]

    async def answer(self, handler: RequestHandler) -> None:
        path, request = handler.request.path, handler.request
        handler.set_header("Set-Cookie", "username-127-0-0-1=me; HttpOnly")
        handler.set_header("Content-Security-Policy", "frame-ancestors 'self'; report-uri /r")
        for name in ("Origin", "Cookie"):
            handler.add_header("Vary", name)
        if path in self.settings:
            handler.set_header("Content-Type", "application/json")
            handler.finish(self.settings[path])
        elif path.startswith("/lab"):
            config = {"token": self.token, "baseUrl": "/", "disabledExtensions": ["a:b"]}
            config["quitButton"] = True
            said = f"<html><head>{CONFIG}{json.dumps(config)}</script></head></html>"
            handler.set_header("Content-Type", "text/html; charset=UTF-8")
            handler.finish(said if self.page is None else self.page)
        elif path == "/files/big":
            handler.finish(b"x" * BIG)
        elif path == "/files/page.html":
            policy = "frame-ancestors 'self'; report-uri /r; sandbox allow-scripts"
            handler.set_header("Content-Security-Policy", policy)
            handler.set_header("Content-Type", "text/html")
            handler.finish(f"<body data-token={self.token}>")
        elif path == "/files/parts":
            handler.set_header("Content-Length", str(len(self.token) + 2))
            handler.write("<" + self.token[:20])
            handler.flush()
            handler.finish(self.token[20:] + ">")
        elif path == "/files/ends":  # as the token begins
            handler.finish("the end: " + self.token[:6])
        elif path in ("/files/half", "/files/none", "/files/half-parts"):
            if path != "/files/half-parts":  # else it says of each part how long that is
                handler.set_header("Content-Length", "100")
            if path != "/files/none":  # it ends while it answers, or before
                handler.write("x" * 10)
                await handler.flush()
                await asyncio.sleep(0.2)  # so that the browser has that half
            handler.request.connection.stream.close()
        elif path == "/moved":
            handler.redirect(f"http://127.0.0.1:{self.port}/lab?token={self.token}")
        elif path == "/gone":
            handler.set_status(404)
            handler.finish("no such thing")
        else:
            handler.finish({"method": request.method, "bytes": len(request.body)})


@contextlib.contextmanager
def lab_running(**fields: Any) -> Iterator[FakeLab]:
    lab, ready = FakeLab(**fields), threading.Event()

    def keep(handler: RequestHandler) -> bool:
        request = handler.request
        lab.asked.append(
            {
                "method": request.method,
                "uri": request.uri,
                "headers": dict(request.headers.get_all()),
                "body": request.body,
            }
        )
        return request.headers.get("Authorization") == f"token {lab.token}"

    class Any_(RequestHandler):
        def prepare(self) -> None:
            known, path = keep(self), self.request.path
            if path == "/login":
                if known:
                    self.redirect(self.get_query_argument("next", "/lab"))
                else:
                    self.finish("<html><body>Password or token:</body></html>")
            elif not known and self.request.method in ("GET", "HEAD") and "/api/" not in path:
                self.redirect("/login?" + urlencode({"next": self.request.uri}))
            elif not known:
                self.set_status(403)
                self.finish("Forbidden")

        async def get(self) -> None:
            await lab.answer(self)

        head = post = put = patch = delete = get

    class Channels(WebSocketHandler):
        async def prepare(self) -> None:
            if self.request.query == "slow":
                await asyncio.sleep(0.2)
            if not keep(self):
                self.set_status(403)
                self.finish()

        def select_subprotocol(self, subprotocols: list[str]) -> str | None:
            return subprotocols[-1] if subprotocols else None

        def open(self) -> None:
            lab.opened, lab.still_open = lab.opened + 1, lab.still_open + 1

        async def on_message(self, message: str | bytes) -> None:
            lab.messages.append(message)
            if message == "bye":
                self.close(4001, "the kernel is gone")
            elif message == "big":
                self.write_message(b"y" * (12 * 1024 * 1024), binary=True)
            elif message == "flood":
                with contextlib.suppress(WebSocketClosedError):
                    for _ in range(64):
                        await self.write_message(b"y" * 1024 * 1024, binary=True)
            else:
                self.write_message(message, binary=isinstance(message, bytes))

        def on_close(self) -> None:
            lab.still_open -= 1
            lab.code = self.close_code
            lab.left.set()

    async def serve() -> None:
        application = Application(
            [(r"/api/kernels/k/channels", Channels), (r".*", Any_)],
            log_function=lambda h: None,
            websocket_max_message_size=2**26,
        )
        server = HTTPServer(application)
        (listener,) = bind_sockets(0, "127.0.0.1")
        lab.port = listener.getsockname()[1]
        server.add_socket(listener)
        ended, loop = asyncio.Event(), asyncio.get_running_loop()
        lab.stop = lambda: loop.is_closed() or loop.call_soon_threadsafe(ended.set)
        ready.set()
        await ended.wait()
        server.stop()
        await server.close_all_connections()

    thread = threading.Thread(target=lambda: asyncio.run(serve()), daemon=True)
    thread.start()
    assert ready.wait(START_S)
    try:
        yield lab
    finally:
        lab.stop()
        thread.join(START_S)


@pytest.fixture
def lab() -> Iterator[FakeLab]:
    with lab_running() as lab:
        yield lab


@dataclass
class Hanging:
    """A JupyterLab that takes every connection and answers none: a computer that sleeps."""

    port: int
    got: list[bytearray] = field(default_factory=list)  # what came, a connection each
    closed: int = 0

    @property
    def server(self) -> Server:
        return Server(77, self.port, f"http://127.0.0.1:{self.port}/", "/n", TOKEN)

    def keep(self, one: socket.socket) -> None:
        said = bytearray()
        self.got.append(said)
        with one, contextlib.suppress(OSError):
            while part := one.recv(2**16):
                said += part
        self.closed += 1

    def take(self, listener: socket.socket) -> None:
        with contextlib.suppress(OSError):  # the listener was closed
            while True:
                one, _ = listener.accept()
                threading.Thread(target=self.keep, args=(one,), daemon=True).start()


@pytest.fixture
def hanging() -> Iterator[Hanging]:
    with socket.create_server(("127.0.0.1", 0), backlog=128) as listener:
        lab = Hanging(listener.getsockname()[1])
        threading.Thread(target=lab.take, args=(listener,), daemon=True).start()
        yield lab


def reached(*labs: FakeLab | Hanging, **by_level: FakeLab | None) -> dict[str, Any]:
    """The answers of a level whose JupyterLab is `labs[0]`, or the one named for the level."""

    def reach(session: Any):
        one = by_level.get(session.level, labs[0] if labs else None)
        if one is None:
            return result("notebook.reach", {"server": None})
        return result("notebook.reach", {"server": one.server.public()}, value=one.server)

    return {"notebook.reach": reach}


@dataclass
class Inside:
    """The browser's side of a level's JupyterLab: requests to the address that the console's page
    gives its frame."""

    browser: Browser
    host: str
    port: int

    @property
    def origin(self) -> str:
        return f"http://{self.host}"

    def ask(self, method: str, target: str, body: bytes | None = None, **changed: Any) -> Reply:
        headers: dict[str, Any] = {"host": self.host, "cookie": self.browser.cookie}
        headers["sec-fetch-site"] = "same-origin"
        if method not in ("GET", "HEAD"):
            headers["origin"] = self.origin
        headers |= {k.replace("_", "-"): v for k, v in changed.items()}
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=START_S)
        with contextlib.closing(con):
            con.request(method, target, body, {k: v for k, v in headers.items() if v is not None})
            reply = con.getresponse()
            return Reply(reply.status, reply.headers, reply.read())

    def get(self, target: str, **changed: Any) -> Reply:
        return self.ask("GET", target, **changed)

    def send(self, method: str, target: str, *headers: str, body: bytes = b"") -> socket.socket:
        """A request whose answer nobody waits for here."""
        cookie = f"Cookie: {self.browser.cookie}"
        origin, site = f"Origin: {self.origin}", "Sec-Fetch-Site: same-origin"
        head = [f"{method} {target} HTTP/1.1", f"Host: {self.host}", cookie, origin, site, *headers]
        one = socket.create_connection(("127.0.0.1", self.port), timeout=START_S)
        one.sendall("\r\n".join([*head, "", ""]).encode() + body)
        return one


def inside(browser: Browser, level: str = "acme") -> Inside:
    reply = browser.get(f"/lab/{level}")
    assert reply.status == 200, reply.text
    origin = reply.text.partition('<iframe src="')[2].partition('/lab"')[0]
    host = origin.removeprefix("http://")
    return Inside(browser, host, int(host.partition(":")[2]))


# -- the console's page around it ------------------------------------------------------------------


def test_the_frame_is_an_address_of_the_levels_own_and_its_page_may_show_that_one_alone(start, lab):
    up = start(reached(lab))
    page = up.browser.get("/lab/acme")
    acme, beta = inside(up.browser), inside(up.browser, "beta")
    assert len({acme.port, beta.port, up.console.port, lab.port}) == 4
    policy = page.headers["Content-Security-Policy"].split("; ")
    assert f"frame-src {acme.origin}/" in policy and "default-src 'none'" in policy
    assert "frame-ancestors 'self'" in policy and not any("script-src" in p for p in policy)
    assert "<script" not in page.text and TOKEN not in page.text
    assert inside(up.browser) == acme  # the same as long as the console runs


def test_the_page_in_it_can_not_replace_the_console_and_has_all_else_that_jupyterlab_needs(
    start, lab
):
    """What a cell shows is code of JupyterLab's page: without a sandbox `top.location = …` in one
    replaced the console's whole tab, as its notebook was opened."""
    page = start(reached(lab)).browser.get("/lab/acme").text
    sandbox = set(page.partition('sandbox="')[2].partition('"')[0].split())
    assert not {one for one in sandbox if one.startswith("allow-top-navigation")}
    assert {
        "allow-same-origin", "allow-scripts", "allow-forms", "allow-modals", "allow-popups",
        "allow-popups-to-escape-sandbox", "allow-downloads",
    } <= sandbox  # fmt: skip


def test_two_that_open_it_at_once_get_the_same_address():
    server = Server(77, 1, "http://127.0.0.1:1/", "/n", TOKEN)

    async def go() -> tuple[Any, Any]:
        async def reach(level: str) -> Server:
            await asyncio.sleep(0.01)
            return server

        both = Labs(Guard(1), Pages({}), 10, 1.0, reach)
        try:
            return tuple(await asyncio.gather(both.page("acme"), both.page("acme")))
        finally:
            both.stop()

    one, other = asyncio.run(go())
    assert one == other


def test_the_consoles_own_page_shows_nothing_but_pages_of_the_console(start):
    up = start()
    (frames,) = [
        p for p in up.browser.get("/").headers["Content-Security-Policy"].split("; ")
        if p.startswith("frame-src")
    ]  # fmt: skip
    assert frames == f"frame-src {up.console.origin}/pdf/ {up.console.origin}/lab/"


def test_the_page_around_it_is_the_consoles_own_request(start, lab):
    up = start(reached(lab))
    assert up.browser.get("/lab/acme", cookie=None).status == 403
    assert up.browser.get("/lab/acme", sec_fetch_site="same-site").status == 403
    assert up.browser.get("/lab/acme", sec_fetch_site="cross-site").status == 403


def test_there_is_none_for_a_level_that_is_not_there_or_runs_none(start, lab):
    up = start(reached(acme=None, beta=lab))
    assert up.browser.get("/lab/gone").error["code"] == "LEVEL_NOT_FOUND"
    assert up.browser.get("/lab/acme").error["code"] == "NOTEBOOK_NOT_RUNNING"
    for path in ("/lab/", "/lab/beta/x", "/lab"):
        assert up.browser.get(path).status == 404, path


def test_what_toft_says_of_it_reaches_the_page(start):
    refused = failed("notebook.reach", "NOT_INSTALLED", ErrorCategory.UNSUPPORTED, hint="uv sync")
    up = start({"notebook.reach": refused})
    error = up.browser.get("/lab/acme").error
    assert (error["code"], error["hint"]) == ("NOT_INSTALLED", "uv sync")


# -- who it answers --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "changed",
    [
        {"cookie": None},
        {"cookie": "toft_console_{port}=x"},
        {"host": "localhost:{lab}"},
        {"host": "127.0.0.1:{port}"},
        {"origin": "http://127.0.0.1:{port}"},  # the console's own page asks nothing of it
        {"origin": "http://evil.example"},
        {"origin": "null"},
        {"sec_fetch_site": "same-site"},  # another program's page on this machine
        {"sec_fetch_site": "cross-site"},
        {"sec_fetch_site": "same-site", "sec_fetch_dest": "image", "sec_fetch_mode": "no-cors"},
        {"sec_fetch_site": "same-site", "sec_fetch_dest": "iframe", "sec_fetch_mode": "no-cors"},
        {"sec_fetch_site": "same-site", "sec_fetch_dest": "document", "sec_fetch_mode": "navigate"},
    ],
)  # fmt: skip
def test_another_program_or_page_gets_nothing_of_it(start, lab, changed):
    up = start(reached(lab))
    acme = inside(up.browser)
    ports = {"port": up.console.port, "lab": acme.port}
    said = {k: v and v.format(**ports) for k, v in changed.items()}
    asked = len(lab.asked)
    for method, target in (("GET", "/lab"), ("GET", "/api/contents"), ("POST", "/api/shutdown")):
        reply = acme.ask(method, target, **said)
        assert reply.status == 403 and up.browser.cookie.partition("=")[2] not in reply.text
    assert len(lab.asked) == asked


def test_a_change_names_the_page_it_comes_from(start, lab):
    acme = inside(start(reached(lab)).browser)
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        # with no body: it is refused before one is read, which would end the connection
        assert acme.ask(method, "/api/contents/a.ipynb", origin=None).status == 403
        assert acme.ask(method, "/api/contents/a.ipynb", b"{}").json()["method"] == method
    refused = acme.ask("OPTIONS", "/api/contents")
    assert (refused.status, refused.body) == (405, b"")  # its number alone, no words of an error
    assert acme.ask("HEAD", "/files/big").headers["Content-Length"] == str(BIG)


def test_the_console_may_put_its_page_in_a_frame_and_ask_nothing_else(start, lab):
    acme = inside(start(reached(lab)).browser)
    frame = {
        "sec_fetch_site": "same-site",
        "sec_fetch_mode": "navigate",
        "sec_fetch_dest": "iframe",
    }
    assert acme.get("/lab", **frame).status == 200
    assert acme.get("/lab/tree/q3/orders.ipynb", **frame).status == 200
    for target in ("/lab?reset", "/files/page.html", "/api/contents", "/labs", "/lab/api/x"):
        assert acme.get(target, **frame).status == 403, target


def test_every_page_of_it_is_shown_by_itself_and_the_console_alone(start, lab):
    """Another page of this machine may ask for it as a frame: its browser then refuses to show
    it."""
    up = start(reached(lab))
    acme = inside(up.browser)
    around = f"frame-ancestors 'self' {up.console.origin}"
    for target in ("/lab", "/api/status", "/files/page.html"):
        policy = [p.strip() for p in acme.get(target).headers["Content-Security-Policy"].split(";")]
        assert around in policy and "frame-ancestors 'self'" not in policy, target
        assert ("sandbox allow-scripts" in policy) == (target == "/files/page.html")
    refused = acme.get("/lab", cookie=None).headers["Content-Security-Policy"]
    assert around in refused and "default-src 'none'" in refused


def test_no_answer_says_more_than_the_page_that_asked_may_know(start, lab):
    acme = inside(start(reached(lab)).browser)
    for reply in (acme.get("/api/status"), acme.get("/gone"), acme.get("/lab", cookie=None)):
        assert reply.headers["X-Content-Type-Options"] == "nosniff"
        assert reply.headers["Referrer-Policy"] == "no-referrer"
        assert reply.headers["Cross-Origin-Resource-Policy"] == "same-origin"


def test_one_client_gets_as_much_of_it_as_of_the_console(start, lab):
    up = start(reached(lab), limits=Limits(connections=2, wait_s=1.0))
    acme = inside(up.browser)
    until(lambda: acme.get("/api/status").status == 200)
    listener = up.console.labs._labs["acme"].listener
    until(lambda: listener._now == 0)  # that one is still counted a moment after its answer
    held = [socket.create_connection(("127.0.0.1", acme.port), START_S) for _ in range(3)]
    began = time.monotonic()
    assert held[2].recv(1) == b"" and time.monotonic() - began < 0.9  # one too many
    assert held[0].recv(1) == held[1].recv(1) == b""  # and these said nothing for so long
    for one in held:
        one.close()


def test_a_level_gets_its_own_jupyterlab_and_never_anothers(start, lab):
    with lab_running(token="betas-own-token-000000000000000000000") as other:
        up = start(reached(acme=lab, beta=other))
        acme, beta = inside(up.browser), inside(up.browser, "beta")
        acme.get("/api/contents/a.ipynb")
        assert [a["uri"] for a in lab.asked] == ["/api/contents/a.ipynb"] and not other.asked
        beta.get("/api/contents/b.ipynb")
        assert [a["uri"] for a in other.asked] == ["/api/contents/b.ipynb"]
        assert acme.get("/lab", origin=beta.origin).status == 403
        assert acme.get("/lab", host=beta.host).status == 403


# -- its token -------------------------------------------------------------------------------------


def test_its_page_has_no_token_and_what_the_console_needs_of_it(start, lab):
    up = start(reached(lab))
    reply = inside(up.browser).get("/lab/tree/a.ipynb")
    config = json.loads(reply.text.partition(CONFIG)[2].partition("</script>")[0])
    assert config["token"] == "" and config["baseUrl"] == "/"
    assert config["exposeAppInBrowser"] is True  # the script asks it what is open
    # it ends by the console's Stop, which saves first: its own leaves a box over the page for good
    assert config["quitButton"] is False
    # no news box: it would ask the internet, and the frame is toft's
    assert config["disabledExtensions"] == ["a:b", "@jupyterlab/apputils-extension:announcements"]
    script = f'<head>{BOTH}<script src="/toft/lab.js" data-console="{up.console.origin}"></script>'
    assert script in reply.text and reply.headers["Cache-Control"] == "no-store"
    assert TOKEN not in reply.text


# -- its look --------------------------------------------------------------------------------------

SETTINGS = "/lab/api/settings"
THEMES = "@jupyterlab/apputils-extension:themes"


def themes(**settings: Any) -> dict[str, Any]:
    """JupyterLab's answer about its themes, with what its owner picked in it."""
    follow = {"type": "boolean", "title": "Adaptive Theme", "default": False}
    dark = {"type": "string", "default": "JupyterLab Dark"}
    schema = {"properties": {"adaptive-theme": follow, "preferred-dark-theme": dark}, "é": "…"}
    return {"id": THEMES, "raw": json.dumps(settings), "schema": schema, "settings": settings}


def follows(one: dict[str, Any]) -> bool:
    return one["schema"]["properties"]["adaptive-theme"]["default"]


def test_every_page_of_it_begins_in_the_look_that_the_console_has(start, lab):
    """The frames go by the page around them, and would be white first if they did not say so."""
    up = start(reached(lab))
    around = up.browser.get("/lab/acme").text
    assert BOTH in around.partition("<style>")[0]
    page = inside(up.browser).get("/lab").text
    assert BOTH in page.partition(CONFIG)[0]
    lab.stop()  # and the console's own words in the frame, when nothing answers
    refused = inside(up.browser).get("/lab")
    assert refused.status == 503 and BOTH in refused.text


def test_it_takes_its_dark_theme_with_the_console_by_a_default_that_is_written_nowhere(start, lab):
    other = {"id": "a:b", "raw": "{}", "schema": {"properties": {}}, "settings": {}}
    lab.settings = {
        SETTINGS: json.dumps({"settings": [other, themes(), other]}),
        f"{SETTINGS}/{THEMES}": json.dumps(themes(**{"theme-scrollbars": True})),
    }
    acme = inside(start(reached(lab)).browser)
    reply = acme.get(f"{SETTINGS}?1798400386121")  # as its page asks for all of them
    first, its, last = reply.json()["settings"]
    assert (first, last) == (other, other)
    assert follows(its)
    its["schema"]["properties"]["adaptive-theme"]["default"] = False
    assert its == themes()  # and nothing else is changed
    one = acme.get(f"{SETTINGS}/{THEMES}").json()
    assert follows(one) and one["settings"] == {"theme-scrollbars": True}
    assert {sent["method"] for sent in lab.asked} == {"GET"}  # its settings are its owner's


@pytest.mark.parametrize("picked", [{"theme": "JupyterLab Light"}, {"adaptive-theme": False}])
def test_a_theme_that_its_owner_picked_there_stays(start, lab, picked):
    lab.settings = {SETTINGS: json.dumps({"settings": [themes(**picked)]})}
    (its,) = inside(start(reached(lab)).browser).get(SETTINGS).json()["settings"]
    assert its == themes(**picked)


@pytest.mark.parametrize("said", [
    "no json", "[]", '{"settings": 7}', '{"settings": [7, {"id": 1}]}', "{}", '"' + TOKEN + '"',
    json.dumps({"settings": [{"id": THEMES, "schema": [], "settings": {}}]}),
    json.dumps({"settings": [{"id": THEMES, "schema": {"properties": {}}, "settings": None}]}),
], ids=["text", "a list", "no list", "others", "empty", "a token", "a schema", "none"])  # fmt: skip
def test_settings_that_the_console_does_not_know_go_on_as_they_are(start, lab, said):
    lab.settings = {SETTINGS: said}
    reply = inside(start(reached(lab)).browser).get(SETTINGS)
    assert reply.status == 200
    assert reply.text == said.replace(TOKEN, "*" * len(TOKEN))


def test_a_text_that_ends_the_script_in_its_page_stays_text(start, lab):
    config = json.dumps({"token": TOKEN, "name": "<\\/script><script>"}).replace("\\\\/", "\\/")
    lab.page = f"<html><head>{CONFIG}{config}</script></head></html>"
    text = inside(start(reached(lab)).browser).get("/lab").text
    said = text.partition(CONFIG)[2].partition("</script>")[0]
    assert json.loads(said)["name"] == "</script><script>"


@pytest.mark.parametrize("page", [
    "<html><head></head></html>", f"<html>{CONFIG}[]</script>", f"<html>{CONFIG}{{</script></html>",
    f"<html><head>{CONFIG}{{}}</script></head><body data-token={TOKEN}></html>",
    f"<html><head>{CONFIG}{{}}</script></head>" + " " * labs.PAGE,
], ids=["none", "a list", "broken", "the token elsewhere", "too large"])  # fmt: skip
def test_a_page_the_console_can_not_read_is_not_shown(start, lab, page):
    """A JupyterLab that writes its page in another way: the token could be anywhere in it."""
    lab.page = page
    reply = inside(start(reached(lab)).browser).get("/lab")
    assert reply.status == 502 and "JupyterLab" in reply.text and CONFIG not in reply.text
    assert TOKEN not in reply.text
    assert reply.headers["Content-Security-Policy"].startswith("default-src 'none'; frame-anc")


def test_no_other_answer_has_the_token(start, lab):
    acme = inside(start(reached(lab)).browser)
    html = acme.get("/files/page.html")
    assert html.status == 200 and TOKEN not in html.text and "data-token=***" in html.text
    parts = acme.get("/files/parts")  # it comes in two parts, the token across them
    assert parts.text == "<" + "*" * len(TOKEN) + ">"
    assert acme.get("/files/ends").text == "the end: " + TOKEN[:6]  # no token, so it comes whole
    moved = acme.get("/moved")
    assert moved.status == 302 and moved.headers["Location"] is None
    for reply in (html, parts, moved, acme.get("/lab"), acme.get("/api/status")):
        assert TOKEN not in str(reply.headers) and reply.headers["Set-Cookie"] is None
        assert reply.headers.get_all("Vary") == ["Origin", "Cookie"]


def test_the_browser_hands_it_nothing_of_the_consoles(start, lab):
    up = start(reached(lab))
    acme = inside(up.browser)
    acme.ask(
        "POST", "/api/sessions?x=1", b'{"a": 1}', authorization="token other",
        referer=acme.origin + "/lab", x_xsrftoken="x", content_type="application/json",
        accept_encoding="gzip",
    )  # fmt: skip
    assert (lab.last["uri"], lab.last["body"]) == ("/api/sessions?x=1", b'{"a": 1}')
    sent = {k.lower(): v for k, v in lab.last["headers"].items()}
    assert sent["authorization"] == f"token {TOKEN}" and sent["host"] == f"127.0.0.1:{lab.port}"
    assert sent["content-type"] == "application/json"
    assert sent["accept-encoding"] == "identity"  # the token is looked for in what comes
    assert not {"cookie", "origin", "referer", "sec-fetch-site"} & set(sent)
    assert up.browser.cookie.partition("=")[2] not in str(lab.last)


def test_the_consoles_own_token_is_refused_in_an_address_of_it(start, lab):
    up = start(reached(lab))
    acme, token = inside(up.browser), up.browser.cookie.partition("=")[2]
    assert acme.get(f"/files/{token}").status == 403
    assert acme.get(f"/files/%{ord(token[0]):x}{token[1:]}").status == 403 and lab.asked == []


# -- what goes through it --------------------------------------------------------------------------


def test_large_files_go_both_ways(start, lab):
    acme = inside(start(reached(lab)).browser)
    down = acme.get("/files/big")
    assert len(down.body) == BIG and down.headers["Content-Length"] == str(BIG)
    up = acme.ask("PUT", "/api/contents/big.csv", b"z" * BIG)
    assert up.json() == {"method": "PUT", "bytes": BIG}
    assert acme.get("/gone").status == 404 and acme.get("/gone").text == "no such thing"


def test_a_request_as_large_as_jupyterlab_takes_goes_through_and_no_larger(start, hanging):
    acme, most = inside(start(reached(hanging)).browser), 512 * 1024 * 1024
    with acme.send("PUT", "/api/contents/a", f"Content-Length: {most}", body=b"it begins"):
        until(lambda: hanging.got and hanging.got[0].endswith(b"it begins"))
    with acme.send("PUT", "/api/contents/a", f"Content-Length: {most + 1}", body=b"x") as one:
        assert one.recv(64).startswith(b"HTTP/1.1 400 ")


def test_a_body_without_its_length_is_refused(start, lab):
    """JupyterLab would take the body of a DELETE for a request of its own."""
    acme = inside(start(reached(lab)).browser)
    inner = b"GET /api/contents/secret HTTP/1.1\r\nHost: x\r\n\r\n"
    body = b"%x\r\n%s\r\n0\r\n\r\n" % (len(inner), inner)
    for method in ("DELETE", "GET", "POST"):
        with acme.send(method, "/api/x", "Transfer-Encoding: chunked", body=body) as one:
            assert one.recv(64).startswith(b"HTTP/1.1 411 "), method
    assert acme.get("/api/status").status == 200 and len(lab.asked) == 1


def test_one_that_ends_while_it_answers_leaves_no_half_an_answer(start, lab):
    acme = inside(start(reached(lab)).browser)
    for target in ("/files/half", "/files/half-parts"):  # the second would look whole
        with pytest.raises(http.client.IncompleteRead):
            acme.get(target)
    reply = acme.get("/files/none")
    assert reply.status == 502 and "ended before it answered" in reply.text


def test_a_browser_that_goes_leaves_nothing_behind(start, hanging):
    acme = inside(start(reached(hanging)).browser)
    with acme.send("GET", "/api/x"):  # it waits for its answer, and goes
        until(lambda: hanging.got and hanging.got[0].endswith(b"\r\n\r\n"))
    until(lambda: hanging.closed == 1)

    def many_go_at_once() -> bool:  # while the console connects to JupyterLab, if it read them yet
        for _ in range(30):
            one = acme.send("GET", "/api/x")
            one.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, NO_FAREWELL)
            one.close()
        return len(hanging.got) > 10

    until(many_go_at_once)
    until(lambda: hanging.closed == len(hanging.got))


def test_a_jupyterlab_that_takes_no_connection_is_not_waited_for_without_end(
    start, lab, monkeypatch
):
    silent = dataclasses.replace(lab.server, answers=False)
    said = result("notebook.reach", {"server": silent.public()}, value=silent)
    acme = inside(start({"notebook.reach": said}).browser)
    closed: list[Any] = []

    class Never(labs.IOStream):
        def connect(self, address: Any, server_hostname: str | None = None) -> Any:
            return asyncio.get_running_loop().create_future()

        def close(self, *args: Any, **kwargs: Any) -> None:
            closed.append(self)
            super().close(*args, **kwargs)

    monkeypatch.setattr(labs, "IOStream", Never)
    monkeypatch.setattr(labs, "CONNECT_S", 0.05)
    reply = acme.get("/lab")
    assert reply.status == 503 and "does not answer" in reply.text and len(closed) == 2


def test_requests_at_once_look_for_it_once():
    server, looks = Server(77, 1, "http://127.0.0.1:1/", "/n", TOKEN), []

    async def reach() -> Server:
        looks.append(1)
        await asyncio.sleep(0.01)
        return server

    async def go() -> list[Server]:
        lab = Lab(reach)
        return await asyncio.gather(*(lab.server() for _ in range(9)))

    assert asyncio.run(go()) == [server] * 9 and len(looks) == 1


def test_a_jupyterlab_that_was_started_again_is_found(start, lab):
    """`toft notebook stop` and `start` in a terminal: another port, and another token."""
    now = [lab]
    up = start({"notebook.reach": lambda s: reached(now[0])["notebook.reach"](s)})
    acme = inside(up.browser)
    assert acme.get("/api/status").status == 200
    with lab_running(token="another-token-00000000000000000000000") as again:
        lab.stop()
        now[0] = again
        until(lambda: acme.get("/api/status").status == 200)
        assert again.last["uri"] == "/api/status"


GONE = "the-token-of-the-one-that-is-gone-000"


@pytest.fixture
def moved(start, lab) -> Callable[[], tuple[Any, Inside]]:
    """`moved()`: acme's page, open since before its JupyterLab ended, its port taken by another
    level's (`lab`), which does not know its token, and acme's started again on another port."""

    def move() -> tuple[Any, Inside]:
        now = [FakeLab(token=GONE, port=lab.port)]
        up = start({"notebook.reach": lambda s: reached(now[0])["notebook.reach"](s)})
        acme = inside(up.browser)
        now[0] = again
        return up, acme

    with lab_running(token="another-token-00000000000000000000000") as again:
        yield move
        assert all(a["headers"]["Authorization"] == f"token {again.token}" for a in again.asked)


@pytest.mark.parametrize("target", ["/api/contents", "/lab", "/files/page.html"])
def test_a_port_that_another_levels_took_is_looked_for_again(moved, target):
    """That one refuses the token of the one that is gone: a page of it goes to a login page, and
    anything else is refused. The next request finds the level's own."""
    _, acme = moved()
    assert acme.get(target).status == (403 if "/api/" in target else 302)
    assert acme.get(target).status == 200
    assert "Password" not in acme.get("/lab").text


def test_a_page_that_is_opened_shows_the_levels_own_at_once(moved):
    up, _ = moved()
    acme = inside(up.browser)  # reloaded, or started again
    assert acme.get("/lab").status == 200


def test_a_web_socket_that_another_levels_refuses_has_it_looked_for_again(moved):
    from tornado.httpclient import HTTPClientError

    async def say(ws: Any) -> Any:
        await ws.write_message("hello")
        return await ws.read_message()

    _, acme = moved()
    with pytest.raises(HTTPClientError):
        talk(acme, say)
    assert talk(acme, say) == "hello"


def test_a_level_whose_jupyterlab_gives_no_answer_keeps_its_page(start, lab):
    """A computer that is busy, or wakes up: what is open there goes on once it answers."""
    silent = dataclasses.replace(lab.server, answers=False)
    said = result("notebook.reach", {"server": silent.public()}, value=silent)
    assert inside(start({"notebook.reach": said}).browser).get("/lab").status == 200


def test_one_that_ended_says_so_in_words(start, lab):
    now: list[FakeLab | None] = [lab]
    up = start({"notebook.reach": lambda s: reached(acme=now[0])["notebook.reach"](s)})
    acme = inside(up.browser)
    lab.stop()
    now[0] = None
    reply = until(lambda: (r := acme.get("/lab")).status == 503 and r)
    assert "JupyterLab" in reply.text and "not running" in reply.text
    now[0] = lab  # it was found, and is gone before it is asked
    reply = acme.get("/lab")
    assert reply.status == 503 and "not running" in reply.text


# -- web sockets -----------------------------------------------------------------------------------


def talk[T](acme: Inside, say: Callable[[Any], Any], **changed: Any) -> T:
    """What `say` gives of a web socket to acme's kernel, opened as its page opens one."""
    from tornado.httpclient import HTTPRequest

    headers = {"Origin": acme.origin, "Host": acme.host, "Cookie": acme.browser.cookie}
    headers |= {"Sec-Fetch-Site": "same-origin"} | changed
    headers = {k: v for k, v in headers.items() if v is not None}
    url = f"ws://127.0.0.1:{acme.port}/api/kernels/k/channels?session_id=1"

    async def go() -> Any:
        ws = await websocket_connect(
            HTTPRequest(url, headers=headers),
            subprotocols=["v0", "v1.kernel.websocket.jupyter.org"],
            max_message_size=2**26,
        )
        try:
            return await asyncio.wait_for(say(ws), START_S)
        finally:
            ws.close(4002)

    return asyncio.run(go())


def test_a_kernels_web_socket_goes_through(start, lab):
    acme = inside(start(reached(lab)).browser)

    async def say(ws: Any) -> list[Any]:
        said = []
        for message in ("text", b"\x00bytes"):
            await ws.write_message(message, binary=isinstance(message, bytes))
            said.append(await ws.read_message())
        return [ws.selected_subprotocol, *said]

    assert talk(acme, say) == ["v1.kernel.websocket.jupyter.org", "text", b"\x00bytes"]
    assert lab.last["uri"] == "/api/kernels/k/channels?session_id=1"
    sent = {k.lower() for k in lab.last["headers"]}
    assert not {"cookie", "origin"} & sent
    assert lab.left.wait(START_S) and lab.code == 4002  # the browser's end closed the other


def test_a_page_that_goes_as_its_web_socket_opens_is_let_go_of(start, lab):
    up = start(reached(lab))
    acme = inside(up.browser)
    web = ("Upgrade: websocket", "Connection: Upgrade", "Sec-WebSocket-Version: 13",
           "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==")  # fmt: skip

    def many_go_at_once() -> bool:
        for _ in range(30):
            one = acme.send("GET", "/api/kernels/k/channels?slow", *web)
            one.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, NO_FAREWELL)
            one.close()
        return lab.opened > 10

    until(many_go_at_once)
    until(lambda: lab.still_open == 0 and not up.console.labs._labs["acme"].sockets)
    assert acme.get("/api/status").status == 200


def test_a_large_output_comes_whole(start, lab):
    acme = inside(start(reached(lab)).browser)

    async def say(ws: Any) -> list[int]:
        await ws.write_message("big")
        out = len(await ws.read_message())
        await ws.write_message(b"z" * (out + 1), binary=True)  # and so does what a page sends
        return [out, len(await ws.read_message())]

    assert talk(acme, say) == [12 * 1024 * 1024, 12 * 1024 * 1024 + 1]


def test_a_page_that_goes_during_a_large_output_says_nothing_in_the_terminal(start, lab, caplog):
    acme = inside(start(reached(lab)).browser)

    async def say(ws: Any) -> None:
        await ws.write_message("flood")
        await ws.read_message()
        ws.protocol.stream.close()  # no farewell, as a browser that was closed

    for _ in range(3):
        lab.left.clear()
        talk(acme, say)
        assert lab.left.wait(START_S)
    gc.collect()  # what asyncio says of a task that failed, it says as that is let go
    assert [r.getMessage() for r in caplog.records if r.name == "asyncio"] == []


def test_its_page_is_told_why_a_web_socket_closed(start, lab):
    acme = inside(start(reached(lab)).browser)

    async def say(ws: Any) -> tuple[Any, ...]:
        await ws.write_message("bye")
        return await ws.read_message(), ws.close_code, ws.close_reason

    assert talk(acme, say) == (None, 4001, "the kernel is gone")


@pytest.mark.parametrize(
    "changed",
    [{"Origin": None}, {"Origin": "http://evil.example"}, {"Cookie": None},
     {"Origin": "http://127.0.0.1:1"}, {"Sec-Fetch-Site": "same-site"}],
)  # fmt: skip
def test_a_web_socket_of_another_page_is_refused(start, lab, changed):
    from tornado.httpclient import HTTPClientError

    acme = inside(start(reached(lab)).browser)
    with pytest.raises(HTTPClientError) as e:
        talk(acme, lambda ws: ws.read_message(), **changed)
    assert e.value.code == 403 and lab.asked == []


def test_a_console_that_stops_lets_go_of_it_all(start, lab):
    up = start(reached(lab))
    acme = inside(up.browser)

    async def say(ws: Any) -> Any:
        await ws.write_message("hello")
        assert await ws.read_message() == "hello"
        await asyncio.to_thread(up.stop)
        return await ws.read_message(), ws.close_code

    assert talk(acme, say) == (None, 1001) and lab.left.wait(START_S)
    with pytest.raises(OSError):
        acme.get("/lab")
