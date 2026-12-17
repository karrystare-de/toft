"""Sessions: one notebook's or script's time with toft (the design, "Sessions").

A session is one Dispatcher bound to one tenant for its whole life, an environment, and a
token (its id, a ULID) that the `sessions` module records in the tenant's `sessions` catalog.
`toft.init()` opens one and makes it the process's current session; `toft.<group>` then
reaches its facades, as the returned `Session` does (`s.<group>`).

- **The tenant** is chosen as `resolve_tenant` chooses it. `use(tenant=...)` switches it only
  before the session's first call: the switch closes the session in the old tenant and opens
  one, with a new token, in the new one. After the first call it is TENANT_LOCKED: data
  already read sits in the kernel's memory and must not reach another tenant. For the same
  reason, once a current session made a call, the process keeps its tenant: `toft.init()` in
  another is TENANT_LOCKED, also after that session closed. Sessions opened as `Session(...)`
  (the console's) are never current and do not lock the process.
- **The environment** changes at any time. The session's handlers are started again for it,
  so nothing opened for the old environment is used for the new one.
- **Personal.** A tenant session reads personal through `s.personal`: a second Dispatcher on a
  read-only context of personal, whose S1 and S2 operations are PERSONAL_READ_ONLY. Its runs
  go to the tenant's run history, never personal's. A personal session's `s.personal` is the
  session itself, and it reaches no tenant.
- **Its record.** The session records itself when it opens (`sessions.open`), on each call
  (`sessions.touch`, its last call and expiry) and when it closes (`sessions.close`), through
  `Dispatcher.session_call`. A call whose record fails still runs, with a
  SESSION_NOT_RECORDED warning.
- **Calls running** keep their Dispatcher: one the session leaves (a new environment, a
  close) is shut down when its last call ends.
"""

from __future__ import annotations

import dataclasses
import html
import keyword
import logging
import os
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Any

import toft
from toft import modules
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import new_id
from toft.core.names import validate_tenant_name
from toft.core.tenant import (
    PERSONAL,
    TenantContext,
    read_tenants,
    resolve_tenant,
    tenant_not_found,
    toft_home,
)
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, RunStore

log = logging.getLogger("toft.session")

# what `toft.session()` was: removed, there is one way in
REMOVED = "session"
REMOVED_HINT = "toft.session() is removed: open a session with toft.init()"
# What `toft` itself holds: no module's command group may take one of these names, as
# `toft.<group>` would hide it (the managing modules' own packages, such as `toft.sessions`,
# are the exception: their group is what `toft.<name>` means)
TOFT_NAMES = frozenset({*(n for n in toft._OWN if not n.startswith("_")), "personal", REMOVED})
# environment variables and names a kernel tells its notebook by
JUPYTERLAB_NOTEBOOK = "JPY_SESSION_NAME"
VS_CODE_NOTEBOOK = "__vsc_ipynb_file__"


class NoSessionError(HandlerError, AttributeError):
    """NO_SESSION: `toft.<group>` before `toft.init()`. An AttributeError too, so `hasattr`,
    `dir()` walkers and Tab completion read it as "not there"."""


def no_session(what: str) -> NoSessionError:
    return NoSessionError(
        ErrorCategory.INVALID_INPUT,
        "NO_SESSION",
        f"{what} needs a session, and none is open",
        "Open one first: toft.init()",
    )


@dataclass(frozen=True)
class SessionInfo:
    """What `toft.current()` tells: the session's tenant, environment, token, when it expires
    (ISO 8601, UTC) and its running jobs (none until jobs outlive their kernel, ticket 30)."""

    tenant: str
    environment: str | None
    token: str
    expires_at: str
    jobs: tuple[str, ...] = ()

    def _repr_html_(self) -> str:
        rows = "".join(
            f"<tr><th>{html.escape(name)}</th><td>{html.escape(_shown(value))}</td></tr>"
            for name, value in dataclasses.asdict(self).items()
        )
        return f"<table>{rows}</table>"


def _shown(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, tuple | list):
        return ", ".join(map(str, value)) or "none"
    return str(value)


def notebook_path() -> str | None:
    """The notebook this kernel runs, when the kernel can tell: VS Code names it in the
    kernel's namespace, JupyterLab in the kernel's environment. None for a script."""
    ipython = sys.modules.get("IPython")
    get_ipython = getattr(ipython, "get_ipython", None)
    shell = get_ipython() if get_ipython is not None else None
    found = (getattr(shell, "user_ns", None) or {}).get(VS_CODE_NOTEBOOK)
    if isinstance(found, str) and found:
        return found
    return os.environ.get(JUPYTERLAB_NOTEBOOK) or None


