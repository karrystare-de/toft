"""The Dispatcher: the one gate every call passes through, for one tenant.

- Modules register their handlers through a ModuleSpec; `register` refuses a spec that breaks
  a rule, and then registers nothing of it.
- Params are built from the call into the handler's `params_cls` before `on_handle`, and
  each outside path in them is bound to the tenant and checked (OTHER_TENANT_PATH,
  INSIDE_TOFT_HOME): a refusal like bad params, so nothing runs or is recorded.
- A handler starts on its first call (`on_init`, once) and stops when the Dispatcher closes
  (`on_shutdown`, newest first, also after an `on_init` that failed part way).
- A refusal before a handler runs (an unknown operation, bad params, an archived tenant)
  comes back as a failed result and is not recorded: nothing ran.
- A handler reaches another module only by child dispatch (`HandlerContext.dispatch`): the
  child runs on this Dispatcher and tenant, with `caller` set to the handler's module and
  `parent_run_id` to its run. A `child_only` operation called at the top level is CHILD_ONLY.
  Only the executor's module may dispatch as another module (`HandlerContext.dispatch_for`),
  to apply a job's writes as the plugin that asked for them, or get a planner that asks as
  one (`planner_for`); any other is NOT_EXECUTOR.
- Only the tenants module reaches another level (`HandlerContext.dispatch_in`), through the
  `TenantGateway` the session gives (`toft.dispatch.gateway`); any other is GATEWAY_OWNED.
- An operation needs a tenant unless it says otherwise (`needs_tenant`): without one it is
  TENANT_REQUIRED, and an archived tenant refuses it at S1 and S2 (TENANT_ARCHIVED), a
  child's too (`refuse_by_tenant`, which the planner applies to what it plans), unless it never
  changes the tenant (`changes_tenant`: promote); so does personal read from a tenant session
  (PERSONAL_READ_ONLY).
- `session_id` names the session the Dispatcher runs for (the token, for a notebook's or a
  script's), and `session_call` runs a child-only operation for the session itself, with the
  caller `session`.
- A `runs_in="runtime"` operation has its params built and its run recorded as any call,
  then goes to the executor that one module provides (`ModuleSpec.executor`) instead of to
  its handler; without one it is refused with NO_EXECUTOR. The executor's module records
  the runs a runtime sends back under the call's run (`record_imported`).
- An operation in main may be `planned_in_main`: its call is planned first, as a job's is, and
  its handler then runs in a temp scope of its own and is held to that plan (`_Frame.bounds`,
  the same `Grants` a ticket gives). When the plan said so (`Planner.at_end`), the operation it
  `ends_with` is run there and then, with the status `running`, and once more as the call ends,
  whatever ended it.
- Cursors (fetch_many): a call that leaves a cursor open is one run, `running` until the
  cursor closes; its id is the run's. `next_batch` and `close_cursor` go to the executor
  inside that run (its log, its secrets, its effects' parent) and are no runs of their own;
  the step that closes the cursor finishes the run (its `rows` and `batches`). A cursor its
  owner dropped (`release_cursor`, from a finalizer) is closed at the next safe point: the
  start and the end of a top-level dispatch, a cursor step, `close_released`,
  `close_cursors` or `close()`, never inside the garbage collector. Each safe point also
  lets the executor give back what released values and batches held (`Executor.drain`).
  `close()` closes the cursors still open before anything else, their effects applied.
  Only a top-level call opens one (CURSOR_IN_CHILD), or, in a runtime, the child whose
  cursor that call gives as its own (`_hands_on`).
- Worker mode (`grants=`, inside a runtime, for one ticket): the Dispatcher asks the
  ticket's `Grants` where it would ask main's rules (`toft.dispatch.grants`, one object for
  both). Runtime operations run right here, and a child call runs only as the ticket allows;
  anything else, an operation with no handler too, is NOT_GRANTED. The only top-level call is the
  ticket's own operation, once: it takes the ticket's run id and caller (its params are
  parsed as main parsed them, its outside paths bound again) and is not recorded here, since
  main records it.
- Runs are recorded through the injected RunStore, except a handler's whose `recorded` is
  False (the session's bookkeeping, reads of run history); a child of one hangs under the
  nearest recorded run. A caller leaves recording off for a read (`read`: S0, in main), and
  for the reads it makes; a child that changes something or starts a job is still recorded.
  Of a result, history keeps the handler's `history_keys` with short
  values, and each warning and error redacted with the call's secrets. The outermost
  recorded run keeps the call's log, what it wrote to stderr (`toft.dispatch.runlog`). A
  failing store never fails the run, it adds a RUN_NOT_RECORDED warning.
- A child dispatched from a thread a handler started has the handler's run as its parent:
  the Dispatcher keeps the calls in progress of each module, and a context with none on its
  thread takes its module's latest. What resolves a secret (the vault) marks it
  (`HandlerContext.mark_secret`), and it is redacted from the call's log and history.
- Metrics are numbers: an Outcome whose metrics are not is INVALID_RESULT.
- An unexpected exception becomes UNEXPECTED_ERROR naming its type only: a driver's message
  can hold a connection string or a bound value.
- `dispatch` never raises a HandlerError: every failure is in the result.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import logging
import math
import queue
import re
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any, Concatenate, Literal, Protocol, get_args

from toft.contracts import ExecutionResult, Issue, Status
from toft.contracts.result import failed_without_error
from toft.core import ages
from toft.core.catalog import held_catalog
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import new_id
from toft.core.interrupts import finishes, interruptible, one_call, stopped_by, unbroken
from toft.core.packages import damaged
from toft.core.params import (
    Params,
    bind_outside_paths,
    on_day,
    parse,
    sanitize,
    secret_values,
    texts_of,
    unused_days,
)
from toft.core.paths import give_to_its_person, one_wait
from toft.core.personal import MISSING, PERSONAL, personal_read_only
from toft.core.redact import Scrubber
from toft.core.scoped_paths import OutsidePlacement, ScopedPath
from toft.core.tenant import tenant_required, toft_home
from toft.dispatch import files, programs
from toft.dispatch.calls import own_temp
from toft.dispatch.channel import doctor_hint
from toft.dispatch.connectors import (
    refuse_connector_without_default,
    refuse_connector_without_schema,
    refuse_owned_platform,
)
from toft.dispatch.debug import print_where
from toft.dispatch.doctor import refuse_unrunnable_doctor
from toft.dispatch.executor import (
    AfterEnd,
    Executor,
    RuntimeCall,
    cursor_not_found,
    no_executor,
)
from toft.dispatch.fetch import LAKE_WRITE, HeldCursor, SourceCursor
from toft.dispatch.gateway import (
    GATEWAY_MODULE,
    RunThere,
    TenantGateway,
    gateway_owned,
    no_dry_run,
    no_gateway,
)
from toft.dispatch.grants import IN_MAIN, CallRules, Grants, not_granted
from toft.dispatch.handler import (
    Handler,
    HandlerContext,
    OperationInfo,
    Outcome,
    Placement,
    Request,
    Returns,
    RunsIn,
    SafetyTier,
    Tenant,
    day_unused,
    has_late_params,
    moved_hint,
    refuse_reserved_params,
    value_required_error,
)
from toft.dispatch.handoff import HandedBy, HandOff, handed_on, refuse_hand_off, refuse_target
from toft.dispatch.loaded import updated
from toft.dispatch.module import SHORTCUT_WORDS, ModuleSpec
from toft.dispatch.planner import Ending, Planner, call_of, local_now, secrets_of
from toft.dispatch.runlog import Capture, RunLog, capturing, followed
from toft.dispatch.scrubbing import (
    Scrub,
    scrubbed_issue,
    scrubbed_json,
    scrubbed_params,
    scrubbed_result,
)
from toft.dispatch.tally import TallyHandler, Told
from toft.dispatch.values import answered_path
from toft.dispatch.wire import to_json
from toft.dispatch.writes import left_by

logger = logging.getLogger("toft.dispatch")

MAX_DEPTH = 8  # child dispatch nesting; deeper means a cycle
SAFETY_TIERS: tuple[str, ...] = get_args(SafetyTier)
RUNS_IN: tuple[str, ...] = get_args(RunsIn)
RUNNING = "running"  # the status of a call that has not ended, for the operation it ends with
_TOLD = frozenset(("run", "status"))  # what the operation a call ends with is told, always
SESSION_CALLER = "session"  # the caller of what a session runs for itself (its temp sweep)
CANCELLED_JOB = "cancelled with toft runs cancel"  # why the run of a cancelled job is
SESSIONS_MODULE = "sessions"  # the module that records sessions, and finishes the gone ones
RUNS_MODULE = "runs"  # the module that makes a call again, as whoever asked for it
# toft's own commands beside the modules' command groups (`toft completion`, `toft doctor`), and
# its short words for an operation (`toft use`): a module of one of these names would make every
# command fail to parse
CLI_COMMANDS = ("completion", "doctor", "console", "use", "today", "capture", "log")
# the plain folder in a tenant's files that holds the runtimes and the package store, which
# the runtimes module makes through storage: no scope, and no module's own scope either
RUNTIMES_FOLDER = "runtimes"
OPERATION_RULE = "lower-case letters, digits and `_`, starting with a letter"
_OPERATION = re.compile(r"[a-z][a-z0-9_]*")
# why a run was not recorded, where the catalog itself knows what to do about it
SAYS_MORE = frozenset((MISSING, "CATALOG_CORRUPT", "CATALOG_TOO_NEW", "CATALOG_WAL_UNAVAILABLE"))
HISTORY_TEXT_MAX = 200  # run history keeps a report's text up to this long, no longer
# where an executor ran a call (`Outcome.placement`), which run history keeps beside the
# handler's own `history_keys`
EXECUTOR_HISTORY_KEYS = tuple(f.name for f in dataclasses.fields(Placement))
ENDED_KEPT = 256  # why a released cursor ended is kept for this many cursors, the latest


Level = Literal["tenant", "personal"]
# what opened the session a run was made in: a CLI command's session records only its runs
OpenedBy = Literal["notebook", "script", "cli", "console"]


@dataclass(frozen=True, kw_only=True)
class Opener:
    """What opened the session a Dispatcher runs for, as its runs keep it: `notebook` is the
    notebook's file name (never the folders above it), for a notebook's. `typed`: a person asks for
    each call and reads its answer at once, in a terminal or on a page. A command that the
    computer runs by itself at a time is none."""

    kind: OpenedBy
    notebook: str | None = None
    typed: bool = False


@dataclass(frozen=True, kw_only=True)
class RunStart:
    """A run as run history records it when it starts. `params` are sanitized (secret fields
    and bind values redacted, every text scrubbed); `tenant` is the tenant it ran in and
    `level` which level that was: `personal` for a run at personal, from a personal session
    or read from a tenant session (`s.personal`), else `tenant`. `session_id` is the
    session's (its token, for a notebook's or a script's). `started_at` is when it started
    (the Dispatcher's clock; a run a runtime sent back keeps the runtime's), None for now
    by the store's own clock. `opener` is what opened the session, None when the
    Dispatcher was not told. `handed_by` is the run that handed this call over (`HandOff`)."""

    run_id: str
    operation: str
    module: str
    safety_tier: str
    caller: str | None
    parent_run_id: str | None
    tenant: str | None
    level: Level
    environment: str | None
    session_id: str
    params: dict[str, Any]
    started_at: datetime | None = None
    opener: Opener | None = None
    handed_by: str | None = None


class RunStore(Protocol):
    """Run history (the `runs` module keeps it). A run arrives as a `RunStart`, a result as
    history keeps it (`history_keys`, issues redacted), and the outermost recorded run's log
    redacted; in-process values never reach the store. `at` is when the run ended (a run a
    runtime sent back), None for now by the store's own clock. A store may have a `kept_open()`
    too, a context manager that holds it open for its thread (`history_kept_open`), and a
    `param_dropped(run_id, param)`, which makes null a param that toft gave a run and its plan has
    no use for (`Planner.day_unused`). A cancelled run that left rows in a lake table says so in
    its `warnings`, which are given only when there are some."""

    # the most of a log the store keeps, its end; 0 keeps none, and nothing is caught
    max_log_bytes: int

    def started(self, run: RunStart) -> None: ...

    def finished(
        self, result: ExecutionResult, *, log: RunLog | None = None, at: datetime | None = None
    ) -> None: ...

    def cancelled(
        self,
        run_id: str,
        reason: str,
        *,
        log: RunLog | None = None,
        at: datetime | None = None,
        report: Mapping[str, Any] | None = None,
        warnings: Sequence[Issue] = (),
    ) -> None: ...


class NullRunStore:
    """Records nothing and keeps no log: a Dispatcher's store where no run history is kept
    (shell completion)."""

    max_log_bytes = 0

    def started(self, run: RunStart) -> None:
        pass

    def finished(
        self, result: ExecutionResult, *, log: RunLog | None = None, at: datetime | None = None
    ) -> None:
        pass

    def cancelled(
        self,
        run_id: str,
        reason: str,
        *,
        log: RunLog | None = None,
        at: datetime | None = None,
        report: Mapping[str, Any] | None = None,
        warnings: Sequence[Issue] = (),
    ) -> None:
        pass


_telling: ContextVar[Callable[[RunStart], None] | None] = ContextVar("toft-runs", default=None)


@contextlib.contextmanager
def runs_told(tell: Callable[[RunStart], None]) -> Iterator[None]:
    """In this block (and thread) `tell` is told of each run as soon as run history has it: the
    console knows the run of a call that it waits for, and need not look for it."""
    token = _telling.set(tell)
    try:
        yield
    finally:
        _telling.reset(token)


@dataclass
class _Telling:
    """How telling of a call's end goes: `whole` until something that keeps how it ended could not
    be told (its run's history, the operation it ends with); `cancelled`: it was a job, and its
    run is no failed one; `after`: what the executor does then (`RuntimeCall.after_end`)."""

    whole: bool = True
    cancelled: bool = False
    after: list[AfterEnd] = field(default_factory=list)


@dataclass(frozen=True)
class _Frame:
    """A call in progress: the runs it is inside (its own last), those of them recorded, and
    its call's capture (the log and secrets of the outermost recorded run; None for an
    unrecorded call that no recorded one holds). `owns_log`: this run keeps the log.
    `quiet`: a read with recording off (`Dispatcher.read`), whose reads are not recorded
    either. `started`: when the last recorded run started. `module` and `caller`: whose operation
    it is, and who called it (`Request.caller`). `applied`: the runs whose runtime result was
    applied in this call (`record_imported`), so none is applied twice. `operation`: the last
    run's; "" for a finished job, whose result main applies, and `tenant` the level that one was
    called at. `bounds`: what main's plan of the call allows its handler
    (`Handler.planned_in_main`); None when it had none. `telling`: how telling of its end goes.
    `at`: the call's one time (`Dispatcher.call_time`), and `days`: its params that have a day
    nobody gave it now: that one (`toft.core.params.on_day`), or the one it had before. `notes`:
    warnings for its result that its handler does not give: what went wrong around the call, though
    not in it, and what a child told its caller of (`Handler.warns_caller`). `made`: what the calls
    that it made in its caller's place gave (`Dispatcher.dispatch_as_called`)."""

    runs: tuple[str, ...]
    recorded: tuple[str, ...]
    capture: Capture | None
    module: str
    caller: str | None
    owns_log: bool = False
    quiet: bool = False
    started: datetime | None = None
    applied: set[str] = field(default_factory=set, compare=False)
    operation: str = ""
    tenant: str | None = None
    bounds: Grants | None = None
    telling: _Telling = field(default_factory=_Telling, compare=False)
    at: datetime = field(default_factory=local_now)
    days: frozenset[str] = frozenset()
    notes: list[Issue] = field(default_factory=list, compare=False)
    made: list[ExecutionResult] = field(default_factory=list, compare=False)

    def log(self) -> RunLog | None:
        """The call's log, for the run that keeps it."""
        return self.capture.log() if self.owns_log and self.capture is not None else None

    @property
    def scrub(self) -> Scrub:
        """What takes the call's secrets out of a text."""
        return (self.capture.scrubber if self.capture is not None else Scrubber()).scrub


