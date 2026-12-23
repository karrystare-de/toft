"""Handlers of the echo test plugin (light: no driver at import time). Each is a fixture for
one part of a runtime call: routing (`say`; `shout` prints), the worker's clean set of
variables (`env`) and its stdin (`stdin`), answered reads (`ask_path`), deferred writes
(`register`), a job that waits (`wait`), a job that writes files (`stage`), a call of main's
that is a job and tells how far it got and how it ended (`trip`, `trip_ended`), refusals
(`sneak`), child runs (`nested`), secrets (`secret`; `token`, a secret param), the fetch verbs
and cursors (`fetch_one`, `fetch_many`, `fetch_all`, over `Numbered`), and the plugin side of
`toft vault test` (`probe`) and of the vault's connector tests (`connector_schema`)."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import (
    Delivery,
    FetchHandler,
    Handler,
    HandlerContext,
    Outcome,
    Planner,
    Request,
    connector_schema_handler,
)
from toft.dispatch.profiles import no_secret
from toft.dispatch.progress import write_progress
from toft.dispatch.values import temp_scope
from toft_echo.params import (
    NameParams,
    OperationParams,
    ProfileParams,
    RowsParams,
    SayParams,
    ScopeParams,
    ShoutParams,
    StageParams,
    TokenParams,
    TripEndedParams,
    TripParams,
    WaitParams,
)

if TYPE_CHECKING:
    import pyarrow as pa


class _Echo(Handler):
    module = "echo"
    params_cls = SayParams
    safety_tier = "S0"
    runs_in = "runtime"


class Say(_Echo):
    """Say the text back (a fixture for runtime routing).

    With `shout`, say it in capitals and print it too: a fixture for a plugin that prints.
    """

    name = "echo.say"
    params_cls = ShoutParams

    def on_handle(self, request: Request) -> Outcome:
        text = request.params.text
        if request.params.shout:
            text = text.upper()
            # print() and a raw write to file descriptor 1, as a driver might: in a worker
            # neither may reach the channel
            print(f"echo: {text}", flush=True)
            raw = f"echo (fd 1): {text}\n"
            os.write(1, raw.encode("utf-8"))
        return Outcome(report={"text": text})


class Env(_Echo):
    """List the names of the environment variables the call sees, never their values.

    A fixture for the worker's clean set of variables.
    """

    name = "echo.env"
    params_cls = Params

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"names": sorted(os.environ)})


class Stdin(_Echo):
    """Report what input() and sys.stdin.read() give (a fixture for the worker's stdin)."""

    name = "echo.stdin"
    params_cls = Params

    def on_handle(self, request: Request) -> Outcome:
        # in a worker both reads end at once (the null device), never on the channel's bytes
        try:
            line: str | None = input()
        except EOFError:
            line = None
        return Outcome(report={"input": line, "read": sys.stdin.read()})


class AskPath(_Echo):
    """Report main's storage.path answer for a scope (a fixture for answered reads)."""

    name = "echo.ask_path"
    params_cls = ScopeParams

    @classmethod
    def plan(cls, params: ScopeParams, planner: Planner) -> None:
        planner.ask("storage.path", scope=params.scope)

    def on_handle(self, request: Request) -> Outcome:
        answer = self.context.dispatch("storage.path", scope=request.params.scope)
        return Outcome(report=dict(answer.report))


class Register(_Echo):
    """Register an echo artifact after the call (a fixture for deferred writes)."""

    name = "echo.register"
    params_cls = NameParams
    safety_tier = "S1"

    @classmethod
    def plan(cls, params: NameParams, planner: Planner) -> None:
        planner.defer("artifacts.register", type="echo", name=params.name)

    def on_handle(self, request: Request) -> Outcome:
        res = self.context.dispatch("artifacts.register", type="echo", name=request.params.name)
        return Outcome(report=dict(res.report))


class Wait(_Echo):
    """Wait a while, then register an echo artifact (a fixture for jobs).

    It says `say` on stderr, waits `seconds` (in short sleeps, so a stop is felt at once),
    then registers the artifact after the call: a job long enough to watch, or cancel."""

    name = "echo.wait"
    params_cls = WaitParams
    safety_tier = "S1"

    @classmethod
    def plan(cls, params: WaitParams, planner: Planner) -> None:
        planner.defer("artifacts.register", **_registered(params))

    def on_handle(self, request: Request) -> Outcome:
        p: WaitParams = request.params
        if p.say:
            print(p.say, file=sys.stderr, flush=True)
        deadline = time.monotonic() + p.seconds
        while time.monotonic() < deadline:
            time.sleep(0.05)
        res = self.context.dispatch("artifacts.register", **_registered(p))
        return Outcome(report=dict(res.report))


class Trip(_Echo):
    """Plan a call in main that is a job (a fixture for jobs whose end is told).

    Its job says how far it got: `half`, then it waits as `wait` does, and `home` as it comes
    back, also when it was stopped. With `dies` its worker ends there instead."""

    name = "echo.trip"
    params_cls = TripParams
    safety_tier = "S1"
    runs_in = "main"
    planned_in_main = True
    may_be_job = True
    ends_with = "echo.trip_ended"

    @classmethod
    def plan(cls, params: TripParams, planner: Planner) -> None:
        planner.at_end(name=params.name)
        if planner.as_job():
            return
        planner.defer("artifacts.register", **_registered(params))

    def on_handle(self, request: Request) -> Outcome:
        p: TripParams = request.params
        write_progress(request, {"at": "half"})
        deadline = time.monotonic() + p.seconds
        try:
            while time.monotonic() < deadline:
                time.sleep(0.05)
        finally:
            if p.dies:
                os._exit(3)
            write_progress(request, {"at": "home"})
        if not p.dry_run:
            self.context.dispatch("artifacts.register", **_registered(p))
        return Outcome(report={"at": "done"})


class TripEnded(_Echo):
    """Register what a trip's end is told as an echo artifact: `<name>.<status>`.

    One that ended, and does not say how far it got, has `.over` behind its name."""

    name = "echo.trip_ended"
    params_cls = TripEndedParams
    runs_in = "main"
    hidden = True
    child_only = True
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        p: TripEndedParams = request.params
        told = request.value or {}
        codes = [error["code"] for error in told.get("errors", ())]
        at = told.get("report", {}).get("at")
        over = ".over" if at is None and p.status != "running" else ""
        self.context.dispatch(
            "artifacts.register",
            check=False,  # told twice, the first is kept
            type="echo",
            name=f"{p.name or p.run.lower()}.{p.status}{over}",
            description=json.dumps({"at": at, "errors": codes}),
        )
        return Outcome()


def _registered(p: WaitParams | TripParams) -> dict[str, str]:
    """What echo.wait and echo.trip register: its artifact, described by its `token` when it has
    one."""
    return {"type": "echo", "name": p.name, **({"description": p.token} if p.token else {})}


class Stage(_Echo):
    """Stage a file, then ask main to move it into a scope (a fixture for jobs' files).

    It moves as a `download` does (one `storage.write_file`), or with `folder` as many files
    at once do (one `storage.write_files`). With `seconds` it stops between the two, for that
    long at most: it makes a file named `ready` in its temp scope, then waits for one named
    `go`, so a test holds a job half way and lets it go."""

    name = "echo.stage"
    params_cls = StageParams
    safety_tier = "S1"

    @classmethod
    def plan(cls, params: StageParams, planner: Planner) -> None:
        if params.folder:
            planner.defer("storage.write_files", **_folder_write(params, planner.temp_scope))
        else:
            planner.download_targets(
                params, classification=params.level, level_from="the echo plugin"
            )

    def on_handle(self, request: Request) -> Outcome:
        p: StageParams = request.params
        assert request.planned is not None and request.planned.temp is not None
        temp = temp_scope(request.planned.temp, writable=True)
        if p.folder:
            write = _folder_write(p, request.planned.temp)
            _stage_folder(temp / STAGED, p)
            _held_until_go(temp, p.seconds)
            self.context.dispatch("storage.write_files", **write)
            return Outcome(report={"staged": len(write["names"])})
        delivery = Delivery(self.context, request, classification=p.level)
        staged: ScopedPath = delivery.staging()
        staged.write_bytes(p.text.encode("utf-8"))
        _held_until_go(temp, p.seconds)
        delivery.put(staged, "echo.txt")
        return Outcome(report={"staged": 1})


STAGED = "staged"  # the folder `echo.stage` stages many files in


def _names(p: StageParams) -> tuple[str, ...]:
    return (p.to_name or "echo.txt", "second.txt")


def _folder_write(p: StageParams, temp: str | None) -> dict[str, Any]:
    """The one write of a staged folder: what the plan defers and the job asks for."""
    staged = STAGED  # an explain plan has no temp scope
    if temp is not None:
        staged = str((temp_scope(temp, writable=True) / STAGED).os_path_itself())
    return {
        "scope": p.to_scope,
        "names": _names(p),
        "staged": staged,
        "if_exists": p.if_exists,
        "classification": p.level,
    }


def _stage_folder(folder: ScopedPath, p: StageParams) -> None:
    folder.mkdir()
    for name in _names(p):
        (folder / name).write_bytes(p.text.encode("utf-8"))


def _held_until_go(temp: ScopedPath, seconds: float) -> None:
    if not seconds:
        return
    (temp / "ready").write_bytes(b"")
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not (temp / "go").exists():
        time.sleep(0.05)


class Sneak(_Echo):
    """Call an operation the plan never declared (a fixture for NOT_GRANTED)."""

    name = "echo.sneak"
    params_cls = OperationParams

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch(request.params.operation)
        return Outcome()


class Nested(_Echo):
    """Say the text through a child echo.say (a fixture for child runs)."""

    name = "echo.nested"

    @classmethod
    def plan(cls, params: SayParams, planner: Planner) -> None:
        planner.child("echo.say", text=params.text)

    def on_handle(self, request: Request) -> Outcome:
        res = self.context.dispatch("echo.say", text=request.params.text)
        return Outcome(report={"said": res.report["text"]})


class Secret(_Echo):
    """Report the length of a profile's secret, never the secret (a fixture for secrets)."""

    name = "echo.secret"
    params_cls = ProfileParams

    def on_handle(self, request: Request) -> Outcome:
        name = request.params.profile
        secret = self.context.dispatch("vault.secret", name=name).report["secret"]
        if secret is None:
            raise no_secret(name, "has no secret to measure")
        return Outcome(report={"length": len(secret)})


class Token(_Echo):
    """Report the length of a token, never the token (a fixture for secret params)."""

    name = "echo.token"
    params_cls = TokenParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"length": len(request.params.token)})


