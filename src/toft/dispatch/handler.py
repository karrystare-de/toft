"""Handler: the base class of every operation, and its lifecycle.

State machine::

    CREATED --init()--> READY --shutdown()--> STOPPED
             \\--on_init raises--> FAILED --shutdown()--> STOPPED

A subclass implements `on_handle`, and `on_init` / `on_shutdown` when it holds resources.
The hooks run only through `init`, `handle` and `shutdown`, which enforce the transitions;
the Dispatcher calls those (for a runtime operation, the executor does), never the handler
itself. `on_shutdown` runs for every handler whose `on_init` ran, also when it failed, so it
must tolerate a partial init.
"""

from __future__ import annotations

import dataclasses
import inspect
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Protocol

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import surrounds
from toft.core.params import GLOBAL_FLAG_NAMES, Params, global_flag_clashes
from toft.dispatch.gateway import Elsewhere, RunThere

if TYPE_CHECKING:
    from toft.dispatch.dispatcher import Dispatcher
    from toft.dispatch.planner import Planner
    from toft.dispatch.tally import Told

SafetyTier = Literal["S0", "S1", "S2"]
RunsIn = Literal["main", "runtime"]
# what `dispatch` and `context.dispatch` take themselves: a param of these names could never
# be passed
DISPATCH_KEYWORDS = ("value", "check", "from_cli")
# the note a failed child's error carries up to its parent: which child run failed, and,
# from further down, how many levels down and in which run
_CHILD_RUN = re.compile(
    r" ?\(child run (?P<first>[0-9A-Z]+)"
    r"(?:; failed (?P<levels>[0-9]+) levels down, in run (?P<last>[0-9A-Z]+))?\)$"
)


def without_child_run(hint: str) -> str:
    """A hint without that note, for one that is told as a sentence and is nobody's failed run."""
    return _CHILD_RUN.sub("", hint)


class Tenant(Protocol):
    """What the Dispatcher reads of the tenant it runs for: its name, its environment, whether
    it is archived, and whether it is personal read from a tenant session (`read_only`).
    `refuse_missing` raises LEVEL_MISSING when its folder is gone.
    `toft.core.tenant.TenantContext` gives it."""

    @property
    def name(self) -> str: ...

    @property
    def environment(self) -> str | None: ...

    @property
    def archived(self) -> bool: ...

    @property
    def read_only(self) -> bool: ...

    def refuse_missing(self) -> None: ...


class HandlerState(StrEnum):
    CREATED = "created"
    READY = "ready"
    FAILED = "failed"
    STOPPED = "stopped"


class Returns(StrEnum):
    """What a call gives its caller beside its report: one of these, so a cursor is always
    a value too (its first batch)."""

    REPORT = "report"  # the report only: a facade gives it as `Item` or `Rows`
    VALUE = "value"  # an in-process value too, a fetch's Arrow table: a facade gives that
    CURSOR = "cursor"  # a cursor left open (fetch_many), its first batch the value
    # the report, and a table to show after it (files.show) or no value: the CLI and a
    # notebook show both (`toft.api.Previewed`)
    PREVIEW = "preview"


class HandlerStateError(RuntimeError):
    """A lifecycle method was called in a state that does not allow it."""


@dataclass(frozen=True)
class Planned:
    """How main planned a runtime call, or one it planned to run itself
    (`Handler.planned_in_main`): the run it planned it as (the ticket's, which a child's own
    `run_id` is not), when, in main's local time with its UTC offset, and the folder of the
    call's temp scope (`temp`, None outside a ticket). A runtime fills `{run_id}`, `{date}` and
    `{time}` with these, as the plan did, and finds a file main staged with
    `files.staged_file`."""

    run_id: str
    at: datetime
    temp: str | None = None


@dataclass(frozen=True)
class Request:
    """One call as a handler gets it: its run, its operation, its parsed params, the value
    it was given, who called it (None at the top level), and how main planned the call
    (`planned`), when it did: inside a runtime, and for a `planned_in_main` operation.
    `from_console`: a page of the console makes the call itself (`refuse_unless_console`)."""

    run_id: str
    operation: str
    params: Params
    # in-process data (an Arrow table): never recorded, logged or serialized
    value: Any = field(default=None, compare=False, repr=False)
    caller: str | None = None  # the module of the handler that dispatched this child call
    parent_run_id: str | None = None
    planned: Planned | None = None  # from the ticket, or main's plan of its own call
    from_console: bool = False


