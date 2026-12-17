"""Sessions: one notebook's or script's time with toft (the design, "Sessions").

A session is one Dispatcher bound to one tenant for its whole life, an environment, and a
token (its id, a ULID) that the `sessions` module records in the tenant's `sessions` catalog.
`toft.init()` opens one and makes it the process's current session; `toft.<group>` then
reaches its facades, as the returned `Session` does (`s.<group>`).

- **The tenant** is chosen as `resolve_tenant` chooses it. `use(tenant=...)` switches it only
  before the session's first call: the switch closes the session in the old tenant and opens
  one, with a new token, in the new one. After the first call it is TENANT_LOCKED: data
  already read sits in the kernel's memory and must not reach another tenant. For the same
  reason, once a current session made a call, the process keeps its tenant: no session opens
  in another (TENANT_LOCKED), also after that one closed. Sessions opened as `Session(...)`
  (the console's) are never current, so their calls do not fix the process's tenant.
- **The environment** changes at any time. The session's handlers are started again for it,
  so nothing opened for the old environment is used for the new one.
- **Personal.** A tenant session reads personal through `s.personal`: a second Dispatcher on a
  read-only context of personal, whose S1 and S2 operations are PERSONAL_READ_ONLY and whose
  paths open catalogs read-only. Its runs go to the tenant's run history, never personal's.
  A personal session's `s.personal` is the session itself, and it reaches no tenant.
- **Its record.** The session records itself when it opens (`sessions.open`), on each call
  (`sessions.touch`, its last call and expiry) and when it closes (`sessions.close`), through
  `Dispatcher.session_call`. A call whose record fails still runs, with a
  SESSION_NOT_RECORDED warning.
- **Calls running** keep their Dispatcher: one the session leaves (a new environment, a
  close) is shut down when its last call ends.
- **Locks.** The process's lock (`_PROCESS.lock`) is always taken before a session's own,
  never after it.
"""

from __future__ import annotations

import dataclasses
import functools
import html
import keyword
import logging
import os
import sys
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import toft
from toft import modules
from toft.contracts import ExecutionResult, Issue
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
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, RunStore, failed_result

log = logging.getLogger("toft.session")

# what `toft.session()` was: removed, there is one way in
REMOVED = "session"
REMOVED_HINT = "toft.session() is removed: open a session with toft.init()"
# process variables and names a kernel tells its notebook by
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
    kernel's namespace, JupyterLab in a variable the kernel sets. None for a script."""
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

    def __init__(self, group: str, methods: Mapping[str, type[Handler]], owner: _Facades) -> None:
        self._group = group
        self._names = sorted(methods)
        self._help = {name: _help(handler) for name, handler in methods.items()}
        for name, handler in methods.items():
            setattr(self, name, _method(name, handler, owner))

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


def _with_names(what: str, name: str, names: Iterable[str], kind: str) -> str:
    """`what`, the closest of `names` to `name`, and every one of them."""
    near = did_you_mean(name, names)
    return " ".join(part for part in (what, near, f"{kind}: {', '.join(sorted(names))}.") if part)


def _help(handler: type[Handler]) -> str:
    """The handler's one-line help: its docstring's first line."""
    return (handler.__doc__ or handler.name).strip().splitlines()[0]


def _method(name: str, handler: type[Handler], owner: _Facades) -> Callable[..., ExecutionResult]:
    operation = handler.name

    def method(value: Any = None, **params: Any) -> ExecutionResult:
        return owner.run(operation, value, **params)

    method.__name__ = method.__qualname__ = name
    method.__doc__ = handler.__doc__
    return method


class _Facades:
    """The command groups of the operations a Dispatcher runs, each a facade made on first
    use (`s.sessions`): what a session and its personal level have in common."""

    def __init__(self, groups: Groups) -> None:
        self._groups = groups
        self._facades: dict[str, Facade] = {}

    @property
    def groups(self) -> frozenset[str]:
        """The command groups reached here: `s.<group>`."""
        return frozenset(self._groups)

    def dispatch(self, operation: str, /, value: Any = None, **params: Any) -> ExecutionResult:
        """Run `operation`; every failure is in the result, nothing is raised."""
        raise NotImplementedError

    def run(self, operation: str, /, value: Any = None, **params: Any) -> ExecutionResult:
        """Run `operation`; a failure raises its error, with its code, message and hint."""
        return self.dispatch(operation, value, **params).raise_for_error()

    def __getattr__(self, name: str) -> Any:
        groups = self.__dict__.get("_groups") or {}
        if name in groups:
            facades = self.__dict__["_facades"]
            if name not in facades:
                facades[name] = Facade(name, groups[name], self)
            return facades[name]
        what = f"{type(self).__name__} has no {name!r}."
        raise AttributeError(_with_names(what, name, groups, "Command groups"))

    def __dir__(self) -> list[str]:
        return [*super().__dir__(), *self.__dict__.get("_groups", {})]


type Call = Callable[[str, Any, dict[str, Any]], ExecutionResult]