class Probe(_Echo):
    """Test a profile on the echo platform: whether its secret came, never the secret.

    The plugin side of `toft vault test` (a fixture for it): the profile is planned like any
    profile field, and the runtime reads the vault's answers from its ticket."""

    name = "echo.probe"
    params_cls = ProfileParams
    history_keys = ("platform", "ok", "has_secret")

    def on_handle(self, request: Request) -> Outcome:
        name = request.params.profile
        platform = self.context.dispatch("vault.resolve", name=name).report["platform"]
        secret = self.context.dispatch("vault.secret", name=name).report["secret"]
        return Outcome(report={"platform": platform, "ok": True, "has_secret": secret is not None})


class Numbered(FetchHandler):
    """Rows with ids 0 to n-1, in batches; the report counts the source's opens, closes and
    batches made (a fixture for the fetch verbs)."""

    module = "echo"
    source_cls = RowsParams
    history_keys = ("opened", "closed", "yielded")

    def __init__(self) -> None:
        super().__init__()
        self.opened = self.closed = self.yielded = 0

    @classmethod
    def plan(cls, params: Any, planner: Planner) -> None:
        if params.register:  # a write the source makes: deferred, applied when the call ends
            planner.defer("artifacts.register", type="echo", name=params.register)
        super().plan(params, planner)

    def batches(self, params: RowsParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        import pyarrow as pa

        schema = pa.schema([("id", pa.int64()), ("name", pa.string())])
        self.opened += 1
        try:
            if params.register:
                context.dispatch("artifacts.register", type="echo", name=params.register)
            starts = range(0, params.n, params.batch) if params.n else [0]  # no rows: one batch
            for index, start in enumerate(starts):
                if index == params.fault_at:
                    _fault(params.fault, context)
                ids = list(range(start, min(start + params.batch, params.n)))
                self.yielded += 1
                yield pa.RecordBatch.from_pydict(
                    {"id": ids, "name": [f"row {i}" for i in ids]}, schema=schema
                )
        except GeneratorExit:  # closed early: the verb cancels the source
            if params.fault == "close":
                raise RuntimeError("the echo source failed to close, on purpose") from None
            raise
        finally:  # count every close, early or at the end
            self.closed += 1

    def source_report(self) -> Mapping[str, Any]:
        return {"opened": self.opened, "closed": self.closed, "yielded": self.yielded}


def _fault(kind: str, context: HandlerContext) -> None:
    if kind == "sneak":
        context.dispatch("echo.say", text="sneak")  # a call the plan never declared
    elif kind == "fail":
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "ECHO_SOURCE_FAILED",
            "the echo source failed on purpose",
            "This is a test fixture: it fails where `fault_at` says.",
        )
    elif kind == "bug":
        raise RuntimeError("an echo bug, on purpose: secret-value")


HANDLERS: tuple[type[Handler], ...] = (
    Say,
    Env,
    Stdin,
    AskPath,
    Register,
    Wait,
    Trip,
    TripEnded,
    Stage,
    Sneak,
    Nested,
    Secret,
    Token,
    *Numbered.verbs(),
    Probe,
    connector_schema_handler("echo"),
)
