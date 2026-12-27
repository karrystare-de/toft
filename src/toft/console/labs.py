"""A level's JupyterLab inside the console's page.

JupyterLab runs beside the console, on a port and behind a token of its own (`notebook.start`). The
console's server listens on one more address for each level whose JupyterLab a page shows, and hands
what comes there on to it, with the token: the browser never gets that. The page shows the address
in a frame, through a small page of the console's (`Labs.page`) that may show nothing else.

An address of its own, and not a path of the console's, is what keeps a notebook to itself. What a
cell writes runs as a script in JupyterLab's page; on the console's address it could read the
console's page and ask for any level's data. On its own it reaches its own JupyterLab alone: the
console's address, and every other level's, refuse it (`toft.console.guard`).

- **The token.** JupyterLab writes it into its page, for its own script: it is taken out there
  (`_page_of`), and a page where that can't be done is not shown. In every other answer it is
  covered, JupyterLab's own login cookie is left out, and nothing the browser sends as a login
  goes on.
- **Its look**: the page around it says that it can be light and dark, as every page of the console
  does, and so JupyterLab's page is told the look that the console has. JupyterLab goes by that when
  its "Adaptive Theme" is on: here that is on by default (`_following`), in what the frame is told
  alone. A theme that its owner picked in it stays, and outside the console it is as it was: what
  JupyterLab itself would write into its settings as the look changes, `lab.js` keeps back.
- **What the page tells the console**: `lab.js` (`console/public/`) is put into JupyterLab's page.
  It hands over the console's keys, and says which notebook is open and what is not saved.
- **Which JupyterLab**: the level's running one, asked for as its page is opened, and when one that
  was found is not there any more or refuses the token (one that ended leaves its port to anyone,
  another level's say). So one that was started again is found, and a page that is still open goes
  on with it."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import html
import json
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from tornado.http1connection import HTTP1Connection, HTTP1ConnectionParameters
from tornado.httpclient import HTTPClientError, HTTPRequest
from tornado.httputil import (
    HTTPHeaders,
    HTTPMessageDelegate,
    RequestStartLine,
    ResponseStartLine,
)
from tornado.iostream import IOStream, StreamClosedError
from tornado.web import Application, stream_request_body
from tornado.websocket import (
    WebSocketClientConnection,
    WebSocketClosedError,
    WebSocketHandler,
    websocket_connect,
)

from toft.console.guard import HERE, Guard, LabGuard
from toft.console.listener import Listener, listen
from toft.console.pages import Pages
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.jupyter import Server

LAB = "/lab/"  # LEVEL: the console's page around that level's JupyterLab
SCRIPT = "/toft/lab.js"  # on JupyterLab's address: no path of its own begins so
SCRIPT_FILE = "/lab.js"  # of the built front end
ANNOUNCES = "@jupyterlab/apputils-extension:announcements"  # it asks the internet for news
THEMES = "@jupyterlab/apputils-extension:themes"
SETTINGS = "/lab/api/settings"  # all of JupyterLab's; and after it, those of one extension
LOOKS = '<meta name="color-scheme" content="light dark">'  # as the page around it has it
STYLE = "html,body{margin:0;height:100%}iframe{display:block;border:0;width:100%;height:100%}"
# All that a page may do, but one thing: take the place of the console in its tab, which code that
# a cell shows could do as its notebook is opened.
SANDBOX = " ".join(
    [
        *("allow-same-origin", "allow-scripts", "allow-forms", "allow-modals", "allow-popups"),
        *("allow-popups-to-escape-sandbox", "allow-downloads", "allow-pointer-lock"),
    ]
)
STYLE_HASH = base64.b64encode(hashlib.sha256(STYLE.encode()).digest()).decode()
CONFIG = re.compile(
    r'(<script id="jupyter-config-data" type="application/json">)(.*?)(</script>)', re.DOTALL
)
BODY = 512 * 1024 * 1024  # bytes of a request: what JupyterLab itself takes
ANSWER = 2**40  # and of an answer: a file of any size
MESSAGE = 512 * 1024 * 1024  # of a web socket's message: a cell's output comes in one
PAGE = 8 * 1024 * 1024  # of JupyterLab's page, which is held whole
PART = 64 * 1024
CONNECT_S = 10.0  # for a connection to JupyterLab: it is on this machine
# what a request says of its own way here, and what would let another in: none goes on
NOT_SENT = frozenset(
    {
        *("accept-encoding", "authorization", "connection", "content-length", "cookie", "expect"),
        *("host", "keep-alive", "origin", "proxy-authorization", "referer", "te", "trailer"),
        *("transfer-encoding", "upgrade"),
    }
)
NOT_GIVEN = frozenset(
    {"connection", "content-security-policy", "date", "server", "set-cookie", "transfer-encoding"}
)
AROUND = re.compile(r"frame-ancestors[^;]*")
NO_CLOSE_CODES = frozenset({1005, 1006, 1015})  # what an end sees, and never sends

type Reach = Callable[[str], Awaitable[Server | None]]


def not_running() -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "NOTEBOOK_NOT_RUNNING",
        "JupyterLab is not running for this level",
        "Start it: the console's Notebooks screen does, and so does toft notebook start.",
    )


class Labs:
    """The address of each level's JupyterLab, listening from when a page first asks for it until
    the console stops."""

    def __init__(
        self, guard: Guard, pages: Pages, connections: int, wait_s: float, reach: Reach
    ) -> None:
        """`reach` finds a level's running JupyterLab; `connections` and `wait_s`: what one address
        gives a client, as the console's own does."""
        self._guard, self._script = guard, pages.files.get(SCRIPT_FILE, (b"", ""))[0]
        self._connections, self._wait_s, self._reach = connections, wait_s, reach
        self._labs: dict[str, Lab] = {}

    async def page(self, level: str) -> tuple[bytes, str]:
        """The page around `level`'s JupyterLab, and its policy: that address, and nothing else.
        NOTEBOOK_NOT_RUNNING when none runs."""
        lab = self._labs.get(level) or Lab(lambda: self._reach(level))
        await lab.look()
        lab = self._labs.setdefault(level, lab)  # another page may have asked meanwhile
        if lab.guard is None:
            self._listen(lab)
        assert lab.guard is not None
        origin = lab.guard.origin
        page = (
            f'<!doctype html><html lang="en"><meta charset="utf-8">{LOOKS}<title>JupyterLab</title>'
            f'<style>{STYLE}</style><iframe src="{origin}/lab" title="JupyterLab" '
            f'sandbox="{SANDBOX}" '
            'allow="clipboard-read; clipboard-write; fullscreen"></iframe></html>'
        )
        policy = (
            f"default-src 'none'; style-src 'sha256-{STYLE_HASH}'; frame-src {origin}/; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
        )
        return page.encode(), policy

    def _listen(self, lab: Lab) -> None:
        listener = listen()
        lab.guard = LabGuard(listener.getsockname()[1], self._guard)
        application = Application(
            [(r".*", _Handler, {"script": self._script})],
            lab=lab,
            log_function=lambda handler: None,
            websocket_max_message_size=MESSAGE,
        )
        lab.listener = Listener(
            application,
            most=self._connections,
            max_body_size=BODY,
            idle_connection_timeout=self._wait_s,
            chunk_size=PART,
        )
        lab.listener.add_sockets([listener])

    def stop(self) -> None:
        """Answer nothing more, and end every web socket."""
        for lab in self._labs.values():
            if lab.listener is not None:
                lab.listener.stop()
            for handler in [*lab.sockets]:
                handler.close(1001, "the console stopped")

    async def closed(self) -> None:
        for lab in self._labs.values():
            if lab.listener is not None:
                await lab.listener.close_all_connections()