def method_name(operation: str) -> str:
    """A facade's method for `operation`: its name after the group, with a trailing underscore
    when that is a Python keyword (`vault.import` is `s.vault.import_`)."""
    suffix = operation.partition(".")[2]
    return f"{suffix}_" if keyword.iskeyword(suffix) else suffix


type Groups = dict[str, dict[str, type[Handler]]]


def command_groups(specs: Sequence[ModuleSpec]) -> Groups:
    """Each command group (an operation's name before its dot) and its methods, for every
    operation that is not hidden."""
    groups: Groups = {}
    for spec in specs:
        for handler in spec.handlers:
            if not handler.hidden:
                group = handler.name.partition(".")[0]
                groups.setdefault(group, {})[method_name(handler.name)] = handler
    return groups


class Facade:
    """The operations of one command group, as methods: `s.sessions.list()`. A method runs
    its operation through the session and returns its `ExecutionResult`; a failure raises
    its error, with its code, message and hint."""

    def __init__(self, group: str, methods: Mapping[str, type[Handler]], level: _Level) -> None:
        self._group = group
        self._names = sorted(methods)
        self._help = {name: _help(handler) for name, handler in methods.items()}
        for name, handler in methods.items():
            setattr(self, name, _method(name, handler, level))

    def __dir__(self) -> list[str]:
        return self._names

    def __getattr__(self, name: str) -> Any:
        group = self.__dict__.get("_group")
        # `import toft.sessions.catalog as m` reaches the module through `toft.sessions`,
        # which is this facade while a session is open
        module = sys.modules.get(f"toft.{group}.{name}")
        if module is not None:
            return module
        names = self.__dict__.get("_names", [])
        what = f"{group} has no operation {name!r}."
        raise AttributeError(_with_names(what, name, names, "Operations"))

    def __repr__(self) -> str:
        lines = [f"{self._group}:"]
        lines += [f"  {name}()  {self._help[name]}" for name in self._names]
        return "\n".join(lines)


def _with_names(what: str, name: str, names: Sequence[str] | Mapping[str, Any], kind: str) -> str:
    """`what`, the closest of `names` to `name`, and every one of them."""
    near = did_you_mean(name, names)
    return " ".join(part for part in (what, near, f"{kind}: {', '.join(sorted(names))}.") if part)


def _help(handler: type[Handler]) -> str:
    """The handler's one-line help: its docstring's first line."""
    return (handler.__doc__ or handler.name).strip().splitlines()[0]


def _method(name: str, handler: type[Handler], level: _Level) -> Callable[..., ExecutionResult]:
    operation = handler.name

    def method(value: Any = None, **params: Any) -> ExecutionResult:
        return level.run(operation, value, **params)

    method.__name__ = method.__qualname__ = name
    method.__doc__ = handler.__doc__
    return method


class _Level:
    """The operations of one level a session reaches: its own tenant, or personal. Each
    command group is an attribute (`level.sessions`), built on first use."""

    _groups: Groups

    def dispatch(self, operation: str, /, value: Any = None, **params: Any) -> ExecutionResult:
        """Run `operation`; every failure is in the result, nothing is raised."""
        raise NotImplementedError

    def run(self, operation: str, /, value: Any = None, **params: Any) -> ExecutionResult:
        """Run `operation`; a failure raises its error, with its code, message and hint."""
        return self.dispatch(operation, value, **params).raise_for_error()

    def __getattr__(self, name: str) -> Any:
        groups = self.__dict__.get("_groups") or {}
        if name in groups:
            facades = self.__dict__.setdefault("_facades", {})
            if name not in facades:
                facades[name] = Facade(name, groups[name], self)
            return facades[name]
        what = f"{type(self).__name__} has no {name!r}."
        raise AttributeError(_with_names(what, name, groups, "Command groups"))

    def __dir__(self) -> list[str]:
        return [*super().__dir__(), *self.__dict__.get("_groups", {})]


