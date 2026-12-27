"""The planner: what main works out before a call runs in a runtime.

A job gets everything it needs at the start and can never ask for more, so main plans the
call first. `Planner.plan(handler, params)` adds the plugin's base feature, plans every
`complete="profile"` param with `profile` (resolved only in the call's own dry run, which
reads nothing through it: no secret, no engine feature), then runs the handler's
`plan(params, planner)` hook, which may name:

- `feature(name)`: a feature the runtime must install (`db[oracle]`);
- `profile(name)`: a profile's settings and secret, answered now, and its engine feature;
- `ask(operation, **params)`: a main-side S0 read, run now and answered from the ticket;
- `child(operation, **params)`: a runtime operation the job may run, planned too (or a main
  one marked `child_in_runtime`, which the runtime runs itself: ADR 0004);
- `defer(operation, **params)`: a main-side write main runs once the job is done;
- `use_runtime(name)`: the runtime the call must run in;
- the file helpers (`toft.dispatch.files`): `resolve_source(params)`, a `FileSource`'s file
  through storage; `stage(path)`, an outside file copied into the call's temp scope;
  `download_targets(params, classification=...)`, a `FileTarget`'s folder grant; and
  `fetch_targets(params)`, `fetch_all(to=)`'s `dataset.write` child.

Each question runs through the Dispatcher now, as the plugin's own module, so owner checks
see the plugin, not main, and run history records it. `Plan.ticket(...)` turns the result
into the single-use `Ticket` handed to the runtime.

Only the executor's module gets a planner (`Dispatcher.planner_for`): planning asks main's
questions in the plugin's name. A dry run (`dry_run=True`) plans no write: it defers nothing
and refuses an ask that would write. Explain (`explain=True`) plans the same way and never
fetches a secret, so neither changes anything; what it leaves out it names instead
(`Plan.would_ask`, `Plan.would_defer`), so `runtimes explain` can say what the call would be
granted.

An operation that runs in main and says so (`Handler.planned_in_main`) is planned the same way,
for the Dispatcher to hold its handler to (`Grants.from_plan`): its `child` may name any
operation, which main plans again when it is called. So this plan keeps no secret and copies
nothing for a child, and `at_end` says what the operation it ends with is told. One that may
turn out to be a job (`Handler.may_be_job`) says so with `as_job`: main's plan ends there, and the
executor plans the call again as a job's, with what this plan heard (`for_job`).

A plan has one time, `planned_at`: main's local time with its UTC offset, fixed when planning
starts, so the runtime fills `{date}` and `{time}` as main would have, after midnight too.

Secrets: `profile` keeps a profile's secret as an `Answer` for the ticket. What `child` is given
in a secret param is a secret of the call (`mark_open` says what is none), and a file's name one
stands in is kept in no history (`mark_names`). No `repr` here shows answers, params or reports,
and no error carries a value.
"""

from __future__ import annotations

import copy
import dataclasses
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from toft.contracts import (
    Answer,
    AnsweredPath,
    Call,
    DeferredGrant,
    Issue,
    PlannedOutside,
    RefusedCall,
    Ticket,
)
from toft.core.classification import Classification, check_classification
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import new_id
from toft.core.interrupts import finishes, interruptible
from toft.core.params import Params, day_fields, on_day, parse, secret_values
from toft.core.personal import from_tenant, personal_part, personal_read_only
from toft.core.scoped_paths import OutsidePath, ScopedPath
from toft.core.tenant import tenant_required
from toft.dispatch import downloads, files
from toft.dispatch.connectors import platform_owner
from toft.dispatch.executor import no_executor
from toft.dispatch.fetch import LAKE_WRITE, FetchHandler, LakeTarget, lake_write_params
from toft.dispatch.handler import Handler, HandlerContext
from toft.dispatch.values import temp_scope
from toft.dispatch.wire import fields_from_json, fields_to_json, to_json

PROFILE = "profile"  # the `complete` metadata of a param that names a profile
FOLDER_WRITE = "storage.write_file"  # the one operation a `path_under` grant can allow
RESOLVE_OPERATION = "vault.resolve"  # a profile's platform and settings, never its secret
# the vault's read that gives a profile's secret: S0, so only this name keeps `ask` from it
SECRET_OPERATION = "vault.secret"


class _Verb(StrEnum):
    """The verb a planned call came through: it says where the operation must run."""

    ASK = "ask"  # a main-side read, run now
    DEFER = "defer"  # a main-side write, run after the call
    CHILD = "child"  # a runtime operation the job runs itself

    @property
    def runs_in(self) -> str:
        return "runtime" if self is _Verb.CHILD else "main"


def call_of(caller: str, operation: str, params: Params) -> Call:
    """The `Call` of `operation` made by module `caller`, with every param (defaults too) as
    JSON values. Planning and the runtime's grants both build calls with this, so they match
    whether a param was given or left to its default."""
    return Call(caller, operation, fields_to_json(params, f"the params of {operation}"))


def secrets_of(call: Call, params_cls: type[Params]) -> set[str]:
    """What the params of `call` keep secret (`secret_values`), which its text alone doesn't say."""
    raw = fields_from_json(params_cls, dict(call.params))
    return secret_values(parse(params_cls, raw, caller=call.module))


def _answered(value: Any) -> AnsweredPath | None:
    """A read's value as an answer carries it: a `ScopedPath` as the data a runtime makes the
    same path from (where storage placed its scope, and the folder's real path then)."""
    if not isinstance(value, ScopedPath):
        return None
    placed = value.placed()
    return AnsweredPath(
        scope=value.scope,
        folder=placed.folder,
        root=placed.root,
        relative=value.relative,
        writable=value.writable,
        read_only=value.read_only,
    )


def ticket_params(params: Params, caller: str | None) -> dict[str, Any]:
    """The params a ticket carries, for the runtime to parse them as main did: every field as
    JSON, less the internal fields of a top-level call (`caller` None). Only a calling module
    can set those, so they hold their defaults, and a top-level parse refuses them."""
    data = fields_to_json(params, "the call's params")
    if caller is None:
        internal = {f.name for f in dataclasses.fields(params) if f.metadata.get("internal")}
        data = {k: v for k, v in data.items() if k not in internal}
    return data