@dataclass(eq=False)
class Lab:
    """One level's JupyterLab: how it is reached, and its address here once it has one."""

    reach: Callable[[], Awaitable[Server | None]]
    guard: LabGuard | None = None
    listener: Listener | None = None
    sockets: set[_Handler] = field(default_factory=set)
    _found: Server | None = None
    _looks: asyncio.Task[Server | None] | None = None

    async def server(self, but: Server | None = None) -> Server:
        """The level's running JupyterLab, as it was found before; found again when that was `but`,
        which was not there. NOTEBOOK_NOT_RUNNING when none runs."""
        if self._found is None or self._found is but:
            return await self.look()
        return self._found

    async def look(self) -> Server:
        """The one that runs now, whichever was found before."""
        if self._looks is None or self._looks.done():  # many ask at once: one look is enough
            self._looks = asyncio.ensure_future(self._look())
        self._found = await asyncio.shield(self._looks)
        if self._found is None:
            raise not_running()
        return self._found

    async def _look(self) -> Server | None:
        return await self.reach()

    def forget(self, server: Server) -> None:
        """`server` refused the token, so it may be another's by now: it is found again."""
        if self._found is server:
            self._found = None


def no_answer() -> HandlerError:
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "NOTEBOOK_SILENT",
        "JupyterLab runs for this level and does not answer now",
        "A busy computer can do that: wait a moment, then try again.",
    )