@dataclass(frozen=True)
class _CursorRun:
    """An open cursor's run: the call that opened it, as it was framed (its run, log and
    secrets), finished when the cursor closes; `recorded` when run history holds it. `held`:
    the cursor itself, when main holds it (a source that runs in main), else the executor's."""

    operation: str
    module: str
    history_keys: tuple[str, ...]
    frame: _Frame
    recorded: bool
    held: HeldCursor | None = None


class _Cursors:
    """The cursors calls left open here, by id, and the ids their owners dropped. In main
    (`in_runtime` False) each is a run, finished when the cursor closes; in a runtime each
    is the ticket's call, whose next steps run in it, and the ticket closes it. Thread-safe:
    taking a cursor out is one step, so no two closes finish one run."""

    def __init__(self, *, in_runtime: bool) -> None:
        self.in_runtime = in_runtime
        self._open: dict[str, _CursorRun] = {}
        self._lock = threading.Lock()
        # dropped by their owner, closed at the next safe point (a finalizer only queues),
        # each with why it ended when its executor gave a reason (the idle watch)
        self._released: queue.SimpleQueue[tuple[str, Issue | None]] = queue.SimpleQueue()
        self._ended: OrderedDict[str, Issue] = OrderedDict()  # why, for a later step

    def keep(self, cursor_id: str, run: _CursorRun) -> None:
        with self._lock:
            self._open[cursor_id] = run

    def get(self, cursor_id: str) -> _CursorRun | None:
        with self._lock:
            return self._open.get(cursor_id)

    def take(self, cursor_id: str) -> _CursorRun | None:
        """Take the cursor out of the open ones: only the caller that took it closes it."""
        with self._lock:
            return self._open.pop(cursor_id, None)

    def ids(self) -> list[str]:
        with self._lock:
            return list(self._open)

    def clear(self) -> list[_CursorRun]:
        """Forget every open cursor; the ones forgotten."""
        with self._lock:
            runs = list(self._open.values())
            self._open.clear()
            return runs

    def release(self, cursor_id: str, reason: Issue | None = None) -> None:
        """Queue `cursor_id` to close at the next safe point; safe in a finalizer."""
        self._released.put((cursor_id, reason))

    def released(self) -> Iterator[tuple[str, Issue | None]]:
        """The ids released since the last time, each once, with why they ended."""
        while True:
            try:
                yield self._released.get_nowait()
            except queue.Empty:
                return

    def ended(self, cursor_id: str, reason: Issue) -> None:
        """Remember why `cursor_id` ended, for a step that comes later (the latest
        ENDED_KEPT only)."""
        with self._lock:
            self._ended[cursor_id] = reason
            self._ended.move_to_end(cursor_id)
            while len(self._ended) > ENDED_KEPT:
                self._ended.popitem(last=False)

    def why_ended(self, cursor_id: str) -> Issue | None:
        with self._lock:
            return self._ended.get(cursor_id)


def _not_a_read(cls: type[Handler]) -> HandlerError:
    return _internal(
        "NOT_A_READ",
        f"{cls.name} may not leave recording off: it does not say that it only reads",
        "Call it with dispatch(), which records it. If it changes nothing, whatever its "
        "params, its handler may say so: `reads_only = True`.",
    )


def _internal(code: str, message: str, hint: str) -> HandlerError:
    """An INTERNAL error: a bug in toft or a plugin (a module that breaks a rule, a call
    cycle), never in what the caller gave."""
    return HandlerError(ErrorCategory.INTERNAL, code, message, hint)


def _with_history_open[**P, R](
    call: Callable[Concatenate[Dispatcher, P], R],
) -> Callable[Concatenate[Dispatcher, P], R]:
    """`call`, a method of the Dispatcher's, with run history held open (`history_kept_open`)."""

    @functools.wraps(call)
    def held(self: Dispatcher, /, *args: P.args, **kwargs: P.kwargs) -> R:
        with self.history_kept_open():
            return call(self, *args, **kwargs)

    return held