def _plugin_versions(*operations: str) -> dict[str, str]:
    """Main's version of each plugin the ticket's calls name, the modules the worker loads
    for it, so a runtime built for an older plugin is caught (RUNTIME_STALE). A module with
    no `toft-<name>` distribution (a managing module: toft's own version covers it) is left
    out."""
    versions: dict[str, str] = {}
    for name in dict.fromkeys(op.split(".")[0] for op in operations):
        try:
            versions[name] = version(f"toft-{name}")
        except PackageNotFoundError:
            continue
    return versions


def _local_now() -> datetime:
    """Now, in main's local time zone, with its UTC offset (a test stands in for it)."""
    return datetime.now().astimezone()


def local_now() -> datetime:
    """This computer's local time, with its UTC offset: what a call that is made now has for its one
    time (`Dispatcher.call_time`)."""
    return _local_now()


@dataclass(frozen=True, kw_only=True)
class Plan:
    """What one call was planned to need and be allowed. Its answers can hold secrets, so its
    repr counts them."""

    features: tuple[str, ...]
    answers: tuple[Answer, ...]
    children: tuple[Call, ...]
    deferred: tuple[DeferredGrant, ...]
    # the outside paths main bound for the call and its children, which the runtime binds
    outside: tuple[PlannedOutside, ...] = ()
    refused: tuple[RefusedCall, ...] = ()  # the children whose own plan refused them, and why
    # what would refuse a part of the call, as it says it itself: in a plan for the features only
    unsure: tuple[Issue, ...] = ()
    runtime: str | None = None  # the runtime the call must run in; None: the executor picks
    made_for: str | None = None  # what that runtime was made for (`pipeline:ID`)
    takes_over: str | None = None  # and whose becomes it when there is none (`draft:NAME`)
    exact: bool = False  # that runtime is to hold `features`, and no others in the end
    # a call planned in main that said it is a job: main's own plan of it says no more than what
    # it heard until then, and the executor plans it whole (`Planner.for_job`)
    as_job: bool = False
    tenant: str | None  # None outside a tenant: such a plan builds no ticket
    environment: str | None
    run_id: str
    temp: str | None  # the call's temp scope, where its runtime works; None in explain
    planned_at: datetime
    profiles: tuple[str, ...] = ()  # the profiles it planned, by name
    # explain only, never in a ticket: the secret answers it did not fetch and the writes it
    # did not defer, which the call would be granted
    would_ask: tuple[Call, ...] = field(default=(), repr=False)
    would_defer: tuple[DeferredGrant, ...] = field(default=(), repr=False)

    def __repr__(self) -> str:
        return (
            f"Plan(features={self.features!r}, answers={len(self.answers)}, "
            f"children={len(self.children)}, deferred={len(self.deferred)}, "
            f"runtime={self.runtime!r})"
        )

    def ticket(
        self,
        *,
        operation: str,
        params: Mapping[str, Any],
        configs: Mapping[str, Mapping[str, Any]],
        value_in: str | None = None,
        caller: str | None = None,
    ) -> Ticket:
        """The single-use ticket for this plan: the call (`params` as `ticket_params` gives
        them), the module configs the job needs, and everything planned. A job runs in a
        tenant and works in its call's temp scope: TENANT_REQUIRED or TEMP_REQUIRED when the
        plan has none."""
        if self.tenant is None:
            raise tenant_required()
        if self.temp is None:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "TEMP_REQUIRED",
                f"the plan of {operation} has no temp scope for its runtime to work in",
                "This is a bug in the executor: plan a call that will run with "
                "dispatcher.planner_for(..., temp_scope=...), never an explain planner.",
            )
        return Ticket(
            ticket_id=new_id(),
            toft_version=version("toft"),
            plugin_versions=_plugin_versions(
                operation,
                *(c.operation for c in self.children),
                *(a.call.operation for a in self.answers),
                *(d.call.operation for d in self.deferred),
            ),
            tenant=self.tenant,
            environment=self.environment,
            runtime=self.runtime,
            run_id=self.run_id,
            operation=operation,
            params=params,
            caller=caller,
            features=self.features,
            configs=configs,
            answers=self.answers,
            children=self.children,
            deferred=self.deferred,
            outside=self.outside,
            refused=self.refused,
            temp=self.temp,
            value_in=value_in,
            planned_at=self.planned_at,
        )


@dataclass(frozen=True)
class _Profile:
    """A planned profile's two reports, fetched once for the whole plan."""

    resolved: Mapping[str, Any]
    secret: Mapping[str, Any] | None = field(repr=False)  # None when explaining


@dataclass
class _State:
    """What one plan collects; a child's planner adds to its parent's."""

    planned_at: datetime
    features: dict[str, None] = field(default_factory=dict)  # an ordered set
    answers: dict[str, Answer] = field(default_factory=dict)  # by Call.key()
    # what each question's caller was given: its report, and the value that stays in main
    heard: dict[str, tuple[Mapping[str, Any], Any]] = field(default_factory=dict)
    children: dict[str, Call] = field(default_factory=dict)  # by Call.key()
    deferred: list[DeferredGrant] = field(default_factory=list)  # each one grants one write
    outside: dict[str, PlannedOutside] = field(default_factory=dict)  # by the text given
    refused: dict[str, RefusedCall] = field(default_factory=dict)  # children, by Call.key()
    unsure: list[Issue] = field(default_factory=list)
    profiles: dict[str, _Profile] = field(default_factory=dict)  # by name
    would_ask: dict[str, Call] = field(default_factory=dict)  # explain: by Call.key()
    would_defer: list[DeferredGrant] = field(default_factory=list)  # explain
    runtime: str | None = None
    made_for: str | None = None
    takes_over: str | None = None
    exact: bool = False
    chain: list[str] = field(default_factory=list)  # operations being planned, outermost first
    in_main: bool = False  # main runs the planned call itself, and each child is a call of its own
    as_job: bool = False  # a call planned in main that is a job after all (`Planner.as_job`)


