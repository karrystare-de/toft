"""What is registered with a Dispatcher, and whether it may be: every rule that a module's spec and
its handlers are checked by, and what a name that is not registered is told."""

from __future__ import annotations

import dataclasses
import functools
import re
from collections.abc import Iterable, Mapping
from contextlib import AbstractContextManager
from typing import get_args

from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.params import Params
from toft.dispatch.carried import (
    BackParams,
    Carried,
    NeedsParams,
    OutParams,
    TakeParams,
)
from toft.dispatch.connectors import (
    refuse_connector_without_default,
    refuse_connector_without_schema,
    refuse_owned_platform,
)
from toft.dispatch.doctor import refuse_unrunnable_doctor
from toft.dispatch.gateway import GATEWAY_MODULE
from toft.dispatch.grants import CallRules
from toft.dispatch.handler import (
    Handler,
    OperationInfo,
    Returns,
    RunsIn,
    SafetyTier,
    has_late_params,
    moved_hint,
    refuse_reserved_params,
)
from toft.dispatch.module import SHORTCUT_WORDS, ModuleSpec
from toft.dispatch.tally import TallyHandler

SAFETY_TIERS: tuple[str, ...] = get_args(SafetyTier)
RUNS_IN: tuple[str, ...] = get_args(RunsIn)
_TOLD = frozenset(("run", "status"))  # what the operation a call ends with is told, always
SESSION_CALLER = "session"  # the caller of what a session runs for itself (its temp sweep)
# toft's own commands beside the modules' command groups (`toft completion`, `toft doctor`), and
# its short words for an operation (`toft use`): a module of one of these names would make every
# command fail to parse
CLI_COMMANDS = ("completion", "doctor", "console", "use", "today", "capture", "log")
# the plain folder in a tenant's files that holds the runtimes and the package store, which
# the runtimes module makes through storage: no scope, and no module's own scope either
RUNTIMES_FOLDER = "runtimes"
# what each operation of a `Carried` takes
CARRIED_PARAMS: dict[str, type[Params]] = {
    "needs": NeedsParams, "out": OutParams, "take": TakeParams, "back": BackParams,
}  # fmt: skip
OPERATION_RULE = "lower-case letters, digits and `_`, starting with a letter"
_OPERATION = re.compile(r"[a-z][a-z0-9_]*")


def internal_error(code: str, message: str, hint: str) -> HandlerError:
    """An INTERNAL error: a bug in toft or a plugin (a module that breaks a rule, a call
    cycle), never in what the caller gave."""
    return HandlerError(ErrorCategory.INTERNAL, code, message, hint)