class Dispatcher:
    def __init__(
        self,
        tenant: Tenant | None,
        configs: Mapping[str, ModuleConfig],
        run_store: RunStore,
        *,
        session_id: str | None = None,
        opener: Opener | None = None,
        grants: Grants | None = None,
        gateway: TenantGateway | None = None,
        home: Dispatcher | None = None,
    ) -> None:
        give_to_its_person()  # before anything is made: a home, a level, a catalog
        self.tenant = tenant
        self._gateway = gateway  # the way into another level, for the tenants module
        # reading personal from a tenant's session: that session's own Dispatcher, in its tenant,
        # which has the runtimes its calls run in (`at_home`)
        self._home = home
        self.session_id = session_id or new_id()  # the session's token, or an id of its own
        self._opener = opener  # what opened the session: each of its runs keeps it
        # what this Dispatcher allows: main's rules, or one ticket's grants (worker mode)
        self._rules: CallRules = IN_MAIN if grants is None else grants
        self._configs = dict(configs)
        self._store = run_store
        self._executor: Executor | None = None
        self._lock = threading.RLock()
        self._specs: dict[str, ModuleSpec] = {}
        self._ops: dict[str, type[Handler]] = {}
        self._ready: dict[str, Handler] = {}
        self._started: list[Handler] = []  # every handler whose init ran, in start order
        self._failed_inits: dict[str, Handler] = {}  # the last failed init of each operation
        # the one context of each module, given to its handlers, its executor and the planner
        # acting for it: a child call is taken only from one of these
        self._contexts: dict[str, HandlerContext] = {}
        # the call this thread is inside: a child's parent is its last run
        self._frame: ContextVar[_Frame | None] = ContextVar(f"toft-call-{id(self)}", default=None)
        # each module's calls in progress, oldest first: a thread a handler started has no
        # frame of its own, and takes its module's latest
        self._calls: dict[str, list[_Frame]] = {}
        self._cursors = _Cursors(in_runtime=self._rules.in_runtime)  # fetch_many's, by id
        # a cursor main holds, from its opening call until its run keeps it (`_keep_if_open`)
        self._opening: dict[str, HeldCursor] = {}
        self._closed = False
        # set once `interrupt` was called: the executor's waits look at it, and a query's in main
        self.interrupted = threading.Event()
        self._ticket_capture: Capture | None = None  # in a runtime: its secrets (see below)
        # by run, the temp scope a call in main made for itself, while it has it (`own_temp`):
        # where its children find a file it shares with them (`values.shared_file`)
        self.own_temps: dict[str, ScopedPath] = {}

    # -- registering ------------------------------------------------------------------

    def register(self, spec: ModuleSpec) -> None:
        """Register a module and its handlers, or refuse the whole spec."""
        with self._lock:
            self._check_spec(spec)
            names: set[str] = set()
            for h in spec.handlers:
                _check_handler(h, spec.name)
                if h.name in self._ops or h.name in names:
                    raise _internal(
                        "OPERATION_EXISTS",
                        f"operation {h.name!r} is already registered",
                        "Give each handler a unique `<module>.<operation>` name.",
                    )
                names.add(h.name)
            refuse_unrunnable_doctor(spec)  # once its handlers passed: it reads them
            _check_ends(spec)
            _check_tally(spec, self._specs.values())
            if not self._rules.in_runtime:  # there a main operation is a stand-in
                _check_days(spec)
            refuse_connector_without_schema(spec)
            refuse_connector_without_default(spec)
            refuse_owned_platform(spec, self._specs.values())
            self._specs[spec.name] = spec
            self._ops.update({h.name: h for h in spec.handlers})

    def _check_spec(self, spec: ModuleSpec) -> None:
        if spec.name == SESSION_CALLER:  # a module by that name could act as the session
            raise _internal(
                "MODULE_NAME_RESERVED",
                f"no module may be named {SESSION_CALLER!r}",
                f"`{SESSION_CALLER}` is the caller of what a session runs for itself (its temp "
                "sweep); give the module another name.",
            )
        if spec.name in CLI_COMMANDS:
            raise _internal(
                "MODULE_NAME_RESERVED",
                f"no module may be named {spec.name!r}: `toft {spec.name}` is a command of "
                "toft's own",
                "Its command group would hide toft's own command: give the module another name.",
            )
        top = (spec.scope or "").split("/")[0]
        if spec.owns_scope and top == RUNTIMES_FOLDER:
            raise _internal(
                "MODULE_SCOPE_RESERVED",
                f"module {spec.name!r} may not keep its own scope at {spec.scope!r}: "
                f"{RUNTIMES_FOLDER!r} is the folder that holds the runtimes and the package "
                "store, and no scope",
                f'Give the module another scope: ModuleSpec(..., scope="{spec.name}-files")'
                if spec.name == RUNTIMES_FOLDER
                else "Give the module another scope: ModuleSpec(..., scope=NAME) with another "
                "NAME, or none for its own name.",
            )
        if spec.name in self._specs:
            raise _internal(
                "MODULE_EXISTS",
                f"module {spec.name!r} is already registered",
                "Register each module once per Dispatcher.",
            )
        if spec.executor is not None:
            holder = self.executor_module()
            if holder is not None:
                raise _internal(
                    "EXECUTOR_EXISTS",
                    f"module {spec.name!r} provides an executor, but {holder!r} already does",
                    f"Only one module may provide the executor, and `{holder}` has it. "
                    f"Remove it from `{spec.name}`.",
                )
        for kind in spec.names:
            holder = next((m.name for m in self._specs.values() if kind in m.names), None)
            if holder is not None:
                raise _internal(
                    "NAME_SOURCE_EXISTS",
                    f"module {spec.name!r} lists the names of {kind!r}; {holder!r} already does",
                    f"One module lists each `complete` type's names, and `{holder}` lists "
                    f"{kind!r}. Remove it from `{spec.name}`, or give the field another type.",
                )
        for word in spec.shortcuts:
            if word not in SHORTCUT_WORDS:
                raise _internal(
                    "SHORTCUT_UNKNOWN",
                    f"module {spec.name!r} fills the shortcut {word!r}, which is none of toft's",
                    f"Fill one of {', '.join(SHORTCUT_WORDS)}, or leave it out.",
                )
            holder = next((m.name for m in self._specs.values() if word in m.shortcuts), None)
            if holder is not None:
                raise _internal(
                    "SHORTCUT_EXISTS",
                    f"module {spec.name!r} fills {word}; {holder!r} already does",
                    f"One module fills each shortcut, and `{holder}` fills {word}. Remove it "
                    f"from `{spec.name}`.",
                )
        config = self._configs.get(spec.name)
        if config is not None and not isinstance(config, spec.config_cls):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_CONFIG",
                f"the config for module {spec.name!r} is a {type(config).__name__}",
                f"Pass a {spec.config_cls.__name__} for module `{spec.name}`.",
            )

    def modules(self) -> list[ModuleSpec]:
        """Every registered module's spec, in the order they were registered (storage reads
        `owns_scope` from them, the vault `connector_configs`)."""
        with self._lock:
            return list(self._specs.values())

    def operations(self) -> list[OperationInfo]:
        """One record per registered operation, in name order, hidden and child-only ones
        included: the CLI's help, shell completion and the facades read them."""
        with self._lock:
            return [_operation_info(h) for _, h in sorted(self._ops.items())]

    def operation(self, name: str) -> OperationInfo:
        """The record of one operation; UNKNOWN_OPERATION, with a close name, for none."""
        return _operation_info(self.handler_for(name))

    def executor_module(self) -> str | None:
        """The name of the module whose spec provides the executor, if any."""
        with self._lock:
            return next((s.name for s in self._specs.values() if s.executor is not None), None)

    def handler_for(self, operation: str) -> type[Handler]:
        """The handler class of `operation` (the planner reads its tier and params from it);
        UNKNOWN_OPERATION, with a close name, when none is registered."""
        with self._lock:
            self._check_open()
            cls = self._ops.get(operation)
            if cls is None:
                raise self._unknown(operation)
            return cls

    def bound[P: Params](self, params: P) -> P:
        """`params` with each outside path bound to this Dispatcher's tenant in TOFT_HOME, and
        checked (`bind_outside_paths`), and with the day of the call in progress for their date
        words (`on_day`): a planned child's and an explained call's, as `_bound` does a call's
        before it is planned or run."""
        return self._bound(params, None, self.call_time())[0]

    def _bound[P: Params](
        self, params: P, placed: Mapping[str, OutsidePlacement] | None, at: datetime
    ) -> tuple[P, frozenset[str]]:
        """`bound` for a call of the time `at` (in a runtime, from what main `placed`), and which
        params have that day as they were given none."""
        tenant = self.tenant.name if self.tenant else ""
        return on_day(bind_outside_paths(params, toft_home(), tenant, placed), at.date())

    def call_time(self) -> datetime:
        """The one time of the call in progress: this computer's local time, with its UTC offset,
        as it was made, or that of the plan it is made for (`Planner.planned_at`), which a job has
        from its ticket. Every day in the call is the day of this."""
        frame = self._frame.get()
        return local_now() if frame is None else frame.at

    def refuse_by_tenant(self, cls: type[Handler]) -> None:
        """Raise if this Dispatcher's tenant refuses a call of `cls` before it runs, unless
        `cls` needs no tenant: TENANT_REQUIRED when there is none, TENANT_ARCHIVED for one
        that could change an archived tenant (any tier but S0, unless it says it never does:
        `Handler.changes_tenant`), LEVEL_MISSING when the tenant's folder is gone (but for
        `Handler.level_may_be_gone`), and PERSONAL_READ_ONLY for
        one that could change personal read from a tenant session, needed tenant or not. The
        planner applies it to the children and writes it plans, as a call of them would be
        refused."""
        if self.tenant is not None and self.tenant.read_only and cls.safety_tier != "S0":
            raise personal_read_only(self.tenant.name, cls.name)
        if not cls.needs_tenant:
            return
        if self.tenant is None:
            raise tenant_required()  # the tenant list is not read: a damaged one is not this call's
        if self.tenant.archived and cls.safety_tier != "S0" and cls.changes_tenant:
            raise tenant_archived(self.tenant.name, cls.name)
        if not cls.level_may_be_gone:
            self.tenant.refuse_missing()

    def planner_for(
        self,
        context: HandlerContext,
        module: str,
        /,
        *,
        run_id: str = "",
        temp_scope: str | None = None,
        dry_run: bool = False,
        explain: bool = False,
        features_only: bool = False,
    ) -> Planner:
        """A planner for a call of `module`'s, which asks main's questions as `module`: so,
        like `dispatch_for`, only for the executor's module (`context`, its own), and
        NOT_EXECUTOR for any other. `explain` plans like a dry run and fetches no secret;
        `features_only`, with it, is `Planner.features_only`.
        UNKNOWN_MODULE, with a close name, for a module that is not registered."""
        holder = self.executor_module()
        if context.module != holder:
            raise _not_executor(context.module, module, holder)
        if not self._gave(context):
            raise _not_a_handler_context(context.module)
        return Planner(
            self._context(module),
            contexts=self._context,
            run_id=run_id,
            temp_scope=temp_scope,
            at=self.call_time(),
            dry_run=dry_run,
            explain=explain,
            features_only=features_only,
        )

    # -- dispatch ---------------------------------------------------------------------

    def dispatch(
        self, operation: str, /, value: Any = None, *, from_cli: bool = False, **raw: Any
    ) -> ExecutionResult:
        """Run `operation` with keyword params. `value` is in-process input (an Arrow table)
        that is never recorded; `from_cli` takes text for numbers and yes/no. A top-level
        call has no caller: only child dispatch (`HandlerContext.dispatch`) sets a module's,
        and `session_call` the session's (`session`), which runs child-only operations only.
        A module calls `context.dispatch` only: the architecture checker refuses its
        `dispatcher.session_call`."""
        return self._from_outside(operation, value, from_cli=from_cli, raw=raw)

    def read(self, operation: str, /, *, from_cli: bool = False, **raw: Any) -> ExecutionResult:
        """Run `operation`, a read, with recording off: the console's own page loads and
        polls, which are no work of the owner's. The reads it makes are not recorded either;
        any other child is. NOT_A_READ for an operation that does not say it only reads
        (`Handler.reads_only`): that is a run, so `dispatch` it."""
        cls = self._ops.get(operation)
        if cls is not None and not cls.reads_only and not cls.child_only:  # CHILD_ONLY below
            return failed_result(operation, _not_a_read(cls))
        return self._from_outside(operation, None, from_cli=from_cli, raw=raw, quiet=True)

    def _from_outside(
        self,
        operation: str,
        value: Any,
        *,
        from_cli: bool,
        raw: dict[str, Any],
        quiet: bool = False,
    ) -> ExecutionResult:
        """A call from outside any handler: nobody's child."""
        top = self._frame.get() is None  # outside any call: a safe point, before and after
        if top:
            self.close_released()
        ended: list[ExecutionResult] = []
        try:
            with one_wait(anew=top):  # one bound for all its waits for files that others hold
                result = self._dispatch(
                    operation,
                    value,
                    caller=None,
                    parent_run_id=None,
                    from_cli=from_cli,
                    raw=raw,
                    quiet=quiet,
                    ended=ended,
                )
            if top:  # what was released while it ran goes now, not at the next call
                self.close_released()
            return result
        except BaseException as stop:  # Ctrl-C, SIGTERM
            if ended:
                self._say_ended(stop, operation, ended[0], dry_run=raw.get("dry_run") is True)
            raise

    def _say_ended(
        self, stop: BaseException, called: str, done: ExecutionResult, *, dry_run: bool
    ) -> None:
        """Say that `stop` came too late for a call of `called`, which gave `done`: whoever pressed
        takes it for stopped, and would make it again. Not of a call that only reads, nor of a dry
        run."""
        with contextlib.suppress(AttributeError):
            stop.toft_ended = (called, done)  # type: ignore[attr-defined]
        made, report = "what it did", done.report
        # that of a table the call only reads is no news
        written = report if done.operation == LAKE_WRITE else report.get("written") or {}
        if dry_run or report.get("dry_run") or written.get("dry_run"):
            return
        if written.get("version") is not None:  # of a lake table: fetch_all(to=) only reads else
            made = f"version {written['version']} of {written['table']}"
        elif self.handler_for(done.operation).safety_tier == "S0":
            return
        said = (
            f"toft: {done.operation} had ended ({done.status.value}) before it was stopped: {made} "
            f"stands. See it: toft runs show {done.run_id}"
        )
        with contextlib.suppress(OSError, ValueError):
            print(said, file=sys.stderr, flush=True)

    @finishes  # Ctrl-C waits, so that a run that starts ends in history; `_run` it stops
    @one_call
    @_with_history_open  # from its run's start to its end, and for the calls it makes
    def _dispatch(
        self,
        operation: str,
        value: Any,
        *,
        caller: str | None,
        parent_run_id: str | None,
        from_cli: bool,
        raw: dict[str, Any],
        quiet: bool = False,
        handed_by: HandedBy | None = None,
        at_once: bool = True,
        kept_days: Collection[str] = (),
        ended: list[ExecutionResult] | None = None,
    ) -> ExecutionResult:
        """`at_once`: whether Ctrl-C stops the handler itself, as it does but for the end of
        a planned call (`_end`), which is written whole. `kept_days`: as `dispatch_as_called` is
        given them. `ended` gets the result, for a caller that a press may keep it from: one that
        waited is raised as this returns. Of an operation that is no run itself but makes the call
        of its caller (`dispatch_as_called`) it is that call's."""
        rules = self._rules
        ticket = rules.ticket_call if caller is None else None  # a runtime's own call
        ticket_call = ticket is not None  # main records this run, not the runtime
        run_id = ticket.run_id if ticket is not None else new_id()
        outer = self._frame.get()
        runs = outer.runs if outer else ()
        bounds = outer.bounds if outer is not None else None
        planned: set[str] = set()  # what the calls that a ticket's may make keep secret
        made_for = rules.planned if bounds is None else bounds.planned  # the plan that named it
        at = local_now() if made_for is None else made_for.at
        try:
            if bounds is not None and not bounds.plans_operation(caller or "", operation):
                raise not_granted(caller or bounds.module, operation)
            cls = self._preflight(operation, depth=len(runs), caller=caller)
            if ticket is not None:
                rules.take_ticket_call(cls)
                caller = ticket.caller  # as main called it, so its params parse the same
                for call in ticket.children:
                    planned |= secrets_of(call, self.handler_for(call.operation).params_cls)
            elif caller is not None:
                rules.allow(cls, caller, operation, None)  # by name: a clearer refusal
            if cls.child_only and caller is None:
                raise _child_only(cls)
            if cls.returns is Returns.CURSOR and caller is not None and not self._hands_on(runs):
                raise _cursor_in_child(cls)
            params = parse(cls.params_cls, raw, from_cli=from_cli, caller=caller)
            params, days = self._bound(params, rules.outside, at)
            if not ticket_call and caller is not None:
                rules.allow(cls, caller, operation, params)
            if caller is None and not ticket_call and value is None and cls.value_required:
                raise value_required_error(operation, cls.value_required)
            if bounds is not None and caller is not None:
                answer, ids = _granted(bounds, caller, operation, params, value)
                if answer is not None:
                    return _result(run_id, operation, answer)
                if ids:  # a param the plan allocated is main's, whatever the handler gives
                    params = parse(cls.params_cls, {**raw, **ids}, caller=caller)
                    params, days = self._bound(params, rules.outside, at)
        except HandlerError as exc:
            return _failed(run_id, operation, exc)
        except Exception as exc:  # a params class's own bug: its message may hold a value
            return ExecutionResult.failed(
                run_id, operation, unexpected_error(run_id, operation, exc)
            )
        days = days.union(kept_days)
        # told to who gave them: no child's caller typed one, and main told what a runtime's says
        tells = caller is None and not rules.in_runtime
        idle = unused_days(params) if tells else []
        notes = [day_unused(name) for name in idle if name not in days]
        request = Request(run_id, operation, params, value, caller, parent_run_id, rules.planned)
        recorded = outer.recorded if outer else ()
        capture = outer.capture if outer else None
        if ticket_call:  # what the runtime learns is secret, no result it sends back holds
            capture = self._ticket_capture = Capture(self._store.max_log_bytes)
            capture.add_planned(planned)
        # a read never recorded records none of the reads it makes: nobody made those
        quiet = quiet or (outer is not None and outer.quiet) or not cls.recorded
        quiet = quiet and cls.reads_only
        if not cls.recorded or ticket_call or quiet:
            started = outer.started if outer else None
            frame = _Frame(
                (*runs, run_id), recorded, capture, cls.module, caller, quiet=quiet,
                started=started, operation=operation, at=at, days=days, notes=notes,
            )  # fmt: skip
            if capture is not None:
                capture.add_params(secret_values(params))
            try:
                with self._in(cls.module, frame):
                    result = self._outcome(cls, request, handed_by, at_once)
            finally:
                if ended is not None:
                    ended.extend(frame.made)
                left = self._after_end(frame)
            result, given = self._open_handed(result, HandedBy(None, capture))
            self._keep_if_open(cls, result, frame, recorded=False)
            return _noted(given, *left)
        # the outermost recorded run keeps the call's log; each run adds its secrets to it
        call = Capture(self._store.max_log_bytes) if capture is None else capture
        call.add_params(secret_values(params))
        started = _now()
        frame = _Frame(
            (*runs, run_id), (*recorded, run_id), call, cls.module, caller,
            owns_log=capture is None, started=started, operation=operation, at=at, days=days,
            notes=notes,
        )  # fmt: skip
        start = RunStart(
            run_id=run_id,
            operation=operation,
            module=cls.module,
            safety_tier=cls.safety_tier,
            caller=caller,
            parent_run_id=recorded[-1] if parent_run_id and recorded else None,
            tenant=self.tenant.name if self.tenant else None,
            level=self._level(),
            environment=self.tenant.environment if self.tenant else None,
            session_id=self.session_id,
            params=sanitize(params, scrub=call.scrubber.scrub),
            started_at=started,
            opener=self._opener,
            handed_by=handed_by.run_id if handed_by is not None else None,
        )
        shown = followed(run_id, call) if frame.owns_log else contextlib.nullcontext()
        # `runs.cancel` names the outermost recorded run, until history has its end
        with contextlib.nullcontext() if recorded else programs.call(run_id):
            note = self._began(start)
            try:
                with shown, self._in(cls.module, frame), _caught(frame):
                    result = self._outcome(cls, request, handed_by, at_once)
                note = self._began_there(note, cls, start)
                if handed_by is not None and handed_by.capture is not None:
                    handed_by.capture.add_secrets(call.secrets)
                result, given = self._open_handed(result, HandedBy(run_id, call))
                if not self._keep_if_open(cls, result, frame, recorded=True):
                    note = self._finished(result, cls.history_keys, frame, cls.result_names) or note
                left = self._after_end(frame)
            except BaseException as exc:  # Ctrl-C, SIGTERM: the run did not finish
                self._began_there(note, cls, start)
                self._cancelled(run_id, frame, exc)
                self._after_end(frame)
                raise
        done = _noted(given, note, *left)
        if ended is not None:
            ended.append(done)
        return done

    def _open_handed(
        self, result: ExecutionResult, by: HandedBy
    ) -> tuple[ExecutionResult, ExecutionResult]:
        """Make the call that a finished one, `by`, hands off as `result`, at the top level;
        `result` as its run ends, and what its caller gets. Both are `result` for any other."""
        off = result.value
        if not isinstance(off, HandOff):
            return result, result
        opened = self._dispatch(
            off.operation,
            None,
            caller=None,
            parent_run_id=None,
            from_cli=False,
            raw=dict(off.params),
            handed_by=by,
        )
        return handed_on(result, opened, off.own)

    def _hands_on(self, runs: tuple[str, ...]) -> bool:
        """Whether the call in progress may open a child's cursor, to hand it on as its own:
        a ticket's own call that opens one itself (a shortcut's fetch_many, whose rows are
        its child `files.fetch_many`'s). Main steps and closes that call's cursor, so the
        child's too. `runs`: the runs in progress, outermost first."""
        own = self._rules.ticket_call
        if own is None or runs != (own.run_id,):
            return False
        return self._ops[own.operation].returns is Returns.CURSOR

    def _finished(
        self,
        result: ExecutionResult,
        keys: Sequence[str],
        frame: _Frame,
        names: Sequence[str] = (),
    ) -> Issue | None:
        """Finish the run of `result` in history, with its log: both scrubbed of every
        secret the call met. A problem recording it, as a warning to add."""
        kept = _for_history(result, keys, frame.scrub, names)
        failed = self._finish(kept, frame.log(), cancelled=frame.telling.cancelled)
        frame.telling.whole &= failed is None
        return failed

    def _after_end(self, frame: _Frame) -> list[Issue]:
        """Do what the executor left for when the end of `frame`'s call is told, each once: a job's
        answer stays on disk until then. Ctrl-C waits for it."""

        def each() -> list[Issue]:
            telling, left = frame.telling, []
            while telling.after:
                left.append(telling.after.pop(0)(telling.whole))
            return [issue for issue in left if issue is not None]

        return unbroken(each)() if frame.telling.after else []

    def _cancelled(
        self, run_id: str, frame: _Frame, exc: BaseException, *, recorded: bool = True
    ) -> None:
        """Ctrl-C or SIGTERM stopped run `run_id`: record it cancelled, with its log, and name
        it on `exc`. Each level names its run on the way out, so the outermost's is left."""
        if recorded:
            reason, left = type(exc).__name__, left_by(exc)
            more = {"warnings": left} if left else {}
            failed = self._record(
                "cancelled", lambda: self._store.cancelled(run_id, reason, log=frame.log(), **more)
            )
            frame.telling.whole &= failed is None
        with contextlib.suppress(AttributeError):
            exc.toft_run_id = run_id  # type: ignore[attr-defined]

    def _level(self) -> Level:
        return _level_of(self.tenant.name if self.tenant is not None else None)

    @contextlib.contextmanager
    def _in(self, module: str, frame: _Frame) -> Iterator[None]:
        """Run the block as `frame`, a call of `module`'s: on this thread, and as the call a
        thread one of `module`'s handlers starts belongs to."""
        token = self._frame.set(frame)
        with self._lock:
            self._calls.setdefault(module, []).append(frame)
        try:
            with stopped_by(self.interrupted):
                yield
        finally:
            with self._lock:
                self._calls[module].remove(frame)
            self._frame.reset(token)

    @contextlib.contextmanager
    def at_home(self, context: HandlerContext) -> Iterator[HandlerContext]:
        """What `HandlerContext.at_home` calls. The calls made there are children of the call in
        progress here: in its run, its log and its secrets. NOT_EXECUTOR for any module but the
        executor's: another one could change the tenant from a read of personal's."""
        holder = self.executor_module()
        if context.module != holder:
            raise _not_executor_at_home(context.module, holder)
        if not self._gave(context):
            raise _not_a_handler_context(context.module)
        if self._home is None:
            yield context
            return
        frame = self._frame_of(context)
        with contextlib.nullcontext() if frame is None else self._home._in(context.module, frame):
            yield self._home._context(context.module)

    def _frame_of(self, context: HandlerContext) -> _Frame | None:
        """The call `context` acts in: this thread's, else (a thread its handler started) its
        module's latest call in progress. THREAD_HAS_NO_CALL when there are several and one is
        held to a plan: nothing tells which of them started the thread, and it must neither get
        another's answers nor do what no plan named."""
        frame = self._frame.get()
        if frame is not None:
            return frame
        calls = self._calls_of(context.module)
        several = len({call.runs[-1:] for call in calls}) > 1
        if several and any(call.bounds is not None for call in calls):
            raise _internal(
                "THREAD_HAS_NO_CALL",
                f"a thread that a handler of {context.module} started has no call of its own, "
                f"and {context.module} has several in progress, one of them held to its plan",
                "Start the thread with its call's context: "
                "contextvars.copy_context().run(work), or pool.submit(copy_context().run, work).",
            )
        return calls[-1] if calls else None

    def _calls_of(self, module: str) -> list[_Frame]:
        """The calls of `module` in progress on any thread, the latest last."""
        with self._lock:
            return list(self._calls.get(module) or ())

    def mark_secret(self, context: HandlerContext, value: str) -> None:
        """Redact `value` from the log and history of the call `context` acts in: what
        `HandlerContext.mark_secret` calls, for a secret a handler resolved. A context this
        Dispatcher did not give is NOT_A_HANDLER_CONTEXT."""
        for capture in self._captures_of(context):
            capture.add_secrets((value,))

    def mark_planned(self, context: HandlerContext, params: Params) -> None:
        """What `params` keep secret, those of a call that is planned in the one `context` acts in,
        is a secret of that one too (`Planner.child`). Its plan, a job's record and its result say
        where the files of such a call go, long before it runs."""
        values = secret_values(params)
        for capture in self._captures_of(context):
            capture.add_planned(values)

    def secrets_of(self, context: HandlerContext) -> frozenset[str]:
        """Every secret the call `context` acts in has met so far, for who writes down what of it
        run history does not (a job's record)."""
        return frozenset().union(*(c.secrets for c in self._captures_of(context)))

    def mark_names(self, context: HandlerContext, names: Collection[str]) -> None:
        """What `HandlerContext.mark_names` calls, for each way a name is said (`_said_as`). Give
        them all at once: the call's scrubber is made again for what is new."""
        for capture in self._captures_of(context):
            scrub = capture.scrubber.scrub
            texts = {text for name in names if scrub(name) != name for text in _said_as(name)}
            capture.add_secrets([text for text in texts if scrub(text) != text])

    def _captures_of(self, context: HandlerContext) -> list[Capture]:
        """The capture of the call `context` acts in. On a thread of its own, nothing says for sure
        which that is, and a secret must stay in none: every one of its module's."""
        if not self._gave(context):
            raise _not_a_handler_context(context.module)
        frame = self._frame.get()
        calls = self._calls_of(context.module) if frame is None else (frame,)
        return [call.capture for call in calls if call.capture is not None]

    def waits_for(
        self, context: HandlerContext, stop: Callable[[], None], keeps: str | None = None
    ) -> AbstractContextManager[None]:
        """What `HandlerContext.waits_for` calls: the call's outermost recorded run is the one
        that can be cancelled. A call that is not recorded has none to name."""
        if not self._gave(context):
            raise _not_a_handler_context(context.module)
        frame = self._frame.get()
        if frame is None or not frame.recorded:
            return contextlib.nullcontext()
        return programs.waits_for(frame.recorded[0], stop, keeps)

    def mark_open(self, context: HandlerContext, values: Iterable[Any]) -> None:
        """What `HandlerContext.mark_open` calls, for the call `context` acts in; nothing on a
        thread that can't say which that is, where a value that is redacted for nothing does no
        harm."""
        if not self._gave(context):
            raise _not_a_handler_context(context.module)
        frame = self._frame.get()
        if frame is not None and frame.capture is not None:
            frame.capture.mark_open({text for value in values for text in texts_of(value)})

    def drop_day(self, context: HandlerContext, param: str) -> bool:
        """What `HandlerContext.drop_day` calls: False when the call in progress was given its
        `param`, a day. Else the day is toft's, and run history forgets it, in a store that can
        (`param_dropped`); one that can't write now keeps a day more than it needs."""
        if not self._gave(context):
            raise _not_a_handler_context(context.module)
        frame, drop = self._frame.get(), getattr(self._store, "param_dropped", None)
        if frame is None or param not in frame.days:
            return False
        if frame.recorded and frame.runs[-1] == frame.recorded[-1] and drop is not None:
            self._record("day", lambda: drop(frame.runs[-1], param))
        return True

    def session_call(self, operation: str, /, **raw: Any) -> ExecutionResult:
        """Run a child-only operation for the session itself (recording it, sweeping its
        temp scopes), with the caller `session`. Anything else is NOT_CHILD_ONLY: call
        `dispatch` for it. A child-only operation the session does not run for itself
        (`session_runs`: the vault's secret, say) is CHILD_ONLY here as at the top level: it
        needs a module's handler as its caller. Never raises a HandlerError."""
        cls = self._ops.get(operation)
        if cls is not None and not cls.child_only:
            refused = _internal(
                "NOT_CHILD_ONLY",
                f"{operation} is not a child-only operation",
                "session_call runs only what a session runs for itself; call it with dispatch().",
            )
            return failed_result(operation, refused)
        if cls is not None and not cls.session_runs:
            return failed_result(operation, _child_only(cls))
        with one_wait():  # as a call from outside; a session's start and its end say less
            return self._dispatch(
                operation,
                None,
                caller=SESSION_CALLER,
                parent_run_id=self._parent_run(),
                from_cli=False,
                raw=raw,
            )

    def history_kept_open(self) -> AbstractContextManager[None]:
        """Run history held open for this thread's calls, from the first event it is told on: for
        a call and those it makes, and for a plan, which asks many short questions. To open and
        close it for each start and each end takes longer than a short call does."""
        kept_open: Callable[[], AbstractContextManager[None]] = getattr(
            self._store, "kept_open", contextlib.nullcontext
        )
        return kept_open()

    def _parent_run(self) -> str | None:
        """The run in progress on this thread: the parent of a call made now."""
        frame = self._frame.get()
        return frame.runs[-1] if frame and frame.runs else None

    def dispatch_child(
        self, context: HandlerContext, operation: str, /, value: Any = None, **params: Any
    ) -> ExecutionResult:
        """Run `operation` as a child of the run in progress, with `caller` set to the module
        of `context`: what `HandlerContext.dispatch` calls. Only a context this Dispatcher
        gave a handler or its executor is taken, so no caller can be forged; any other is
        NOT_A_HANDLER_CONTEXT. Raises no HandlerError but DISPATCH_IN_TRANSACTION."""
        return self._child(context, context.module, operation, value, params)

    def read_child(
        self, context: HandlerContext, operation: str, /, **params: Any
    ) -> ExecutionResult:
        """`dispatch_child` with recording off, as in `read`: what `HandlerContext.read` calls."""
        return self._child(context, context.module, operation, None, params, quiet=True)

    def dispatch_as_called(
        self,
        context: HandlerContext,
        operation: str,
        /,
        *,
        kept_days: Collection[str] = (),
        **params: Any,
    ) -> ExecutionResult:
        """Run `operation` for whoever called the call in progress: what
        `HandlerContext.dispatch_as_called` calls, for the runs module's re-run and presets. The
        owner's call of one is the owner's call of `operation`, with no caller; a module's, or a
        job's, stays that module's. The caller is the one this Dispatcher set for the call in
        progress, never one that is given: any other module, and a thread with no call of its
        own, is RUNS_MODULE_ONLY. It opens no cursor, as a child doesn't: nothing could step or
        close it. Raises no HandlerError but DISPATCH_IN_TRANSACTION."""
        if not self._gave(context):
            return _failed(new_id(), operation, _not_a_handler_context(context.module))
        frame = self._frame.get()
        if context.module != RUNS_MODULE or frame is None or frame.module != RUNS_MODULE:
            return _failed(new_id(), operation, _not_the_runs_module(context.module))
        cls = self._ops.get(operation)
        if cls is not None and cls.returns is Returns.CURSOR:
            return _failed(new_id(), operation, _cursor_in_child(cls))
        return self._child(
            context, frame.caller, operation, None, params, kept_days=kept_days, ended=frame.made
        )

    def dispatch_for(
        self,
        context: HandlerContext,
        module: str,
        operation: str,
        /,
        value: Any = None,
        **params: Any,
    ) -> ExecutionResult:
        """Run `operation` as a child of the run in progress, with `caller` set to `module`:
        the executor's module acting for a plugin (applying the writes its job asked for).
        What `HandlerContext.dispatch_for` calls. Only the module that provides the executor
        may; any other is NOT_EXECUTOR. Raises as `dispatch_child` does."""
        holder = self.executor_module()
        if context.module != holder:
            return _failed(new_id(), operation, _not_executor(context.module, module, holder))
        return self._child(context, module, operation, value, params)

    @contextlib.contextmanager
    def at_level(
        self, context: HandlerContext, level: str, *, dry_run: bool = False
    ) -> Iterator[RunThere]:
        """What runs an operation at `level`, in one session of its own (`toft.dispatch.gateway`)
        for the length of the `with`: what `HandlerContext.at_level` gives. Each run is recorded
        here as a child of the call in progress; what is refused before it runs there, and any
        dry run, is recorded in neither. Only a call of the tenants module may; any other module,
        and a thread with no call of its own, is GATEWAY_OWNED."""
        if not self._gave(context):
            raise _not_a_handler_context(context.module)
        if (frame := self._reaching()) is None:
            raise gateway_owned(context.module)
        self._refuse_in_transaction(context, frame, "")
        if self._gateway is None:
            raise no_gateway()
        with self._gateway.open(level, dry_run=dry_run) as there:

            def run(operation: str, value: Any, params: Mapping[str, Any]) -> ExecutionResult:
                frame = self._reaching()
                if frame is None:  # a thread the handler started
                    return _failed(new_id(), operation, gateway_owned(context.module))
                self._refuse_in_transaction(context, frame, operation)
                given = {**params, "dry_run": True} if dry_run else dict(params)
                try:
                    cls = self._preflight_there(operation, dry_run=dry_run)
                    asked = parse(cls.params_cls, given)
                except HandlerError as exc:
                    return _failed(new_id(), operation, exc)
                if dry_run:
                    return there(operation, value, given)
                return self._recorded_here(
                    frame, level, cls, asked, lambda: there(operation, value, given)
                )

            yield run

    def tally_level(
        self, context: HandlerContext, level: str, params: Mapping[str, Any]
    ) -> list[Told]:
        """What `HandlerContext.tally_level` gives: each module's tally of `level`, by the gateway.
        Only a call of the tenants module may ask (GATEWAY_OWNED), and no run is recorded."""
        if not self._gave(context):
            raise _not_a_handler_context(context.module)
        if (frame := self._reaching()) is None:
            raise gateway_owned(context.module)
        self._refuse_in_transaction(context, frame, "")
        if self._gateway is None:
            raise no_gateway()
        return self._gateway.tally(level, params)

    def tallies(self, params: Mapping[str, Any]) -> list[Told]:
        """What each module here tells the global view (`ModuleSpec.tally`), as the tenants module
        asks it, which alone does: with recording off. For the gateway. With `busy` in `params`
        those alone are asked that say when the level's owner is busy."""
        return [
            Told(
                spec.name,
                spec.tally,
                self._dispatch(
                    spec.tally.operation,
                    None,
                    caller=GATEWAY_MODULE,
                    parent_run_id=None,
                    from_cli=False,
                    raw=dict(params),
                    quiet=True,
                ),
            )
            for spec in self.modules()
            if spec.tally is not None and (spec.tally.busy or not params.get("busy"))
        ]

    def _reaching(self) -> _Frame | None:
        """This thread's call, when it is one of the module that may reach another level."""
        frame = self._frame.get()
        return frame if frame is not None and frame.module == GATEWAY_MODULE else None

    def _preflight_there(self, operation: str, *, dry_run: bool) -> type[Handler]:
        """The handler class of an operation another level is to run: every level has the same."""
        cls = self.handler_for(operation)
        if cls.child_only:
            raise _child_only(cls)
        if dry_run and all(f.name != "dry_run" for f in dataclasses.fields(cls.params_cls)):
            raise no_dry_run(operation)
        return cls

    @finishes  # Ctrl-C waits, so that a run that starts ends in history; what it runs it stops
    def _recorded_here(
        self,
        frame: _Frame,
        level: str,
        cls: type[Handler],
        params: Params,
        run: Callable[[], ExecutionResult],
    ) -> ExecutionResult:
        """What `run` gives at `level`, kept in this history too: as a child of `frame`'s run,
        under an id of its own. The log is the outermost run's here, and that level's there."""
        run_id = new_id()
        capture = frame.capture if frame.capture is not None else Capture(0)
        capture.add_secrets(secret_values(params))
        start = RunStart(
            run_id=run_id,
            operation=cls.name,
            module=cls.module,
            safety_tier=cls.safety_tier,
            caller=frame.module,
            parent_run_id=frame.recorded[-1] if frame.recorded else None,
            tenant=level,
            level="personal" if level == PERSONAL else "tenant",
            environment=None,
            session_id=self.session_id,
            params=sanitize(params, scrub=capture.scrubber.scrub),
            started_at=_now(),
            opener=self._opener,
        )
        note = self._began(start)
        try:
            result = dataclasses.replace(run(), run_id=run_id)
        except BaseException as exc:  # Ctrl-C, SIGTERM
            reason = type(exc).__name__
            self._record("cancelled", lambda: self._store.cancelled(run_id, reason))
            raise
        kept = _for_history(result, cls.history_keys, capture.scrubber.scrub)
        return _noted(result, self._finish(kept, None) or note)

    def _child(
        self,
        context: HandlerContext,
        caller: str | None,
        operation: str,
        value: Any,
        params: dict[str, Any],
        *,
        quiet: bool = False,
        kept_days: Collection[str] = (),
        ended: list[ExecutionResult] | None = None,
    ) -> ExecutionResult:
        """Run a child call as `caller`, if `context` is one this Dispatcher gave out.
        DISPATCH_IN_TRANSACTION, raised so that no caller takes it for a failed child, while its
        thread holds a catalog's lock."""
        if not self._gave(context):
            return _failed(new_id(), operation, _not_a_handler_context(context.module))
        own = self._frame.get()
        self._refuse_in_transaction(context, own, operation)
        try:  # a thread the handler started has no call of its own: it acts in its module's
            frame = self._frame_of(context)
        except HandlerError as exc:
            return _failed(new_id(), operation, exc)
        token = self._frame.set(frame)
        try:
            with contextlib.nullcontext() if own is not None else _caught(frame, joined=True):
                result = self._dispatch(
                    operation,
                    value,
                    caller=caller,
                    parent_run_id=self._parent_run(),
                    from_cli=False,
                    raw=params,
                    quiet=quiet,
                    kept_days=kept_days,
                    ended=ended,
                )
            if result.warnings and frame is not None and self.handler_for(operation).warns_caller:
                frame.notes.extend(result.warnings)
            return result
        finally:
            self._frame.reset(token)

    def _refuse_in_transaction(
        self, context: HandlerContext, own: _Frame | None, operation: str
    ) -> None:
        """DISPATCH_IN_TRANSACTION, raised, while this thread holds a catalog's lock."""
        held = held_catalog()
        if held is not None:
            by = own.operation if own is not None else ""
            raise _in_transaction(
                by or f"the {context.module} module",
                operation if operation in self._ops else "another operation",  # any text at all
                held,
            )

    def _outcome(
        self,
        cls: type[Handler],
        request: Request,
        handed_by: HandedBy | None = None,
        at_once: bool = True,
    ) -> ExecutionResult:
        """The result of running the request, a failure included; the end of a planned call
        written (`_end`), whatever ended it."""
        run_id, operation = request.run_id, request.operation
        frame = self._frame.get()
        assert frame is not None  # `_dispatch` runs every call in one
        notes = frame.notes
        ending = Ending()  # what its plan says its end is told, when it says so
        if cls.ends_with is not None:
            ending.begin = functools.partial(self._begin, cls, request, ending, notes)
        try:
            run = interruptible(self._run) if at_once else self._run
            outcome = run(cls, request, notes, ending)
            if not isinstance(outcome, Outcome):
                raise TypeError("on_handle must return an Outcome")
            if isinstance(outcome.value, HandOff):  # before its run ends: its bug, its failure
                refuse_hand_off(cls, handed_by)
                refuse_target(cls, self.handler_for(outcome.value.operation))
            result = _result(run_id, operation, outcome)  # refuses a status it does not know
        except HandlerError as exc:
            result = _failed(run_id, operation, exc)
        except Exception as exc:  # a bug in a handler: report the type only
            result = ExecutionResult.failed(
                run_id, operation, unexpected_error(run_id, operation, exc)
            )
        except BaseException:  # Ctrl-C, SIGTERM
            self._end(cls, request, ending, None)
            raise
        if notes:
            result = dataclasses.replace(result, warnings=(*result.warnings, *notes))
        result = _of_the_call(result, cls)
        frame.telling.cancelled = ending.cancelled
        return _noted(result, *self._end(cls, request, ending, result))

    def _begin(
        self, cls: type[Handler], request: Request, ending: Ending, notes: list[Issue]
    ) -> None:
        """Tell the operation `cls` ends with that the call began, as its plan says what that is
        told (`Planner.at_end`): from here on a call whose process is killed is known to it. A
        problem doing so is one of the call's `notes`, and the call goes on: its end is written
        all the same."""
        assert ending.params is not None  # it is known: that is what calls this
        done = self._tell(cls, request.run_id, ending.params, RUNNING, None)
        notes.extend(done.warnings)
        if not done.ok:
            notes.append(
                Issue(
                    "START_NOT_RECORDED",
                    f"{cls.ends_with} did not write that {cls.name} began ({_codes(done)})",
                    f"The call goes on, and its end is written as any other's. Its own record is "
                    f"there: toft runs show {request.run_id}.",
                )
            )

    def _end(
        self,
        cls: type[Handler],
        request: Request,
        ending: Ending,
        result: ExecutionResult | None,
    ) -> Sequence[Issue]:
        """Tell the operation `cls` ends with how the call ended, once, when its plan said to:
        with `result` as JSON, its texts redacted with the call's secrets (None: it was stopped).
        A problem doing so, as a warning: the call did what it did."""
        if cls.ends_with is None or ending.params is None:
            return ()
        given, status = None, "cancelled"
        if result is not None and not ending.cancelled:  # a cancelled job's says only that
            frame = self._frame.get()
            scrub = frame.scrub if frame is not None else Scrubber().scrub
            given = scrubbed_result(result.to_dict(), scrub, cls.result_names)
            status = result.status.value
        given = with_progress(given, ending.progress)
        return self._tell_end(cls, request.run_id, ending.params, status, given)

    def _tell_end(
        self, cls: type[Handler], run_id: str, params: Mapping[str, Any], status: str, given: Any
    ) -> Sequence[Issue]:
        """Tell the operation `cls` ends with how run `run_id` ended; a problem as a warning."""
        done = self._tell(cls, run_id, params, status, given)
        frame = self._frame.get()
        assert frame is not None  # the call's own: this is its end
        if told_whole(done):
            return done.warnings
        frame.telling.whole = False
        if done.ok:
            return done.warnings
        again = "This session's next call tells it again. " if frame.telling.after else ""
        return (
            Issue(
                "END_NOT_RECORDED",
                f"{cls.name} ran, but {cls.ends_with} did not write how it ended ({_codes(done)})",
                f"{again}What the run did stands, and so does its own record: toft runs show "
                f"{run_id}. `toft doctor` looks at the tenant's catalogs.",
            ),
        )

    def _tell(
        self, cls: type[Handler], run_id: str, params: Mapping[str, Any], status: str, value: Any
    ) -> ExecutionResult:
        """Run the operation `cls` ends with: what the call's plan gave for it, the run, its
        `status` and a value. Ctrl-C waits for it and for the calls it makes (`unbroken`): one that
        is told half an end is never told the rest."""
        assert cls.ends_with is not None
        return unbroken(self._dispatch)(
            cls.ends_with,
            value,
            caller=cls.module,
            parent_run_id=run_id,
            from_cli=False,
            raw={**params, "run": run_id, "status": status},
            at_once=False,
        )

    def _run_planned(
        self, cls: type[Handler], request: Request, notes: list[Issue], ending: Ending
    ) -> Outcome:
        """Run a call in main as its plan says (`Handler.planned_in_main`): plan it, make its
        temp scope, then run its handler with nothing granted but what the plan named. One whose
        plan says that it is a job (`Planner.as_job`) goes to the executor instead."""
        context = self._context(cls.module)
        planner = Planner(
            context,
            contexts=self._context,
            run_id=request.run_id,
            temp_scope=None,  # made once the plan stands: a call it refuses makes none
            at=self.call_time(),
            dry_run=getattr(request.params, "dry_run", False) is True,
            ending=ending,
            notes=notes,
        )
        plan = planner.plan(cls, request.params)
        if plan.as_job:
            call = RuntimeCall(
                request, cls, dict(self._configs), planner, ending, self._left_for_the_end()
            )
            return self._executor_for_call(cls).execute(call)
        handler = self._acquire(cls, notes)  # its start is no part of the call
        with own_temp(context, request) as temp:
            folder = str(temp.folder.placed().folder)
            bounds = Grants.from_plan(plan, cls.name, request.caller, folder)
            outcome = self._held_to(bounds, handler, request)
        notes.extend(temp.left)
        return outcome

    @finishes  # so that Ctrl-C leaves no frame of a call that is over, which would hold the next
    def _held_to(self, bounds: Grants, handler: Handler, request: Request) -> Outcome:
        """Run `handler` with nothing granted but what `bounds` names. Ctrl-C stops the handler
        at once, and waits for the rest."""
        frame = self._frame.get()
        assert frame is not None  # `_dispatch` runs every call in one
        with self._in(handler.module, dataclasses.replace(frame, bounds=bounds)):
            planned = dataclasses.replace(request, planned=bounds.planned)
            return interruptible(handler.handle)(planned)

    def _run(
        self, cls: type[Handler], request: Request, notes: list[Issue], ending: Ending
    ) -> Outcome:
        if cls.planned_in_main and not self._rules.in_runtime:
            return self._run_planned(cls, request, notes, ending)
        if cls.runs_in == "runtime" and not self._rules.in_runtime:
            self._refuse_interrupted()
            after = self._left_for_the_end()
            configs = dict(self._configs)
            call = RuntimeCall(request, cls, configs, ending=ending, after_end=after)
            outcome = self._executor_for_call(cls).execute(call)
            opened = cls.returns is Returns.CURSOR
            return _cursor_outcome(outcome, request.run_id) if opened else outcome
        if cls.returns is Returns.CURSOR and not self._rules.in_runtime:
            return self._open_held(cls, request, notes)
        return self._acquire(cls, notes).handle(request)

    def _left_for_the_end(self) -> list[AfterEnd]:
        """What the executor leaves for the end of the call in progress (`_after_end`)."""
        frame = self._frame.get()
        assert frame is not None  # `_dispatch` runs every call in one
        return frame.telling.after

    def _open_held(self, cls: type[Handler], request: Request, notes: list[Issue]) -> Outcome:
        """fetch_many of a source that runs in main, called here: main holds the cursor
        (`HeldCursor`) and serves its steps from memory; its run keeps it once the call is
        done. The cursor gets a handler of its own, as a ticket gets a runtime of its own, so
        cursors open at once each keep their source's state; it is shut down with the
        cursor."""
        handler = cls()
        try:
            self._init(handler)
            outcome = handler.handle(request)
        except BaseException:  # its init or its source failed: nothing is held
            notes.extend(_shut_down(handler))
            raise
        if not isinstance(outcome.value, SourceCursor):  # it failed before its source opened
            notes.extend(_shut_down(handler))
            if isinstance(outcome.value, HandOff):  # the call it hands off to has the cursor
                return outcome
            return _cursor_outcome(outcome, request.run_id)
        held = HeldCursor(request.run_id, outcome, shut_down=lambda: _shut_down(handler))
        try:
            opened = held.opening()
        except BaseException:  # a bug or Ctrl-C closing a cursor done at once
            held.abandon()
            raise
        if opened.cursor is not None:
            with self._lock:
                self._opening[request.run_id] = held
        return _cursor_outcome(opened, request.run_id)

    def _executor_for_call(self, cls: type[Handler]) -> Executor:
        """The executor for a call of `cls`, built on the first runtime call from its own module's
        context."""
        with self._lock:
            self._check_open()
            if self._executor is None:
                module = self.executor_module()
                if module is None:  # the preflight knows of no call its plan makes a job
                    raise no_executor(cls)
                self._executor = self._specs[module].executor(self._context(module))
            return self._executor

    def _gave(self, context: HandlerContext) -> bool:
        """Whether `context` is the one this Dispatcher gave its module."""
        with self._lock:
            return self._contexts.get(context.module) is context

    def _context(self, module: str) -> HandlerContext:
        """The context that dispatches as `module`, made on first use: one per module, so
        planning many calls keeps no more of them. Never handed out but to that module's own
        handlers, its executor and a planner acting for it: it could act as the module.
        UNKNOWN_MODULE, with a close name, for a module that is not registered."""
        with self._lock:
            context = self._contexts.get(module)
            if context is not None:
                return context
            spec = self._specs.get(module)
            if spec is None:
                raise _unknown_module(module, sorted(self._specs))
            config = self._configs.get(module)
            if config is None:
                config = spec.config_cls()
            context = HandlerContext(self.tenant, config, module, self)
            self._contexts[module] = context
            return context

    def _check_open(self) -> None:
        if self._closed:
            raise _internal(
                "DISPATCHER_CLOSED",
                "this Dispatcher has been closed",
                "Open a new session: toft.init().",
            )

    def _preflight(self, operation: str, depth: int, caller: str | None) -> type[Handler]:
        """The handler class of `operation`, once nothing refuses the call before it runs."""
        refused = self._rules.unknown(caller, operation) if operation not in self._ops else None
        if refused is not None:  # in a runtime: NOT_GRANTED, never UNKNOWN_OPERATION
            raise refused
        cls = self.handler_for(operation)
        self.refuse_by_tenant(cls)
        if depth > MAX_DEPTH:
            raise _internal(
                "DISPATCH_TOO_DEEP",
                f"{operation}: child dispatch nested deeper than {MAX_DEPTH}",
                "An operation probably calls itself in a cycle: look at its child dispatches.",
            )
        here = self._rules.in_runtime
        if cls.runs_in == "runtime" and not here and self.executor_module() is None:
            raise no_executor(cls)
        return cls

    def _unknown(self, operation: str) -> HandlerError:
        refused = self._rules.unknown(None, operation)
        if refused is not None:  # a runtime has only what the ticket needs
            return refused
        if moved := moved_hint(operation):
            return _unknown_operation(operation, moved)
        module = operation.split(".")[0]
        names = sorted(self._ops)
        ops = [n for n in names if n.split(".")[0] == module]
        # within the module first, then over every full name (`echo` finds `a.echo`)
        near = did_you_mean(operation, ops) or did_you_mean(operation, names)
        modules = sorted({n.split(".")[0] for n in names} | set(self._specs))
        listing = (
            f"Operations in `{module}`: {', '.join(ops)}."
            if ops
            else f"Modules: {', '.join(modules) or '(none registered)'}."
        )
        return _unknown_operation(operation, f"{near} {listing}".lstrip())

    def _acquire(self, cls: type[Handler], notes: list[Issue]) -> Handler:
        """The handler of `cls`, started on its first call. A failed init is retried on the
        next call with a new handler, after the failed one is shut down; a failure of that
        shutdown goes into `notes`, for the call's result."""
        # One lock is held during on_init, so a slow init holds up other threads' calls.
        with self._lock:
            self._check_open()  # close() may have run since the preflight
            handler = self._ready.get(cls.name)
            if handler is not None:
                return handler
            failed = self._failed_inits.pop(cls.name, None)
            if failed is not None:
                self._started.remove(failed)
                notes.extend(_shut_down(failed))
            handler = cls()
            self._started.append(handler)
            try:
                self._init(handler)
            except HandlerError:
                self._failed_inits[cls.name] = handler
                raise
            self._ready[cls.name] = handler
            return handler

    def _init(self, handler: Handler) -> None:
        """Start `handler` (its `on_init`): a bug there is HANDLER_INIT_FAILED, and no bug when an
        update changed toft's code under it."""
        try:
            handler.init(self._context(handler.module))
        except HandlerError:
            raise
        except Exception as exc:  # its message may hold what it failed to open
            print_where(exc, f"{handler.name} (starting it)")
            raise updated(exc, handler.name) or _internal(
                "HANDLER_INIT_FAILED",
                f"{type(exc).__name__} while starting {handler.name}",
                "Run `toft doctor` to see whether the module's config and drivers work, "
                "then try again.",
            ) from None

    def _began(self, start: RunStart) -> Issue | None:
        """Record that a run started, and tell who asked to be told (`runs_told`)."""
        note = self._record("started", lambda: self._store.started(start))
        tell = _telling.get()
        if tell is not None and note is None and not isinstance(self._store, NullRunStore):
            tell(start)
        return note

    def _began_there(self, note: Issue | None, cls: type[Handler], start: RunStart) -> Issue | None:
        """`note`, why a run could not begin in history. A restore puts a history there, of a level
        that had none or a damaged one: then its run begins in that, before its end is written."""
        return note if note is None or not cls.level_may_be_gone else self._began(start)

    def _record(self, event: str, write: Callable[[], None]) -> Issue | None:
        """Write one run event (`event` names it in the log); a failure becomes a note on
        the result, never an error."""
        try:
            write()
            return None
        except Exception as exc:  # run history must never break the run itself
            why = exc.code if isinstance(exc, HandlerError) else type(exc).__name__
            logger.warning("run history: %s failed (%s)", event, why)
            hint = (
                exc.hint
                if isinstance(exc, HandlerError) and exc.code in SAYS_MORE
                else "Another toft process is writing the run history; later runs are recorded "
                "once it is free (see them with: toft runs list)."
                if why == "CATALOG_BUSY"
                else "Free some disk space or fix the permissions of the tenant's catalogs "
                "folder; `toft doctor` looks at the run history too."
            )
            return Issue(
                "RUN_NOT_RECORDED",
                f"the operation ran, but its run history was not saved ({why})",
                hint,
            )

    def record_imported(
        self, context: HandlerContext, run_id: str, records: Sequence[Mapping[str, Any]]
    ) -> list[Issue]:
        """Take the runtime result of run `run_id`, the call `context` acts in, and record
        the runs the runtime ran for it, as if they had run in main: each under the run it
        names when that is one of `records`, else under the call's run, with main's tenant,
        level, environment and session, and the runtime's times kept within the call's own
        (from its start to now). The runtime sanitized them; main scrubs them again with the
        call's secrets, but for the names of the operation's own params, and keeps of each result
        only what history keeps of its operation's.

        Only the executor's module may (NOT_EXECUTOR for any other), for the call in
        progress (TICKET_MISMATCH for another), once: a second time is RESULT_APPLIED, so one
        envelope's effects are never applied twice. A record that is not one toft's worker
        writes is a RUN_RECORD_INVALID note, and one the store cannot keep RUN_NOT_RECORDED."""
        holder = self.executor_module()
        if context.module != holder:
            raise _not_executor(context.module, "runs", holder)
        if not self._gave(context):
            raise _not_a_handler_context(context.module)
        frame = self._frame_of(context)
        if frame is None or frame.runs[-1:] != (run_id,):
            raise _not_this_call(run_id)
        with self._lock:
            if run_id in frame.applied:
                raise _applied(run_id)
            frame.applied.add(run_id)
        parent = frame.recorded[-1] if frame.recorded else None
        window = (frame.started, _now())
        ids = {r.get("run_id") for r in records}
        notes: list[Issue] = []
        for record in records:
            try:
                run = self._imported(record, ids, parent, frame.scrub, window, frame.tenant)
            except HandlerError as exc:
                note: Issue | None = Issue.from_error(exc)
            else:
                note = self._record("imported", lambda r=run: self._keep(r))
            if note is not None and note not in notes:
                notes.append(note)
        return notes

    def finish_job(
        self, context: HandlerContext, job: FinishedJob, collect: Callable[[], Outcome]
    ) -> tuple[ExecutionResult, bool]:
        """Finish the run of a job whose main is gone, in this session: `collect()` applies
        its result inside a frame for its run (so `record_imported` takes it, once, and its
        effects are that run's children), then the run ends in history, with the job's log
        (`job.log`, read whole: redacted, then cut) as its log and `job.placement` among its
        history keys. The operation its own ends with is told of it, as main would have told
        it (`job.at_end`). A HandlerError of `collect` fails the run with it. Beside the result:
        whether all that keeps how a run ended was told. What was told already stays as it is, so
        this may be done again. Only the executor's module may (NOT_EXECUTOR for any other)."""
        holder = self.executor_module()
        if context.module != holder:
            raise _not_executor(context.module, "jobs", holder)
        if not self._gave(context):
            raise _not_a_handler_context(context.module)
        capture = Capture(self._store.max_log_bytes)
        if capture.keeps_log:
            for piece in job.log:
                capture.write(piece)
        module = context.module  # never the owner's call: what it applies, a job asked for
        frame = _Frame(
            (job.run_id,), (job.run_id,), capture, module, module,
            owns_log=True, started=job.started, tenant=job.tenant,
        )  # fmt: skip
        try:
            with self._in(context.module, frame):
                outcome = collect()
        except HandlerError as exc:
            outcome = Outcome(Status.FAILED, errors=(Issue.from_error(exc),))
        placed = dataclasses.replace(outcome, placement=job.placement)
        result = _result(job.run_id, job.operation, placed)
        cls = self._ops.get(job.operation)
        if cls is not None and cls.ends_with is not None and job.at_end is not None:
            given = scrubbed_result(result.to_dict(), frame.scrub, cls.result_names)
            given = with_progress(given, job.progress)
            with self._in(cls.module, frame):
                told = self._tell_end(cls, job.run_id, job.at_end, result.status.value, given)
            result = _noted(result, *told)
        keys, names = (cls.history_keys, cls.result_names) if cls else ((), ())
        note = self._finished(result, keys, frame, names)
        return _noted(result, note), frame.telling.whole

    @finishes
    def _keep(self, run: _ImportedRun) -> None:
        """Record one run a runtime sent back (`record_imported`)."""
        self._store.started(run.start)
        if run.result is None:  # it never finished in the runtime (stopped there)
            self._store.cancelled(run.start.run_id, run.reason, at=run.finished_at)
        else:
            self._store.finished(run.result, at=run.finished_at)

    def _imported(
        self,
        record: Mapping[str, Any],
        ids: Collection[Any],
        parent: str | None,
        scrub: Scrub,
        window: tuple[datetime | None, datetime],
        called_at: str | None = None,
    ) -> _ImportedRun:
        """One run of `record_imported`, read: RUN_RECORD_INVALID when the record is not one
        toft's worker writes (a field missing or of another type, a result of another run).
        Its times are kept within `window` (from the call's start to now). `called_at`: the
        level of a finished job's call, which may have read personal; None: this Dispatcher's."""
        if not isinstance(record, Mapping):
            raise _record_invalid("it is not a record")
        operation = _text(record, "operation")
        run_id = _text(record, "run_id")
        cls = self._ops.get(operation)
        named = record.get("parent_run_id")
        caller = record.get("caller")
        params = record.get("params")
        if not isinstance(params, Mapping):
            raise _record_invalid("its params are not a mapping")
        began = _clamped(_time(record, "started_at"), *window)
        ended = window[1] if record.get("finished_at") is None else _time(record, "finished_at")
        tenant = self.tenant
        name = called_at or (tenant.name if tenant else None)
        own = [f.name for f in dataclasses.fields(cls.params_cls)] if cls else ()
        start = RunStart(
            run_id=run_id,
            operation=operation,
            module=cls.module if cls else _text(record, "module"),
            safety_tier=cls.safety_tier if cls else _text(record, "safety_tier"),
            caller=None if caller is None else _text(record, "caller"),
            parent_run_id=named if named in ids else parent,
            tenant=name,
            level=_level_of(name),
            environment=tenant.environment if tenant else None,
            session_id=self.session_id,
            params=scrubbed_params(params, scrub, own),
            started_at=began,
            opener=self._opener,
        )
        finished_at = max(_clamped(ended, *window), began)
        sent = record.get("result")
        if sent is None:
            reason = record.get("reason")
            return _ImportedRun(
                start, None, reason if isinstance(reason, str) else "unfinished", finished_at
            )
        try:  # scrubbed once, as history keeps it (`_for_history`)
            result = ExecutionResult.from_dict(scrubbed_json(sent, None), "a runtime's run")
        except (HandlerError, TypeError, ValueError, KeyError, AttributeError):
            raise _record_invalid("its result is not a result") from None
        if (result.run_id, result.operation) != (run_id, operation):
            raise _record_invalid("it holds the result of another run")
        keys, names = (cls.history_keys, cls.result_names) if cls else ((), ())
        return _ImportedRun(start, _for_history(result, keys, scrub, names), "", finished_at)

    def _finish(
        self, result: ExecutionResult, log: RunLog | None, *, cancelled: bool = False
    ) -> Issue | None:
        """Record the end of the run of `result`; `cancelled`: that of a job that was, which whoever
        cancelled it may be gone too soon to tell."""

        def write() -> None:
            if cancelled:
                more = {"report": result.to_dict()["report"], "warnings": result.warnings}
                self._store.cancelled(result.run_id, CANCELLED_JOB, log=log, **more)
            else:
                self._store.finished(result, log=log)

        event = "cancelled" if cancelled else "finished"
        # once more: a short lock should not leave the run `running`
        return self._record(event, write) and self._record(event, write)

    def ticket_secrets(self) -> frozenset[str]:
        """Inside a runtime, every secret the ticket's own call has met: its secret params and
        those of the calls it was planned to make, the secret answers it read, what its handlers
        marked. `TicketRun` scrubs them from
        everything it sends back to main. None before the call."""
        capture = self._ticket_capture
        return frozenset() if capture is None else capture.secrets

    # -- cursors ----------------------------------------------------------------------

    def next_batch(self, cursor_id: str, size: int | None = None) -> ExecutionResult:
        """The next batch of open cursor `cursor_id` (its fetch_many run's id): up to `size`
        rows, default the cursor's own size, in `value`. No run of its own: the batch that
        empties the cursor closes it and finishes its run. CURSOR_NOT_FOUND for an id with no
        open cursor; a size under 1 is INVALID_PARAMS, and the cursor stays open. Never
        raises a HandlerError."""
        self.close_released()
        return self._cursor_step(cursor_id, size, close=False)

    def close_cursor(self, cursor_id: str) -> ExecutionResult:
        """Close open cursor `cursor_id`: its source is cancelled, its effects applied and
        its run finished. CURSOR_NOT_FOUND for an id with no open cursor. Never raises a
        HandlerError."""
        self.close_released()
        return self._cursor_step(cursor_id, None, close=True)

    def release_cursor(self, cursor_id: str, reason: Issue | None = None) -> None:
        """A cursor's owner dropped it, or its executor ended it (`reason`, why: an idle
        cursor): close it at the next safe point. Only queues the id, so it is safe in a
        finalizer, which can run in the middle of anything (the cyclic garbage collector) and
        on any thread, and on an executor's own thread. An id with no open cursor is let go
        there; once one that was open is closed, a later step on it gets `reason`."""
        self._cursors.release(cursor_id, reason)

    def interrupt(self) -> None:
        """End, from any thread, the runtime call, the cursor step or the DuckDB query in main
        (`toft.core.sql.Stoppable`) that waits in another one, as a Ctrl-C ends one in the main
        thread: its worker or its query is stopped, its run is cancelled, and KeyboardInterrupt is
        raised where it waits. No signal reaches a thread, and `runs.cancel` ends jobs only. For
        good: each later runtime call, step and query ends so too, so it can't come too early.
        Whatever else runs in main goes on to its next query or its end: a table read with no SQL,
        a commit, what is `unbroken`. The cursors still open then are dropped as this Dispatcher
        closes them, and nothing is raised for it: nobody pressed Ctrl-C there."""
        self.interrupted.set()

    def _refuse_interrupted(self) -> None:
        if self.interrupted.is_set():
            raise KeyboardInterrupt

    def has_cursor(self, cursor_id: str) -> bool:
        """Whether cursor `cursor_id` is open here."""
        return self._cursors.get(cursor_id) is not None

    def close_released(self) -> None:
        """A safe point: close the cursors released since the last one, and let the executor
        give back what released values and batches held (their temp scopes, their files).
        What their closes reported is logged (codes and safe messages): nobody waits for it."""
        if (executor := self._executor) is not None:
            executor.drain()
        self._release_idle()
        for cursor_id, issue in self._close_released():
            logger.warning(
                "dropped cursor %s closed with %s: %s; see: toft runs show %s",
                cursor_id,
                issue.code,
                issue.message,
                cursor_id,
            )

    def close_cursors(self) -> list[Issue]:
        """Close every open cursor now, released ones first: their effects are applied and
        their runs finished (a session closing, before its temp scopes go). What their
        closes reported, errors and warnings. `close()` does this first."""
        if self._cursors.in_runtime:  # a runtime's cursors are its ticket's to close
            return []
        problems = [issue for _, issue in self._close_released()]
        interrupted: BaseException | None = None
        for cursor_id in self._cursors.ids():
            try:
                closed = self._close_open(cursor_id)
            except BaseException as exc:  # Ctrl-C: still close the rest, then re-raise
                interrupted = interrupted or exc
                continue
            if closed is not None:
                problems += (*closed.errors, *closed.warnings)
        if interrupted is not None:
            raise interrupted
        return problems

    @contextlib.contextmanager
    def serving_cursor(self, cursor_id: str) -> Iterator[None]:
        """Run the block as a step of cursor `cursor_id`, which a ticket's call left open in
        this runtime (`TicketRun`): inside that call, so what its source calls is that
        call's child, under the ticket's grants, and what it marks secret is that call's.
        CURSOR_NOT_FOUND when no call here left it open."""
        cursor = self._cursors.get(cursor_id)
        if cursor is None:
            raise cursor_not_found(cursor_id)
        with self._in(cursor.module, cursor.frame), _caught(cursor.frame):
            yield

    def _keep_if_open(
        self, cls: type[Handler], result: ExecutionResult, frame: _Frame, *, recorded: bool
    ) -> bool:
        """Keep the frame of a call that left its cursor open: in main, its run, to finish
        when the cursor closes; in a runtime, the ticket's call, whose cursor's next steps
        run in it (`serving_cursor`). Whether main keeps the run."""
        if cls.returns is not Returns.CURSOR:
            return False
        in_runtime = self._cursors.in_runtime
        if in_runtime:
            opened = result.status is not Status.FAILED  # its value is the source's cursor
        else:
            opened = result.report.get("done") is False
        with self._lock:
            held = self._opening.pop(result.run_id, None)
        if held is not None and not opened:  # its call failed after the source opened
            held.abandon()
            held = None
        if opened:
            run = _CursorRun(cls.name, cls.module, cls.history_keys, frame, recorded, held)
            self._cursors.keep(result.run_id, run)
        return opened and not in_runtime

    def _release_idle(self) -> None:
        """Queue to close the cursors main holds that got no request for their idle time,
        each with why: closed at this safe point, as a runtime's idle cursor is."""
        now = time.monotonic()
        for cursor_id in self._cursors.ids():
            cursor = self._cursors.get(cursor_id)
            held = cursor.held if cursor is not None else None
            reason = held.idle_reason(now) if held is not None else None
            if reason is not None:
                self._cursors.release(cursor_id, reason)

    def _close_released(self) -> list[tuple[str, Issue]]:
        problems: list[tuple[str, Issue]] = []
        for cursor_id, reason in self._cursors.released():
            closed = self._close_open(cursor_id)
            if closed is not None:  # still open: not closed by its last batch, nor its owner
                problems += [(cursor_id, i) for i in (*closed.errors, *closed.warnings)]
                if reason is not None:
                    self._cursors.ended(cursor_id, reason)
        return problems

    @finishes
    def _close_open(self, cursor_id: str) -> ExecutionResult | None:
        """Close the cursor if it is still open: what its close gave, or None when it was
        not open, or was dropped as `interrupt` asks."""
        cursor = self._cursors.take(cursor_id)  # at once: no second close finishes its run
        if cursor is None:
            return None
        try:
            return self._step(cursor_id, cursor, None, close=True)
        except KeyboardInterrupt:
            if not self.interrupted.is_set():
                raise
            return None

    @finishes
    def _cursor_step(self, cursor_id: str, size: int | None, *, close: bool) -> ExecutionResult:
        step = "close_cursor" if close else "next_batch"
        # a close takes the cursor at once: no second close finishes its run
        cursor = self._cursors.take(cursor_id) if close else self._cursors.get(cursor_id)
        if cursor is None:
            why = self._cursors.why_ended(cursor_id)
            if why is not None:  # its executor ended it, and said why
                return ExecutionResult.failed(cursor_id, step, why)
            return failed_result(step, cursor_not_found(cursor_id))
        if size is not None and (type(size) is not int or size < 1):
            refused = HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"{step}: `size` must be a whole number of 1 or more",
                "Pass size=1 or more, or leave it out for the cursor's own size.",
            )
            return _failed(cursor_id, cursor.operation, refused)
        return self._step(cursor_id, cursor, size, close=close)

    def _step(
        self, cursor_id: str, cursor: _CursorRun, size: int | None, *, close: bool
    ) -> ExecutionResult:
        """One step of an open cursor, inside its run: the executor's batch, or its close. A
        close has taken the cursor out of the open ones already, so no second close
        finishes its run; Ctrl-C leaves it cancelled, its effects dropped."""
        frame = cursor.frame
        try:
            with self._in(cursor.module, frame), _caught(frame):
                outcome = self._executor_step(cursor_id, cursor, size, close=close)
            result = _result(cursor_id, cursor.operation, _cursor_outcome(outcome, cursor_id))
            if outcome.cursor is not None and not close:  # a batch: the cursor stays open
                return result
            # the batch closed it; a close that took it meanwhile finishes it
            if not close and self._cursors.take(cursor_id) is None:
                return result
            if not cursor.recorded:
                return result
            note = self._finished(result, cursor.history_keys, frame)
        except BaseException as exc:  # Ctrl-C, SIGTERM: the executor abandoned the cursor
            self._cursors.take(cursor_id)
            self._cancelled(cursor_id, frame, exc, recorded=cursor.recorded)
            if cursor.held is not None:  # the press may have come before the step began
                interruptible(cursor.held.abandon)()
            raise
        return _noted(result, note)

    @interruptible
    def _executor_step(
        self, cursor_id: str, cursor: _CursorRun, size: int | None, *, close: bool
    ) -> Outcome:
        """One step in the executor, or here for a cursor main holds; a failure ends the
        cursor, failed."""
        executor = self._executor
        try:
            if cursor.held is not None:
                self._refuse_interrupted()  # an executor does this itself, and lets go of its own
                return _held_step(cursor.held, size, close=close)
            if executor is None:  # only a cursor opened through it is ever open
                raise cursor_not_found(cursor_id)
            if close:
                return executor.close_cursor(cursor_id)
            return executor.next_batch(cursor_id, size)
        except HandlerError as exc:
            return Outcome(Status.FAILED, errors=(Issue.from_error(exc),))
        except Exception as exc:  # a bug in the executor: report the type only
            return Outcome(
                Status.FAILED, errors=(unexpected_error(cursor_id, cursor.operation, exc),)
            )

    # -- shutdown ---------------------------------------------------------------------

    def close(self) -> list[Issue]:
        """Close the open cursors (their effects applied, their runs finished), then the
        executor, then shut down every started handler, newest first. Idempotent; returns
        problems."""
        problems: list[Issue] = []
        interrupted: BaseException | None = None
        try:  # while still open: closing a cursor applies its effects through here
            problems += self.close_cursors()
        except BaseException as exc:  # Ctrl-C: still close the rest, then re-raise
            interrupted = exc
        with self._lock:
            self._closed = True
            executor, self._executor = self._executor, None
            handlers, self._started = self._started[::-1], []
            self._ready.clear()
            self._failed_inits.clear()
            self._contexts.clear()
        # left by a close that Ctrl-C stopped: the executor drops its own, main its sources
        for left in self._cursors.clear():
            if left.held is not None:
                left.held.abandon()
        if executor is not None:
            try:
                executor.close()
            except Exception as exc:
                problems.append(
                    Issue(
                        "SHUTDOWN_FAILED",
                        f"executor: {type(exc).__name__} during shutdown",
                        "Runtime processes may still run; restart the process if they stay.",
                        ErrorCategory.INTERNAL,
                    )
                )
            except BaseException as exc:  # Ctrl-C: still shut down the handlers, then re-raise
                interrupted = interrupted or exc
        for h in handlers:
            try:
                problems.extend(_shut_down(h))
            except BaseException as exc:  # Ctrl-C: still shut down the rest, then re-raise
                interrupted = interrupted or exc
        if interrupted is not None:
            raise interrupted
        return problems

    def __enter__(self) -> Dispatcher:
        return self

    def __exit__(self, *exc_info: object) -> None:
        for issue in self.close():
            logger.warning("%s: %s", issue.code, issue.message)