@dataclass
class Ending:
    """What a plan said of its call's end (`Planner.at_end`), for the Dispatcher to pass on
    even when the rest of the plan was refused; None: nothing is to be written of it. `begin`
    writes that the call began, once `params` is known.

    Of a call that is a job its executor adds, before the job's temp scope goes, what the job
    last wrote of its `progress` (`toft.dispatch.progress.write_progress`), and that it was
    `cancelled` (`toft runs cancel`)."""

    params: dict[str, Any] | None = None
    begin: Callable[[], None] | None = None
    progress: Mapping[str, Any] | None = None
    cancelled: bool = False

    def said(self, params: dict[str, Any]) -> None:
        if self.params is not None:  # said by the plan before a job's
            return
        self.params = params
        if self.begin is not None:
            self.begin()


class Planner:
    """Collects what one call needs. Get one from `Dispatcher.planner_for`. `context` is the
    planned module's own context: every question is asked as that module, and `contexts`
    gives a child's module its own. Both stay private: a plan hook has the planner's verbs
    only, so it cannot dispatch past them (fetch a secret in explain, say)."""

    def __init__(
        self,
        context: HandlerContext,
        *,
        contexts: Callable[[str], HandlerContext],
        run_id: str,
        temp_scope: str | None,
        dry_run: bool = False,
        explain: bool = False,
        features_only: bool = False,
        ending: Ending | None = None,
        at: datetime | None = None,
        notes: list[Issue] | None = None,
    ) -> None:
        self._context = context
        self.run_id = run_id
        self.temp_scope = temp_scope
        self.dry_run = dry_run or explain  # explaining must not change anything either
        self.explain = explain
        # the plan is for the runtime alone (to prepare it, say), explaining: a hook that would
        # refuse the call for what a run gives it (a value, a table) goes on without that
        self.features_only = features_only
        self.call_dry_run = dry_run  # the call's own: explaining one names no write
        self._contexts = contexts
        self._ending = Ending() if ending is None else ending
        self._notes = notes  # the warnings of the call that is planned; None when it only explains
        self._state = _State(planned_at=local_now() if at is None else at)

    def __repr__(self) -> str:
        return f"Planner(module={self.module!r}, run_id={self.run_id!r})"

    @property
    def module(self) -> str:
        """The module this planner asks as: the planned call's, or a child's."""
        return self._context.module

    @property
    def config(self) -> ModuleConfig:
        """The planned module's config, which the job's handlers get too."""
        return self._context.config

    @property
    def call_scope(self) -> str:
        """The name of the call's own temp scope, where its job works and a shortcut keeps
        the file it downloads (`toft.dispatch.shortcuts`); a stand-in in explain, which
        makes none."""
        return downloads.call_scope(self.temp_scope)

    def is_call_scope(self, scope: str | None) -> bool:
        """Whether `scope` is the call's own temp scope: a file there is one the job itself
        makes, so main can look at nothing yet, and nothing needs granting."""
        return scope == self.call_scope

    def has_operation(self, operation: str) -> bool:
        """Whether an installed module provides `operation`."""
        return any(o.name == operation for o in self._context.dispatcher.operations())

    @property
    def planned_at(self) -> datetime:
        """The plan's one time: main's local time when the call was made (`Dispatcher.call_time`),
        with its UTC offset. The ticket carries it."""
        return self._state.planned_at

    # -- planning a call ----------------------------------------------------------------

    @finishes  # so that Ctrl-C leaves run history closed
    def plan(self, handler: type[Handler], params: Params) -> Plan:
        """Plan one call: its base feature, its profile params, then its own `plan` hook."""
        self._state.in_main = handler.planned_in_main and not self._state.as_job
        with self._context.dispatcher.history_kept_open():  # each question is a run of its own
            interruptible(self._plan_handler)(handler, params)
        return self.finish()

    def finish(self) -> Plan:
        """The plan so far. Each plugin an answer or a (would-be) deferred write names joins
        its features: the worker loads that module to answer from the ticket."""
        s, tenant = self._state, self._context.tenant
        named = (*s.answers.values(), *s.deferred, *s.would_defer)
        asked = _plugin_versions(*(item.call.operation for item in named))
        return Plan(
            features=tuple(dict.fromkeys([*s.features, *asked])),
            answers=tuple(s.answers.values()),
            children=tuple(s.children.values()),
            deferred=tuple(s.deferred),
            outside=tuple(s.outside.values()),
            refused=tuple(s.refused.values()),
            unsure=tuple(s.unsure),
            runtime=s.runtime,
            made_for=s.made_for,
            takes_over=s.takes_over,
            exact=s.exact,
            as_job=s.as_job,
            tenant=tenant.name if tenant else None,
            environment=tenant.environment if tenant else None,
            run_id=self.run_id,
            temp=self.temp_scope,
            planned_at=s.planned_at,
            profiles=tuple(sorted(s.profiles)),
            would_ask=tuple(s.would_ask.values()),
            would_defer=tuple(s.would_defer),
        )

    def _plan_handler(self, handler: type[Handler], params: Params) -> None:
        chain = self._state.chain
        if handler.name in chain:
            loop = " → ".join([*chain[chain.index(handler.name) :], handler.name])
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "PLAN_CYCLE",
                f"planning {handler.name} loops back to an operation being planned",
                f"{loop}: remove the `planner.child` call that loops.",
            )
        chain.append(handler.name)
        try:
            self.feature(handler.module)
            for f in dataclasses.fields(params):
                value = getattr(params, f.name)
                if f.metadata.get("complete") == PROFILE and value is not None:
                    self._plan_profile(value)
                self._place_outside(value)
            self._run_hook(handler, params)
        finally:
            chain.pop()

    def _plan_profile(self, name: str) -> None:
        """A profile param: `profile`, or in the call's own dry run, which reads nothing
        through it, the profile resolved only (no secret fetched, no engine feature)."""
        if self.call_dry_run:
            self.ask(RESOLVE_OPERATION, name=name)
        else:
            self.profile(name)

    def _place_outside(self, value: Any) -> None:
        """Keep what main found binding each outside path of a params field (alone or in a
        list), for the ticket: the runtime binds the same path from it. One left unbound (a
        field's SCOPE:PATH) is its handler's to read in the scope."""
        for path in value if isinstance(value, list | tuple) else (value,):
            if isinstance(path, OutsidePath) and path.is_bound():
                self._state.outside[path.given] = PlannedOutside.of(path.given, path.placement())

    def _run_hook(self, handler: type[Handler], params: Params) -> None:
        """Run `handler`'s plan hook. A bug in it (any exception but a HandlerError) becomes
        UNEXPECTED_ERROR naming its type only, as the Dispatcher reports a handler's: its
        message can hold a secret or a bound value. A path past the system's limit is no bug."""
        try:
            handler.plan(params, self)
        except HandlerError:
            raise
        except Exception as exc:
            if long := files.too_long(exc, f"{handler.name} needs a file that can't be used"):
                raise long from None
            report = f" with run id {self.run_id}" if self.run_id else ""
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "UNEXPECTED_ERROR",
                f"{type(exc).__name__} while planning {handler.name}",
                f"This is a bug in the {handler.module} plugin's plan() hook; report it{report}.",
            ) from None

    def for_job(self, temp_scope: str) -> Planner:
        """The planner that plans the same call as a job's, for the executor, once this one's plan
        said it is one: it hears again what this one heard, and has the plan's one time."""
        planner, before = copy.copy(self), self._state
        planner.temp_scope = temp_scope
        planner._notes = None  # this one's said it
        planner._state = _State(
            planned_at=before.planned_at,
            answers=dict(before.answers),
            heard=dict(before.heard),
            as_job=True,
        )
        return planner

    def _for_module(self, module: str) -> Planner:
        """A planner that asks as `module` (a child's) and adds to this plan."""
        planner = copy.copy(self)  # the same state: what the child needs is the call's too
        planner._context = self._contexts(module)
        return planner

    # -- what a plan() hook may do --------------------------------------------------------

    def feature(self, name: str) -> None:
        """The runtime must install feature `name` (`db[oracle]`, `toolkit[xlsx]`)."""
        self._state.features.setdefault(name, None)

    def profile(self, name: str) -> Mapping[str, Any]:
        """Resolve profile `name` (`vault.resolve`) and fetch its secret (`vault.secret`) now,
        keeping both answers, and add the engine feature of the plugin that owns its platform
        (`<plugin>[<platform>]`). Returns the resolved profile, never the secret. A profile
        planned twice is fetched once, and answered for each module that plans it (the job's
        vault calls are granted by module); explaining, the secret is named (`would_ask`),
        never fetched."""
        known = self._state.profiles.get(name)
        if known is None:
            resolved = self.ask(RESOLVE_OPERATION, name=name)
            platform = resolved.get("platform")
            owner = platform_owner(self._context.dispatcher.modules(), platform, name)
            self.feature(f"{owner.name}[{platform}]")
            secret = None
            _, parsed = self._parse(_Verb.ASK, SECRET_OPERATION, {"name": name})
            if self.explain or self._state.in_main:  # the call that uses it fetches it
                self._would_ask(parsed)
            else:  # the planner's own read: `ask` refuses it
                secret, _ = self._answer(SECRET_OPERATION, {"name": name}, parsed)
            self._state.profiles[name] = _Profile(resolved, secret)
            return resolved
        for operation, report in (
            (RESOLVE_OPERATION, known.resolved),
            (SECRET_OPERATION, known.secret),
        ):
            _, parsed = self._parse(_Verb.ASK, operation, {"name": name})
            if report is not None:
                self._keep(operation, parsed, report)
            elif self.explain or self._state.in_main:  # another module's planning names it too
                self._would_ask(parsed)
        return known.resolved

    def _would_ask(self, parsed: Params) -> None:
        """Explaining: the secret this module would be answered, named, never fetched."""
        call = call_of(self._context.module, SECRET_OPERATION, parsed)
        self._state.would_ask.setdefault(call.key(), call)

    def ask(self, operation: str, /, **params: Any) -> Mapping[str, Any]:
        """Run the read-only (S0) main-side `operation` now, as this module, and keep its
        report for the job, which gets it without asking main again. The same question again,
        from the hook of a child too, has the same answer. Returns the report as
        the job will see it (JSON values). A write is planned with `defer`, never asked, and a
        secret with `profile`."""
        return self._ask(operation, params)[0]

    def path(self, scope: str, relative: str = "", *, write: bool = False) -> ScopedPath:
        """`ask storage.path(scope, relative, write)`, returning the `ScopedPath` storage gave,
        for a plan that must look inside a scope now (dataset: whether a table's Delta log is
        there). The job gets the same path when it asks the same. `write=True` is refused in a
        dry run, as `ask` refuses it."""
        params = {"scope": scope, "relative": relative, "write": write}
        return self._ask("storage.path", params)[1]

    def _ask(self, operation: str, params: dict[str, Any]) -> tuple[Mapping[str, Any], Any]:
        """`ask`, returning the call's value too (storage.path's `ScopedPath`), which stays in
        main. A question the plan asked before, as the same module, is not asked again."""
        if operation == SECRET_OPERATION:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "ASK_SECRET",
                f"`ask` never fetches a secret ({SECRET_OPERATION})",
                "Plan the profile with planner.profile(name): it fetches the secret for the "
                "job, never in explain, and adds the feature of the plugin that owns its "
                "platform.",
            )
        cls, parsed = self._parse(_Verb.ASK, operation, params)
        if cls.safety_tier != "S0":
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "ASK_NOT_READ_ONLY",
                f"{operation} is {cls.safety_tier}, so it may change something, and `ask` "
                "would run it now, while planning",
                f"`ask` runs read-only (S0) operations only. Plan it with "
                f"`planner.defer({operation!r}, ...)`: main runs it after the call, and never "
                "in a dry run.",
            )
        if self.dry_run and getattr(parsed, "write", False) is True:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "PLAN_WRITE_IN_DRY_RUN",
                f"{operation} with write=True would write, which a dry run or explain must not",
                "Leave write=True out of the ask in a dry run (planner.dry_run), or plan the "
                "write with `planner.defer`.",
            )
        self._refuse_personal_path(parsed)
        self._refuse_of_personal(operation, parsed)
        key = call_of(self._context.module, operation, parsed).key()
        if key not in self._state.heard:
            self._state.heard[key] = self._answer(operation, params, parsed)
        report, value = self._state.heard[key]
        return copy.deepcopy(report), value  # one asker may change its own: no other sees it

    def _refuse_personal_path(self, parsed: Params) -> None:
        """PERSONAL_NOT_COPIED for a scope of personal's in a tenant's plan. In main, storage
        lets a module read its own scope there, to show it; a job uses only its tenant's."""
        scope, tenant = getattr(parsed, "scope", None), self._context.tenant
        if tenant is None or not from_tenant(tenant) or not isinstance(scope, str):
            return
        theirs = personal_part(scope)
        if theirs is not None:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "PERSONAL_NOT_COPIED",
                f"a tenant's runs and jobs use only its own files, and `{scope}` is personal's",
                "Take a copy into a scope of this tenant's, in a notebook with s = toft.init(): "
                f"data = s.personal.dispatch('storage.path', scope={theirs!r}, "
                "relative='FILE').value.read_bytes(), then s.dispatch('storage.write_file', "
                "data, scope='SCOPE', path='FILE').",
            )

    def _refuse_of_personal(self, operation: str, parsed: Params) -> None:
        """PERSONAL_NOT_COPIED for what a job planned through `s.personal` in a tenant's session
        asks main: it is the tenant's job, in the tenant's runtime, and its ticket would carry
        what personal answers (a path, a profile's settings and secret). PERSONAL_READ_ONLY for
        a path to write in. What main runs itself reads personal by hand."""
        tenant = self._context.tenant
        if tenant is None or not tenant.read_only or self._state.in_main:
            return
        if getattr(parsed, "write", False) is True:
            self._refuse_change(operation)
        call = self._state.chain[0] if self._state.chain else self.module
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "PERSONAL_NOT_COPIED",
            f"{call} would take what {operation} answers of personal's into a "
            "job of this tenant, and a tenant's jobs use only its own things",
            "Copy what it needs into this tenant and call it there, without `personal`. A lake "
            "table, in a notebook with s = toft.init(): s.dataset.write('LAKE.TABLE', "
            "value=s.personal.dataset.fetch_all(table='LAKE.TABLE')). Or make the call in a "
            f'personal session: toft --tenant {tenant.name} ..., or toft.init(tenant="'
            f'{tenant.name}") in a new kernel.',
        )

    def _refuse_change(self, operation: str) -> None:
        """PERSONAL_READ_ONLY for a write planned at personal from a tenant's session, whatever
        its tier: a job has none there, so the tenant's next session can finish one whose own
        session is gone."""
        tenant = self._context.tenant
        if tenant is not None and tenant.read_only:
            raise personal_read_only(tenant.name, operation)

    def _answer(
        self, operation: str, params: dict[str, Any], parsed: Params
    ) -> tuple[Mapping[str, Any], Any]:
        """Run `operation` now, as this module, and keep its report as an answer. Returns the
        report and the call's value (storage.path's `ScopedPath`), which stays in main: the
        answer carries a `ScopedPath` as data, so the job's same read gets the same path."""
        days = {day: getattr(parsed, day) for day in day_fields(type(parsed)).values()}
        done = self._context.dispatch(operation, **{**params, **days})
        report = to_json(done.report, f"the report of {operation}")
        self._keep(operation, parsed, report, _answered(done.value))
        return report, done.value

    def _keep(
        self,
        operation: str,
        parsed: Params,
        report: Mapping[str, Any],
        path: AnsweredPath | None = None,
    ) -> None:
        """Keep `report` (and `path`, the read's ScopedPath as data) as this module's answer to
        `operation` with `parsed` params."""
        call = call_of(self._context.module, operation, parsed)
        # a profile's secret: the runtime marks it, so no result it sends back holds it
        secret = operation == SECRET_OPERATION
        self._state.answers[call.key()] = Answer(call, report, secret=secret, path=path)

    def child(self, operation: str, /, **params: Any) -> Classification | None:
        """The job may run the runtime operation `operation` itself, in the same runtime (or a
        main one marked `child_in_runtime`: dataset's lake reads and writes, ADR 0004); a call
        that is `planned_in_main` may name any operation. What its params keep secret is a secret
        of this call from here on (`mark_open` says what is none). It is planned too (its features,
        profiles, questions and writes join this plan), so what refuses it refuses this call;
        it is granted before that, for a plan that takes its refusal for an answer: the job
        that calls it then hears that refusal, and it does not run. Returns the level its rows
        will have, when it is a fetch that knows it (`FetchHandler.planned_classification`)."""
        cls, parsed = self._parse(_Verb.CHILD, operation, params)
        self._context.dispatcher.refuse_by_tenant(cls)
        # its outside paths checked now, as the Dispatcher checks a call's: the runtime binds
        # them from what main found, having no TOFT_HOME of its own
        parsed = self._context.dispatcher.bound(parsed)
        self._context.dispatcher.mark_planned(self._context, parsed)
        call = call_of(self._context.module, operation, parsed)
        self._state.children.setdefault(call.key(), call)
        planner = self._for_module(cls.module)
        try:
            planner._plan_handler(cls, parsed)
            if not issubclass(cls, FetchHandler):
                return None
            return cls.planned_classification(parsed, planner.ask)
        except HandlerError as exc:
            self._state.refused[call.key()] = RefusedCall(call, Issue.from_error(exc))
            raise

    def mark_open(self, *values: Any) -> None:
        """Say that `values`, which the plan gives children as binds, are no secrets, before it
        plans them: what `HandlerContext.mark_open` says as the call runs, here for main, where a
        job's handler never runs."""
        self._context.mark_open(*values)

    def day_unused(self, param: str) -> None:
        """Say that nothing in the call counts from its day, which is in `param` (a field's
        `day_words`). One that toft gave it (`toft.core.params.on_day`) is then forgotten in run
        history, so the call made again is given none; one that the caller gave is a warning. A plan
        that only explains says nothing, nor does a child's."""
        if self._notes is None or len(self._state.chain) != 1 or self._context.drop_day(param):
            return
        self._notes.append(
            Issue(
                "DAY_NOT_USED",
                f"`{param}` changed nothing: no value of this call is a date word",
                f"Leave `{param}` out, or give a value that is a date as a date word, such as "
                "@yesterday, which is worked out from that day.",
            )
        )

    def mark_names(self, *names: str) -> None:
        """What `HandlerContext.mark_names` says of a file's name, before the plan asks or refuses
        anything by it. `download_targets` says it of its own."""
        self._context.mark_names(*names)

    def goes_on(self, refusal: HandlerError) -> None:
        """A plan for the features alone (`features_only`) goes on past `refusal`, which would end
        a run, in the words the run would give: who prepares the runtime is told of it."""
        self._state.unsure.append(Issue.from_error(refusal))

    def defer(
        self,
        operation: str,
        /,
        *,
        allocate: Sequence[str] = (),
        path_under: str | None = None,
        known_files: Sequence[str] = (),
        **params: Any,
    ) -> Mapping[str, str]:
        """The job may ask main to run the main-side write `operation` once it finishes: one
        write per `defer` (defer twice for two). `allocate` names params of `operation` that
        main fills now, each with a new id, which the job gets back from the write's stand-in
        (it leaves them out). Returns those ids, in a dry run too, where nothing is granted.
        `path_under` grants a folder instead of one path, for `storage.write_file` only: a
        relative folder (`orders/2026`, or "" for the scope itself) whose names Windows takes
        as they are. `known_files` are the paths in the scope of the files under it that the plan
        knows already: a value of the call may stand in such a name (`orders_2026-12-26.csv`),
        and in no other."""
        ids = self._allocate(operation, allocate, params)
        cls, parsed = self._parse(_Verb.DEFER, operation, {**params, **ids})
        self._refuse_change(operation)
        self._context.dispatcher.refuse_by_tenant(cls)
        if path_under is not None and operation != FOLDER_WRITE:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "PATH_UNDER_NOT_SUPPORTED",
                f"path_under= cannot grant {operation}: no write of it could ever match a folder",
                f"A folder grant allows only {FOLDER_WRITE}. Defer {operation} with its exact "
                f"params, or defer {FOLDER_WRITE} with path_under= for files named at run time.",
            )
        if path_under is not None:
            files.check_folder(path_under, "path_under")
        call = call_of(self._context.module, operation, parsed)
        grant = DeferredGrant(call, path_under, ids, tuple(known_files))
        if self.explain and not self.call_dry_run:  # what the call would be granted
            self._state.would_defer.append(grant)
        elif not self.dry_run:
            self._state.deferred.append(grant)
        return ids

    def at_end(self, **params: Any) -> None:
        """Main runs the operation the call `ends_with` with these params, the call's `run` and
        its `status`: now, as `running`, and once more as the call ends, however it does. Say
        it as soon as the call is known to be a real one, before the plan asks anything else: a
        call refused, or killed, before it leaves no trace there. A dry run never has one, nor
        does a child's plan: main plans that call again."""
        planned = self._state.chain
        handler = self._handler(planned[0]) if len(planned) == 1 else None
        if handler is None or handler.ends_with is None:
            return
        if self.explain and not self.call_dry_run:
            call = Call(self.module, handler.ends_with, params)
            self._state.would_defer.append(DeferredGrant(call))
        elif not self.dry_run:
            self._ending.said(params)

    def as_job(self) -> bool:
        """Say that the call needs a runtime, for an operation that `may_be_job`: as soon as its
        plan knows, before it names a child. True: name nothing more and return. The call is a
        job, and the hook runs again to plan it as one, hearing what it heard now. False: go on, as
        a job's plan (that second time, and in explain), or as a planned child's, which main
        plans again as it is called."""
        state = self._state
        handler = self._handler(state.chain[-1])
        if not handler.may_be_job:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "NOT_A_JOB",
                f"the plan of {handler.name} says it is a job, and {handler.__name__} does not say "
                "that it may be one",
                f"Set `may_be_job = True` on {handler.__name__}, or call no `planner.as_job()`.",
            )
        if len(state.chain) > 1 or not state.in_main:
            return False
        state.as_job = True
        state.in_main = not self.explain  # explained whole, by this plan
        return not self.explain

    def reading(self) -> Planner:
        """A planner to name a child with that a dry run runs all the same, as it only reads (a
        pipeline's source): its profile's secret and driver are planned as a real call's, which
        a dry run that reads nothing leaves out. It writes no more than this one."""
        planner = copy.copy(self)  # the same state
        planner.call_dry_run = False
        return planner

    def use_runtime(
        self,
        name: str,
        *,
        made_for: str | None = None,
        takes_over: str | None = None,
        exact: bool = False,
    ) -> None:
        """The call must run in runtime `name`. Without `made_for` that one must be there and
        have every feature (one a pipeline's document names). With it (`pipeline:ID`, or
        `draft:NAME` for one that was never saved) it is the runtime made for that, which is
        made, called `name` when no other runtime is, and filled. When there is none yet, the one
        made for `takes_over` (its draft's) becomes it. `exact` also takes away what the plan does
        not need, as the pipeline's latest revision may, once no other call uses it."""
        self._state.runtime = name
        self._state.made_for = made_for
        self._state.takes_over = takes_over
        self._state.exact = exact

    # -- files (toft.dispatch.files) -----------------------------------------------------

    def resolve_source(self, params: files.FileSource) -> Mapping[str, Any] | None:
        """Check a `FileSource` (`check()`) and resolve its file through storage now, as a
        scoped path: `ask storage.path(scope, dir/name)`, or `storage.path(scope, dir)` for a
        pattern, so the scope's rules refuse it before any runtime starts: SCOPE_NOT_FOUND,
        and storage's PATH_OUTSIDE_SCOPE for a path that leaves the scope (a `..`, or a link
        into another tenant). Returns storage's answer, which the job reads too; None for an
        `outside` file, which `stage` copies in."""
        params.check()
        if params.outside is not None:
            return None
        assert params.scope is not None and params.name is not None  # check() saw to it
        if params.is_pattern():  # each file is checked as it is read
            return self.ask("storage.path", scope=params.scope, relative=params.dir)
        relative = files.path_in_folder(params.dir, params.name)
        report, path = self._ask("storage.path", {"scope": params.scope, "relative": relative})
        path.refuse_hard_link()  # as reading it would, before any runtime starts
        return report

    def stage(self, path: OutsidePath) -> str:
        """Copy the outside file `path` into the call's temp scope now (`storage.copy_in`, as
        the executor's module, which made the scope), under `files.staged_name(path)`, its
        name made safe: storage keeps Windows' name rule on every system. The job finds it
        with `files.staged_file`. Returns its path in the temp scope. The Dispatcher checked
        `path` when it bound it (TOFT_HOME, another tenant, links, hard links), and copy_in
        checks it again; a file whose identity, size or change time differ after the copy
        is SOURCE_CHANGED, so a torn copy is never read. OUTSIDE_NOT_A_FILE for a folder and
        FILE_NOT_FOUND for no file, even in a dry run or explain, which copy nothing;
        STAGE_WITHOUT_TEMP for a call with no temp scope and NO_EXECUTOR with no executor."""
        files.validate_outside(path)
        name = files.staged_name(path)
        if self.dry_run or self._state.in_main:  # the call that reads it copies it in
            return name
        if not self.temp_scope:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "STAGE_WITHOUT_TEMP",
                "cannot stage the outside file: this call has no temp scope",
                "A file outside toft is read in a runtime call's temp scope: plan the call "
                "with dispatcher.planner_for(..., temp_scope=...), or copy the file into a "
                "scope first (toft storage copy-in SCOPE FILE) and read it by scope and name.",
            )
        holder = self._context.dispatcher.executor_module()
        if holder is None:
            raise no_executor(None)
        before = path.stat()
        # the bound, absolute path, so a file named like SCOPE:PATH (raw:a.csv) is never read
        # in a scope: copy_in takes that form, and `outside` never does
        with self._contexts(holder).at_home() as home:  # the temp scope is the session's own
            done = home.dispatch(
                "storage.copy_in",
                scope=temp_scope(self.temp_scope, writable=False).scope,
                source=path.absolute,
                path=name,
            )
        if _changed(path, before, done.report.get("bytes")):
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "SOURCE_CHANGED",
                "`outside` changed while it was copied in, so the copy is not read",
                "Something wrote to the file, or replaced it, while toft copied it; run the "
                "call again once it is finished. The file itself is untouched.",
            )
        return str(done.report["path"])

    def download_targets(
        self,
        params: files.DownloadTarget,
        *,
        classification: Classification,
        sources: Sequence[str] = (),
        names: Sequence[str] = (),
        level_from: str | None = None,
    ) -> str:
        """Check `to_name` is a plain name (`files.check_name_template`: the caller's own name
        is refused, never rewritten), `to_dir` a folder a grant can match (`check_folder`),
        `to_scope` there (`ask storage.show`: SCOPE_NOT_FOUND, hinted with `toft storage
        create`) and `to_dir` inside it now (`ask storage.path`: PATH_OUTSIDE_SCOPE for a
        folder already linked out of it). Then grant the job one `storage.write_file` per file
        anywhere under `to_dir`, filled with the plan's run id and time: a folder grant with
        the source's `classification` and the call's `allow_classification`, so storage's own
        gate rules on the level in main. Returns the filled folder (`files.planned_dir` gives
        the job the same). A dry run (`params.dry_run`, or the planner's) grants nothing.

        `sources`: the source names of the files, when the plan knows them (`files.target_name`
        names each): two written to one file (`a.csv` and `d/a.csv`; `a.csv` and `A.CSV`
        where names fold case) are INVALID_PARAMS, and under `if_exists="fail"` the ones
        already there are FILE_EXISTS, listed together, before anything runs. `names`: the files
        the plan names itself (a kit's), as they will be called under `to_dir`; those already there
        are refused as well. The grant names them all (`known_files`), so give the plan every name
        it can know: a value of the call may stand in one of these, and in no other.

        `level_from`: what sets the files' level (`profile erp`). With it, a level the scope
        does not take is CLASSIFICATION_BLOCKED now, its hint naming it, so nothing is read
        for a file storage would refuse; storage's own gate rules again.

        In a shortcut (`to_scope` is the call's own temp scope) the job keeps its file there
        (`downloads.Delivery`): the names are checked, nothing is asked or granted."""
        when = {"run_id": self.run_id, "now": self.planned_at}
        to_dir = files.fill_dir_template(params.to_dir, **when)
        if params.to_name is not None:
            files.check_name_template(params.to_name, **when)
        files.check_folder(to_dir, "to_dir")
        if self.is_call_scope(params.to_scope):
            return to_dir
        self._refuse_change(FOLDER_WRITE)  # a dry run's too
        self.mark_names(to_dir)
        try:
            held = self.ask("storage.show", scope=params.to_scope)
        except HandlerError as exc:
            if exc.code != "SCOPE_NOT_FOUND":
                raise
            more = f"To make it: toft storage create {params.to_scope}"
            raise HandlerError(
                exc.category, exc.code, exc.message, f"{exc.hint or ''} {more}".strip()
            ) from None
        # where the folder is now: one already linked out of the scope (into another
        # tenant's) is storage's PATH_OUTSIDE_SCOPE before anything is granted
        self.ask("storage.path", scope=params.to_scope, relative=to_dir)
        to_names = [files.target_name(params, source, **when) for source in sources]
        paths = [files.path_in_folder(to_dir, name) for name in (*to_names, *names)]
        self.mark_names(*paths)
        downloads.refuse_shared_names(to_names)
        if params.if_exists == "fail":
            self._refuse_existing(params.to_scope, paths)
        if level_from is not None:
            _refuse_level(params, classification, held.get("classification"), level_from)
        if not params.dry_run:  # the planner's own dry run grants nothing either
            self.defer(
                FOLDER_WRITE,
                path_under=to_dir,
                known_files=paths,
                scope=params.to_scope,
                path=to_dir,
                if_exists=params.if_exists,
                classification=classification,
                allow_classification=params.allow_classification,
            )
        return to_dir

    def _refuse_existing(self, scope: str, paths: Sequence[str]) -> None:
        """FILE_EXISTS listing each of `paths` already in `scope`, read now (`self.path`)."""
        downloads.refuse_existing(
            scope, [path for path in paths if self.path(scope, path).lexists()]
        )

    def fetch_targets(
        self,
        params: LakeTarget,
        *,
        classification: Classification | None = None,
        level_from: str | None = None,
    ) -> None:
        """Plan `fetch_all(to=...)`'s write: a `dataset.write` child the job runs (a main
        operation a runtime runs as a planned child, ADR 0004), carrying `to`, `mode`, `keys`,
        `allow_classification`, the rows' level (`classification`, None when the plan knows
        none) and what set it (`level_from`), whose own plan checks the table. Nothing
        without `to`; NEEDS_DATASET when no installed plugin provides `dataset.write`."""
        if params.to is None:
            return
        if not self.has_operation(LAKE_WRITE):
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "NEEDS_DATASET",
                "`to` writes the rows to a lake table, which needs the dataset plugin",
                f"No installed plugin provides {LAKE_WRITE}, so no lake table can be written "
                f"here. Call {self.module}.fetch_all without `to` (and `mode`, `keys`) to get "
                "the rows back as a table.",
            )
        self.child(LAKE_WRITE, **lake_write_params(params, classification, level_from))

    # -- checks -------------------------------------------------------------------------

    def _allocate(
        self, operation: str, names: Sequence[str], params: Mapping[str, Any]
    ) -> dict[str, str]:
        """A new id for each name, which must be a param of `operation` the plan leaves to
        main (not given in `params`); INVALID_ALLOCATE otherwise."""
        fields = [f.name for f in dataclasses.fields(self._handler(operation).params_cls)]
        for name in names:
            if name not in fields:
                near = did_you_mean(name, fields)
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "INVALID_ALLOCATE",
                    f"allocate= names `{name}`, which is not a param of {operation}",
                    f"{near} allocate= names params of the deferred operation, each filled "
                    f"with a new id: {', '.join(fields)}.".lstrip(),
                )
            if name in params:
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "INVALID_ALLOCATE",
                    f"`{name}` is both given and allocated for {operation}",
                    f"Leave `{name}` out of the params: allocate= fills it with a new id.",
                )
        return {name: new_id() for name in names}

    def _runs_in_main(self) -> bool:
        """Whether main itself runs the call whose hook plans now, and its children."""
        state = self._state
        if not state.in_main or not state.chain:
            return False
        return self._handler(state.chain[-1]).planned_in_main

    def _handler(self, operation: str) -> type[Handler]:
        return self._context.dispatcher.handler_for(operation)

    def _parse(
        self, verb: _Verb, operation: str, raw: Mapping[str, Any]
    ) -> tuple[type[Handler], Params]:
        """The handler and parsed params of a call the plan declares through `verb`, parsed
        as a child of this module would be, once the operation runs where `verb` needs it: with
        the plan's day for their date words (`on_day`), as the call itself then has it."""
        cls = self._handler(operation)
        anywhere = verb is _Verb.CHILD and (cls.child_in_runtime or self._runs_in_main())
        if cls.runs_in != verb.runs_in and not anywhere:
            raise _runs_elsewhere(verb, operation)
        parsed = parse(cls.params_cls, raw, caller=self._context.module)
        return cls, on_day(parsed, self.planned_at.date())[0]