def _empty() -> Mapping[str, Any]:
    return MappingProxyType({})


@dataclass(frozen=True)
class Outcome:
    """What `on_handle` returns; the Dispatcher makes the call's `ExecutionResult` from it."""

    status: Status = Status.SUCCESS
    report: Mapping[str, Any] = field(default_factory=_empty)
    warnings: tuple[Issue, ...] = ()
    errors: tuple[Issue, ...] = ()
    metrics: Mapping[str, int | float] = field(default_factory=_empty)
    value: Any = field(default=None, compare=False, repr=False)
    classification: str | None = None
    artifacts: tuple[str, ...] = ()
    # an executor's, never a handler's: the id of the cursor this call left open (fetch_many)
    cursor: str | None = None
    # an executor's, never a handler's: where it ran the call, added to the report under
    # keys the handler's report does not use
    placement: Placement | None = None


@dataclass(frozen=True, kw_only=True)
class Placement:
    """Where an executor ran a call (`Outcome.placement`): the runtime, what it installed for
    the call (text, short enough for run history), and the ticket it ran under (None when
    the call failed before it had one). The Dispatcher adds each to the call's report under
    its field's name, when the handler's report does not use that key, and run history keeps
    them (`EXECUTOR_HISTORY_KEYS`, these fields' names)."""

    runtime: str
    installed: str = ""
    ticket_id: str | None = None

    def report(self) -> dict[str, Any]:
        """What the report gains: each field that has a value, under its name."""
        given = {"runtime": self.runtime, "installed": self.installed, "ticket_id": self.ticket_id}
        return {k: v for k, v in given.items() if v is not None}


