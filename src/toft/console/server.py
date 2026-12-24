"""The console's HTTP server: the built page, and what the page asks of a level.

Every request goes through one handler, which asks the guard before anything else, a file's
request and a request that is no path of the console's included. What a page asks of a level is
answered by the `Route` that takes it, in that level's session. Tornado reads and writes HTTP
(why: the pull request that added the console).

The handler takes GET and POST, and no web socket. A handler for anything else, as ticket 48's
JupyterLab will need, has to ask the guard first too: `_Handler.prepare` is where."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import signal
import socket
import sys
import threading
import time
import urllib.parse
from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import Any

from tornado.httpserver import HTTPServer
from tornado.web import Application, RequestHandler, stream_request_body

from toft import __version__
from toft.console.cursors import Cursors, OpenIn
from toft.console.doctors import Doctors
from toft.console.guard import HERE, Guard, Refusal
from toft.console.leaving import Leaving
from toft.console.levels import (
    Levels,
    OpenCommands,
    OpenSession,
    bug,
    problem_shown,
    stopping,
)
from toft.console.pages import Pages
from toft.console.screens import ROUTES, Action, Asked, Place, Route
from toft.console.sizes import Sizes
from toft.console.starts import Starts
from toft.console.tidy import Tidy
from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PERSONAL

API = "/api/"
LEVELS = "/api/levels/"
APP_PATHS = ("/l/", "/global")  # the page's own addresses, beside `/`: it reads the rest itself
LEVEL_KEYS = ("name", "display_name", "status", "current")  # what the page is told of a level
SAFE_INT = 2**53 - 1  # the largest whole number a browser reads exactly
QUERY_FIELDS = 50

HEADERS = {
    # nothing but the console's own files: no inline script or style, no other site's page
    # around it, and nowhere to send anything
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}
STATUS = {
    ErrorCategory.INVALID_INPUT: 400,
    ErrorCategory.PERMISSION: 403,
    ErrorCategory.NOT_FOUND: 404,
    ErrorCategory.CONFLICT: 409,
    ErrorCategory.UNSUPPORTED: 422,
}  # any other: 500
STATUS_OF_CODE = {
    "LEVEL_BUSY": 503,
    "CONSOLE_STOPPING": 503,
    "METHOD_NOT_ALLOWED": 405,
    "BODY_TOO_LARGE": 413,
    "CONSOLE_BUSY": 503,
}
LAST_ANSWERS_S = 1.0  # for the answers that are ready when the sessions are closed, to be sent


@dataclass(frozen=True)
class Limits:
    """What one client can take of the console."""

    body: int = 1024 * 1024  # bytes of a request's body
    large: int = 128 * 1024 * 1024  # of all those larger, which a document's text makes, at once
    headers: int = 32 * 1024  # and of its headers
    connections: int = 100  # at once; a browser holds six to a site
    wait_s: float = 15.0  # for a request to arrive whole, and for its answer to be read
    busy_s: float = 30.0  # for a call's turn in its level
    alone_s: float = 2.0  # and in one that a restore has to itself
    close_s: float = 10.0  # for the calls that run when the console stops


def _nothing(*_: object) -> None:
    pass


class Room:
    """The memory that large requests may hold together. One that finds no room waits, in the
    order they came, before anything of it is read."""

    def __init__(self, most: int) -> None:
        self._most = most
        self.held = 0
        self._asked: deque[tuple[int, asyncio.Future[None]]] = deque()

    @property
    def waiting(self) -> int:
        return len(self._asked)

    async def take(self, size: int, within_s: float) -> None:
        """Hold `size` bytes until `give`; CONSOLE_BUSY when there is no room for so long."""
        turn: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._asked.append((size, turn))
        self._next()
        mine = False
        try:
            await asyncio.wait_for(turn, within_s)
            mine = True
        except TimeoutError:
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "CONSOLE_BUSY",
                "the console is taking other large texts, so this one was not read",
                "Send it again in a moment.",
            ) from None
        finally:
            if not mine and turn.done() and not turn.cancelled():  # it came in the same moment
                self.give(size)
            elif not mine:
                self._asked = deque(one for one in self._asked if one[1] is not turn)
                self._next()

    def give(self, size: int) -> None:
        self.held -= size
        self._next()

    def _next(self) -> None:
        while self._asked and self.held + self._asked[0][0] <= self._most:
            size, turn = self._asked.popleft()
            self.held += size
            turn.set_result(None)


class Console:
    """A console, listening from the moment it is made. `serve` answers until `stop` (or
    until it is interrupted), then closes every level's session."""

    def __init__(
        self,
        *,
        open_session: OpenSession,
        open_reader: OpenSession,
        open_passing: OpenSession,
        open_in: OpenIn,
        open_commands: OpenCommands,
        pages: Pages,
        selected: str | None = None,
        toft: str = "toft",
        environment: str | None = None,
        limits: Limits = Limits(),  # noqa: B008  (frozen)
        routes: Sequence[Route] = ROUTES,
        tidy: Tidy | None = None,
        unkept: Callable[[str, str, Issue], None] = _nothing,
    ) -> None:
        self.pages, self.selected, self.limits, self.routes = pages, selected, limits, routes
        self._socket = _listen()
        self.address: tuple[str, int] = self._socket.getsockname()
        self.guard = Guard(self.address[1])
        self.toft = toft  # what a command line starts with, as the owner types it
        waits = {"busy_s": limits.busy_s, "alone_s": limits.alone_s}
        self.levels = Levels(open_session, open_reader, open_commands, **waits)
        self.starts = Starts(open_session, open_in)
        self.cursors = Cursors(open_in)
        self.sizes = Sizes(open_reader)
        self.doctors = Doctors(open_passing, open_commands)
        self.environment = environment  # what every session of it was given, else None
        self.large = Room(limits.large)
        self.tidy = tidy  # what it does by itself once it answers
        # each try is a session, and there may be many: they leave no record of themselves
        self.leaving = Leaving(open_passing, unkept)
        self._open_reader = open_reader
        self.link_used: Callable[[], None] = _nothing
        self.answering: set[asyncio.Task[Any]] = set()  # the requests that have no answer yet
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stopped = asyncio.Event()

    @property
    def port(self) -> int:
        return self.guard.port

    @property
    def host(self) -> str:
        return self.guard.host

    @property
    def origin(self) -> str:
        return self.guard.origin

    @property
    def link(self) -> str:
        """What a browser is opened with. It works once: then this is another."""
        return self.guard.link

    async def serve(
        self, ready: Callable[[], None] = _nothing, link_used: Callable[[], None] = _nothing
    ) -> None:
        """Answer requests until `stop`, then close. `ready` is called once it answers, and
        `link_used` each time a browser came in by its link, so that the fresh one can be
        shown; neither may wait for anything."""
        self.link_used = link_used
        self._loop = asyncio.get_running_loop()
        application = Application(
            [(r".*", _Handler, {"console": self})],
            log_function=lambda handler: None,  # an address may hold a token
        )
        server = _Server(
            application,
            most=self.limits.connections,
            max_body_size=self.limits.body,
            max_header_size=self.limits.headers,
            idle_connection_timeout=self.limits.wait_s,
            body_timeout=self.limits.wait_s,
        )
        with _tornado_silent(), _woken_by_signals(self._loop):
            server.add_sockets([self._socket])
            try:
                ready()
                if self.tidy is not None:
                    self.tidy.start()
                await self._stopped.wait()
            finally:
                server.stop()
                by = time.monotonic() + self.limits.close_s
                self.close()  # an interrupt awaits nothing more, so this waits here
                if self.answering:
                    await asyncio.wait(self.answering, timeout=LAST_ANSWERS_S)
                # a page that left just now has its text here only since then
                self.leaving.closed(max(by, time.monotonic() + LAST_ANSWERS_S))
                await server.close_all_connections()

    def stop(self) -> None:
        """Stop serving, from any thread; before it serves, it then ends as it starts."""
        if self._loop is None:
            self._stopped.set()
        elif not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._stopped.set)

    def close(self) -> None:
        """Close the socket and every session: `serve` does as it ends."""
        self._socket.close()
        by = time.monotonic() + self.limits.close_s
        tidy = [] if self.tidy is None else [self.tidy]
        beside = (self.cursors, self.starts, self.sizes, self.doctors, *tidy)
        for one in beside:
            one.stop()
        self.levels.close(self.limits.close_s)
        for one in beside:
            one.closed(by)

    @contextmanager
    def _held(self, level: str) -> Iterator[None]:
        """The level is one call's alone: what the console does by itself opens no session there,
        a cursor that waits for its page is closed, and what reads beside the level's session
        ends first."""
        tidied = nullcontext() if self.tidy is None else self.tidy.held()
        with self.leaving.held(level), tidied:
            self.cursors.give_way(level)
            self.levels.give_way(level)
            yield

    def place(self, level: str) -> Place:
        return Place(
            level,
            self._open_reader,
            lambda: self.levels.worker(level),
            self.starts,
            self.cursors,
            self.sizes,
            self.doctors,
            self.environment,
            self.leaving,
            lambda: self._held(level),
            untidied=self.tidy.failed.get(level) if self.tidy is not None else None,
        )


