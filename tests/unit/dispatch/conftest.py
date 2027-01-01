"""What the Dispatcher's tests share: a tenant, a run store that keeps what it is told, a
secret that must appear in no result, message or stored run, tickets made by hand, and a
stand-in for the dataset plugin's lake write (`lake_write`), which main's light job lacks.

The echo plugin's tests keep their own tenant: a plugin's tests stand alone."""

from __future__ import annotations

import contextlib
import dataclasses
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

import pytest

from toft import modules
from toft.contracts import ExecutionResult, Issue, PlannedOutside, Ticket
from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.scoped_paths import OutsidePath
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request, RunLog, RunStart
from toft.session import Session
from toft.testing import inline_session


def managing_session(**given: Any) -> Session:
    """An inline session with no plugin but the `modules` that it is given: core's tests run where
    none is installed, and a stand-in `dataset` or `files` would clash with the real one
    (MODULE_EXISTS)."""
    return inline_session(specs=modules.MANAGING, **given)


@dataclass(frozen=True)
class Acme:
    """A tenant, as the Dispatcher sees one."""

    name: str = "acme"
    environment: str | None = None
    archived: bool = False
    read_only: bool = False

    def refuse_missing(self) -> None:
        """It has no folder that could be gone."""


class RecordingStore:
    """A run store that keeps what it is told. `given`: all that it was ever handed, by the method's
    name, a try that failed too. `fails`: what each try of a method raises, in turn, by its name;
    None, or no more of them: it works. It keeps no log unless a test sets `max_log_bytes`."""

    def __init__(self) -> None:
        self.given: list[tuple[str, tuple, dict[str, Any]]] = []
        self.fails: dict[str, Iterator[BaseException | None]] = {}
        self.events: list[tuple] = []
        self.started_runs: list[dict] = []
        self.results: dict[str, ExecutionResult] = {}  # what `finished` was given, by run
        self.logs: dict[str, RunLog | None] = {}  # what `finished` or `cancelled` was given
        self.max_log_bytes = 0

    def _hear(self, method: str, *args: object, **kept: object) -> None:
        self.given.append((method, args, kept))
        if (error := next(self.fails.get(method, iter(())), None)) is not None:
            raise error

    def methods(self) -> list[str]:
        return [method for method, _, _ in self.given]

    def started(self, run: RunStart) -> None:
        self._hear("started", run)
        self.started_runs.append(dataclasses.asdict(run))
        self.events.append(("started", run.run_id, run.operation))

    def finished(self, result: ExecutionResult, **kept: Any) -> None:
        self._hear("finished", result, **kept)
        self.results[result.run_id] = result
        self.logs[result.run_id] = kept.get("log")
        self.events.append(("finished", result.run_id, result.status))

    def cancelled(self, run_id: str, reason: str, **kept: Any) -> None:
        self._hear("cancelled", run_id, reason, **kept)
        self.logs[run_id] = kept.get("log")
        self.events.append(("cancelled", run_id, reason))


class WholeStore(RecordingStore):
    """A `RecordingStore` with the two methods more that a store may have."""

    def param_dropped(self, run_id: str, param: str) -> None:
        self._hear("param_dropped", run_id, param)

    @contextlib.contextmanager
    def kept_open(self) -> Iterator[None]:
        self.given.append(("kept_open", (), {}))
        yield
        self.given.append(("let_go", (), {}))


class Lock:
    """The lock that a part of the Dispatcher is given, which counts how often it is taken. Like the
    Dispatcher's it may be taken by who has it."""

    taken = 0

    def __enter__(self) -> None:
        self.taken += 1

    def __exit__(self, *exc_info: object) -> None:
        pass


@dataclass(frozen=True, kw_only=True)
class LoginParams(Params):
    """Params that have a secret."""

    password: str = dataclasses.field(default="", metadata={"secret": True})


def op(name: str, **declared: object) -> type[Handler]:
    """A handler named `name`, of the module that the name begins with unless it is `declared`. It
    gives an empty outcome unless an `on_handle` is."""

    def on_handle(self: Handler, request: Request) -> Outcome:
        return Outcome()

    body = {
        "__doc__": f"What {name} does.", "name": name, "module": str(name).partition(".")[0],
        "safety_tier": "S0", "on_handle": on_handle,
    }  # fmt: skip
    return type("Op", (Handler,), body | declared)