@dataclass(frozen=True)
class HandlerContext:
    """What a handler gets at init: its tenant (None for the commands that make tenants), its
    module's config, its module's name, and child dispatch."""

    tenant: Tenant | None
    config: ModuleConfig
    module: str
    dispatcher: Dispatcher = field(repr=False)

    def dispatch(
        self, operation: str, /, value: Any = None, check: bool = True, **params: Any
    ) -> ExecutionResult:
        """Run another operation as a child of the current run, on the same Dispatcher and
        tenant, with `caller` set to this module. A failed child raises its error as a
        HandlerError unless `check=False`; its hint names the child run."""
        result = self.dispatcher.dispatch_child(self, operation, value, **params)
        return child_result(result, check)

    def read(self, operation: str, /, check: bool = True, **params: Any) -> ExecutionResult:
        """`dispatch` for a read that leaves no run: an operation that is not recorded itself
        (`Handler.recorded`) reads another module's with it, or its reads would stand in run
        history as runs of the owner's, and `@last-run` would name one."""
        return child_result(self.dispatcher.read_child(self, operation, **params), check)

    def dispatch_as_called(
        self,
        operation: str,
        /,
        check: bool = True,
        kept_days: Collection[str] = (),
        **params: Any,
    ) -> ExecutionResult:
        """Like `dispatch`, but for whoever called this handler: the owner's own call when the
        owner did (no caller), that module's when a module or a job did. For the runs module,
        which makes a call again (`runs.rerun`, `runs.preset_run`); any other module is
        RUNS_MODULE_ONLY. `kept_days` names those of `params` that have the day the call had then,
        which nobody gives it now: so nobody is told when it has no use for one."""
        done = self.dispatcher.dispatch_as_called(self, operation, kept_days=kept_days, **params)
        return child_result(done, check)

    def dispatch_for(
        self,
        module: str,
        operation: str,
        /,
        value: Any = None,
        check: bool = True,
        **params: Any,
    ) -> ExecutionResult:
        """Like `dispatch`, but as module `module`: the executor's module acting for a plugin
        (applying the writes its job asked for). Only the module that provides the executor
        may; any other is NOT_EXECUTOR."""
        result = self.dispatcher.dispatch_for(self, module, operation, value, **params)
        return child_result(result, check)

    def at_home(self) -> AbstractContextManager[HandlerContext]:
        """This module's context in the session's own tenant, for the block: itself, but for a
        call that reads personal from a tenant's session (`s.personal`). What a runtime call
        needs of toft's own is the tenant's, never personal's: the runtime it runs in. Only for
        the module that provides the executor; any other is NOT_EXECUTOR."""
        return self.dispatcher.at_home(self)

    @surrounds
    def at_level(self, level: str, *, dry_run: bool = False) -> Iterator[AtLevel]:
        """Another level (`personal`), for the length of the `with`: what is dispatched there runs
        in one session of its own, recorded there as the owner's call and here as a child of the
        current run. With `dry_run` each operation is only asked whether it would do it (its own
        `dry_run`), and neither history has it. For the tenants module (promote's copies); any
        other is GATEWAY_OWNED, and so is a thread with no call of its own."""
        with self.dispatcher.at_level(self, level, dry_run=dry_run) as run:
            yield AtLevel(run)

    def tally_level(self, level: str, **params: Any) -> list[Told]:
        """What each module tells of `level`, any there is: `TallyParams` of `params`, asked with
        nothing recorded anywhere (`toft.dispatch.tally`). For the tenants module's global view,
        from no level; any other module is GATEWAY_OWNED."""
        return self.dispatcher.tally_level(self, level, params)

    def elsewhere(self, ids: Sequence[str]) -> Elsewhere:
        """Which of these ids another level has, and how many levels could not say: never which
        level, nor what a thing is. For the tenants module (`tenant.elsewhere`); any other is
        GATEWAY_OWNED."""
        return self.dispatcher.elsewhere(self, ids)

    def mark_secret(self, value: str) -> None:
        """Redact `value` from the log and run history of the call this handler runs in, as a
        secret param is: for a secret it resolved that no param held (the vault's, one the
        planner fetched). A caller that prints or raises it then leaves no trace of it."""
        self.dispatcher.mark_secret(self, value)

    def mark_names(self, *names: str) -> None:
        """Say that `names` are where this call's files go (each a path or a name), one that toft
        filled in (`orders_{date}.csv`) above all, before the first call that is given one and the
        first refusal that says one. A name in which a secret of the call stands is then redacted
        whole: `orders_<redacted>.csv` beside its template says which value the call was given.
        The person is told the name as it is."""
        self.dispatcher.mark_names(self, names)

    def waits_for(
        self, stop: Callable[[], None], keeps: str | None = None
    ) -> AbstractContextManager[None]:
        """Say that the block starts a program and waits for it, and that `stop` ends it (nothing,
        before it has started): `runs.cancel` of the call calls it, on another thread, and the
        block then ends as Ctrl-C ends one (`toft.dispatch.programs`). `keeps`, a sentence, says
        why the program can't be cancelled, where its end would leave something half changed."""
        return self.dispatcher.waits_for(self, stop, keeps)

    def mark_open(self, *values: Any) -> None:
        """Say that `values`, which this handler gives calls it makes as binds, are no secrets: the
        owner wrote them down where toft keeps them (a constant of a saved pipeline's). Nothing
        is redacted for them, unless the call was given the same value itself, or met it as a
        secret."""
        self.dispatcher.mark_open(self, values)

    @property
    def called_at(self) -> datetime:
        """The one time of the call this handler runs in: this computer's local time as it was made,
        with its UTC offset, and its plan's where main planned it. The day of it is the day that the
        call's date words count from, when it is given no other."""
        return self.dispatcher.call_time()

    def drop_day(self, param: str) -> bool:
        """What `Planner.day_unused` says of the call this context acts in: False when the day in
        `param` was given, and is not toft's own to forget."""
        return self.dispatcher.drop_day(self, param)


def day_unused(param: str) -> Issue:
    """The warning that `param`, the day a call was given for its date words, changed nothing."""
    return Issue(
        "DAY_NOT_USED",
        f"`{param}` changed nothing: no value of this call is a date word",
        f"Leave `{param}` out, or give a value that is a date as a date word, such as "
        "@yesterday, which is worked out from that day.",
    )


class AtLevel:
    """Another level, as `HandlerContext.at_level` gives it."""

    def __init__(self, run: RunThere) -> None:
        self._run = run

    def dispatch(
        self, operation: str, /, value: Any = None, check: bool = True, **params: Any
    ) -> ExecutionResult:
        """`HandlerContext.dispatch`, there."""
        return child_result(self._run(operation, value, params), check)