def _listen() -> socket.socket:
    """A socket on this machine's own address only, on a port the system picks."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform == "win32":  # else another program could listen on the same port
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    listener.setblocking(False)
    listener.bind((HERE, 0))
    listener.listen(128)
    return listener


@contextmanager
def _tornado_silent() -> Iterator[None]:
    """Tornado's loggers write what a request held (its address, a malformed line): nothing
    of them is shown. What goes wrong is in the answer, by its kind."""
    logger = logging.getLogger("tornado")
    silent = logging.NullHandler()
    before = logger.propagate
    logger.propagate = False
    logger.addHandler(silent)
    try:
        yield
    finally:
        logger.removeHandler(silent)
        logger.propagate = before


@contextmanager
def _woken_by_signals(loop: asyncio.AbstractEventLoop) -> Iterator[None]:
    """Wake the loop when a signal comes. The system may give one to any thread, a level's for
    one, and only the main thread runs what the signal does: asleep in the loop, it would wait
    for the next request. On Windows asyncio does this by itself."""
    if sys.platform == "win32" or threading.current_thread() is not threading.main_thread():
        yield
        return
    woken, wakes = socket.socketpair()
    with woken, wakes:
        woken.setblocking(False)
        wakes.setblocking(False)
        loop.add_reader(woken, woken.recv, 4096)
        before = signal.set_wakeup_fd(wakes.fileno(), warn_on_full_buffer=False)
        try:
            yield
        finally:
            signal.set_wakeup_fd(before)
            loop.remove_reader(woken)


class _Server(HTTPServer):
    """Tornado's server, with only `most` connections at once."""

    def initialize(self, *args: Any, most: int, **kwargs: Any) -> None:
        super().initialize(*args, **kwargs)
        self._most, self._now = most, 0

    def handle_stream(self, stream: Any, address: Any) -> None:
        if self._now >= self._most:
            stream.close()
            return
        self._now += 1
        super().handle_stream(stream, address)

    def on_close(self, server_conn: object) -> None:
        self._now -= 1
        super().on_close(server_conn)


