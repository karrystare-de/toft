"""A level's JupyterLab inside the console's page (ticket 48, criteria 2, 4 and 9): on an address
of its own, for the browser the console let in and the console's page around it, and with
JupyterLab's token in nothing that the browser gets. `FakeLab` stands in for JupyterLab."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import http.client
import json
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import pytest
from tornado.httpserver import HTTPServer
from tornado.netutil import bind_sockets
from tornado.web import Application, RequestHandler
from tornado.websocket import WebSocketHandler, websocket_connect

from toft.core.errors import ErrorCategory
from toft.core.jupyter import Server

from .conftest import START_S, Browser, Reply, failed, result, until

TOKEN = "jupyters-own-token-0123456789abcdefghijklmno"
CONFIG = '<script id="jupyter-config-data" type="application/json">'
BIG = 3 * 1024 * 1024


@dataclass
class FakeLab:
    """JupyterLab: it answers only who sends its token, and keeps every request. Who does not is
    refused as a real one refuses: 403 for its API and a web socket, and a page moves to `/login`,
    which asks for the token."""

    token: str = TOKEN
    port: int = 0
    page: str | None = None  # what `/lab` answers; None: a page as JupyterLab's
    asked: list[dict[str, Any]] = field(default_factory=list)
    messages: list[str | bytes] = field(default_factory=list)
    left: threading.Event = field(default_factory=threading.Event)  # a web socket was closed
    stop: Callable[[], None] = lambda: None

    @property
    def server(self) -> Server:
        return Server(77, self.port, f"http://127.0.0.1:{self.port}/", "/n", self.token)

    @property
    def last(self) -> dict[str, Any]:
        return self.asked[-1]

    def answer(self, handler: RequestHandler) -> None:
        path, request = handler.request.path, handler.request
        handler.set_header("Set-Cookie", "username-127-0-0-1=me; HttpOnly")
        handler.set_header("Content-Security-Policy", "frame-ancestors 'self'; report-uri /r")
        if path.startswith("/lab"):
            config = {"token": self.token, "baseUrl": "/", "disabledExtensions": ["a:b"]}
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

        def get(self) -> None:
            lab.answer(self)

        head = post = put = patch = delete = get

    class Channels(WebSocketHandler):
        def prepare(self) -> None:
            if not keep(self):
                self.set_status(403)
                self.finish()

        def select_subprotocol(self, subprotocols: list[str]) -> str | None:
            return subprotocols[-1] if subprotocols else None

        def on_message(self, message: str | bytes) -> None:
            lab.messages.append(message)
            if message == "bye":
                self.close(4001, "the kernel is gone")
            elif message == "big":
                self.write_message(b"y" * (12 * 1024 * 1024), binary=True)
            else:
                self.write_message(message, binary=isinstance(message, bytes))

        def on_close(self) -> None:
            lab.left.set()

    async def serve() -> None:
        application = Application(
            [(r"/api/kernels/k/channels", Channels), (r".*", Any_)], log_function=lambda h: None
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


def reached(*labs: FakeLab, **by_level: FakeLab | None) -> dict[str, Any]:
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
    assert acme.ask("OPTIONS", "/api/contents").status == 405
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
    assert around in acme.get("/lab", cookie=None).headers["Content-Security-Policy"]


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
    # no news box: it would ask the internet, and the frame is toft's
    assert config["disabledExtensions"] == ["a:b", "@jupyterlab/apputils-extension:announcements"]
    script = f'<head><script src="/toft/lab.js" data-console="{up.console.origin}"></script>'
    assert script in reply.text and reply.headers["Cache-Control"] == "no-store"
    assert TOKEN not in reply.text


def test_a_text_that_ends_the_script_in_its_page_stays_text(start, lab):
    config = json.dumps({"token": TOKEN, "name": "<\\/script><script>"}).replace("\\\\/", "\\/")
    lab.page = f"<html><head>{CONFIG}{config}</script></head></html>"
    text = inside(start(reached(lab)).browser).get("/lab").text
    said = text.partition(CONFIG)[2].partition("</script>")[0]
    assert json.loads(said)["name"] == "</script><script>"


@pytest.mark.parametrize("page", ["<html><head></head></html>", f"<html>{CONFIG}[]</script>",
                                  f"<html>{CONFIG}{{</script></html>"])  # fmt: skip
def test_a_page_the_console_can_not_read_is_not_shown(start, lab, page):
    """A JupyterLab that writes its page in another way: the token could be anywhere in it."""
    lab.page = page
    reply = inside(start(reached(lab)).browser).get("/lab")
    assert reply.status == 502 and "JupyterLab" in reply.text and CONFIG not in reply.text


def test_no_other_answer_has_the_token(start, lab):
    acme = inside(start(reached(lab)).browser)
    html = acme.get("/files/page.html")
    assert html.status == 200 and TOKEN not in html.text and "data-token=***" in html.text
    parts = acme.get("/files/parts")  # it comes in two parts, the token across them
    assert parts.text == "<" + "*" * len(TOKEN) + ">"
    moved = acme.get("/moved")
    assert moved.status == 302 and moved.headers["Location"] is None
    for reply in (html, parts, moved, acme.get("/lab"), acme.get("/api/status")):
        assert TOKEN not in str(reply.headers) and reply.headers["Set-Cookie"] is None


def test_the_browser_hands_it_nothing_of_the_consoles(start, lab):
    up = start(reached(lab))
    acme = inside(up.browser)
    acme.ask(
        "POST", "/api/sessions?x=1", b'{"a": 1}', authorization="token other",
        referer=acme.origin + "/lab", x_xsrftoken="x", content_type="application/json",
    )  # fmt: skip
    assert (lab.last["uri"], lab.last["body"]) == ("/api/sessions?x=1", b'{"a": 1}')
    sent = {k.lower(): v for k, v in lab.last["headers"].items()}
    assert sent["authorization"] == f"token {TOKEN}" and sent["host"] == f"127.0.0.1:{lab.port}"
    assert sent["content-type"] == "application/json"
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
            ws.close()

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
    assert lab.left.wait(START_S)  # the browser's end closed the other


def test_a_large_output_comes_whole(start, lab):
    acme = inside(start(reached(lab)).browser)

    async def say(ws: Any) -> int:
        await ws.write_message("big")
        return len(await ws.read_message())

    assert talk(acme, say) == 12 * 1024 * 1024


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
        return await ws.read_message()

    assert talk(acme, say) is None and lab.left.wait(START_S)
    with pytest.raises(OSError):
        acme.get("/lab")