class Personal(_Facades):
    """Personal as a session reaches it: read-only from a tenant session, its own level in a
    personal session. `call` runs a call of the session at personal; `read_only` tells
    whether personal is only read here."""

    def __init__(self, groups: Groups, call: Call, read_only: Callable[[], bool]) -> None:
        super().__init__(groups)
        self._personal_call = call
        self._read_only = read_only

    def dispatch(self, operation: str, /, value: Any = None, **params: Any) -> ExecutionResult:
        return self._personal_call(operation, value, params)

    def __repr__(self) -> str:
        how = ", read-only" if self._read_only() else ""
        return f"<toft personal level{how}: {', '.join(sorted(self._groups))}>"


@dataclass(frozen=True)
class Choice:
    """A tenant and an environment as a caller names them, None for the default. Each name is
    held to the name rule when the choice is made (INVALID_NAME)."""

    tenant: str | None = None
    environment: str | None = None

    def __post_init__(self) -> None:
        if self.tenant is not None:
            validate_tenant_name(self.tenant)
        if self.environment is not None:
            validate_tenant_name(self.environment, "environment name")

    def resolve(self, home: Path, environment_now: str | None = None) -> TenantContext:
        """The context a session opens in: the tenant as `resolve_tenant` chooses it, with
        this environment, or `environment_now` when the choice names none."""
        environment = self.environment if self.environment is not None else environment_now
        return dataclasses.replace(resolve_tenant(home, self.tenant), environment=environment)


class Session(_Facades):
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
        choice = Choice(tenant, environment)
        self._home = toft_home()
        self._specs: tuple[ModuleSpec, ...] = tuple(modules.MODULES)
        self._configs = dict(configs or {})
        _refuse_unknown_modules(self._configs, self._specs)
        super().__init__(_facade_groups(self._specs))
        self._notebook = notebook_path()
        self._lock = threading.RLock()
        self._called = False  # set by the first call: the tenant is fixed from then on
        self._closed = False
        self._reader: Dispatcher | None = None  # personal, read-only: made on first use
        self._running: dict[Dispatcher, int] = {}  # calls running, by Dispatcher
        self._retired: set[Dispatcher] = set()  # left by the session: closed after their calls
        self._personal = Personal(
            self._groups,
            functools.partial(self._call, personal=True),
            lambda: self.context.name != PERSONAL,
        )
        with _PROCESS.lock:
            self._open(choice.resolve(self._home))

    # -- what it is ---------------------------------------------------------------------------

    @property
    def context(self) -> TenantContext:
        """The tenant the session runs in, with its environment."""
        return self._context

    @property
    def token(self) -> str:
        """The session's id, as its record in the tenant's `sessions` catalog holds it."""
        return self._token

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
            expires_at=self._expires_at,
        )

    def __repr__(self) -> str:
        state = "closed" if self._closed else f"expires {self._expires_at}"
        return (
            f"<toft session {self.context.name}, environment {self.context.environment}, "
            f"token {self.token}, {state}; groups: {', '.join(sorted(self._groups))}>"
        )

    # -- calls --------------------------------------------------------------------------------

    def dispatch(self, operation: str, /, value: Any = None, **params: Any) -> ExecutionResult:
        return self._call(operation, value, params, personal=False)

    def _call(
        self, operation: str, value: Any, params: dict[str, Any], *, personal: bool
    ) -> ExecutionResult:
        """Run a call of the session at its own level, or at personal's: the first call fixes
        the tenant (and a current session's, the process's), and each call is recorded as
        its last."""
        with _PROCESS.lock, self._lock:
            try:
                if self._closed:
                    raise _closed()
                dispatcher = self._personal_dispatcher() if personal else self._own
            except HandlerError as exc:
                return failed_result(operation, exc)
            self._called = True
            _PROCESS.called(self)
            warning = self._touch()
            self._running[dispatcher] = self._running.get(dispatcher, 0) + 1
        try:
            result = dispatcher.dispatch(operation, value, **params)
        finally:
            self._ended(dispatcher)
        if warning is not None:
            result = dataclasses.replace(result, warnings=(*result.warnings, warning))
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
        """Record a call (`sessions.touch`); a warning for the call when that fails."""
        touched = self._own.session_call("sessions.touch")
        if touched.ok:
            self._expires_at = str(touched.report["expires_at"])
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
        choice = Choice(tenant, environment)  # INVALID_NAME before anything changes
        with _PROCESS.lock, self._lock:
            if self._closed:
                raise _closed()
            if choice.tenant is not None and choice.tenant != self.context.name:
                self._switch_tenant(choice)
            elif choice.environment not in (None, self.context.environment):
                self._switch_environment(choice.environment)
        return self

    def _switch_tenant(self, choice: Choice) -> None:
        """Close the session in its tenant and open it, with a new token, in the chosen one."""
        if self._called:
            raise tenant_locked(self.context.name, str(choice.tenant))
        context = choice.resolve(self._home, self.context.environment)
        own, reader = self._own, self._reader
        self._reader = None
        self._open(context)
        _close_record(own)
        self._retire(reader)
        self._retire(own)

    def _switch_environment(self, environment: str | None) -> None:
        """Start the handlers again for `environment`, under the same token."""
        context = dataclasses.replace(self.context, environment=environment)
        own = self._build(context, self.token, self._store)
        self._expires_at = _record_open(own, self._notebook)
        old, reader = self._own, self._reader
        self._context, self._own, self._reader = context, own, None
        self._retire(reader)
        self._retire(old)

    # -- building, recording and closing ------------------------------------------------------

    def _open(self, context: TenantContext) -> None:
        """Open the session in `context` with a new token, and record it. Nothing changes
        when that fails. Once the process's tenant is fixed, only that tenant opens."""
        _PROCESS.refuse_other(context.name)
        token = new_id()
        history = next((s.run_store for s in self._specs if s.run_store is not None), None)
        store = history(context) if history is not None else NullRunStore()
        own = self._build(context, token, store)
        expires_at = _record_open(own, self._notebook)
        self._token, self._store, self._expires_at = token, store, expires_at
        self._context, self._own = context, own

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
        with _PROCESS.lock, self._lock:
            if self._closed:
                return
            self._closed = True
            own, reader, self._reader = self._own, self._reader, None
            try:
                _close_record(own)
            finally:
                self._retire(reader)
                self._retire(own)
                _PROCESS.forget(self)

    def __enter__(self) -> Session:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def _record_open(dispatcher: Dispatcher, notebook: str | None) -> str:
    """Run `sessions.open` through `dispatcher`, which records the session or brings its
    environment up to date: when the session expires. A failure closes the Dispatcher and
    raises."""
    result = dispatcher.session_call("sessions.open", notebook=notebook)
    if not result.ok:
        _close_quietly(dispatcher)
        result.raise_for_error()
    return str(result.report["expires_at"])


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