# What a class declares never changes, and a session registers every handler of toft more than
# once: what is made of a class, and that it passed, is kept. A refusal is not: it is raised again.
@functools.cache
def _operation_info(handler: type[Handler]) -> OperationInfo:
    """The record of one handler class, as `Dispatcher.operations()` gives it."""
    first, _, rest = (handler.__doc__ or "").strip().partition("\n")
    return OperationInfo(
        name=handler.name,
        module=handler.module,
        safety_tier=handler.safety_tier,
        help=first.strip(),
        more_help=" ".join(rest.split()) if handler.full_help else "",
        handler=handler,
        needs_tenant=handler.needs_tenant,
        hidden=handler.hidden,
        child_only=handler.child_only,
        runs_in=handler.runs_in,
        tables={name: dict(columns) for name, columns in handler.tables.items()},
        returns=handler.returns,
        value_required=handler.value_required,
        needs_terminal=handler.needs_terminal,
        needs_level_alone=handler.needs_level_alone,
        asks_first=handler.asks_first,
        deletes_for_good=handler.deletes_for_good,
        persons_words=handler.persons_words,
        none_found=handler.none_found,
    )


def _unknown_operation(operation: str, hint: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND, "UNKNOWN_OPERATION", f"unknown operation {operation!r}", hint
    )


