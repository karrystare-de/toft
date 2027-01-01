"""The console's HTTP server: the built page, and what the page asks of a level.

Every request goes through one handler, which asks the guard before anything else, a file's
request and a request that is no path of the console's included. What a page asks of a level is
answered by the `Route` that takes it, in that level's session. Tornado reads and writes HTTP
(why: the pull request that added the console).

A file comes and goes in parts (`toft.console.transfers`): the call that stores one begins as soon
as the request says what it is, and reads it as it comes.

A request that changes something may arrive twice, when the connection broke before its answer came:
it is done once, by the key that its page gave it (`toft.console.answered`).

The handler takes GET and POST, and no web socket. A level's JupyterLab needs both more methods and
web sockets, and has an address of its own for them, with a guard of its own (`toft.console.labs`):
here is only the page that shows that address in a frame."""

from __future__ import annotations

import asyncio
import hashlib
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
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal

from tornado.web import Application, RequestHandler, stream_request_body

from toft import __version__
from toft.console.address import ASKS, PROVES, Address
from toft.console.answered import NOW, ONCE, Answered, Said
from toft.console.backs import Backs
from toft.console.columns import Columns
from toft.console.cursors import Cursors, OpenIn
from toft.console.doctors import Doctors
from toft.console.guard import NO_TOKEN, PASSED_ON, Guard, Refusal
from toft.console.labs import LAB, Labs
from toft.console.leaving import Leaving
from toft.console.levels import (
    Levels,
    LevelSession,
    OpenCommands,
    OpenReader,
    OpenSession,
    bug,
    problem_shown,
    stopping,
)
from toft.console.listener import Listener, listen
from toft.console.look import Look, kept_in
from toft.console.pages import AS_THE_COMPUTER, Pages
from toft.console.screens import ROUTES, Action, Asked, Place, Route
from toft.console.sizes import Sizes
from toft.console.starts import Starts
from toft.console.tidy import Tidy
from toft.console.transfers import PART, SAID_MAX, SENT, Coming, Going, page_left, part_of
from toft.console.worked import Worked
from toft.console.yeses import Yeses
from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.jupyter import Server as JupyterLab
from toft.core.personal import PERSONAL
from toft.core.tenant import locked_tenant
from toft.dispatch import ModuleSpec

API = "/api/"
LEVELS = "/api/levels/"
FRAMED = "/pdf/"  # LEVEL/ID: the one address a page may show inside itself, for a PDF alone
LEFT = "/left"  # what a refused link's page asks for, so that the browser drops what is left there
FORGET = (
    '"cache", "storage"'  # what it keeps of this address: files, and a service worker with them
)
APP_PATHS = ("/l/", "/global")  # the page's own addresses, beside `/`: it reads the rest itself
# what the page is told of a level
LEVEL_KEYS = ("name", "display_name", "number", "colour", "status", "archived_at", "current")
SAFE_INT = 2**53 - 1  # the largest whole number a browser reads exactly
QUERY_FIELDS = 50

# nothing but the console's own files: no inline script or style, no other site's page around it,
# and nowhere to send anything. A page shows two things inside itself, a PDF of the library in the
# browser's own viewer and a level's JupyterLab, so it may frame the addresses that serve nothing
# else: `FRAMED`, and `LAB`, whose page has a policy of its own (`toft.console.labs`).
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; frame-src {origin}" + FRAMED + " {origin}" + LAB + "; "
    "base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)