@pytest.fixture
def tenant() -> Acme:
    """The tenant `acme`: live, no environment. `dataclasses.replace` it for another."""
    return Acme()


@pytest.fixture
def store() -> RecordingStore:
    return RecordingStore()


@pytest.fixture
def marker() -> str:
    """A secret: it must appear in no result, message or stored run."""
    return "hunter2-marker-secret"


def planned_outside(path: Path, tenant: str = "acme") -> PlannedOutside:
    """What main sends of outside path `path` once it has bound and checked it for `tenant`
    while planning, as the planner does."""
    bound = OutsidePath(path).bound(toft_home(), tenant, "the path")
    return PlannedOutside.of(str(path), bound.placement())


@pytest.fixture
def make_ticket(tmp_path):
    """`make_ticket(operation, params, temp=None, **grants)`: a ticket made by hand, as main
    would hand it to a runtime: tenant `acme`, its temp folder `temp` (default the test's
    `temp/`, made), and the `answers`, `children`, `deferred`, `outside` (`planned_outside`)
    and `caller` given."""

    def make(operation: str, params: dict | None = None, temp: Path | None = None, **grants):
        if temp is None:
            temp = tmp_path / "temp"
            temp.mkdir(exist_ok=True)
        return Ticket(
            ticket_id=new_id(),
            toft_version="0.0.0",
            tenant="acme",
            run_id=new_id(),
            operation=operation,
            params=params or {},
            caller=grants.get("caller"),
            features=(operation.split(".")[0],),
            answers=grants.get("answers", ()),
            children=grants.get("children", ()),
            deferred=grants.get("deferred", ()),
            outside=grants.get("outside", ()),
            temp=str(temp),
            planned_at=datetime.now().astimezone(),
        )

    return make


# -- a stand-in for dataset.write ---------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class LakeWriteParams(Params):
    """The dataset plugin's lake write, as fetch_all(to=) plans it."""

    table: str
    mode: str = "append"
    keys: tuple[str, ...] = ()
    allow_classification: Classification | None = None
    classification: Classification | None = dataclasses.field(
        default=None, metadata={"internal": True}
    )
    level_from: str | None = dataclasses.field(default=None, metadata={"internal": True})


class LakeWrite(Handler):
    """A stand-in for dataset.write, which runs in main and, in a runtime, as a job's planned
    child (ADR 0004). It keeps what it was given in `writes`, with `progress()` as it read
    each batch (a test points it at its source's count). A table in lake `nowhere` has no
    lake while planning; `sales.warned` warns as a write that cut a value does."""

    name = "dataset.write"
    module = "dataset"
    params_cls = LakeWriteParams
    safety_tier = "S1"
    child_in_runtime = True
    writes: ClassVar[list[dict[str, Any]]] = []
    progress: ClassVar[Callable[[], int]] = staticmethod(lambda: 0)

    @classmethod
    def plan(cls, params: LakeWriteParams, planner) -> None:
        if params.table == "nowhere.orders":
            raise HandlerError(
                ErrorCategory.NOT_FOUND, "LAKE_NOT_FOUND", "no lake `nowhere`", "Make it first."
            )

    def on_handle(self, request: Request) -> Outcome:
        made, rows = [], 0
        for batch in request.value:  # as dataset.write reads it: one batch at a time
            made.append(type(self).progress())
            rows += batch.num_rows
        given = dataclasses.asdict(request.params)
        self.writes.append({**given, "rows": rows, "value": type(request.value), "made": made})
        warned = request.params.table == "sales.warned"
        warnings = (Issue("TIMESTAMP_TRUNCATED", "cut to microseconds", "Round first."),)
        return Outcome(
            report={"table": request.params.table, "rows": rows},
            warnings=warnings if warned else (),
        )


@pytest.fixture
def lake_write(monkeypatch) -> Iterator[type[LakeWrite]]:
    """The stand-in lake write, keeping this test's writes only."""
    monkeypatch.setattr(LakeWrite, "writes", [])
    yield LakeWrite


@pytest.fixture
def lake_module(lake_write) -> ModuleSpec:
    """A `dataset` module of the stand-in alone."""
    return ModuleSpec("dataset", ModuleConfig, (lake_write,))