def _refused(status: int, headers: HTTPHeaders) -> bool:
    """Whether a JupyterLab did not know the token: it refuses, or shows a page that asks for it."""
    moved = urlsplit(headers.get("Location", "")).path if 300 <= status < 400 else ""
    return status in (401, 403) or moved.endswith("/login")


async def _connected(port: int) -> IOStream:
    stream = IOStream(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
    try:
        async with asyncio.timeout(CONNECT_S):
            await stream.connect((HERE, port))
        stream.set_nodelay(True)
    except BaseException:
        stream.close()
        raise
    return stream


class _Covered:
    """Bytes that come in parts, with every `secret` in them covered: as many stars, so that the
    length stays what was said of it. What could be the beginning of one waits for the next part."""

    def __init__(self, secret: bytes) -> None:
        self._secret, self._held = secret, b""

    def part(self, data: bytes) -> bytes:
        data = (self._held + data).replace(self._secret, b"*" * len(self._secret))
        ends = min(len(self._secret) - 1, len(data))
        held = next((n for n in range(ends, 0, -1) if self._secret.startswith(data[-n:])), 0)
        self._held = data[len(data) - held :]
        return data[: len(data) - held]

    def rest(self) -> bytes:
        return self._held


def _page_of(data: bytes, token: str, console: str) -> bytes | None:
    """JupyterLab's page as the console's browser gets it: without the token, with `lab.js`, and
    without the extension that asks the internet. None when it is not the page that is known."""
    try:
        text = data.decode("utf-8")
        found = CONFIG.search(text)
        config = json.loads(found[2]) if found else None
    except ValueError:
        return None
    if found is None or not isinstance(config, dict) or "<head>" not in text:
        return None
    off = config.get("disabledExtensions")
    config |= {
        "token": "",
        "exposeAppInBrowser": True,  # `window.jupyterapp`, which `lab.js` asks what is open
        "quitButton": False,  # File > Shut Down: the console's Stop asks and saves first
        "disabledExtensions": [*(off if isinstance(off, list) else []), ANNOUNCES],
    }
    said = json.dumps(config).replace("<", "\\u003c")  # no text of it ends the script
    text = text[: found.start(2)] + said + text[found.end(2) :]
    ours = f'<head>{LOOKS}<script src="{SCRIPT}" data-console="{html.escape(console)}"></script>'
    text = text.replace("<head>", ours, 1)
    return None if token in text else text.encode()


def _following(data: bytes) -> bytes:
    """JupyterLab's settings as the frame gets them: its theme goes with the look of the page around
    it, unless its owner picked one there. As they came when they are not those that are known."""
    try:
        said = json.loads(data)
        all_ = said["settings"] if "schema" not in said else [said]
        for one in all_:
            if one["id"] == THEMES and not {"theme", "adaptive-theme"} & one["settings"].keys():
                one["schema"]["properties"]["adaptive-theme"]["default"] = True
    except (ValueError, TypeError, LookupError, AttributeError):
        return data
    return json.dumps(said).encode()


class _Answer(HTTPMessageDelegate):
    """JupyterLab's answer to a request, handed to the browser as it comes, and as fast as that
    reads it."""

    def __init__(self, handler: _Handler, server: Server) -> None:
        self._handler, self._server = handler, server
        self._covered = _Covered(server.token.encode())
        self._page: bytearray | None = None  # JupyterLab's own page, held until it is whole
        self._settings: bytearray | None = None  # and so are its settings, of its themes or of all
        self.whole = False

    def headers_received(
        self, start_line: RequestStartLine | ResponseStartLine, headers: HTTPHeaders
    ) -> None:
        assert isinstance(start_line, ResponseStartLine)
        handler = self._handler
        if _refused(start_line.code, headers):
            handler.lab.forget(self._server)
        handler.set_status(start_line.code, start_line.reason)
        handler.clear_header("Content-Type")
        handler.clear_header("Cache-Control")
        for name, value in headers.get_all():
            if name.lower() not in NOT_GIVEN and self._server.token not in value:
                handler.add_header(name, value)
        handler.set_policy(headers.get("Content-Security-Policy", ""))
        kind = headers.get("Content-Type", "").partition(";")[0].strip().lower()
        path, moves = handler.request.path, 300 <= start_line.code < 400
        is_read = handler.request.method == "GET" and start_line.code == 200
        if kind == "text/html" and not moves and (path == "/lab" or path.startswith("/lab/")):
            self._page = bytearray()
            handler.clear_header("Content-Length")
            handler.set_header("Cache-Control", "no-store")
        elif is_read and path in (SETTINGS, f"{SETTINGS}/{THEMES}"):
            self._settings = bytearray()
            handler.clear_header("Content-Length")

    async def data_received(self, chunk: bytes) -> None:
        if self._settings is not None:
            self._settings += chunk
            if len(self._settings) <= PAGE:
                return
            chunk, self._settings = bytes(self._settings), None  # no settings are that many
        if self._page is None:
            await self._give(self._covered.part(chunk))
            return
        self._page += chunk
        if len(self._page) > PAGE:
            raise ValueError("a page that large is not JupyterLab's")

    async def _give(self, data: bytes) -> None:
        if data:
            self._handler.write(data)
            await self._handler.flush()

    def finish(self) -> None:
        self.whole = True

    async def end(self) -> None:
        """Give what was held back, once it is whole."""
        handler = self._handler
        if self._settings is not None:
            await self._give(self._covered.part(_following(bytes(self._settings))))
        if self._page is None or handler.request.method == "HEAD":
            await self._give(self._covered.rest())
            await handler.finish()
            return
        page = _page_of(bytes(self._page), self._server.token, handler.console)
        if page is None:
            await handler.say(
                502,
                "JupyterLab's page is not the one this toft knows, so it is not shown",
                "Open the notebooks in VS Code, or in a browser: toft notebook open.",
            )
            return
        await handler.finish(page)


@stream_request_body  # so `prepare` refuses a request before its body is read
class _Handler(WebSocketHandler):
    """One request of JupyterLab's page, or one of its web sockets."""

    SUPPORTED_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE")  # else refused at once

    def initialize(self, script: bytes) -> None:
        self._script = script
        self._up: tuple[Server, HTTP1Connection] | None = None
        self._far: WebSocketClientConnection | None = None
        self._pump: asyncio.Task[None] | None = None

    @property
    def lab(self) -> Lab:
        lab: Lab = self.settings["lab"]  # Tornado asks for the headers before `initialize`
        return lab

    @property
    def guard(self) -> LabGuard:
        assert self.lab.guard is not None
        return self.lab.guard

    @property
    def console(self) -> str:
        """The console's own origin."""
        return self.guard.console.origin

    def set_default_headers(self) -> None:
        self.clear_header("Server")
        self.set_header("X-Content-Type-Options", "nosniff")
        self.set_header("Referrer-Policy", "no-referrer")
        self.set_header("Cross-Origin-Resource-Policy", "same-origin")
        self.set_header("Cache-Control", "no-store")
        self.set_policy("default-src 'none'")

    def set_policy(self, policy: str) -> None:
        """JupyterLab's own `policy`, but who may be around the page: the page itself, and the
        console."""
        around = f"frame-ancestors 'self' {self.console}"
        rest = [p for one in policy.split(";") if (p := one.strip()) and not AROUND.match(p)]
        self.set_header("Content-Security-Policy", "; ".join([*rest, around]))

    def compute_etag(self) -> None:
        return None

    def check_origin(self, origin: str) -> bool:
        return origin == self.guard.origin

    async def say(self, status: int, message: str, hint: str) -> None:
        """A page of the console's own, in the frame."""
        self.set_status(status)
        self.set_header("Content-Type", "text/html; charset=utf-8")
        self.set_policy("default-src 'none'")
        page = f"<!doctype html>{LOOKS}<title>toft</title><p>{message}. {hint}</p>"
        await self.finish(page)

    async def prepare(self) -> None:
        request = self.request
        assert request.method is not None and request.uri is not None
        refusal = self.guard.refusal(request.method, request.uri, request.headers)
        if refusal is not None:
            await self.say(403, refusal.message, refusal.hint)
        elif "Transfer-Encoding" in request.headers:  # no browser sends one here
            await self.say(411, "This request does not say how long it is", "Send its length.")
        elif request.path == SCRIPT:
            self.set_header("Content-Type", "text/javascript; charset=utf-8")
            await self.finish(self._script)
        elif not self._socket:
            try:
                self._up = await self._reached(self._begin)
            except HandlerError as exc:
                await self.say(503, html.escape(exc.message), html.escape(exc.hint or ""))

    @property
    def _gone(self) -> bool:
        """Whether the browser closed the connection."""
        stream = self.request.connection.stream  # type: ignore[union-attr]
        return stream is None or stream.closed()

    @property
    def _socket(self) -> bool:
        return bool(self.request.headers.get_list("Upgrade"))

    async def _reached[T](self, begin: Callable[[Server], Awaitable[T]]) -> T:
        """What `begin` makes with the level's JupyterLab, found again when the one that was found
        before is not there any more."""
        server = await self.lab.server()
        try:
            return await begin(server)
        except OSError:
            server = await self.lab.server(but=server)
        try:
            return await begin(server)
        except OSError:
            raise (not_running() if server.answers else no_answer()) from None

    def _sent(self, server: Server) -> HTTPHeaders:
        """The request's headers as JupyterLab gets them."""
        headers = HTTPHeaders()
        for name, value in self.request.headers.get_all():
            if name.lower() not in NOT_SENT and not name.lower().startswith("sec-"):
                headers.add(name, value)
        headers["Authorization"] = f"token {server.token}"
        return headers

    # -- a request --------------------------------------------------------------------------------

    async def _begin(self, server: Server) -> tuple[Server, HTTP1Connection]:
        request = self.request
        assert request.method is not None and request.uri is not None
        up = HTTP1Connection(
            await _connected(server.port),
            True,
            HTTP1ConnectionParameters(no_keep_alive=True, chunk_size=PART, max_body_size=ANSWER),
        )
        headers = self._sent(server)
        headers["Host"] = f"{HERE}:{server.port}"
        headers["Connection"] = "close"
        headers["Accept-Encoding"] = "identity"  # the token is looked for in what comes
        if "Content-Length" in request.headers:
            headers["Content-Length"] = request.headers["Content-Length"]
        await up.write_headers(RequestStartLine(request.method, request.uri, "HTTP/1.1"), headers)
        return server, up

    def data_received(self, chunk: bytes) -> Awaitable[None] | None:
        return None if self._up is None else self._up[1].write(chunk)

    async def _through(self) -> None:
        """Hand the request over whole, and its answer back."""
        assert self._up is not None  # `prepare` ends every other request
        server, up = self._up
        if self._gone:  # while it was connected, and then nothing tells of it any more
            up.close()
            return
        answer = _Answer(self, server)
        up.finish()
        with contextlib.suppress(StreamClosedError):  # it ended before its answer did
            await up.read_response(answer)
        if answer.whole:
            await answer.end()
        elif self._headers_written:  # half an answer is none
            self.request.connection.close()  # type: ignore[union-attr]
        else:
            await self.say(502, "JupyterLab ended before it answered", "Try again.")

    async def get(self, *args: Any, **kwargs: Any) -> None:
        if not self._socket:
            await self._through()
            return
        try:
            self._far = await self._reached(self._far_end)
        except HTTPClientError as exc:  # it refuses, as for a kernel that is gone
            self.set_status(exc.code if 400 <= exc.code < 600 else 502)
            await self.finish()
        except HandlerError:
            self.set_status(503)
            await self.finish()
        else:
            if not self._gone:
                await super().get(*args, **kwargs)
            if self.ws_connection is None:  # it was no web socket after all, or has gone
                self._far.close()

    async def head(self) -> None:
        await self._through()

    async def post(self) -> None:
        await self._through()

    async def put(self) -> None:
        await self._through()

    async def patch(self) -> None:
        await self._through()

    async def delete(self) -> None:
        await self._through()

    # -- a web socket -----------------------------------------------------------------------------

    async def _far_end(self, server: Server) -> WebSocketClientConnection:
        """The web socket to JupyterLab, open before the browser's is."""
        said = ",".join(self.request.headers.get_list("Sec-WebSocket-Protocol"))
        url = f"ws://{HERE}:{server.port}{self.request.uri}"
        try:
            return await websocket_connect(
                HTTPRequest(url, headers=self._sent(server), follow_redirects=False),
                subprotocols=[one for part in said.split(",") if (one := part.strip())] or None,
                max_message_size=MESSAGE,
            )
        except HTTPClientError as exc:
            if _refused(exc.code, exc.response.headers if exc.response else HTTPHeaders()):
                self.lab.forget(server)
            raise

    def select_subprotocol(self, subprotocols: list[str]) -> str | None:
        return None if self._far is None else self._far.selected_subprotocol

    def open(self, *args: str, **kwargs: str) -> None:
        self.set_nodelay(True)
        self.lab.sockets.add(self)
        self._pump = asyncio.create_task(self._from_far())

    async def _from_far(self) -> None:
        far = self._far
        assert far is not None
        while (message := await far.read_message()) is not None:
            # once the browser is gone, `on_close` closes this end: until then what comes is read,
            # as an end that nobody reads never closes
            with contextlib.suppress(WebSocketClosedError):
                await self.write_message(message, binary=isinstance(message, bytes))
        code = far.close_code
        self.close(code if code not in NO_CLOSE_CODES else None, far.close_reason)

    async def on_message(self, message: str | bytes) -> None:
        if self._far is not None:
            with contextlib.suppress(WebSocketClosedError):  # `_from_far` says so to the page
                await self._far.write_message(message, binary=isinstance(message, bytes))

    def on_close(self) -> None:
        self.lab.sockets.discard(self)
        if self._far is not None:
            self._far.close(self.close_code if self.close_code not in NO_CLOSE_CODES else None)

    # -- its end ----------------------------------------------------------------------------------

    def on_connection_close(self) -> None:
        """The browser is gone: JupyterLab need not go on with its request."""
        if self._up is not None:
            self._up[1].close()
        super().on_connection_close()

    def write_error(self, status_code: int, **kwargs: Any) -> None:
        """What no other answer covers, by its number alone: an error's text may hold anything."""
        self.finish()

    def log_exception(self, *exc_info: Any) -> None:
        """Nothing: Tornado would write the request's address and the error's text."""
