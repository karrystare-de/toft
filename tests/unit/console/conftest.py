"""A console running for a test: its real server on a free port of this machine, over fake
sessions that keep each call they get (`FakeSession`), and a browser that is only an HTTP client
(`Browser`), which sends exactly the headers it is given. Every console a test starts is
stopped after it, also when the test fails. No test opens a real browser (the root conftest)."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import functools
import http.client
import json
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft import modules
from toft.console.levels import passing, reader
from toft.console.look import Look
from toft.console.pages import Pages
from toft.console.server import Console, Limits
from toft.console.tidy import Tidy
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import (
    Dispatcher,
    Handler,
    ModuleSpec,
    NullRunStore,
    OperationInfo,
    Outcome,
    Returns,
)
from toft.session import Session, TenantCommands, operations
from toft.sessions import MODULE as SESSIONS
from toft.storage import MODULE as STORAGE
from toft.testing import make_tenants, read_all

START_S = 30  # the longest a test waits for a console to start, answer or stop

type Answer = Mapping[str, Any] | ExecutionResult | Callable[..., Any]


def result(operation: str, report: Mapping[str, Any] | None = None, **fields: Any):
    return ExecutionResult(
        run_id=new_id(),
        operation=operation,
        status=fields.pop("status", Status.SUCCESS),
        report=dict(report or {}),
        **fields,
    )


def failed(operation: str, code: str, category: ErrorCategory, message="no", hint="Do this."):
    error = Issue(code=code, message=message, hint=hint, category=category)
    return result(operation, status=Status.FAILED, errors=(error,))


def _none(session: FakeSession, **_: Any) -> ExecutionResult:
    return failed("a read", "THING_NOT_FOUND", ErrorCategory.NOT_FOUND)


DOCUMENT = {
    "id": "D1", "title": "A document", "kind": "note", "status": "active", "deleted_at": None,
    "tags": [], "description": None, "fields": {}, "own_fields": {}, "text": "",
}  # fmt: skip
# what a level with no runs, no profile and no other session answers, and none of the things that a
# change is of but a document: the console looks at one before and after it changes it
# (`toft.console.backs`)
NOTHING: Mapping[str, Answer] = {
    "runs.list": {"runs": []},
    "runs.counts": {"counts": [{"filter": "total", "value": None, "runs": 0}]},
    "sessions.list": {"sessions": []},
    "storage.list": {"scopes": []},
    "storage.trash_list": {"trash": [], "trash_days": 7},
    "vault.list": {"profiles": []},
    "runs.ended": {"runs": []},
    "artifacts.saved": {"views": []},
    "artifacts.pages": {"pins": [], "recent": [], "opened": 0},
    "artifacts.visits": {"visits": []},
    "artifacts.get": {"kind": DOCUMENT["kind"]},
    "backup.list": {"backups": []},
    "dataset.tables": {"tables": []},
    "docs.show": DOCUMENT,
    "pipeline.uses": {"pipelines": [], "may": [], "contracts": [], "queries": []},
    **dict.fromkeys(
        (
            "docs.library_show",
            "query.show",
            "dataset.show",
            "runs.preset_show",
            "tenant.show",
        ),
        _none,  # fmt: skip
    ),
}


def _doing_nothing(handler: type[Handler]) -> type[Handler]:
    """`handler` with its name, tier and params, and none of its work."""
    does = {
        "on_init": lambda self, context: None,
        "on_handle": lambda self, request: Outcome(),
        "on_shutdown": lambda self: None,
        "runs_in": "main",  # no runtime is there to send it to
        "returns": Returns.REPORT,
    }
    return type(handler.__name__, (handler,), {"__module__": handler.__module__, **does})


@functools.cache
def _operations() -> tuple[ModuleSpec, ...]:
    """Every operation a session has, doing nothing."""
    return tuple(
        dataclasses.replace(spec, handlers=tuple(_doing_nothing(h) for h in spec.handlers))
        for spec in modules.MODULES
    )


@functools.cache
def _infos() -> list[OperationInfo]:
    return operations()


@dataclass
class FakeSession:
    """A level's session: it keeps each call (how it was made, the operation, its params) and
    answers it from `answers`, by operation. It answers none that a session refuses: a
    Dispatcher with the real operations' names, tiers and params is asked first."""

    level: str
    answers: Mapping[str, Answer]
    calls: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)
    closed: bool = False
    token: str = field(default_factory=new_id)
    cursor_idle_s: float = 600.0

    @functools.cached_property
    def _real(self) -> Dispatcher:
        tenant = TenantContext.at(toft_home(), self.level) if self.level else None
        for folder in tenant.folders.values() if tenant is not None else ():
            folder.mkdir(parents=True, exist_ok=True)  # else each call is LEVEL_MISSING
        real = Dispatcher(tenant, {}, NullRunStore())
        for spec in _operations():
            real.register(spec)
        return real

    def _answer(self, how: str, operation: str, params: dict[str, Any]) -> ExecutionResult:
        allowed = getattr(self._real, how)(operation, **params)
        params.pop("from_cli", None)
        self.calls.append((how, operation, params))
        if not allowed.ok:
            return allowed
        answer = self.answers.get(operation, NOTHING.get(operation, {}))
        if callable(answer):
            answer = answer(self, **params)
        return answer if isinstance(answer, ExecutionResult) else result(operation, answer)

    def dispatch(self, operation: str, /, **params: Any) -> ExecutionResult:
        return self._answer("dispatch", operation, params)

    @property
    def dispatched(self) -> list[tuple[str, dict[str, Any]]]:
        """What was changed: the calls but for the looks at a thing before and after that."""
        return [(operation, params) for how, operation, params in self.calls if how == "dispatch"]

    def read(self, operation: str, /, **params: Any) -> ExecutionResult:
        return self._answer("read", operation, params)

    @property
    def personal(self) -> FakeSession:
        """Personal, as the level reaches it: answered by the answers named `personal:...`."""
        named = {
            name.removeprefix("personal:"): answer
            for name, answer in self.answers.items()
            if name.startswith("personal:")
        }
        return FakeSession(self.level, named, self.calls)

    def operations(self) -> list[OperationInfo]:
        return [o for o in _infos() if not (o.hidden or o.child_only) and o.needs_tenant]

    def close(self) -> None:
        self.closed = True