def tenant_archived(name: str, operation: str) -> HandlerError:
    """An archived tenant refuses `operation`, which could change it (any tier but S0)."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "TENANT_ARCHIVED",
        f"tenant {name!r} is archived; {operation} could change it",
        f"toft tenant unarchive {name}",
    )


def refuse_changes(tenant: Tenant, operation: str) -> None:
    """Refuse a change the Dispatcher's tier check does not see (an S0 operation that writes
    when asked, a doctor's `--repair`) where it refuses any other: PERSONAL_READ_ONLY in
    personal read from a tenant session, TENANT_ARCHIVED in an archived tenant."""
    if tenant.read_only:
        raise personal_read_only(tenant.name, operation)
    if tenant.archived:
        raise tenant_archived(tenant.name, operation)


def _child_only(cls: type[Handler]) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "CHILD_ONLY",
        f"{cls.name} is run by toft itself when it needs to, not called directly",
        f"Nothing to do here. See what you can run: toft {cls.module} --help",
    )


def _cursor_in_child(cls: type[Handler]) -> HandlerError:
    """A child call opens no cursor: nothing could ask for its next batch, or close it."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "CURSOR_IN_CHILD",
        f"{cls.name} opens a cursor, which only a top-level call keeps",
        f"In a child call, read every row with {cls.module}.fetch_all, or the first with "
        f"{cls.module}.fetch_one.",
    )


