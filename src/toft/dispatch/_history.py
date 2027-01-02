"""How a run is written: what run history is told of it, and what comes of a store that fails."""

from __future__ import annotations

import contextlib
import dataclasses
import logging
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol

from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import finishes
from toft.core.personal import MISSING, PERSONAL
from toft.dispatch.channel import doctor_hint
from toft.dispatch.handler import Handler, Placement, Tenant
from toft.dispatch.runlog import RunLog
from toft.dispatch.scrubbing import Scrub, below, scrubbed_issue, scrubbed_json, scrubbed_params

logger = logging.getLogger("toft.dispatch")

CANCELLED_JOB = "cancelled with toft runs cancel"  # why the run of a cancelled job is
# why a run was not recorded, where the catalog itself knows what to do about it
SAYS_MORE = frozenset((MISSING, "CATALOG_CORRUPT", "CATALOG_TOO_NEW", "CATALOG_WAL_UNAVAILABLE"))
HISTORY_TEXT_MAX = 200  # run history keeps a report's text up to this long, no longer
# where an executor ran a call (`Outcome.placement`), which run history keeps beside the
# handler's own `history_keys`
EXECUTOR_HISTORY_KEYS = tuple(f.name for f in dataclasses.fields(Placement))


Level = Literal["tenant", "personal"]
# what opened the session a run was made in: a CLI command's session records only its runs
OpenedBy = Literal["notebook", "script", "cli", "console"]


@dataclass(frozen=True, kw_only=True)
class Opener:
    """What opened the session a Dispatcher runs for, as its runs keep it: `notebook` is the
    notebook's file name (never the folders above it), for a notebook's. `typed`: a person asks for
    each call and reads its answer at once, in a terminal or on a page. A command that the
    computer runs by itself at a time is none. `through`: a call of the tenants module reaches the
    level, so what is asked there, that module asks (`TenantGateway`)."""

    kind: OpenedBy
    notebook: str | None = None
    typed: bool = False
    through: bool = False

    @property
    def is_console(self) -> bool:
        """Whether a page of the console makes the session's own calls."""
        return self.kind == "console" and not self.through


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


def _no_log() -> None:
    """The log of a run that keeps none."""