@dataclass
class Reply:
    status: int
    headers: http.client.HTTPMessage
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode("utf-8")

    def json(self) -> Any:
        return json.loads(self.body)

    @property
    def error(self) -> dict[str, Any]:
        return self.json()["error"]


@dataclass
class Browser:
    """Requests to a console: with the headers a browser on its page sends, but those a test
    changes (None leaves one out; a list repeats it)."""

    console: Console
    cookie: str | None = None

    def ask(self, method: str, target: str, body: bytes | None = None, **changed: Any) -> Reply:
        headers: dict[str, Any] = {"host": self.console.host, "cookie": self.cookie}
        if method != "GET":
            headers |= {"origin": self.console.origin, "content-type": "application/json"}
        headers |= {k.replace("_", "-"): v for k, v in changed.items()}
        con = http.client.HTTPConnection("127.0.0.1", self.console.port, timeout=START_S)
        with contextlib.closing(con):
            con.putrequest(method, target, skip_host=True, skip_accept_encoding=True)
            for name, value in headers.items():
                for one in value if isinstance(value, list) else [value]:
                    if one is not None:
                        con.putheader(name, one)
            if body is not None and "content-length" not in headers:
                con.putheader("content-length", str(len(body)))
            con.endheaders(body)
            reply = con.getresponse()
            return Reply(reply.status, reply.headers, reply.read())

    def get(self, target: str, **changed: Any) -> Reply:
        return self.ask("GET", target, **changed)

    def post(self, target: str, body: Mapping[str, Any] | None = None, **changed: Any) -> Reply:
        return self.ask("POST", target, json.dumps(body or {}).encode(), **changed)

    def enter(self) -> Reply:
        """Open the link the console starts the browser with, and keep the cookie it sets."""
        reply = self.get(self.console.link.removeprefix(self.console.origin), cookie=None)
        self.cookie = (reply.headers["Set-Cookie"] or "").split(";")[0]
        return reply