def _error(status: ErrorCategory, code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(status, code, message, hint)


NOT_THERE = _error(
    ErrorCategory.NOT_FOUND, "NOT_FOUND", "the console has nothing at this address", "Go to /"
)
WRONG_METHOD = _error(
    ErrorCategory.INVALID_INPUT,
    "METHOD_NOT_ALLOWED",
    "this address is not asked in this way",
    "Reload the page: it may be older than the console.",
)
TOO_LARGE = _error(
    ErrorCategory.INVALID_INPUT, "BODY_TOO_LARGE", "the request is too large", "Send less at once."
)
NOT_JSON = _error(
    ErrorCategory.INVALID_INPUT,
    "INVALID_REQUEST",
    "the request's body is not a JSON object",
    "Send application/json with an object.",
)
HOLDS_LINK = _error(
    ErrorCategory.INVALID_INPUT,
    "INVALID_REQUEST",
    "the request holds a link that lets a browser into this console, so nothing was kept",
    "Take the link out of the text, then send it again.",
)
SAYS_LINK = _error(
    ErrorCategory.CONFLICT,
    "HOLDS_LINK",
    "the text holds the link that lets a browser into this console, so it is not shown",
    "Open that link: it works once, and then the text can be shown.",
)


@stream_request_body  # so `prepare` refuses a request before its body is read
class _Handler(RequestHandler):
    """One request."""

    SUPPORTED_METHODS = ("GET", "POST")  # any other is refused before `prepare`

    def initialize(self, console: Console) -> None:
        self.console = console
        self._body = bytearray()
        self._read: dict[str, Any] | HandlerError | None = None  # what it gives, once read
        self._gone: asyncio.Future[None] = asyncio.get_running_loop().create_future()

    def on_connection_close(self) -> None:
        """The page that asked is gone: what has not begun for it does not."""
        if not self._gone.done():
            self._gone.set_result(None)
        super().on_connection_close()

    def set_default_headers(self) -> None:
        self.clear_header("Server")
        for name, value in HEADERS.items():
            self.set_header(name, value)

    def compute_etag(self) -> None:
        return None

    async def prepare(self) -> None:
        if (task := asyncio.current_task()) is not None:
            self.console.answering.add(task)
            task.add_done_callback(self.console.answering.discard)
        request, guard = self.request, self.console.guard
        assert request.method is not None and request.uri is not None
        refusal = guard.refusal(request.method, request.uri, request.headers)
        if refusal is not None:
            await self._refuse(refusal)
        elif guard.is_link(request.method, request.uri):
            if guard.use(request.uri):
                self.set_header("Set-Cookie", guard.set_cookie)
                self.console.link_used()
            self.set_header("Location", "/")
            self.set_status(303)
            await self._send(b"", "text/plain")
        elif self._length() > self.console.limits.body:
            await self._large(self._length())

    def _length(self) -> int:
        length = self.request.headers.get("Content-Length", "0")
        return int(length) if length.isdecimal() else 0  # Tornado refuses what is no number

    async def _large(self, length: int) -> None:
        """Take a body larger than `Limits.body`, for a route that may have one, once there is
        room for it."""
        try:
            _, route, _ = self._route()
        except HandlerError:
            route = None
        if route is None or length > route.body:
            await self._fail(TOO_LARGE)
            return
        large, task = self.console.large, asyncio.current_task()
        assert task is not None
        try:
            await large.take(length, self.console.limits.busy_s)
        except HandlerError as exc:
            await self._fail(exc)
            return
        task.add_done_callback(lambda _: large.give(length))  # however the request ends
        self.request.connection.set_max_body_size(length)  # type: ignore[union-attr]

    def data_received(self, chunk: bytes) -> None:
        self._body += chunk  # at most `Limits.body`, or what `_large` took: Tornado stops there

    async def get(self) -> None:
        path = self.request.path
        if path.startswith(API):
            await self._answer(self._asked)
        elif path == "/" or path.startswith(APP_PATHS):
            await self._send(*self.console.pages.index)
        elif path in self.console.pages.files:
            await self._send(*self.console.pages.files[path])
        else:
            await self._fail(NOT_THERE)

    async def post(self) -> None:
        if self.request.path.startswith(API):
            await self._answer(self._asked)
        else:
            await self._fail(WRONG_METHOD)

    # -- what the page asks -------------------------------------------------------------------

    async def _answer(self, answer: Callable[[], Any]) -> None:
        try:
            body = await answer()
        except HandlerError as exc:
            await self._fail(exc)
        else:
            await self._json(200, body)

    async def _asked(self) -> dict[str, Any]:
        if self.request.path == API + "start":
            if self.request.method != "GET":
                raise WRONG_METHOD
            return await self._start()
        level, route, named = self._route()
        try:
            return await self._level(level, route, named)
        except (Exception, asyncio.CancelledError) as exc:
            if (
                level is not None
                and route.insists
                and await self._insisted(level, route, named, exc)
            ):
                return {"kept": "later", "warnings": []}
            raise

    def _route(self) -> tuple[str | None, Route, dict[str, str]]:
        """The level the request names (none: it is about the tenants themselves), the route that
        takes it, and the values in its path."""
        path, method = self.request.path, self.request.method
        level, rest = None, _parts(path.removeprefix(API))
        if path.startswith(LEVELS):
            level, *rest = _parts(path.removeprefix(LEVELS))
        of = "level" if level is not None else "tenants"
        routes = [route for route in self.console.routes if route.of == of]
        found = [(r, m) for r in routes if (m := r.match(rest)) is not None]
        if not found:
            raise NOT_THERE
        for route, named in found:
            if route.method == method:
                return level, route, named
        raise WRONG_METHOD

    async def _start(self) -> dict[str, Any]:
        """What the page starts from: the levels there are, and the one asked for."""
        listed = await self.console.levels.listed()
        return {
            "levels": [{key: level.get(key) for key in LEVEL_KEYS} for level in listed],
            "selected": self.console.selected,
            "toft": self.console.toft,
            "version": __version__,
        }

    async def _insisted(
        self, level: str, route: Route, named: dict[str, str], failed: BaseException
    ) -> bool:
        """Whether the console does this again without the page, as it failed. What it can't do
        is told, for the page is gone."""
        leaving = self.console.leaving
        if isinstance(failed, asyncio.CancelledError):  # the console ended before the call did
            why = stopping()
        else:
            why = failed if isinstance(failed, HandlerError) else bug(failed)
        try:
            given = await self._given(route)
        except HandlerError:  # nobody can tell what it holds
            leaving.lose(level, named["id"], why)
            return False
        if not any(name in given for name in route.insists):
            return False
        return leaving.take(level, named["id"], self._work(level, route, named, given), why)

    async def _level(
        self, level: str | None, route: Route, named: dict[str, str]
    ) -> dict[str, Any]:
        """What `route` answers of `level`, or of the tenants themselves."""
        work = self._work(level, route, named, await self._given(route))
        if level is not None and route.meanwhile is not None:
            told = route.meanwhile(self.console.place(level), named)
            if told is not None:
                return {**told, "warnings": []}
        levels = self.console.levels
        if route.beside:
            if not route.exact:
                return work(None)
            said = await asyncio.to_thread(work, None)  # texts, which may be long to get ready
        elif level is None:
            return await levels.command(work)
        else:
            if route.apart:
                said = await levels.apart(level, work, self._gone)
            else:
                said = await (levels.ask if route.opens else levels.look)(level, work)
        if route.exact and any(map(self.console.guard.holds_token, map(str, said.values()))):
            raise SAYS_LINK
        return said

    async def _given(self, route: Route) -> dict[str, Any]:
        """What the request gives besides its path, read once. A large one is read beside the
        loop, so that others are answered; but Python reads JSON in one go, and holds them up
        for as long as that takes (0.4 s for 60 MB)."""
        if self._read is None:
            try:
                if route.method == "GET":
                    self._read = self._query()
                elif len(self._body) > self.console.limits.body:
                    self._read = await asyncio.to_thread(self._fields)
                else:
                    self._read = self._fields()
            except HandlerError as exc:
                self._read = exc
        if isinstance(self._read, HandlerError):
            raise self._read
        _refuse_unknown(self._read, route.takes)
        return self._read

    def _work(
        self, level: str | None, route: Route, named: dict[str, str], given: dict[str, Any]
    ) -> Callable[[Any], dict[str, Any]]:
        """What answers the request, in a session of the level. It may be done after the request
        has ended, so it holds nothing of that."""
        console, kind = self.console, Asked if route.method == "GET" else Action

        def work(session: Any) -> dict[str, Any]:
            # what is about the levels themselves is no level's: it asks for nothing of its place
            asked = kind(session, named, given, console.place(level or PERSONAL))
            report = route.answer(asked)
            return {**report, "warnings": [problem_shown(w) for w in asked.warnings]}

        return work

    def _query(self) -> dict[str, str]:
        try:
            pairs = urllib.parse.parse_qsl(
                self.request.query,
                keep_blank_values=True,
                errors="strict",
                max_num_fields=QUERY_FIELDS,
            )
        except ValueError:
            pairs = None
        if pairs is None or len(dict(pairs)) != len(pairs):
            raise _error(
                ErrorCategory.INVALID_INPUT,
                "INVALID_REQUEST",
                "the address's query can't be read, or names something twice",
                "Give each name once, as name=value.",
            )
        return dict(pairs)

    def _fields(self) -> dict[str, Any]:
        """The JSON object of a POST. A form of another site can send text, never JSON."""
        kind = self.request.headers.get("Content-Type", "").partition(";")[0].strip().lower()
        if kind != "application/json":
            raise NOT_JSON
        try:
            found = json.loads(bytes(self._body) or b"{}")
            read = json.dumps(found)  # as it was read: a letter may be sent as its number
        except (ValueError, RecursionError):
            raise NOT_JSON from None
        finally:
            self._body = bytearray()
        if not isinstance(found, dict):
            raise NOT_JSON
        if self.console.guard.holds_token(read):
            raise HOLDS_LINK  # it would be kept with the run, or in a document
        return found

    # -- answers --------------------------------------------------------------------------------

    async def _refuse(self, refusal: Refusal) -> None:
        self.set_status(403)
        if self.request.path.startswith(API):
            await self._send(
                json.dumps({"error": problem_shown(refusal)}).encode(), "application/json"
            )
        else:
            page = f"<!doctype html><title>toft</title><p>{refusal.message}. {refusal.hint}</p>"
            await self._send(page.encode(), "text/html")

    async def _fail(self, exc: HandlerError) -> None:
        status = STATUS_OF_CODE.get(exc.code) or STATUS.get(exc.category, 500)
        await self._json(status, {"error": problem_shown(exc)})

    async def _json(self, status: int, body: Mapping[str, Any]) -> None:
        self.set_status(status)
        text = json.dumps(_readable(body), allow_nan=False)  # ASCII: a lone surrogate too
        await self._send(self.console.guard.redacted(text).encode("ascii"), "application/json")

    async def _send(self, body: bytes, kind: str) -> None:
        """Answer, and wait until the client has read it, only so long: what it leaves unread
        stays in memory."""
        self.set_header("Content-Type", f"{kind}; charset=utf-8")
        sent = self.finish(body)
        try:
            await asyncio.wait_for(asyncio.shield(sent), self.console.limits.wait_s)
        except TimeoutError:
            self.request.connection.close()  # type: ignore[union-attr]
        except OSError:  # it went away
            return

    def write_error(self, status_code: int, **kwargs: Any) -> None:
        """What no other answer covers: another method, or a bug, said by its kind, as its
        text may hold anything."""
        exc = (kwargs.get("exc_info") or (None, None))[1]
        failure = WRONG_METHOD if status_code == 405 else bug(exc)
        self.set_header("Content-Type", "application/json; charset=utf-8")
        self.finish(json.dumps({"error": problem_shown(failure)}))

    def log_exception(self, *exc_info: Any) -> None:
        """Nothing: Tornado would write the request's address and the error's text."""


def _parts(path: str) -> list[str]:
    try:
        return [urllib.parse.unquote(part, errors="strict") for part in path.split("/")]
    except UnicodeDecodeError:
        raise NOT_THERE from None


def _refuse_unknown(given: Mapping[str, Any], takes: Sequence[str]) -> None:
    if set(given) <= set(takes):
        return
    raise _error(
        ErrorCategory.INVALID_INPUT,
        "INVALID_REQUEST",
        "the request gives a name this address does not take",
        f"It takes: {', '.join(takes) or 'none'}.",
    )


def _readable(value: Any) -> Any:
    """`value` as a browser reads it exactly: a whole number too large for it, and a number
    that is none (NaN), as text."""
    if isinstance(value, Mapping):
        return {str(k): _readable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_readable(v) for v in value]
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int):
        return value if abs(value) <= SAFE_INT else str(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    return str(value)