class History:
    """How the runs of one Dispatcher are written in its run store. A store may fail to write, or be
    busy, and that never fails a call, which did what it did: what could not be written is a
    RUN_NOT_RECORDED warning for the call's result. Only what its `kept_open` raises does fail the
    call: toft's own opens nothing before it has something to write. `find`: the handler class of
    an operation, or None (`Registry.find`). `tenant`, `session_id` and `opener`: the Dispatcher's,
    for a run that a runtime sent back and that says none of them (`take`). It takes no lock: it
    keeps nothing of its own, and a store works from any thread.

    A press of Ctrl-C stops `begin`, `end` and `cancel`. So they are called inside what `finishes`,
    where a run that began gets its end, or where that end can be written again
    (`Dispatcher.finish_job`). `take` has a press wait itself."""

    def __init__(
        self,
        store: RunStore,
        *,
        find: Callable[[str], type[Handler] | None],
        tenant: Tenant | None,
        session_id: str,
        opener: Opener | None,
    ) -> None:
        self._store = store
        self._find = find
        self._tenant = tenant
        self._session_id = session_id
        self._opener = opener

    @property
    def max_log_bytes(self) -> int:
        """The most of a call's log that the store keeps (`RunStore.max_log_bytes`)."""
        return self._store.max_log_bytes

    def kept_open(self) -> AbstractContextManager[None]:
        """The store held open for this thread, when it can be (`RunStore`)."""
        kept_open: Callable[[], AbstractContextManager[None]] = getattr(
            self._store, "kept_open", contextlib.nullcontext
        )
        return kept_open()

    def begin(self, start: RunStart) -> Issue | None:
        """Record that a run started, and tell who asked to be told (`runs_told`)."""
        note = self._record("started", lambda: self._store.started(start))
        tell = _telling.get()
        if tell is not None and note is None and not isinstance(self._store, NullRunStore):
            tell(start)
        return note

    def end(
        self,
        result: ExecutionResult,
        *,
        scrub: Scrub,
        log: RunLog | None = None,
        cancelled: bool = False,
    ) -> Issue | None:
        """Record the end of the run of `result`: what history keeps of it (`_kept`), the call's
        secrets taken (`scrub`) out, with its `log`. `cancelled`: that of a job that was, which
        whoever cancelled it may be gone too soon to tell."""
        kept = self._kept(result, scrub)

        def write() -> None:
            if cancelled:
                more = {"report": kept.to_dict()["report"], "warnings": kept.warnings}
                self._store.cancelled(kept.run_id, CANCELLED_JOB, log=log, **more)
            else:
                self._store.finished(kept, log=log)

        event = "cancelled" if cancelled else "finished"
        # once more: a short lock should not leave the run `running`
        return self._record(event, write) and self._record(event, write)

    def cancel(
        self,
        run_id: str,
        reason: str,
        *,
        log: Callable[[], RunLog | None] = _no_log,
        warnings: Sequence[Issue] = (),
    ) -> Issue | None:
        """Record that run `run_id` was stopped, for `reason`; `warnings`: what it left. Who asks is
        on the way out with what stopped it, so `log` gives the log: one that can't be read is a
        warning too."""
        more = {"warnings": warnings} if warnings else {}
        return self._record(
            "cancelled", lambda: self._store.cancelled(run_id, reason, log=log(), **more)
        )

    def drop_param(self, run_id: str, param: str) -> None:
        """Have the store forget a param of run `run_id`, when it can (`param_dropped`). One that
        can't write now keeps a param more than it needs, which nobody has to know."""
        drop = getattr(self._store, "param_dropped", None)
        if drop is not None:
            self._record("day", lambda: drop(run_id, param))

    def take(
        self,
        record: Mapping[str, Any],
        *,
        ids: Collection[Any],
        parent: str | None,
        scrub: Scrub,
        window: tuple[datetime | None, datetime],
        level: str | None = None,
    ) -> Issue | None:
        """Record a run that a runtime ran and sent back as `record`, as if it had run in main: with
        the Dispatcher's tenant, environment and session, and under the run it names when that is
        one of `ids`, those that came with it, else under `parent`. The runtime sanitized it; here
        its texts are scrubbed again (`scrub`), but for the names of the operation's own params, and
        of its result only what history keeps of that operation's stays. Its times are kept within
        `window` (from the call's start to now). `level`: where a finished job was called, by its
        name, as that may have read personal; None: in the Dispatcher's tenant.
        RUN_RECORD_INVALID when it is no record that toft's worker writes."""
        try:
            run = self._imported(record, ids, parent, scrub, window, level)
        except HandlerError as exc:
            return Issue.from_error(exc)
        return self._record("imported", lambda: self._keep(run))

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

    @finishes  # a press between its two writes would leave the run `running`
    def _keep(self, run: _ImportedRun) -> None:
        """Record one run a runtime sent back, its start and its end at once."""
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
        level: str | None,
    ) -> _ImportedRun:
        """The record that `take` is given, read: RUN_RECORD_INVALID when a field is missing or of
        another type, or its result is of another run."""
        if not isinstance(record, Mapping):
            raise _record_invalid("it is not a record")
        operation = _text(record, "operation")
        run_id = _text(record, "run_id")
        cls = self._find(operation)
        named = record.get("parent_run_id")
        caller = record.get("caller")
        params = record.get("params")
        if not isinstance(params, Mapping):
            raise _record_invalid("its params are not a mapping")
        began = _clamped(_time(record, "started_at"), *window)
        ended = window[1] if record.get("finished_at") is None else _time(record, "finished_at")
        tenant = self._tenant
        name = level or (tenant.name if tenant else None)
        own = [f.name for f in dataclasses.fields(cls.params_cls)] if cls else ()
        start = RunStart(
            run_id=run_id,
            operation=operation,
            module=cls.module if cls else _text(record, "module"),
            safety_tier=cls.safety_tier if cls else _text(record, "safety_tier"),
            caller=None if caller is None else _text(record, "caller"),
            parent_run_id=named if named in ids else parent,
            tenant=name,
            level=run_level(name),
            environment=tenant.environment if tenant else None,
            session_id=self._session_id,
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
        return _ImportedRun(start, self._kept(result, scrub), "", finished_at)

    def _kept(self, result: ExecutionResult, scrub: Scrub) -> ExecutionResult:
        """`result` as history keeps it (`_for_history`): its operation says which keys of the
        report stay, and what in them is a name. Of one that is not registered none do."""
        cls = self._find(result.operation)
        keys, names = (cls.history_keys, cls.result_names) if cls else ((), ())
        return _for_history(result, keys, scrub, names)


def _for_history(
    result: ExecutionResult,
    keys: Sequence[str],
    scrub: Scrub,
    names: Sequence[str] = (),
) -> ExecutionResult:
    """The result as run history keeps it: of the report, only the handler's `history_keys`
    whose values are short text, numbers or yes/no (a report can quote rows, files and
    secrets: `vault.secret` names none, so its secret is never stored), a mapping of such values
    where the handler says so (`KEY.*`), and those of EXECUTOR_HISTORY_KEYS an executor added; the
    call's secrets taken (`scrub`) out of each warning and error, and of each text of the report but
    its `names` (`Handler.result_names`); never the value."""
    keys = (*keys, *(k for k in EXECUTOR_HISTORY_KEYS if k in result.executor_keys))
    named = [tuple(name.split(".")) for name in names]
    report = {}
    for key in keys:
        name, _, every = key.partition(".")
        value = result.report.get(name)
        if name in result.report and (_short(value) or (every and _all_short(value))):
            report[name] = scrubbed_json(value, scrub, below(below(named, "report"), name))
    return dataclasses.replace(
        result,
        report=report,
        warnings=tuple(scrubbed_issue(w, scrub) for w in result.warnings),
        errors=tuple(scrubbed_issue(e, scrub) for e in result.errors),
        value=None,
    )


def run_level(tenant: str | None) -> Level:
    """Which level a run is of that ran in `tenant` (None: in none)."""
    return "personal" if tenant == PERSONAL else "tenant"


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


def _short(value: Any) -> bool:
    if value is None or isinstance(value, bool | int | float):
        return True
    return isinstance(value, str) and len(value) <= HISTORY_TEXT_MAX


def _all_short(value: Any) -> bool:
    return isinstance(value, Mapping) and all(map(_short, (*value, *value.values())))


def _record_invalid(why: str) -> HandlerError:
    """A run a runtime sent back that is not one toft's worker writes; `why` names the field,
    never its value."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "RUN_RECORD_INVALID",
        f"a run the runtime sent back was not recorded: {why}",
        f"The runtime is not running toft's worker as it should; fix it: {doctor_hint(None)}.",
    )