HEADERS = {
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
PAGE_WENT = ("PAGE_LEFT", "FILE_NOT_SENT")  # what was not done, as its connection broke before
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
        specs: Sequence[ModuleSpec],  # the modules of every session that these open
        open_session: OpenSession,
        open_reader: OpenReader,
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
        at: Address | None = None,  # where it answers, else on a port the system picks
        answered: Answered | None = None,
        worked: Callable[[str], bool] = lambda level: True,  # notes one that its owner works in
        look: Look | None = None,  # of its pages, else the one that Personal keeps
    ) -> None:
        self.pages, self.selected, self.limits, self.routes = pages, selected, limits, routes
        self.modules = tuple(specs)
        self.at = at or Address(listen())
        self._socket = self.at.socket
        self.address: tuple[str, int] = self._socket.getsockname()
        self.guard = Guard(self.address[1])
        self.toft = toft  # what a command line starts with, as the owner types it
        waits = {"busy_s": limits.busy_s, "alone_s": limits.alone_s}
        self.levels = Levels(open_session, open_reader, open_passing, open_commands, **waits)
        self.look = look or Look(kept_in(self.levels, self.modules))
        self.answered = answered or Answered()
        self.worked = Worked(worked)
        self.backs = Backs(self.modules)
        self.starts = Starts(open_session, open_in, self.backs)
        self.cursors = Cursors(open_in)
        self.yeses = Yeses()
        self.sizes = Sizes(open_reader)
        self.columns = Columns()
        self.doctors = Doctors(open_passing, open_commands)
        self.began = stamp(datetime.now(UTC))
        self.environment = environment  # what every session of it was given, else None
        self.large = Room(limits.large)
        self.tidy = tidy  # what it does by itself once it answers
        if tidy is not None:
            tidy.made = self.backs.by_itself
        # each try is a session, and there may be many: they leave no record of themselves
        self.leaving = Leaving(open_passing, unkept)
        self.labs = Labs(self.guard, pages, limits.connections, limits.wait_s, self._reach)
        self._open_reader = open_reader
        self.link_used: Callable[[], None] = _nothing
        self.answering: set[asyncio.Task[Any]] = set()  # the requests that have no answer yet
        self.coming: set[Coming] = set()  # the files that pages send now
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
            policy=POLICY.format(origin=self.origin),
        )
        server = Listener(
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
                self.labs.stop()
                by = time.monotonic() + self.limits.close_s
                self.close()  # an interrupt awaits nothing more, so this waits here
                if self.answering:
                    await asyncio.wait(self.answering, timeout=LAST_ANSWERS_S)
                # a page that left just now has its text here only since then
                self.leaving.closed(max(by, time.monotonic() + LAST_ANSWERS_S))
                await self.labs.closed()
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
        for file in [*self.coming]:
            file.stop(stopping())
        self.levels.close(self.limits.close_s)
        for one in beside:
            one.closed(by)

    async def _reach(self, level: str) -> JupyterLab | None:
        """The level's running JupyterLab, with the token that lets the console in; None when none
        runs."""

        def work(session: LevelSession) -> JupyterLab | None:
            found: JupyterLab | None = session.read("notebook.reach").raise_for_error().value
            return found

        nobody_leaves: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        return await self.levels.apart(level, work, nobody_leaves)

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

    def place(self, level: str | None) -> Place:
        """What it has for a request to a level, or for one about the tenants themselves (None):
        that is no level's, and asks for nothing of its place."""
        self.backs.drop_old()
        return Place(
            level or PERSONAL,
            self._open_reader,
            lambda: self.levels.worker(level or PERSONAL),
            self.starts,
            self.cursors,
            self.sizes,
            self.columns,
            self.doctors,
            self.environment,
            self.began,
            self.leaving,
            lambda: self._held(level or PERSONAL),
            self.backs,
            self.yeses,
            self.modules,
            of_tenants=level is None,
            untidied=self.tidy.failed.get(level or PERSONAL) if self.tidy is not None else None,
        )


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


# What a request is refused with, made anew by each call: an error that is raised again keeps the
# frames of each time, and with them the request that they were about.
NOT_THERE = partial(
    HandlerError,
    ErrorCategory.NOT_FOUND,
    "NOT_FOUND",
    "the console has nothing at this address",
    "Go to /",
)
WRONG_METHOD = partial(
    HandlerError,
    ErrorCategory.INVALID_INPUT,
    "METHOD_NOT_ALLOWED",
    "this address is not asked in this way",
    "Reload the page: it may be older than the console.",
)
TOO_LARGE = partial(
    HandlerError,
    ErrorCategory.INVALID_INPUT,
    "BODY_TOO_LARGE",
    "the request is too large",
    "Send less at once.",
)
NO_SIZE = partial(
    HandlerError,
    ErrorCategory.INVALID_INPUT,
    "INVALID_REQUEST",
    "the request is no file with its size",
    f"Send {SENT}: a line of JSON, then the file's bytes.",
)
NOT_JSON = partial(
    HandlerError,
    ErrorCategory.INVALID_INPUT,
    "INVALID_REQUEST",
    "the request's body is not a JSON object",
    "Send application/json with an object.",
)
NO_LINE = partial(
    HandlerError,
    ErrorCategory.INVALID_INPUT,
    "INVALID_REQUEST",
    "the request's first line is not a JSON object that says what the file is",
    f"Send {SENT}: a JSON object, a line end, then the file's bytes.",
)
HOLDS_LINK = partial(
    HandlerError,
    ErrorCategory.INVALID_INPUT,
    "INVALID_REQUEST",
    "the request holds a link that lets a browser into this console, so nothing was kept",
    "Take the link out of the text, then send it again.",
)
SAYS_LINK = partial(
    HandlerError,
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
        self._sum = hashlib.sha256()  # of its body; of a file's, of the line that says what it is
        self._changes = threading.Event()  # set once it did anything but read
        self._sends = False  # whether it sends a file
        self._file: Coming | None = None  # that file, once it said what it is
        self._storing: asyncio.Task[Said] | None = None  # the call that takes the file
        self._silent: asyncio.TimerHandle | None = None  # ends a request that sends nothing more
        self._gone: asyncio.Future[None] = asyncio.get_running_loop().create_future()

    def on_connection_close(self) -> None:
        """The page that asked is gone: what has not begun for it does not, and a file it sends
        is not kept."""
        if not self._gone.done():
            self._gone.set_result(None)
        self._listen(False)
        if self._file is not None:
            self._file.stop(page_left())
        super().on_connection_close()

    def _look_whether_gone(self) -> None:
        """Tornado tells of a page that leaves while it reads the request, or while it waits for the
        answer, but not of one that leaves between the two."""
        connection: Any = self.request.connection
        if connection.stream is not None and connection.stream.closed():
            self.on_connection_close()

    def set_default_headers(self) -> None:
        self.clear_header("Server")
        for name, value in HEADERS.items():
            self.set_header(name, value)
        self.set_header("Content-Security-Policy", self.settings["policy"])

    def compute_etag(self) -> None:
        return None

    async def prepare(self) -> None:
        if (task := asyncio.current_task()) is not None:
            self.console.answering.add(task)
            task.add_done_callback(self.console.answering.discard)
        request, guard = self.request, self.console.guard
        assert request.method is not None and request.uri is not None
        refusal = guard.refusal(request.method, request.uri, request.headers)
        if refusal in (None, NO_TOKEN):  # the console's own page asks, let in or not
            if proof := self.console.at.proof(request.headers.get(ASKS, "")):
                self.set_header(PROVES, proof)
            self.set_header(NOW, self.console.answered.now())
            if request.path == LEFT:
                self.set_header("Clear-Site-Data", FORGET)
        if refusal is not None:
            await self._refuse(refusal)
        elif guard.is_link(request.method, request.uri):
            used = guard.use(request.uri)
            if used:
                self.console.link_used()
            if guard.passed_on(request.headers):
                await self._refuse(PASSED_ON)
                return
            if used:
                self.set_header("Set-Cookie", guard.set_cookie)
            self.set_header("Clear-Site-Data", FORGET)  # another program's, that was here before
            self.set_header("Location", "/")
            self.set_status(303)
            await self._send(b"", "text/plain")
        elif self._is("brings"):
            self._sends = True
            if self.request.headers.get("Content-Type") != SENT or not self._length():
                await self._fail(NO_SIZE())
                return
            connection: Any = self.request.connection
            connection.set_max_body_size(self._length())
            connection.set_body_timeout(None)  # a large one takes its time: `_listen` watches it
            self._listen(True)
        elif self._length() > self.console.limits.body:
            await self._large(self._length())

    def _is(self, what: Literal["brings", "gives"]) -> bool:
        """Whether the request is for a route that does this with a file."""
        _, _, taken = self._taken()
        return taken is not None and bool(getattr(taken[0], what))

    def _length(self) -> int:
        length = self.request.headers.get("Content-Length", "0")
        return int(length) if length.isdecimal() else 0  # Tornado refuses what is no number

    async def _large(self, length: int) -> None:
        """Take a body larger than `Limits.body`, for a route that may have one, once there is
        room for it."""
        _, _, taken = self._taken()
        if taken is None or length > taken[0].body:
            await self._fail(TOO_LARGE())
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

    def data_received(self, chunk: bytes) -> Awaitable[None] | None:
        if self._sends:
            return self._came(chunk)
        self._body += chunk  # at most `Limits.body`, or what `_large` took: Tornado stops there
        self._sum.update(chunk)
        return None

    # -- a file that a page sends -----------------------------------------------------------------

    def _listen(self, on: bool) -> None:
        """Give up a request that is silent for so long, from now on; or not, while it is not its
        turn to say something."""
        if self._silent is not None:
            self._silent.cancel()
            self._silent = None
        if on:
            loop = asyncio.get_running_loop()
            self._silent = loop.call_later(self.console.limits.wait_s, self._give_up)

    def _give_up(self) -> None:
        if self._file is not None:
            self._file.stop(page_left())
        self.request.connection.close()  # type: ignore[union-attr]

    async def _came(self, chunk: bytes) -> None:
        """A part of the request's body: what the page says of the file, which begins the call that
        stores it, then the file."""
        self._listen(False)
        if self._file is None:
            said, ends, chunk = (bytes(self._body) + chunk).partition(b"\n")
            self._body = bytearray(said)
            if not ends and len(said) <= SAID_MAX:
                self._listen(True)
                return
            self._sum.update(said)
            self._file = Coming(self._length() - len(said) - 1)
            self._storing = asyncio.create_task(self._store(self._file))
            # a page that left asks no more how it ended: its run says so
            self._storing.add_done_callback(lambda task: task.cancelled() or task.exception())
        if chunk:
            await self._file.give(chunk)
        self._listen(True)

    async def _store(self, file: Coming) -> Said:
        """What the call says that takes the file; or what it said before of the same file, which
        then goes nowhere."""
        self.console.coming.add(file)
        try:
            return await self._once(self._asked)
        finally:
            self.console.coming.discard(file)
            file.drop()

    async def _stored(self) -> Said:
        """What is said of the file, now that it is all here."""
        self._listen(False)
        if self._file is None or self._storing is None:  # its line had no end
            return self._refused(NO_LINE())
        self._file.end()
        return await self._storing

    async def get(self) -> None:
        self._look_whether_gone()
        path = self.request.path
        if self._is("gives"):
            await self._give()
        elif path.startswith(API):
            await self._tell(await self._said(self._asked))
        elif path.startswith(LAB):
            await self._lab(path.removeprefix(LAB))
        elif path == "/" or path.startswith(APP_PATHS):
            await self.console.look.now()
            await self._send(*self.console.pages.page_in(self.console.look.last))
        elif path in self.console.pages.files:
            await self._send(*self.console.pages.files[path])
        else:
            await self._fail(NOT_THERE())

    async def _lab(self, named: str) -> None:
        """The page around a level's JupyterLab, which may show that one address alone."""
        parts = _parts(named)
        if len(parts) != 1 or not parts[0]:
            await self._fail(NOT_THERE())
            return
        try:
            page, policy = await self.console.labs.page(parts[0])
        except HandlerError as exc:
            await self._fail(exc)
            return
        self.set_header("Content-Security-Policy", policy)
        await self._send(page, "text/html")

    async def post(self) -> None:
        self._look_whether_gone()
        if self._sends:
            await self._tell(await self._stored())
        elif self.request.path.startswith(API):
            await self._tell(await self._once(self._asked))
        else:
            await self._fail(WRONG_METHOD())

    # -- a file that a page is given --------------------------------------------------------------

    async def _give(self) -> None:
        """Send a file, or the part of it that is asked for, as the browser reads it."""
        try:
            file: Going = (await self._asked())["file"]
        except HandlerError as exc:
            await self._fail(exc)
            return
        try:
            await self._parts_of(file)
        except OSError:  # the browser has enough of it, or the file can't be read on
            self.request.connection.close()  # type: ignore[union-attr]
        finally:
            await asyncio.to_thread(file.opened.close)

    async def _parts_of(self, file: Going) -> None:
        for name, value in file.headers.items():
            self.set_header(name, value)
        try:
            part = part_of(self.request.headers.get("Range", ""), file.size)
        except ValueError:
            self.set_status(416)
            self.set_header("Content-Range", f"bytes */{file.size}")
            await self.finish()
            return
        start, end = part or (0, file.size)
        if part is not None:
            self.set_status(206)
            self.set_header("Content-Range", f"bytes {start}-{end - 1}/{file.size}")
        self.set_header("Content-Length", str(end - start))
        await asyncio.to_thread(file.opened.seek, start)
        while start < end:
            data = await asyncio.to_thread(file.opened.read, min(PART, end - start))
            if not data:  # it is shorter now than when it was opened
                raise OSError
            start += len(data)
            self.write(data)
            await self.flush()  # until the browser took it, however long that is
        await self.finish()

    # -- what the page asks -------------------------------------------------------------------

    async def _once(self, answer: Callable[[], Awaitable[Mapping[str, Any]]]) -> Said:
        """What `answer` says of a request that may change something, or what it said when this
        request came before. One without a key is done each time it comes."""
        key = self.request.headers.get(ONCE)
        if key is None:
            return await self._said(answer)
        asks = self._sum.copy()
        asks.update(f"\n{self.request.uri}\n{self._length()}".encode())
        try:
            return await self.console.answered.once(key, asks.digest(), lambda: self._said(answer))
        except HandlerError as exc:
            return self._refused(exc)

    async def _said(self, answer: Callable[[], Awaitable[Mapping[str, Any]]]) -> Said:
        """What `answer` says, as it is sent, or why it says nothing."""
        try:
            body = self._written(await answer())
        except HandlerError as exc:
            return self._refused(exc)
        except Exception as exc:  # a boundary: a bug is said by its kind
            return self._refused(bug(exc))
        return Said(200, body, again=not self._changes.is_set())

    def _refused(self, exc: HandlerError) -> Said:
        status = STATUS_OF_CODE.get(exc.code) or STATUS.get(exc.category, 500)
        body = self._written({"error": problem_shown(exc)})
        return Said(status, body, again=exc.code in PAGE_WENT)

    async def _asked(self) -> dict[str, Any]:
        if self.request.path == API + "start":
            if self.request.method != "GET":
                raise WRONG_METHOD()
            return await self._start()
        if self.request.path == API + "worked":
            if self.request.method != "POST":
                raise WRONG_METHOD()
            given = self._fields()
            return {"noted": await asyncio.to_thread(self.console.worked.says, given)}
        level, route, named = self._route()
        try:
            return await self._level(level, route, named)
        except (Exception, asyncio.CancelledError) as exc:
            if (
                level is not None
                and route.insists
                and await self._insisted(level, route, named, exc)
            ):
                self._changes.set()
                return {"kept": "later", "warnings": []}
            raise

    def _route(self) -> tuple[str | None, Route, dict[str, str]]:
        """The level the request names (none: it is about the tenants themselves), the route that
        takes it, and the values in its path."""
        level, is_there, taken = self._taken()
        if taken is None:
            raise WRONG_METHOD() if is_there else NOT_THERE()
        return level, *taken

    def _taken(self) -> tuple[str | None, bool, tuple[Route, dict[str, str]] | None]:
        """The same, for who asks whether there is one: the level, whether a route has the address,
        and the one that takes it in the way it is asked."""
        path = self.request.path
        if not _parts(path):
            return None, False, None
        level, of, rest = None, "tenants", _parts(path.removeprefix(API))
        for start, named in ((LEVELS, "level"), (FRAMED, "frame")):
            if path.startswith(start):
                level, *rest = _parts(path.removeprefix(start))
                of = named
        found = [
            (route, values)
            for route in self.console.routes
            if route.of == of and (values := route.match(rest)) is not None
        ]
        takes = (one for one in found if one[0].method == self.request.method)
        return level, bool(found), next(takes, None)

    async def _start(self) -> dict[str, Any]:
        """What the page starts from: the levels there are, and the one asked for."""
        listed, look = await asyncio.gather(self.console.levels.listed(), self.console.look.now())
        return {
            "levels": [{key: level.get(key) for key in LEVEL_KEYS} for level in listed],
            "selected": self.console.selected,
            "held_to": locked_tenant(),
            "toft": self.console.toft,
            "version": __version__,
            "built": self.console.pages.built,
            "page": self.console.at.new_page(),
            "address": self.console.at.told(),
            "look": look,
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
            if route.apart:
                return await levels.across(work, self._gone, **named)
            return await levels.command(work)
        else:
            if route.apart or route.brings:
                said = await levels.apart(level, work, self._gone, changes=route.brings)
            else:
                said = await (levels.ask if route.opens else levels.look)(level, work)
        if route.exact and any(map(self.console.guard.holds_token, map(str, said.values()))):
            raise SAYS_LINK()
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
        file, changes = self._file, self._changes

        def work(session: Any) -> dict[str, Any]:
            asked = kind(session, named, given, console.place(level))
            if file is not None and isinstance(asked, Action):
                asked.file = file
            report = route.answer(asked)
            if isinstance(asked, Action) and asked.changes:
                changes.set()
            if isinstance(asked, Action) and asked.runs_made:
                report = {**report, "runs_made": asked.runs_made}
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
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_REQUEST",
                "the address's query can't be read, or names something twice",
                "Give each name once, as name=value.",
            )
        return dict(pairs)

    def _fields(self) -> dict[str, Any]:
        """The JSON object of a POST, or the one before a file that it sends. A form of another
        site can send text, never JSON."""
        none = (NO_LINE if self._file is not None else NOT_JSON)()
        kind = self.request.headers.get("Content-Type", "").partition(";")[0].strip().lower()
        if kind != (SENT if self._file is not None else "application/json"):
            raise none
        try:
            found = json.loads(bytes(self._body) or b"{}")
            read = json.dumps(found)  # as it was read: a letter may be sent as its number
        except (ValueError, RecursionError):
            raise none from None
        finally:
            self._body = bytearray()
        if not isinstance(found, dict):
            raise none
        if self.console.guard.holds_token(read):
            raise HOLDS_LINK()  # it would be kept with the run, or in a document
        return found

    # -- answers --------------------------------------------------------------------------------

    async def _refuse(self, refusal: Refusal) -> None:
        self.set_status(403)
        if self.request.path.startswith(API):
            await self._send(
                json.dumps({"error": problem_shown(refusal)}).encode(), "application/json"
            )
        else:
            page = (
                f'<!doctype html><meta name="color-scheme" content="{AS_THE_COMPUTER}">'
                f"<title>toft</title><p>{refusal.message}. {refusal.hint}</p>"
            )
            if refusal is PASSED_ON:
                # not with this answer: a service worker that waits for it would wait for its own
                # end. A picture may never come, and the page shows all the same
                page += f'<img src="{LEFT}" alt="">'
            await self._send(page.encode(), "text/html")

    async def _fail(self, exc: HandlerError) -> None:
        await self._tell(self._refused(exc))

    async def _tell(self, said: Said) -> None:
        self.set_status(said.status)
        await self._send(said.body, "application/json")

    def _written(self, body: Mapping[str, Any]) -> bytes:
        text = json.dumps(_readable(body), allow_nan=False)  # ASCII: a lone surrogate too
        return self.console.guard.redacted(text).encode("ascii")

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
        failure = WRONG_METHOD() if status_code == 405 else bug(exc)
        self.set_header("Content-Type", "application/json; charset=utf-8")
        self.finish(json.dumps({"error": problem_shown(failure)}))

    def log_exception(self, *exc_info: Any) -> None:
        """Nothing: Tornado would write the request's address and the error's text."""


def _parts(path: str) -> list[str]:
    """The names in `path`; none when it can't be read, which is no address of the console's."""
    try:
        return [urllib.parse.unquote(part, errors="strict") for part in path.split("/")]
    except UnicodeDecodeError:
        return []


def _refuse_unknown(given: Mapping[str, Any], takes: Sequence[str]) -> None:
    if set(given) <= set(takes):
        return
    raise HandlerError(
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