def _noted(result: ExecutionResult, *notes: Issue | None) -> ExecutionResult:
    """`result` with `notes` (each a problem recording its run) added to its warnings."""
    found = [note for note in notes if note is not None]
    return dataclasses.replace(result, warnings=(*result.warnings, *found)) if found else result


def told_whole(done: ExecutionResult) -> bool:
    """Whether the operation that a call ends with (`Handler.ends_with`) wrote all of that end:
    `done` is its result, whose report says `tell_again` when a part is left for later."""
    return done.ok and done.report.get("tell_again") is not True


def _codes(failed: ExecutionResult) -> str:
    """The code of each of its errors, once: what a warning says of it."""
    return ", ".join(dict.fromkeys(error.code for error in failed.errors))


def _granted(
    bounds: Grants, caller: str, operation: str, params: Params, value: Any
) -> tuple[Outcome | None, Mapping[str, str]]:
    """How a planned call's handler may make this one (`bounds`): answered as its plan heard
    it, or run here, once for a deferred write, with the ids its plan allocated. NOT_GRANTED, or
    VALUE_NOT_PLANNED for one with an in-process `value`: a plan names params alone."""
    call = call_of(caller, operation, params)
    kind, grant = bounds.find(call)
    if value is not None:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "VALUE_NOT_PLANNED",
            f"{operation} was given an in-process value, which this call's plan could not name",
            "Write the data into the call's temp scope (own_temp) and pass its path as a param, "
            "which the plan names.",
        )
    if kind == "answer":
        path = None if grant.path is None else answered_path(grant.path)
        return Outcome(report=to_json(grant.report), value=path), {}  # a copy of its own
    return None, bounds.use(call).ids if kind == "deferred" else {}