class Registry:
    """The modules registered with one Dispatcher, and their operations. `configs`: each module's
    config; a module whose config is of another class is refused. `rules`: those of the place the
    Dispatcher runs in, which say what an unknown operation is there. `lock`: the Dispatcher's own
    RLock. Who has it takes it again (`register` asks for `executor_module`, where a plain Lock
    would hang), and the Dispatcher holds it while a handler starts, too: with a second one here,
    a thread could hold the one and wait for the other while another thread does the opposite."""

    def __init__(
        self,
        configs: Mapping[str, ModuleConfig],
        *,
        rules: CallRules,
        lock: AbstractContextManager[object],
    ) -> None:
        self._configs = configs
        self._rules = rules
        self._lock = lock
        self._specs: dict[str, ModuleSpec] = {}
        self._ops: dict[str, type[Handler]] = {}

    def register(self, spec: ModuleSpec) -> None:
        """Keep `spec` and its handlers; refused, nothing of it is kept."""
        with self._lock:
            self._check_spec(spec)
            names: set[str] = set()
            for h in spec.handlers:
                _check_handler(h, spec.name)
                if h.name in self._ops or h.name in names:
                    raise internal_error(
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
                _check_carried(spec)
            refuse_connector_without_schema(spec)
            refuse_connector_without_default(spec)
            refuse_owned_platform(spec, self._specs.values())
            self._specs[spec.name] = spec
            self._ops.update({h.name: h for h in spec.handlers})

    def _check_spec(self, spec: ModuleSpec) -> None:
        if spec.name == SESSION_CALLER:  # a module by that name could act as the session
            raise internal_error(
                "MODULE_NAME_RESERVED",
                f"no module may be named {SESSION_CALLER!r}",
                f"`{SESSION_CALLER}` is the caller of what a session runs for itself (its temp "
                "sweep); give the module another name.",
            )
        if spec.name in CLI_COMMANDS:
            raise internal_error(
                "MODULE_NAME_RESERVED",
                f"no module may be named {spec.name!r}: `toft {spec.name}` is a command of "
                "toft's own",
                "Its command group would hide toft's own command: give the module another name.",
            )
        top = (spec.scope or "").split("/")[0]
        if spec.owns_scope and top == RUNTIMES_FOLDER:
            raise internal_error(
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
            raise internal_error(
                "MODULE_EXISTS",
                f"module {spec.name!r} is already registered",
                "Register each module once per Dispatcher.",
            )
        if spec.executor is not None:
            holder = self.executor_module()
            if holder is not None:
                raise internal_error(
                    "EXECUTOR_EXISTS",
                    f"module {spec.name!r} provides an executor, but {holder!r} already does",
                    f"Only one module may provide the executor, and `{holder}` has it. "
                    f"Remove it from `{spec.name}`.",
                )
        for kind in spec.names:
            holder = next((m.name for m in self._specs.values() if kind in m.names), None)
            if holder is not None:
                raise internal_error(
                    "NAME_SOURCE_EXISTS",
                    f"module {spec.name!r} lists the names of {kind!r}; {holder!r} already does",
                    f"One module lists each `complete` type's names, and `{holder}` lists "
                    f"{kind!r}. Remove it from `{spec.name}`, or give the field another type.",
                )
        for word in spec.shortcuts:
            if word not in SHORTCUT_WORDS:
                raise internal_error(
                    "SHORTCUT_UNKNOWN",
                    f"module {spec.name!r} fills the shortcut {word!r}, which is none of toft's",
                    f"Fill one of {', '.join(SHORTCUT_WORDS)}, or leave it out.",
                )
            holder = next((m.name for m in self._specs.values() if word in m.shortcuts), None)
            if holder is not None:
                raise internal_error(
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
        """Every spec, in the order they were registered."""
        with self._lock:
            return list(self._specs.values())

    def operations(self) -> list[OperationInfo]:
        """One record per operation, in name order, hidden and child-only ones included."""
        with self._lock:
            return [_operation_info(h) for _, h in sorted(self._ops.items())]

    def executor_module(self) -> str | None:
        """The name of the module that has the executor, or None."""
        with self._lock:
            return next((s.name for s in self._specs.values() if s.executor is not None), None)

    def spec(self, module: str) -> ModuleSpec:
        """The spec of `module`; UNKNOWN_MODULE, with a close name, when none is registered."""
        with self._lock:
            spec = self._specs.get(module)
            if spec is None:
                raise _unknown_module(module, sorted(self._specs))
            return spec

    def handler(self, operation: str) -> type[Handler]:
        """The handler class of `operation`; UNKNOWN_OPERATION, with a close name, when none is
        registered, and NOT_GRANTED in a runtime."""
        with self._lock:
            cls = self._ops.get(operation)
            if cls is None:
                raise self._unknown(operation)
            return cls

    def find(self, operation: str) -> type[Handler] | None:
        """The handler class of `operation`, or None. It takes no lock: who asks may hold a
        catalog's, which a handler that starts under this one may wait for."""
        return self._ops.get(operation)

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
        shows_first=handler.shows_first,
    )


def _unknown_operation(operation: str, hint: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND, "UNKNOWN_OPERATION", f"unknown operation {operation!r}", hint
    )


def _unknown_module(module: str, modules: list[str]) -> HandlerError:
    near = did_you_mean(module, modules)
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "UNKNOWN_MODULE",
        f"unknown module {module!r}",
        f"{near} Modules: {', '.join(modules) or '(none registered)'}.".lstrip(),
    )


@functools.cache  # as `_operation_info`
def _check_handler(h: type[Handler], module: str) -> None:
    """Refuse a handler that does not declare what every handler must."""
    if getattr(h, "module", None) != module:
        raise internal_error(
            "HANDLER_MODULE_MISMATCH",
            f"handler {h.__name__} has module {getattr(h, 'module', None)!r}",
            f"Set `module = {module!r}` on {h.__name__}.",
        )
    _check_name(h, module)
    if getattr(h, "safety_tier", None) not in SAFETY_TIERS:
        raise internal_error(
            "INVALID_SAFETY_TIER",
            f"handler {h.__name__} has safety_tier {getattr(h, 'safety_tier', None)!r}",
            f"Set `safety_tier` to one of: {', '.join(SAFETY_TIERS)}.",
        )
    if getattr(h, "runs_in", None) not in RUNS_IN:
        raise internal_error(
            "INVALID_RUNS_IN",
            f"handler {h.__name__} has runs_in {getattr(h, 'runs_in', None)!r}",
            f"Set `runs_in` to one of: {', '.join(RUNS_IN)}.",
        )
    if h.reads_only and (h.safety_tier, h.runs_in) != ("S0", "main"):
        raise internal_error(
            "INVALID_READS_ONLY",
            f"handler {h.__name__} says it only reads, and is {h.safety_tier} in {h.runs_in}: "
            "only an S0 operation that runs in main can say that",
            f"Remove `reads_only` from {h.__name__}: its calls are recorded, as every run is.",
        )
    if not h.changes_tenant and (module != GATEWAY_MODULE or h.runs_in != "main"):
        raise internal_error(
            "INVALID_CHANGES_TENANT",
            f"handler {h.__name__} says it never changes the tenant it runs in, so that an "
            "archived one runs it: only the tenants module's own operations can say that",
            f"Remove `changes_tenant` from {h.__name__}.",
        )
    if h.planned_in_main and (h.runs_in != "main" or h.returns is Returns.CURSOR):
        raise internal_error(
            "INVALID_PLANNED_IN_MAIN",
            f"handler {h.__name__} is planned in main, and "
            + ("opens a cursor" if h.runs_in == "main" else f"runs in {h.runs_in}"),
            f"Remove `planned_in_main` from {h.__name__}: main plans an operation that runs in "
            "a runtime anyway, and holds a cursor open past its call.",
        )
    if h.may_be_job and not h.planned_in_main:
        raise internal_error(
            "INVALID_PLANNED_IN_MAIN",
            f"handler {h.__name__} says that a call of it may be a job, and is not planned in main",
            f"Set `planned_in_main = True` on {h.__name__}, whose plan then says which call is one "
            "(`planner.as_job()`), or remove `may_be_job`.",
        )
    ends = h.ends_with
    if ends is not None and not (h.planned_in_main and ends.startswith(f"{module}.")):
        raise internal_error(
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
    raise internal_error(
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
        raise internal_error(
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
        raise internal_error(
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
    raise internal_error(
        "INVALID_TALLY",
        f"module {spec.name!r} has its tally told by {spec.tally.operation!r}, which can't tell it",
        wrong.rstrip(),
    )


def _check_carried(spec: ModuleSpec) -> None:
    """INVALID_CARRIED unless each type it carries is its own, and each operation is there for the
    parcel plugin alone to ask: else a parcel would fail half way through somebody's things."""
    for type_, carried in spec.carried.items():
        wrong = _wrong_carried(spec, type_, carried)
        if wrong is not None:
            raise internal_error(
                "INVALID_CARRIED",
                f"module {spec.name!r} can't carry its {type_!r} in a parcel as it says",
                wrong,
            )


def _wrong_carried(spec: ModuleSpec, type_: str, carried: Carried) -> str | None:
    if type_ not in spec.artifact_types:
        return f"{type_!r} is no artifact type of {spec.name}."
    if carried.schema < 1:
        return "The version of its document counts from 1 on."
    handlers = {h.name: h for h in spec.handlers}
    for word, params_cls in CARRIED_PARAMS.items():
        name, reads = getattr(carried, word), word in ("needs", "out")
        found = handlers.get(name)
        if found is None:
            no_such = f"{spec.name} has no such operation as {name!r}."
            return f"{no_such} {did_you_mean(name, handlers)}".rstrip()
        if not (found.hidden and (reads or found.child_only) and found.runs_in == "main"):
            alone = "hidden" if reads else "hidden and child-only"
            return f"{name} must be {alone}, and run in main."
        if not issubclass(found.params_cls, params_cls):
            return f"{name} must take {params_cls.__name__}."
        if found.reads_only != reads:
            return f"{name} must only read." if reads else f"{name} changes the level: say so."
    return None


def _check_name(h: type[Handler], module: str) -> None:
    """Refuse a name that is not `<module>.<operation>`, the operation following the rule."""
    name = getattr(h, "name", None)
    operation = name.partition(".")[2] if isinstance(name, str) else ""
    if name == f"{module}.{operation}" and _OPERATION.fullmatch(operation):
        return
    what = f"is named {name!r}" if isinstance(name, str) else "has no name"
    fix = f"{module}.{operation}" if _OPERATION.fullmatch(operation) else f"{module}.<operation>"
    raise internal_error(
        "HANDLER_NAME_INVALID",
        f"handler {h.__name__} {what}",
        f"Name it `{fix}`: the module, a dot, then the operation in {OPERATION_RULE} (e.g. "
        f"`{module}.fetch_all`).",
    )