class Personal(_Level):
    """Personal as a session reaches it: read-only from a tenant session, its own level in a
    personal session."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._groups = session._groups

    def dispatch(self, operation: str, /, value: Any = None, **params: Any) -> ExecutionResult:
        return self._session._call(True, operation, value, params)

    def __repr__(self) -> str:
        how = "" if self._session.context.name == PERSONAL else ", read-only"
        return f"<toft personal level{how}: {', '.join(sorted(self._groups))}>"


class Session(_Level):
    """One notebook's or script's time with toft: one tenant for its whole life, an
    environment, and a token. `toft.init()` opens one and makes it current; open one with
    `Session(...)` to keep it apart (the console's sessions). `with Session(...) as s:` and
    `with toft.init() as s:` close it at the end of the block."""

    def __init__(
        self,
        tenant: str | None = None,
        environment: str | None = None,
        *,
        configs: Mapping[str, ModuleConfig] | None = None,
    ) -> None:
        self._home = toft_home()
        self._specs: tuple[ModuleSpec, ...] = tuple(modules.MODULES)
        self._configs = dict(configs or {})
        _refuse_unknown_modules(self._configs, self._specs)
        self._groups = _checked_groups(self._specs)
        context = _resolve(self._home, tenant, environment)
        self._notebook = notebook_path()
        self._lock = threading.RLock()
        self._locked = False  # set by the first call: the tenant is fixed from then on
        self._current = False  # opened by toft.init(): its first call fixes the process's tenant
        self._closed = False
        self._reader: Dispatcher | None = None  # personal, read-only: made on first use
        self._running: dict[Dispatcher, int] = {}  # calls running, by Dispatcher
        self._retired: set[Dispatcher] = set()  # left by the session: closed after their calls
        self._personal = Personal(self)
        self._open(context)

    # -- what it is ---------------------------------------------------------------------------

    @property
    def personal(self) -> Personal:
        """Personal: read-only from a tenant session (PERSONAL_READ_ONLY for S1 and S2)."""
        return self._personal

    def current(self) -> SessionInfo:
        """The session's tenant, environment, token, expiry and running jobs."""
        return SessionInfo(
            tenant=self.context.name,
            environment=self.context.environment,
            token=self.token,
            expires_at=self._record["expires_at"],
        )

    def __repr__(self) -> str:
        state = "closed" if self._closed else f"expires {self._record['expires_at']}"
        return (
            f"<toft session {self.context.name}, environment {self.context.environment}, "
            f"token {self.token}, {state}; groups: {', '.join(sorted(self._groups))}>"
        )

    # -- calls --------------------------------------------------------------------------------

    def dispatch(self, operation: str, /, value: Any = None, **params: Any) -> ExecutionResult:
        return self._call(False, operation, value, params)

    def _call(
        self, personal: bool, operation: str, value: Any, params: dict[str, Any]
    ) -> ExecutionResult:
        """Run a call of the session at its own level or at personal's: the first call fixes
        the tenant, and each call is recorded as its last."""
        with self._lock:
            try:
                if self._closed:
                    raise _closed()
                dispatcher = self._personal_dispatcher() if personal else self._own
            except HandlerError as exc:
                return ExecutionResult(
                    run_id=new_id(),
                    operation=operation,
                    status=Status.FAILED,
                    errors=(Issue.from_error(exc),),
                )
            self._locked = True
            if self._current:
                _lock_process(self.context.name)
            note = self._touch()
            self._running[dispatcher] = self._running.get(dispatcher, 0) + 1
        try:
            result = dispatcher.dispatch(operation, value, **params)
        finally:
            self._ended(dispatcher)
        if note is not None:
            result = dataclasses.replace(result, warnings=(*result.warnings, note))
        return result

    def _ended(self, dispatcher: Dispatcher) -> None:
        """A call through `dispatcher` ended: close it if the session left it meanwhile."""
        with self._lock:
            left = self._running[dispatcher] - 1
            if left:
                self._running[dispatcher] = left
                return
            del self._running[dispatcher]
            if dispatcher not in self._retired:
                return
            self._retired.discard(dispatcher)
        _close_quietly(dispatcher)

    def _retire(self, dispatcher: Dispatcher | None) -> None:
        """Close a Dispatcher the session left, now or when its last running call ends."""
        if dispatcher is None:
            return
        with self._lock:
            if dispatcher in self._running:
                self._retired.add(dispatcher)
                return
        _close_quietly(dispatcher)

    def _touch(self) -> Issue | None:
        """Record a call; what went wrong, as a warning for the call, when it fails."""
        touched = self._own.session_call("sessions.touch")
        if touched.ok:
            self._record = dict(touched.report)
            return None
        problem = touched.errors[0]
        return Issue(
            "SESSION_NOT_RECORDED",
            f"the call ran, but the session's last call was not saved ({problem.code})",
            problem.hint or "Open a new session: toft.init()",
        )

    # -- the tenant and the environment -------------------------------------------------------

    def use(self, *, tenant: str | None = None, environment: str | None = None) -> Session:
        """Switch the tenant (only before the first call) or the environment (at any time)."""
        with self._lock:
            if self._closed:
                raise _closed()
            if environment is not None:
                validate_tenant_name(environment, "environment name")
            if tenant is not None and tenant != self.context.name:
                self._switch_tenant(tenant, environment)
            elif environment is not None and environment != self.context.environment:
                self._switch_environment(environment)
        return self

    def _switch_tenant(self, tenant: str, environment: str | None) -> None:
        validate_tenant_name(tenant)
        if self._locked:
            raise tenant_locked(self.context.name, tenant)
        environment = environment if environment is not None else self.context.environment
        context = _resolve(self._home, tenant, environment)
        own, reader = self._own, self._reader
        self._reader = None
        self._open(context)
        _close_record(own)
        self._retire(reader)
        self._retire(own)

    def _switch_environment(self, environment: str) -> None:
        """Start the handlers again for `environment`, under the same token."""
        context = dataclasses.replace(self.context, environment=environment)
        own = self._build(context, self.token, self._store)
        self._record = _recorded(own, notebook=self._notebook)
        old, reader = self._own, self._reader
        self.context, self._own, self._reader = context, own, None
        self._retire(reader)
        self._retire(old)

    # -- building, recording and closing ------------------------------------------------------

    def _open(self, context: TenantContext) -> None:
        """Open the session in `context` with a new token, and record it. Nothing changes
        when that fails. Once a current session made a call, only its tenant opens."""
        if _process_tenant is not None and context.name != _process_tenant:
            raise tenant_locked(_process_tenant, context.name)
        token = new_id()
        history = next((s.run_store for s in self._specs if s.run_store is not None), None)
        store = history(context) if history is not None else NullRunStore()
        own = self._build(context, token, store)
        record = _recorded(own, notebook=self._notebook)
        self.token, self._store, self._record = token, store, record
        self.context, self._own = context, own

    def _build(self, context: TenantContext, token: str, store: RunStore) -> Dispatcher:
        """A Dispatcher for `context` with every module, under the session's token. Its runs
        go to the session's tenant's history, also when `context` is personal read from it."""
        dispatcher = Dispatcher(context, self._configs, store, session_id=token)
        try:
            for spec in self._specs:
                dispatcher.register(spec)
        except BaseException:
            _close_quietly(dispatcher)
            raise
        return dispatcher

    def _personal_dispatcher(self) -> Dispatcher:
        if self.context.name == PERSONAL:
            return self._own
        if self._reader is None:
            records = read_tenants(self._home)
            if not any(r.name == PERSONAL for r in records):
                raise tenant_not_found(PERSONAL, [r.name for r in records])
            reader = TenantContext.at(
                self._home, PERSONAL, self.context.environment, read_only=True
            )
            self._reader = self._build(reader, self.token, self._store)
        return self._reader

    def close(self) -> None:
        """Record the session closed and shut its handlers down. Closing again does nothing."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            own, reader, self._reader = self._own, self._reader, None
        try:
            _close_record(own)
        finally:
            self._retire(reader)
            self._retire(own)
            _forget(self)

    def __enter__(self) -> Session:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def _resolve(home: Any, tenant: str | None, environment: str | None) -> TenantContext:
    """The context a session opens in: the tenant as `resolve_tenant` chooses it, with the
    environment. Names that break the rule are INVALID_NAME."""
    if tenant is not None:
        validate_tenant_name(tenant)
    if environment is not None:
        validate_tenant_name(environment, "environment name")
    return dataclasses.replace(resolve_tenant(home, tenant), environment=environment)


def _recorded(dispatcher: Dispatcher, **params: Any) -> dict[str, Any]:
    """Record the session through `dispatcher` (`sessions.open`): its record. A failure
    closes the Dispatcher and raises."""
    result = dispatcher.session_call("sessions.open", **params)
    if not result.ok:
        _close_quietly(dispatcher)
        result.raise_for_error()
    return dict(result.report)


def _close_record(dispatcher: Dispatcher) -> None:
    closed = dispatcher.session_call("sessions.close")
    for issue in closed.errors:
        log.warning("closing the session's record: %s: %s", issue.code, issue.message)


def _close_quietly(dispatcher: Dispatcher | None) -> None:
    """Close `dispatcher`, logging what failed: closing never stops a session's end."""
    if dispatcher is None:
        return
    for issue in dispatcher.close():
        log.warning("%s: %s", issue.code, issue.message)


def _refuse_unknown_modules(configs: Mapping[str, Any], specs: Sequence[ModuleSpec]) -> None:
    """INVALID_CONFIG, with the close name, for a config of a module that is not registered.
    The Dispatcher refuses a config of the wrong class when the module registers."""
    names = sorted(s.name for s in specs)
    for name in configs:
        if name not in names:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_CONFIG",
                f"no module named {name!r} takes a config",
                f"{did_you_mean(name, names)} Modules: {', '.join(names)}.".lstrip(),
            )