def _held_step(held: HeldCursor, size: int | None, *, close: bool) -> Outcome:
    """One step of a cursor main holds. A bug or Ctrl-C in it closes its source on the way
    out: the cursor ends with the step."""
    try:
        return held.close() if close else held.step(size)
    except BaseException:
        held.abandon()
        raise


def _cursor_outcome(outcome: Outcome, cursor_id: str) -> Outcome:
    """A cursor call's outcome with the cursor's id and whether it is done (closed)."""
    report = {**outcome.report, "cursor": cursor_id, "done": outcome.cursor is None}
    return dataclasses.replace(outcome, report=report)


def unexpected_error(run_id: str, operation: str, exc: BaseException) -> Issue:
    """A bug's error, safe to keep: the exception's type only (a driver's message can hold a
    connection string or a bound value). Where it happened goes to stderr when debugging.
    The worker gives one too, for what escapes a call or the worker itself. What the computer
    refuses is no bug, wherever the call met it: a path too long, a full disk, a held file; nor is
    an installed package that lost a file, or toft's own code that an update changed under it."""
    print_where(exc, f"{operation} (run {run_id})")
    if told := files.refused(exc, operation) or damaged(exc) or updated(exc, operation):
        return Issue.from_error(told)
    return Issue(
        "UNEXPECTED_ERROR",
        f"{type(exc).__name__} in {operation}",
        f"This is a bug in toft or its plugin; report it with run id {run_id}.",
        ErrorCategory.INTERNAL,
    )


def failed_result(
    operation: str, error: HandlerError, *, run_id: str | None = None
) -> ExecutionResult:
    """The result of a call refused before it ran: failed with `error`, under a new run id
    (nothing was recorded under it), or the `run_id` of a run that was stopped."""
    return _failed(run_id or new_id(), operation, error)


def refuse_unless_session(request: Request, operation: str, hint: str) -> None:
    """SESSION_ONLY unless the session itself runs `operation` (`Dispatcher.session_call`):
    what a session runs for itself (its record, its temp sweep)."""
    if request.caller != SESSION_CALLER:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "SESSION_ONLY",
            f"{operation} is run by the session itself, not for the {request.caller} module",
            hint,
        )


def refuse_unless_caller(
    request: Request, operation: str, callers: Sequence[str], hint: str
) -> None:
    """NOT_FOR_CALLER unless one of the modules `callers` runs `operation`: a step of their
    work (a job's grant record, its run), never another's."""
    if request.caller not in callers:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "NOT_FOR_CALLER",
            f"{operation} is a step of the {' or '.join(callers)} module's work, not for "
            f"{request.caller or 'a direct call'}",
            hint,
        )


def refuse_unless_sessions_module(request: Request, operation: str) -> None:
    """SESSIONS_MODULE_ONLY unless the sessions module runs `operation`: a step of finishing
    a session whose process is gone."""
    if request.caller != SESSIONS_MODULE:
        caller = "the session itself" if request.caller == SESSION_CALLER else request.caller
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "SESSIONS_MODULE_ONLY",
            f"{operation} runs when the sessions module finishes a session, not for {caller}",
            "Nothing to do here: finish a session with: toft sessions finish TOKEN",
        )


def _stops(exc: BaseException) -> Iterator[BaseException]:
    """`exc`, and what was on its way when it came: a second Ctrl-C as the session closes, say,
    which knows nothing of the run that the first one stopped."""
    on_its_way: BaseException | None = exc
    while on_its_way is not None:
        yield on_its_way
        on_its_way = on_its_way.__context__


def cancelled_run(exc: BaseException) -> str | None:
    """The id of the outermost run `exc` (Ctrl-C, SIGTERM) stopped, as recorded `cancelled`;
    None when it stopped no run (it came before one started)."""
    found = (getattr(stop, "toft_run_id", None) for stop in _stops(exc))
    return next((run_id for run_id in found if run_id is not None), None)


def ended_run(exc: BaseException, operation: str) -> ExecutionResult | None:
    """What the call of `operation` gave that had ended when `exc` (Ctrl-C, SIGTERM) came, too late
    to stop it: of a re-run what the call gave that it made. None when there was none
    (`cancelled_run` names one that it stopped)."""
    found = (getattr(stop, "toft_ended", ("", None)) for stop in _stops(exc))
    return next((done for called, done in found if called == operation), None)


@contextlib.contextmanager
def _caught(frame: _Frame | None, *, joined: bool = False) -> Iterator[None]:
    """Catch what this thread writes to stderr in the call's log: from the run that keeps
    it, or (`joined`) from a thread a handler started, for the child it runs."""
    if frame is None or frame.capture is None or not (frame.owns_log or joined):
        yield
        return
    with capturing(frame.capture):
        yield


def _failed(run_id: str, operation: str, exc: HandlerError) -> ExecutionResult:
    return ExecutionResult.failed(run_id, operation, Issue.from_error(exc))


def _result(run_id: str, operation: str, o: Outcome) -> ExecutionResult:
    bad = _not_a_metric(o.metrics)
    if bad is not None:
        return ExecutionResult.failed(run_id, operation, _invalid_metric(run_id, operation, bad))
    errors = o.errors
    if o.status is Status.FAILED and not errors:
        errors = (failed_without_error(operation, run_id),)
    placed = {} if o.placement is None else o.placement.report()
    added = {k: v for k, v in placed.items() if k not in o.report}
    return ExecutionResult(
        run_id=run_id,
        operation=operation,
        status=o.status,
        report={**o.report, **added},
        warnings=o.warnings,
        errors=errors,
        metrics=o.metrics,
        classification=o.classification,
        artifacts=o.artifacts,
        value=o.value,
        executor_keys=tuple(added),
    )


def _of_the_call(result: ExecutionResult, cls: type[Handler]) -> ExecutionResult:
    """The result, with no error that names a param the call does not have (`Issue.param`): what a
    part of the call says of a param of its own, a call it made say, is about no field of a form."""
    own = {None, *(f.name for f in dataclasses.fields(cls.params_cls))}
    if all(error.param in own for error in result.errors):
        return result
    errors = (e if e.param in own else dataclasses.replace(e, param=None) for e in result.errors)
    return dataclasses.replace(result, errors=tuple(errors))


def _not_a_metric(metrics: Mapping[Any, Any]) -> str | None:
    """How the first metric that is not a finite number names itself (its key and type,
    never its value: a value that is no number may be anything), or None."""
    for key, value in metrics.items():
        if not isinstance(key, str):
            return f"a key of type {type(key).__name__}"
        number = isinstance(value, int | float) and not isinstance(value, bool)
        if not number or not math.isfinite(value):
            return f"{key!r} ({type(value).__name__})"
    return None


def _invalid_metric(run_id: str, operation: str, what: str) -> Issue:
    return Issue(
        "INVALID_RESULT",
        f"{operation} returned a metric that is not a number: {what}",
        "This is a bug in toft or its plugin: a metric is an int or a float, finite, never "
        f"yes/no or text; report it with run id {run_id}.",
        ErrorCategory.INTERNAL,
    )


def _for_history(
    result: ExecutionResult,
    keys: Sequence[str],
    scrub: Scrub,
    names: Sequence[str] = (),
) -> ExecutionResult:
    """The result as run history keeps it: of the report, only the handler's `history_keys`
    whose values are short text, numbers or yes/no (a report can quote rows, files and
    secrets: `vault.secret` names none, so its secret is never stored), and those of
    EXECUTOR_HISTORY_KEYS an executor added; the call's secrets taken (`scrub`) out of each
    warning and error, and of each text of the report but its `names` (`Handler.result_names`);
    never the value."""
    keys = (*keys, *(k for k in EXECUTOR_HISTORY_KEYS if k in result.executor_keys))
    report = {
        k: scrub(v) if isinstance(v, str) and f"report.{k}" not in names else v
        for k in keys
        if k in result.report and _short(v := result.report[k])
    }
    return dataclasses.replace(
        result,
        report=report,
        warnings=tuple(scrubbed_issue(w, scrub) for w in result.warnings),
        errors=tuple(scrubbed_issue(e, scrub) for e in result.errors),
        value=None,
    )