def kept_under(folder: Path, but: str = "") -> bytes:
    """What all files under `folder` hold (`read_all`), but for what is in its folder `but`. The
    session of a started call closes after its answer is there, and changes files as it does."""
    held = read_all(folder).items()
    return b"".join(data for path, data in held if path.relative_to(folder).parts[0] != but)


def until[T](true: Callable[[], T]) -> T:
    """Wait for `true` to say so: what it gives then."""
    by = time.monotonic() + START_S
    while not (found := true()):
        assert time.monotonic() < by, "it did not come to be"
        time.sleep(0.01)
    return found


type Tells = Callable[[str, Issue, str | None], None]


def _tidy(tidies: bool | Tells, open_commands, open_reader, open_session) -> Tidy | None:
    """What the console does by itself as it starts, for a test that asks for it: it opens
    sessions of its own, which no other test counts on."""
    if tidies is False:
        return None
    tell = (lambda level, issue, gc: None) if tidies is True else tidies
    return Tidy(open_commands, open_reader, open_session, tell)


@contextlib.contextmanager
def running(console: Console) -> Iterator[Callable[[], None]]:
    """`console` serving, in a thread; stopped after the block, or by what this gives."""
    ready, ended = threading.Event(), []

    def serve() -> None:
        try:
            asyncio.run(console.serve(ready.set))
        except BaseException as exc:
            ended.append(exc)
        finally:
            ready.set()

    thread = threading.Thread(target=serve, name="console-under-test", daemon=True)
    thread.start()

    def stop() -> None:
        console.stop()
        thread.join(START_S)
        assert not thread.is_alive() and not ended, ended

    try:
        assert ready.wait(START_S) and not ended, ended
        yield stop
    finally:
        stop()


TENANTS = {
    "tenants": [
        {"name": n, "status": "active", "root": f"/home/me/{n}"}
        for n in ("personal", "acme", "beta")
    ]
}


@pytest.fixture(autouse=True)
def patient(monkeypatch: pytest.MonkeyPatch) -> None:
    """A page goes without its look when a busy machine reads that slowly, as it should. No test
    counts on how fast this one is but those of the wait itself (`test_look.py`)."""
    for wait in ("FIRST_S", "LATER_S"):
        monkeypatch.setattr(f"toft.console.look.{wait}", 30)


async def _as_the_computer() -> str:
    """The look of the pages, for a test that doesn't ask for it: the console reads the kept one in
    a session of its own, which no other test counts on."""
    return ""


INDEX = b'<!doctype html><meta name="color-scheme" content="light dark"><title>toft</title>'
PAGES = Pages({"/index.html": (INDEX, "text/html"),
               "/assets/app-1.js": (b"export {}", "text/javascript"),
               "/lab.js": (b"/* asks */", "text/javascript")})  # fmt: skip


@dataclass
class Setup:
    """A console over fake sessions, and the sessions it opened, by level."""

    console: Console
    browser: Browser
    opened: list[FakeSession]
    commands: FakeSession
    stop: Callable[[], None]

    def session(self, level: str) -> FakeSession:
        (found,) = [s for s in self.opened if s.level == level]
        return found

    @property
    def calls(self) -> list[tuple[str, str, dict[str, Any]]]:
        """Every call any session got but the list of levels: what was dispatched."""
        return [c for s in self.opened for c in s.calls]