def _checked_groups(specs: Sequence[ModuleSpec]) -> Groups:
    groups = command_groups(specs)
    taken = sorted(set(groups) & (TOFT_NAMES | SESSION_NAMES))
    if taken:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "FACADE_NAME_CLASH",
            f"command group {taken[0]!r} would hide toft.{taken[0]} or a session's own",
            f"Rename the `{taken[0]}.*` operations: these names are toft's own: "
            f"{', '.join(sorted(TOFT_NAMES | SESSION_NAMES))}.",
        )
    return groups


def tenant_locked(tenant: str, wanted: str) -> HandlerError:
    """TENANT_LOCKED: a session, or a process, that made a call in `tenant` never works in
    `wanted`."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "TENANT_LOCKED",
        f"calls were made in tenant {tenant!r} here, and a session never changes tenant",
        f"Restart the kernel (or start a new process) to work in {wanted}: what was read "
        f"from {tenant} stays in this one's memory.",
    )


def _closed() -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "SESSION_CLOSED",
        "this session is closed",
        "Open a new session: toft.init()",
    )


# the names a session holds itself, which no command group may take
SESSION_NAMES = frozenset(
    {name for name in dir(Session) if not name.startswith("_")} | {"context", "token"}
)

# -- the process's current session --------------------------------------------------------------

_current: Session | None = None
_current_lock = threading.RLock()
# the tenant a current session made a call in: the process's for good, as what was read
# from it stays in memory (TENANT_LOCKED for any other)
_process_tenant: str | None = None


def _lock_process(tenant: str) -> None:
    global _process_tenant
    if _process_tenant is None:
        _process_tenant = tenant


def current_session() -> Session | None:
    """The process's current session, or None when none is open."""
    return _current