def _facade_groups(specs: Sequence[ModuleSpec]) -> Groups:
    """The command groups of `specs`, or FACADE_NAME_CLASH for one named like toft's own
    (`toft.RESERVED`) or a session's own, which `toft.<group>` or `s.<group>` would hide."""
    groups = command_groups(specs)
    own = toft.RESERVED | SESSION_NAMES
    taken = sorted(set(groups) & own)
    if taken:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "FACADE_NAME_CLASH",
            f"command group {taken[0]!r} would hide toft.{taken[0]} or a session's own",
            f"Rename the `{taken[0]}.*` operations: these names are toft's own: "
            f"{', '.join(sorted(own))}.",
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
SESSION_NAMES = frozenset(name for name in dir(Session) if not name.startswith("_"))

# -- the process ---------------------------------------------------------------------------------


class _Process:
    """This process's current session (`toft.init()`), and its tenant once a current session
    made a call: what was read from it stays in memory, so no session opens in another."""

    def __init__(self) -> None:
        self.lock = threading.RLock()  # taken before a session's own lock, never after it
        self.current: Session | None = None
        self.tenant: str | None = None

    def refuse_other(self, wanted: str) -> None:
        """TENANT_LOCKED when the process's tenant is fixed and is not `wanted`."""
        if self.tenant is not None and wanted != self.tenant:
            raise tenant_locked(self.tenant, wanted)

    def called(self, session: Session) -> None:
        """A call of `session`: the current session's first fixes the process's tenant."""
        if session is self.current and self.tenant is None:
            self.tenant = session.context.name

    def forget(self, session: Session) -> None:
        """`session` closed: it is no longer current."""
        with self.lock:
            if self.current is session:
                self.current = None


_PROCESS = _Process()


def current_session() -> Session | None:
    """The process's current session, or None when none is open."""
    return _PROCESS.current


def reset_process() -> None:
    """Close the current session and forget the process's tenant, as a new process starts.
    For tests, where each test is a process of its own (the root conftest.py)."""
    with _PROCESS.lock:
        if _PROCESS.current is not None:
            _PROCESS.current.close()
        _PROCESS.tenant = None


def _the_current(what: str) -> Session:
    session = _PROCESS.current
    if session is None:
        raise no_session(what)
    return session


def init(
    tenant: str | None = None, environment: str | None = None, **module_configs: ModuleConfig
) -> Session:
    """Open a session and make it the process's current one: `toft.<group>` reaches it. The
    current session before it is closed. Once a current session made a call, any other tenant
    is TENANT_LOCKED (restart the kernel)."""
    with _PROCESS.lock:  # no call of the previous session runs between the new one and its close
        session = Session(tenant, environment, configs=module_configs)
        previous, _PROCESS.current = _PROCESS.current, session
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
    session = _PROCESS.current
    if name == "personal":
        return _the_current("toft.personal").personal
    groups = session.groups if session is not None else frozenset(command_groups(modules.MODULES))
    if name in groups:
        return getattr(_the_current(f"toft.{name}"), name)
    try:
        return plain()
    except AttributeError:
        what = f"toft has no {name!r}."
        raise AttributeError(_with_names(what, name, groups, "Command groups")) from None


def namespace_names() -> list[str]:
    """What `dir(toft)` adds: the current session's command groups, and personal."""
    session = _PROCESS.current
    return [*session.groups, "personal"] if session is not None else []