@pytest.fixture
def start() -> Iterator[Callable[..., Setup]]:
    """`start(answers, **console)`: a console over fake sessions, its browser entered."""
    with contextlib.ExitStack() as running_now:

        def make(
            answers: Mapping[str, Answer] | None = None,
            *,
            tenants: Answer = TENANTS,
            limits: Limits | None = None,
            enter: bool = True,
            open_session: Callable[[str], Any] | None = None,
            tidies: bool | Tells = False,
            tells: Callable[[str, str, Issue], None] = lambda level, id_, why: None,
            **fields: Any,
        ) -> Setup:
            opened: list[FakeSession] = []

            def open_fake(level: str) -> FakeSession:
                opened.append(FakeSession(level, answers or {}))
                return opened[-1]

            commands = FakeSession("", {"tenant.list": tenants})
            openers = {
                "open_session": open_session or open_fake,
                "open_reader": fields.pop("open_reader", open_session or open_fake),
                "open_commands": fields.pop("open_commands", lambda: commands),
            }
            console = Console(
                specs=modules.MODULES,
                **openers,
                open_passing=fields.pop("open_passing", open_session or open_fake),
                open_in=fields.pop("open_in", lambda level, _: open_fake(level)),
                tidy=_tidy(tidies, **openers),
                pages=fields.pop("pages", PAGES),
                look=fields.pop("look", None) or Look(_as_the_computer),
                limits=limits or Limits(),
                unkept=tells,
                **fields,
            )
            stop = running_now.enter_context(running(console))
            browser = Browser(console)
            if enter:
                browser.enter()
            return Setup(console, browser, opened, commands, stop)

        yield make


# -- over toft's own sessions ----------------------------------------------------------------------


@contextlib.contextmanager
def over_own_sessions(
    open_session: Callable[[str], Session] | None = None,
    tidies: bool | Tells = False,
    specs: Sequence[ModuleSpec] | None = None,
    **fields: Any,
) -> Iterator[Browser]:
    """A browser in a console over toft's own sessions, each with the modules `specs` (toft's own
    by default), but for those that the test opens itself."""
    specs = modules.given(specs)

    def open_in(level: str, environment: str | None = None) -> Session:
        return Session(level, environment, specs=specs, opened_by="console")

    openers = {
        "open_session": open_session or open_in,
        "open_reader": fields.pop(
            "open_reader", lambda level, environment=None: reader(level, environment, specs)
        ),
        "open_commands": lambda: TenantCommands(specs=specs, opened_by="console"),
    }
    console = Console(
        specs=specs,
        **openers,
        open_passing=lambda level: passing(level, None, specs),
        open_in=fields.pop("open_in", open_in),
        tidy=_tidy(tidies, **openers),
        pages=PAGES,
        **fields,
    )
    with running(console):
        browser = Browser(console)
        browser.enter()
        yield browser


@pytest.fixture
def acme_and_beta() -> None:
    make_tenants("acme", "beta")


@pytest.fixture
def real(acme_and_beta: None) -> Iterator[Browser]:
    """A browser in a console over toft's own sessions, in the tenants acme and beta."""
    with over_own_sessions() as browser:
        yield browser


@pytest.fixture
def deleted_once_found(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    """`deleted_once_found(operation)`: from now on somebody else deletes the file that the read
    `operation` has just found."""

    def begin(operation: str) -> None:
        own_read = Session.read

        def read(self: Session, name: str, /, **params: Any) -> ExecutionResult:
            found = own_read(self, name, **params)
            if name == operation and found.value is not None:
                Path(found.value.os_path_to_read()).unlink()
            return found

        monkeypatch.setattr(Session, "read", read)

    return begin


@pytest.fixture
def gone_session() -> Callable[..., str]:
    """`gone_session(tenant)`: a session whose process went without closing it: its record
    stays open, and its lock is free. Its token."""

    def make(tenant: str, notebook: str = "load.ipynb") -> str:
        d = Dispatcher(
            TenantContext.at(toft_home(), tenant), {}, NullRunStore(), session_id=new_id()
        )
        for spec in (SESSIONS, STORAGE):
            d.register(spec)
        d.session_call("sessions.open", notebook=notebook, opened_by="notebook")
        d.close()
        return str(d.session_id)

    return make


@pytest.fixture
def web(tmp_path: Path) -> Path:
    folder = tmp_path / "web"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<!doctype html>", encoding="utf-8")
    (folder / "assets" / "app-1.js").write_text("export {}", encoding="utf-8")
    return folder