def _the_current(what: str) -> Session:
    session = _current
    if session is None:
        raise no_session(what)
    return session


def _forget(session: Session) -> None:
    global _current
    with _current_lock:
        if _current is session:
            _current = None


def init(
    tenant: str | None = None, environment: str | None = None, **module_configs: ModuleConfig
) -> Session:
    """Open a session and make it the process's current one: `toft.<group>` reaches it. The
    current session before it is closed. Once a current session made a call, any other tenant
    is TENANT_LOCKED (restart the kernel)."""
    global _current
    with _current_lock:
        previous = _current
        # no call of the previous session slips in between the check and its close
        with previous._lock if previous is not None else nullcontext():
            locked = _process_tenant
            if locked is not None:
                wanted = _resolve(toft_home(), tenant, environment).name
                if wanted != locked:
                    raise tenant_locked(locked, wanted)
            session = Session(tenant, environment, configs=module_configs)
            session._current = True
            session._locked = locked is not None  # its tenant is the process's already
            _current = session
            if previous is not None:
                previous.close()
        return session


def use(*, tenant: str | None = None, environment: str | None = None) -> Session:
    """Switch the current session's tenant (before its first call) or environment."""
    return _the_current("toft.use()").use(tenant=tenant, environment=environment)


def current() -> SessionInfo:
    """The current session's tenant, environment, token, expiry and running jobs."""
    return _the_current("toft.current()").current()


def namespace_attribute(name: str, plain: Callable[[], Any]) -> Any:
    """`toft.<name>`: the current session's command group `name` (NO_SESSION when none is
    open), its personal level for `personal`, else what `plain()` finds. A command group wins
    over a package of the same name (`toft.sessions`)."""
    if name == REMOVED:
        raise AttributeError(REMOVED_HINT)
    session = _current
    if name == "personal":
        return _the_current("toft.personal").personal
    groups = session._groups if session is not None else command_groups(modules.MODULES)
    if name in groups:
        return getattr(_the_current(f"toft.{name}"), name)
    try:
        return plain()
    except AttributeError:
        what = f"toft has no {name!r}."
        raise AttributeError(_with_names(what, name, groups, "Command groups")) from None


def namespace_names() -> list[str]:
    """What `dir(toft)` adds: the current session's command groups, and personal."""
    session = _current
    return [*session._groups, "personal"] if session is not None else []