def child_result(result: ExecutionResult, check: bool = True) -> ExecutionResult:
    """`result`, or with `check` its error raised, the hint naming the child run."""
    if not check:
        return result
    try:
        return result.raise_for_error()
    except HandlerError as exc:
        exc.hint = with_child_run(exc.hint, result.run_id)
        raise


def child_errors(result: ExecutionResult) -> tuple[Issue, ...]:
    """The errors of a child call, as its parent's own: each hint names the child run."""
    return tuple(
        dataclasses.replace(e, hint=with_child_run(e.hint, result.run_id)) for e in result.errors
    )


def raised_or_errors(result: ExecutionResult) -> tuple[Issue, ...]:
    """`child_errors` of a child call made with `check=False` for what it gives all the same (a
    partial write's rows): one that only raised gave nothing to keep, so its error is raised."""
    if not result.ok and not result.report:
        child_result(result)
    return child_errors(result)


def with_child_run(hint: str | None, run_id: str) -> str:
    """`hint` with a note naming the failed child run. A note from further down becomes how
    many levels down the call failed, and in which run, so a deep chain stays one short note."""
    hint = hint or ""
    found = _CHILD_RUN.search(hint)
    if found is None:
        return f"{hint} (child run {run_id})".lstrip()
    levels = int(found["levels"] or 1) + 1
    last = found["last"] or found["first"]
    note = f"(child run {run_id}; failed {levels} levels down, in run {last})"
    return f"{hint[: found.start()]} {note}".lstrip()


def refuse_reserved_params(operation: str, params_cls: type[Params]) -> None:
    """PARAM_NAME_RESERVED for a field of `operation`'s params that dispatch or the CLI would
    take as its own, so it could never be passed."""
    names = [f.name for f in dataclasses.fields(params_cls)]
    taken = next((n for n in names if n in DISPATCH_KEYWORDS), None)
    if taken is not None:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "PARAM_NAME_RESERVED",
            f"{operation} has a param `{taken}`, which dispatch takes as its own keyword",
            f"Rename `{taken}` in {params_cls.__name__} (e.g. `{taken}_name`): "
            f"{', '.join(DISPATCH_KEYWORDS)} are dispatch's own keywords, so a param of one "
            "of these names could never be passed.",
        )
    clash = global_flag_clashes(params_cls)
    if clash:
        name, flag = clash[0], "--" + clash[0].rstrip("_")
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "PARAM_NAME_RESERVED",
            f"{operation} has a param `{name}`, which the CLI would read as its global {flag} flag",
            f"Rename `{name}` in {params_cls.__name__} (e.g. `{name.rstrip('_')}_name`). "
            "The CLI keeps "
            + ", ".join("--" + n for n in GLOBAL_FLAG_NAMES)
            + "; only an option block (a Config field) may share one of these names, and the "
            "CLI shows it as --<name>-opts.",
        )


class LateParams:
    """A handler's `params_cls` that `read` gives when it is first asked for, for an operation
    whose params are slow to load (a kit's script): registering it, listing it
    (`Dispatcher.operations`) and answering for it in a runtime read nothing. They keep the
    rules of every handler's params (`refuse_reserved_params`), tested as they are read, so
    ones that can't be read fail their own operation only, and are read again the next time.
    One for each handler class."""

    def __init__(self, read: Callable[[], type[Params]]) -> None:
        self._read = read
        self._found: type[Params] | None = None

    def __get__(self, handler: Handler | None, owner: type[Handler]) -> type[Params]:
        if self._found is None:  # two calls at once read it twice, and find the same
            found = self._read()
            refuse_reserved_params(owner.name, found)
            self._found = found
        return self._found


def has_late_params(handler: type[Handler]) -> bool:
    """Whether reading `handler.params_cls` may load something: its params are `LateParams`."""
    return isinstance(inspect.getattr_static(handler, "params_cls"), LateParams)