def _level_of(tenant: str | None) -> Level:
    return "personal" if tenant == PERSONAL else "tenant"


@dataclass(frozen=True)
class FinishedJob:
    """A job whose main is gone, as `Dispatcher.finish_job` finishes its run: its run and
    operation, the level it was called at (`tenant`: personal for a read of it), when it started,
    its whole log in pieces (its worker scrubbed it; run history redacts it again, then cuts it),
    and where it ran (`placement`, kept in its history). `at_end` is what its plan gave for the
    operation it ends with (`Planner.at_end`; None when that is told of nothing) and `progress`
    how far it got, for one that left no result."""

    run_id: str
    operation: str
    tenant: str
    started: datetime | None
    log: Iterable[str] = ()
    placement: Placement | None = None
    at_end: Mapping[str, Any] | None = None
    progress: Mapping[str, Any] | None = None


def with_progress(
    given: Mapping[str, Any] | None, progress: Mapping[str, Any] | None
) -> Mapping[str, Any] | None:
    """What the operation a call ends with is told: its result as JSON (`given`; None for one
    that was stopped). `progress` is what a job last wrote of its own: it stands in the report,
    behind what is there, as a job that left a result says it all in its report."""
    if progress is None:
        return given
    given = given or {}
    return {**given, "report": {**progress, **given.get("report", {})}}


@dataclass(frozen=True)
class _ImportedRun:
    """A run a runtime sent back, read and ready to record: its start, then its result as
    history keeps it, or the reason it stopped (no result)."""

    start: RunStart
    result: ExecutionResult | None
    reason: str
    finished_at: datetime


def _text(record: Mapping[str, Any], key: str) -> str:
    value = record.get(key)
    if not isinstance(value, str):
        raise _record_invalid(f"its {key} is not text")
    return value


def _time(record: Mapping[str, Any], key: str) -> datetime:
    """A time a runtime sent (ISO 8601, with its zone)."""
    try:
        moment = datetime.fromisoformat(_text(record, key))
    except ValueError:
        raise _record_invalid(f"its {key} is not a time") from None
    if moment.tzinfo is None:
        raise _record_invalid(f"its {key} names no time zone")
    return moment


def _clamped(moment: datetime, earliest: datetime | None, latest: datetime) -> datetime:
    """`moment` kept within the call's window: a runtime's clock is not main's."""
    if earliest is not None and moment < earliest:
        moment = earliest
    return min(moment, latest)


def _now() -> datetime:
    return ages.now()


def _said_as(name: str) -> tuple[str, ...]:
    """What is said of a file at `name`: the path, each folder on the way, its last name, and the
    two parts of that which storage puts a number between for a free name (`a-2.tar.gz`)."""
    last = re.split(r"[/\\]", name)[-1]
    cut = last.find(".", 1)
    parts = () if cut == -1 else (last[:cut], last[cut:])
    return (name, *map(str, PurePosixPath(name).parents), last, *parts)


def _short(value: Any) -> bool:
    if value is None or isinstance(value, bool | int | float):
        return True
    return isinstance(value, str) and len(value) <= HISTORY_TEXT_MAX


def _shut_down(handler: Handler) -> list[Issue]:
    """Shut a handler down; what failed, as SHUTDOWN_FAILED naming the exception's type."""
    try:
        handler.shutdown()
    except Exception as exc:
        return [
            Issue(
                "SHUTDOWN_FAILED",
                f"{handler.name}: {type(exc).__name__} during shutdown",
                "Resources may still be open; restart the process if files stay locked.",
                ErrorCategory.INTERNAL,
            )
        ]
    return []


def _unknown_module(module: str, modules: list[str]) -> HandlerError:
    near = did_you_mean(module, modules)
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "UNKNOWN_MODULE",
        f"unknown module {module!r}",
        f"{near} Modules: {', '.join(modules) or '(none registered)'}.".lstrip(),
    )


def _not_executor(module: str, acting_for: str, holder: str | None) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "NOT_EXECUTOR",
        f"module {module!r} cannot dispatch as module {acting_for!r}",
        "Only the module that provides the executor may act for another module; dispatch as "
        "your own module with self.context.dispatch(operation, ...)."
        + (f" The executor is `{holder}`." if holder else ""),
    )


def _not_executor_at_home(module: str, holder: str | None) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "NOT_EXECUTOR",
        f"module {module!r} cannot act in the session's own tenant from another level",
        "Only the module that provides the executor may, for the runtime a call runs in; what "
        "your own module needs there is a call of its own through the session."
        + (f" The executor is `{holder}`." if holder else ""),
    )


def _not_the_runs_module(module: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "RUNS_MODULE_ONLY",
        f"module {module!r} cannot make a call as the one who called it",
        "Only a re-run or a preset of the runs module makes a call as its own caller; dispatch "
        "as your own module with self.context.dispatch(operation, ...).",
    )


def _not_this_call(run_id: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "TICKET_MISMATCH",
        f"a runtime result for run {run_id} arrived outside that run's call",
        "Main applies a runtime's result only in the call it was planned for. Run the call "
        "again; if it repeats, the executor is not applying results as it should.",
    )


def _applied(run_id: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "RESULT_APPLIED",
        f"the runtime result of run {run_id} was applied already",
        "A runtime result is applied once: its effects ran and its runs were recorded. Run "
        "the call again for a new result.",
    )


def _record_invalid(why: str) -> HandlerError:
    """A run a runtime sent back that is not one toft's worker writes; `why` names the field,
    never its value."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "RUN_RECORD_INVALID",
        f"a run the runtime sent back was not recorded: {why}",
        f"The runtime is not running toft's worker as it should; fix it: {doctor_hint(None)}.",
    )


def _in_transaction(by: str, operation: str, catalog: str) -> HandlerError:
    return _internal(
        "DISPATCH_IN_TRANSACTION",
        f"{by} called {operation} inside a transaction of {catalog}",
        "A bug in toft or a plugin: report it. An operation writes to catalogs of its own, and "
        "every process that writes to this one waits meanwhile, so call it before the "
        "transaction, or after it.",
    )


def _not_a_handler_context(module: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "NOT_A_HANDLER_CONTEXT",
        f"a call as module {module!r} came with a context this Dispatcher did not give",
        "Dispatch a child call (or plan one) from a handler, through its own context: "
        "self.context.dispatch(operation, ...).",
    )


@functools.cache  # as `_operation_info`
def _check_handler(h: type[Handler], module: str) -> None:
    """Refuse a handler that does not declare what every handler must."""
    if getattr(h, "module", None) != module:
        raise _internal(
            "HANDLER_MODULE_MISMATCH",
            f"handler {h.__name__} has module {getattr(h, 'module', None)!r}",
            f"Set `module = {module!r}` on {h.__name__}.",
        )
    _check_name(h, module)
    if getattr(h, "safety_tier", None) not in SAFETY_TIERS:
        raise _internal(
            "INVALID_SAFETY_TIER",
            f"handler {h.__name__} has safety_tier {getattr(h, 'safety_tier', None)!r}",
            f"Set `safety_tier` to one of: {', '.join(SAFETY_TIERS)}.",
        )
    if getattr(h, "runs_in", None) not in RUNS_IN:
        raise _internal(
            "INVALID_RUNS_IN",
            f"handler {h.__name__} has runs_in {getattr(h, 'runs_in', None)!r}",
            f"Set `runs_in` to one of: {', '.join(RUNS_IN)}.",
        )
    if h.reads_only and (h.safety_tier, h.runs_in) != ("S0", "main"):
        raise _internal(
            "INVALID_READS_ONLY",
            f"handler {h.__name__} says it only reads, and is {h.safety_tier} in {h.runs_in}: "
            "only an S0 operation that runs in main can say that",
            f"Remove `reads_only` from {h.__name__}: its calls are recorded, as every run is.",
        )
    if not h.changes_tenant and (module != GATEWAY_MODULE or h.runs_in != "main"):
        raise _internal(
            "INVALID_CHANGES_TENANT",
            f"handler {h.__name__} says it never changes the tenant it runs in, so that an "
            "archived one runs it: only the tenants module's own operations can say that",
            f"Remove `changes_tenant` from {h.__name__}.",
        )
    if h.planned_in_main and (h.runs_in != "main" or h.returns is Returns.CURSOR):
        raise _internal(
            "INVALID_PLANNED_IN_MAIN",
            f"handler {h.__name__} is planned in main, and "
            + ("opens a cursor" if h.runs_in == "main" else f"runs in {h.runs_in}"),
            f"Remove `planned_in_main` from {h.__name__}: main plans an operation that runs in "
            "a runtime anyway, and holds a cursor open past its call.",
        )
    if h.may_be_job and not h.planned_in_main:
        raise _internal(
            "INVALID_PLANNED_IN_MAIN",
            f"handler {h.__name__} says that a call of it may be a job, and is not planned in main",
            f"Set `planned_in_main = True` on {h.__name__}, whose plan then says which call is one "
            "(`planner.as_job()`), or remove `may_be_job`.",
        )
    ends = h.ends_with
    if ends is not None and not (h.planned_in_main and ends.startswith(f"{module}.")):
        raise _internal(
            "INVALID_ENDS_WITH",
            f"handler {h.__name__} ends with {ends!r}: only one planned in main ends with an "
            "operation, and that is one of its own module",
            f"Set `planned_in_main = True` on {h.__name__} and name one of {module}'s "
            "operations, or remove `ends_with`.",
        )
    if not has_late_params(h):  # late ones are held to it as they are read
        refuse_reserved_params(h.name, h.params_cls)
        _check_deletes(h)


def _check_deletes(h: type[Handler]) -> None:
    """INVALID_DELETES_FOR_GOOD unless a person can be told first what one that deletes for good
    would delete, and be asked with the sentence that says what is lost."""
    fields = dataclasses.fields(h.params_cls)
    own = h.deletes_for_good is not None
    if not own and not any("deletes_for_good" in f.metadata for f in fields):
        return
    if "dry_run" in {f.name for f in fields} and (h.asks_first or not own):
        return
    raise _internal(
        "INVALID_DELETES_FOR_GOOD",
        f"handler {h.__name__} says that it deletes for good, and has no `dry_run` or no "
        "`asks_first`",
        "Give its params a `dry_run` that refuses what the call refuses and says what would go, "
        "and say in `asks_first` what is lost: a person who types it is shown the one and asked "
        "with the other.",
    )


def _field_names(params_cls: type[Params]) -> set[str]:
    return {f.name for f in dataclasses.fields(params_cls)}


def _check_ends(spec: ModuleSpec) -> None:
    """INVALID_ENDS_WITH unless each operation that one of `spec`'s ends with is there, runs in
    main unplanned, and takes what it is told: else every call would warn that its end was not
    recorded, and none would say why."""
    handlers = {h.name: h for h in spec.handlers}
    for h in spec.handlers:
        if h.ends_with is None:
            continue
        found = handlers.get(h.ends_with)
        if found is None:
            wrong = f"{spec.name} has no such operation. {did_you_mean(h.ends_with, handlers)}"
        elif found.runs_in != "main" or found.planned_in_main:
            wrong = "It must run in main, and be no planned call itself."
        elif not has_late_params(found) and not _field_names(found.params_cls) >= _TOLD:
            wrong = "It must take the params `run` and `status`."
        else:
            continue
        raise _internal(
            "INVALID_ENDS_WITH",
            f"handler {h.__name__} ends with {h.ends_with!r}, which can't be told of its calls",
            f"{wrong.rstrip()} Name the hidden, child-only operation of {spec.name} that keeps "
            "them.",
        )


def _check_days(spec: ModuleSpec) -> None:
    """INVALID_DAYS_BY unless each operation that says the days of another's calls (`days_by`) is
    there, only reads, and takes nothing that those calls have not: else a screen could say no day
    of any of them."""
    handlers = {h.name: h for h in spec.handlers}
    for h in spec.handlers:
        if h.days_by is None:
            continue
        found = handlers.get(h.days_by)
        if found is None:
            wrong = f"{spec.name} has no such operation. {did_you_mean(h.days_by, handlers)}"
        elif not found.reads_only:
            wrong = "It must only read (`reads_only`): a screen asks it again and again."
        elif not _field_names(found.params_cls) <= _field_names(h.params_cls):
            wrong = f"Each of its params must be one of {h.name}'s, whose values it is given."
        else:
            continue
        raise _internal(
            "INVALID_DAYS_BY",
            f"handler {h.__name__} has its days said by {h.days_by!r}, which can't say them",
            f"{wrong.rstrip()} Name the hidden read of {spec.name} that does, or remove `days_by`.",
        )


def _check_tally(spec: ModuleSpec, others: Iterable[ModuleSpec]) -> None:
    """INVALID_TALLY unless what tells the global view of the module is an operation of its own that
    was made for that, as no other may be asked across levels, and tells what no other module
    does."""
    if spec.tally is None:
        return
    handlers = {h.name: h for h in spec.handlers}
    found = handlers.get(spec.tally.operation)
    tells = {*spec.tally.held, *spec.tally.daily}
    twice = [
        f"{other.name} tells `{name}`"
        for other in others
        if other.tally is not None and other.name != spec.name
        for name in sorted(tells & {*other.tally.held, *other.tally.daily})
    ]
    if found is None:
        wrong = f"{spec.name} has no such operation. {did_you_mean(spec.tally.operation, handlers)}"
    elif not issubclass(found, TallyHandler):
        wrong = "It must be a `TallyHandler`, which tells numbers and moments alone."
    elif not (found.reads_only and found.child_only and found.hidden) or found.recorded:
        wrong = "It must stay hidden, child-only and unrecorded, and only read, as its base is."
    elif spec.tally.busy and found.busy is TallyHandler.busy:
        wrong = "It never says when the level's owner is busy: give it a `busy`."
    elif twice:
        wrong = f"{', '.join(twice)}: each number has one module that tells it."
    else:
        return
    raise _internal(
        "INVALID_TALLY",
        f"module {spec.name!r} has its tally told by {spec.tally.operation!r}, which can't tell it",
        wrong.rstrip(),
    )


def _check_name(h: type[Handler], module: str) -> None:
    """Refuse a name that is not `<module>.<operation>`, the operation following the rule."""
    name = getattr(h, "name", None)
    operation = name.partition(".")[2] if isinstance(name, str) else ""
    if name == f"{module}.{operation}" and _OPERATION.fullmatch(operation):
        return
    what = f"is named {name!r}" if isinstance(name, str) else "has no name"
    fix = f"{module}.{operation}" if _OPERATION.fullmatch(operation) else f"{module}.<operation>"
    raise _internal(
        "HANDLER_NAME_INVALID",
        f"handler {h.__name__} {what}",
        f"Name it `{fix}`: the module, a dot, then the operation in {OPERATION_RULE} (e.g. "
        f"`{module}.fetch_all`).",
    )