def _changed(path: OutsidePath, before: os.stat_result, copied: Any) -> bool:
    """Whether the file `path` is not the one read when its copy began: another file (its
    identity), or another size or change time; or the copy holds another size."""
    try:
        after = path.stat()
    except OSError:  # gone, or moved away
        return True

    def stamp(found: os.stat_result) -> tuple[int, int, int, int]:
        return found.st_dev, found.st_ino, found.st_size, found.st_mtime_ns

    return stamp(after) != stamp(before) or copied != before.st_size


def _runs_elsewhere(verb: _Verb, operation: str) -> HandlerError:
    """`operation` runs where `verb` can never plan it: NOT_A_MAIN_OPERATION for `ask` and
    `defer`, NOT_A_RUNTIME_OPERATION for `child`."""
    if verb is _Verb.CHILD:
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NOT_A_RUNTIME_OPERATION",
            f"{operation} runs in main, so a runtime cannot run it as a child",
            f"Use `ask` to run a read of {operation} now, in main, or `defer` a write of it "
            "for main to run after the call.",
        )
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_A_MAIN_OPERATION",
        f"{operation} runs in a runtime, so `{verb}` can never be granted it",
        f"Use `planner.child({operation!r}, ...)` to let the job run it itself.",
    )


def _refuse_level(
    params: files.DownloadTarget, level: Classification, held: Any, level_from: str
) -> None:
    """CLASSIFICATION_BLOCKED for files of `level` in a scope that holds `held`, unless the
    call allows it; the hint says what set the level."""
    try:
        check_classification(level, held, params.allow_classification, scope=params.to_scope)
    except HandlerError as exc:
        why = f"The files are {level} because of {level_from}. "
        raise HandlerError(exc.category, exc.code, exc.message, why + (exc.hint or "")) from None