class Handler(ABC):
    """The base of every operation. The docstring's first line is its one-line help."""

    name: ClassVar[str]  # "<module>.<operation>"
    module: ClassVar[str]
    # `LateParams` for the few whose params are slow to load
    params_cls: ClassVar[type[Params]] = Params
    safety_tier: ClassVar[SafetyTier]
    # "main": needs only main's own dependencies; "runtime": touches a driver or a remote
    # system, so the Dispatcher hands it to the executor
    runs_in: ClassVar[RunsIn] = "main"
    # True: it changes nothing, whatever its params: no file, no record, no program or job
    # started. Then it may run with recording off (`Dispatcher.read`: the console's page
    # loads). `safety_tier` doesn't say this: an S0 operation may repair an index or end what
    # is gone. tests/unit/test_reads_only.py runs each one that says so. S0 in main only
    reads_only: ClassVar[bool] = False
    # True: a main operation a runtime runs too, as a job's planned child (`planner.child`),
    # never a stand-in there: dataset's lake reads and writes (ADR 0004)
    child_in_runtime: ClassVar[bool] = False
    hidden: ClassVar[bool] = False  # left out of the CLI, completion and facades
    # True: it opens a program in the person's terminal (`docs.edit`, their editor). The console
    # never runs it: the terminal it would find is the one the console was started in
    needs_terminal: ClassVar[bool] = False
    # True: nobody else may have the level open while it runs (`backup.restore`, which replaces
    # the level's folders); it refuses to run otherwise. The console, which keeps a session open
    # for each level, makes such a call in that one, and nothing of the level beside it
    needs_level_alone: ClassVar[bool] = False
    # True: it also runs in a level whose folder is gone, where any other call is LEVEL_MISSING:
    # a restore, and what that asks. It makes nothing there but what the restore puts back
    level_may_be_gone: ClassVar[bool] = False
    # True: `--help` gives its whole docstring, which is then written for the person who runs it.
    # Else the first line alone, and the rest is for who reads the code
    full_help: ClassVar[bool] = False
    # True: only a child dispatch runs it; a top-level call gets CHILD_ONLY
    child_only: ClassVar[bool] = False
    # True: a child-only operation the session runs for itself (`Dispatcher.session_call`: its
    # record, its temp scopes). Any other child-only one needs a module's handler as caller
    session_runs: ClassVar[bool] = False
    # True: main plans the call before it runs it, as it plans a job's (`plan`), and its handler
    # then makes the calls its plan named and no other: a child as planned, a read it asked for
    # answered as the plan heard it, a deferred write once. Any other is NOT_GRANTED. It works
    # in a temp scope of its own (`request.planned`). For an operation whose params say what it
    # calls (a pipeline's document), so that what an explain shows is all it can do. What its
    # children call is theirs. In main only, and never a cursor's
    planned_in_main: ClassVar[bool] = False
    # True: a call of an operation `planned_in_main` may turn out to need a runtime (a pipeline
    # whose document has a source). Its plan says so (`Planner.as_job`), and the same call, one
    # run, is then a job: planned again as one, run in a runtime by this same handler, its
    # effects applied as any job's
    may_be_job: ClassVar[bool] = False
    # an operation of its own module that keeps each call whose plan said so (`Planner.at_end`).
    # Main runs it as the plan says it, with the status `running`, and once as the call ends:
    # done, failed, refused by the rest of its plan, or stopped. It takes `run` and `status`
    # (`cancelled` for one that was stopped), what the plan gave, and at the end as its value
    # the result as JSON (None for `cancelled`), with no secret of the call in it. A run
    # whose process was killed gets it as its session is finished, as `interrupted`, with no
    # more than its `run`. Only with `planned_in_main`. It may be told of one end again, by who goes
    # on for a main that was killed: the first one stays. A report with `tell_again` true asks for
    # that, as a part of it could not be written now
    ends_with: ClassVar[str | None] = None
    # True: what it warns of is a warning of the call whose handler dispatched it too, whatever that
    # one does with the result, and also when it then fails. For what is asked for its value alone,
    # so that nobody has to hand its warnings on: a folder of `storage.path`, whose first use makes
    # a scope
    warns_caller: ClassVar[bool] = False
    # False only for the tenant commands, which run on a Dispatcher without a tenant
    needs_tenant: ClassVar[bool] = True
    # False: it changes another level and never the tenant it runs in (promote), so an archived
    # tenant runs it all the same. For the tenants module alone
    changes_tenant: ClassVar[bool] = True
    # False: run history never records it (the session's own bookkeeping, reads of history)
    recorded: ClassVar[bool] = True
    # the report keys run history keeps of each call, when their values are short text,
    # numbers or yes/no; `KEY.*`: a mapping of names to such values, kept whole however many they
    # are (the version of each table that was read). Nothing else of the report is ever stored
    history_keys: ClassVar[tuple[str, ...]] = ()
    # the places in the result that hold a name and never a text of a source, a driver or a value
    # the call was given: a table's, a step's id. Each is the keys down to it, `*` for each item:
    # `report.steps.*.id`. What stands there is never taken for a secret it happens to hold, as
    # toft reads it again; of a mapping there (`metrics`), that goes for its keys
    result_names: ClassVar[tuple[str, ...]] = ()
    # the report's lists of records, each with its columns' types (str, int, float, bool,
    # list, dict), so a facade gives each as a table whose Arrow columns are typed even with
    # no row
    tables: ClassVar[Mapping[str, Mapping[str, type]]] = MappingProxyType({})
    # what the command line says under a listing that came out empty: where else to look
    none_found: ClassVar[str] = ""
    # by list of the report: its columns that a person at a terminal needs, those first that a
    # narrow one is to have
    shows_first: ClassVar[Mapping[str, tuple[str, ...]]] = MappingProxyType({})
    returns: ClassVar[Returns] = Returns.REPORT  # a fetch's VALUE; fetch_many's CURSOR
    # set (to a hint: how to give the value) for an operation that needs its value
    # (dataset.write's rows): main refuses a top-level call with none, VALUE_REQUIRED, right
    # after its params parse, before any planning and with no run; a child call is never
    # refused (fetch_all(to=) plans its write before a row exists)
    value_required: ClassVar[str | None] = None
    # what a call deletes, stops or replaces that no other call simply puts back, in a
    # sentence: the console asks with it before it runs one. Each S2 operation says it; a
    # field whose one value does so says it for that value (`Params`: asks_first)
    asks_first: ClassVar[str | None] = None
    # it deletes for good, so a person who types it at a terminal is asked too (`toft.cli.deleting`,
    # with `asks_first`). Its names are the lists of its dry run's report that say what would go:
    # nobody is asked when all are empty. (): it always deletes the one thing it is given, and the
    # whole report says which. None: it never does. A field whose one value does so says it
    # (`deletes_for_good` in its metadata)
    deletes_for_good: ClassVar[tuple[str, ...] | None] = None
    # the keys of its report that hold what the person wrote (a table's `note`): nothing of toft's
    # is put into it where the answer is shown
    persons_words: ClassVar[tuple[str, ...]] = ()
    # an S0 operation that changes something only when it is asked to: by which params, as the
    # command line has them (`--repair`). Its tier says that it reads, so a screen says this too
    changes_with: ClassVar[tuple[str, ...]] = ()
    # a hidden read of its own module, with params of the same names, that says which day each date
    # word of a call is (`dates`: its `word` and `day`), and the day they count from (`today`;
    # `now`: this computer's), and which given value can't be read (`wrong`: its `name`, the
    # `param` it is in, `message` and `hint`). The console shows them above the button that runs
    # the call, and gives the call that day as its `today`
    days_by: ClassVar[str | None] = None

    def __init__(self) -> None:
        self.state = HandlerState.CREATED
        self._context: HandlerContext | None = None

    @property
    def context(self) -> HandlerContext:
        if self._context is None:
            raise HandlerStateError(f"{self.name}: the context is only available after init()")
        return self._context

    def init(self, context: HandlerContext) -> None:
        if self.state is not HandlerState.CREATED:
            raise HandlerStateError(f"{self.name}: cannot init while {self.state.value}")
        self._context = context
        try:
            self.on_init(context)
        except BaseException:
            self.state = HandlerState.FAILED
            raise
        self.state = HandlerState.READY

    def handle(self, request: Request) -> Outcome:
        if self.state is not HandlerState.READY:
            raise HandlerStateError(f"{self.name}: cannot handle while {self.state.value}")
        return self.on_handle(request)

    def shutdown(self) -> None:
        """Idempotent; runs `on_shutdown` once if `on_init` ran, also when it failed."""
        if self.state in (HandlerState.STOPPED, HandlerState.CREATED):
            self.state = HandlerState.STOPPED
            return
        self.state = HandlerState.STOPPED
        self.on_shutdown()

    @classmethod  # noqa: B027 - optional hook
    def plan(cls, params: Params, planner: Planner) -> None:
        """Optional, for a runtime operation, or one `planned_in_main`: tell main's planner what
        a call needs before it runs (features, reads answered now, children, deferred writes;
        see `Planner`). Main has already added the plugin's base feature and planned every
        `complete="profile"` param."""

    @classmethod
    def runtime_call(cls, params: Params, planner: Planner) -> tuple[str, Mapping[str, Any]] | None:
        """Optional, for a main operation whose work is one call of a runtime operation (a saved
        query's fetch is db's): that operation and its params, so an explain can say what the
        call needs. `planner` answers main's questions, as in `plan`. None: it makes none."""
        return None

    def on_init(self, context: HandlerContext) -> None:  # noqa: B027 - optional hook
        """Optional: make sure the config and drivers are usable, open long-lived resources."""

    @abstractmethod
    def on_handle(self, request: Request) -> Outcome:
        """Do the work for one request."""

    def on_shutdown(self) -> None:  # noqa: B027 - optional hook
        """Optional: close resources. Must tolerate a partial init."""


@dataclass(frozen=True, kw_only=True)
class OperationInfo:
    """What one operation declares, as the CLI's help, shell completion and the facades read
    it: its name and module, its tier, its one-line help (the docstring's first line), where
    it runs, whether it needs a tenant, is hidden or child-only, its report's tables
    (`Handler.tables`), and whether it returns a value or opens a cursor (the fetch verbs), or
    a preview. Its params, and whether they take `dry_run`, are read from its handler when
    asked for: with `late` that loads something, so ask it of the operation at hand, never of
    every one."""

    name: str
    module: str
    safety_tier: SafetyTier
    help: str
    handler: type[Handler] = field(repr=False)
    needs_tenant: bool
    hidden: bool
    child_only: bool
    runs_in: RunsIn
    tables: Mapping[str, Mapping[str, type]] = field(default_factory=dict, hash=False)
    returns: Returns = Returns.REPORT
    value_required: str | None = None  # `Handler.value_required`: the CLI refuses it itself
    asks_first: str | None = None  # `Handler.asks_first`: a screen asks before it runs it
    deletes_for_good: tuple[str, ...] | None = None  # `Handler`'s: a typed command asks too
    persons_words: tuple[str, ...] = ()  # `Handler`'s: shown as they were written
    needs_terminal: bool = False  # `Handler.needs_terminal`: no screen runs it
    needs_level_alone: bool = False  # `Handler.needs_level_alone`: the console steps aside
    more_help: str = ""  # what `--help` says after `help` (`Handler.full_help`)
    none_found: str = ""  # `Handler.none_found`: said under an empty listing
    # `Handler.shows_first`: what a narrow terminal has of each listing
    shows_first: Mapping[str, tuple[str, ...]] = field(default_factory=dict, hash=False)

    @property
    def late(self) -> bool:
        return has_late_params(self.handler)

    @property
    def params_cls(self) -> type[Params]:
        return self.handler.params_cls

    @property
    def dry_run(self) -> bool:
        return any(f.name == "dry_run" for f in dataclasses.fields(self.params_cls))


# operations of debox that toft has under another name, for whoever types the old one
MOVED_OPERATIONS: Mapping[str, str] = MappingProxyType({"storage.write_parquet": "files.write"})


def moved_hint(operation: str) -> str | None:
    """Where `operation` went, if it moved (`MOVED_OPERATIONS`): what the Dispatcher, the CLI
    and a facade say for its old name, instead of a close name."""
    to = MOVED_OPERATIONS.get(operation)
    return None if to is None else f"{operation} moved: use {to} (s.{to}(table, ...))"


def value_required_error(operation: str, hint: str) -> HandlerError:
    """VALUE_REQUIRED: `operation` needs a value (`Handler.value_required`), and the call
    gave none; `hint` says how to give one. Main and the CLI refuse alike."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "VALUE_REQUIRED",
        f"{operation} needs a value, and none was given",
        hint,
    )
