"""Sessions: one notebook's or script's time with toft (the design, "Sessions").

A session is one Dispatcher bound to one tenant for its whole life, an environment, and a
token (its id, a ULID) that the `sessions` module records in the tenant's `sessions` catalog.
`toft.init()` opens one and makes it the process's current session; `toft.<group>` then
reaches its facades, as the returned `Session` does (`s.<group>`).

- **The tenant** is chosen as `resolve_tenant` chooses it, except in a notebook kept in a
  tenant's notebooks folder (the notebook module's scope): it belongs to that tenant, and
  asking for another is TENANT_MISMATCH. `use(tenant=...)` switches it only
  before the session's first call: the switch closes the session in the old tenant and opens
  one, with a new token, in the new one. After the first call it is TENANT_LOCKED: data
  already read sits in the kernel's memory and must not reach another tenant. For the same
  reason, once a current session made a call, the process keeps its tenant: no session opens
  in another (TENANT_LOCKED), also after that one closed. Sessions opened as `Session(...)`
  (the console's) are never current, so their calls do not fix the process's tenant.
- **The environment** is the one named, else `TOFT_ENVIRONMENT`, and changes at any time.
  The session's handlers are started again for it, so nothing opened for the old
  environment is used for the new one.
- **Personal.** A tenant session reads personal through `s.personal`: a second Dispatcher on a
  read-only context of personal, whose S1 and S2 operations are PERSONAL_READ_ONLY and whose
  paths open catalogs read-only. Its runs go to the tenant's run history, never personal's,
  and one that needs a runtime runs in the tenant's own (`Dispatcher.at_home`).
  A personal session's `s.personal` is the session itself, and it reaches no tenant.
- **Its record.** The session records itself when it opens (`sessions.open`), on each call
  (`sessions.touch`, its last call and expiry) and when it closes (`sessions.close`), through
  `Dispatcher.session_call`. A call whose record fails still runs, with a
  SESSION_NOT_RECORDED warning.
- **Resuming.** A notebook's or script's session opens by finishing the one it carries on
  from (`sessions.resume`, before it records itself): the notebook's own open session whose
  kernel is gone, or the one `toft.init(token)` names, or `toft.init("@last")` the tenant's
  most recent one. Its tenant and environment carry over: the tenant is looked up from the
  token, and a tenant named otherwise must be the same (TENANT_MISMATCH, or TENANT_LOCKED
  for `TOFT_TENANT` and the process's tenant). Every expired session whose process is gone
  is finished then too. A CLI command's session (`record=False`) resumes nothing.
- **Its lock.** A session whose lock is free is gone, and may be finished; so a recorded
  session takes its lock (`storage.temp_hold`) as it starts, before anything records it, and
  every Dispatcher it builds later (another environment) takes it before the old one lets go.
- **Its temp scopes.** The session sweeps (`storage.temp_sweep`, through
  `Dispatcher.session_call`) when it opens and when it closes: it discards the temp scopes
  of the sessions that are gone, and its own when it closes. A sweep that fails, or leaves
  a folder the OS will not delete yet, never stops the session: what stays is the doctor's
  to report (`toft doctor`), so it goes to the debug log only.
- **The way into personal** (`_Gateway`, the Dispatcher's `TenantGateway`): what the
  tenants module's promote does at personal from a tenant's session runs in one session of
  personal's own, which opens and ends with it. It fixes no process's tenant.
- **Calls running** keep their Dispatcher: one the session leaves (a new environment, a
  close) is shut down when its last call ends. Closing sweeps then too, never in the middle
  of a call: a call still running keeps its temp scope and the session's lock.
- **Locks.** The process's lock (`_PROCESS.lock`) is always taken before a session's own,
  never after it.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import html
import logging
import math
import os
import re
import sys
import threading
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol

import toft
from toft import modules
from toft.api import (
    CursorSteps,
    Facade,
    command_groups,
    facade_result,
    raise_or_warn,
    show_tables,
)
from toft.contracts import ExecutionResult, Issue
from toft.core import ages
from toft.core.catalog import brief_waits
from toft.core.config import ModuleConfig
from toft.core.days import date_word, wrong_word
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean, with_names
from toft.core.ids import new_id
from toft.core.interrupts import finishes, interruptible
from toft.core.level_swap import being_restored, is_restoring
from toft.core.names import is_tenant_name, validate_tenant_name
from toft.core.params import describe
from toft.core.paths import FILES, last_name, locate, one_wait
from toft.core.personal import PERSONAL
from toft.core.tenant import (
    TENANT_VARIABLE,
    TenantContext,
    default_environment,
    level_missing,
    locked_out,
    locked_tenant,
    read_tenants,
    resolve_tenant,
    tenant_not_found,
    toft_home,
    worked_in,
)
from toft.core.terminal import is_read
from toft.dispatch import (
    SESSIONS_MODULE,
    SHORTCUT_WORDS,
    Dispatcher,
    ModuleSpec,
    NullRunStore,
    OpenedBy,
    Opener,
    OperationInfo,
    RunLog,
    RunStart,
    RunStore,
    RunThere,
    Shortcut,
    failed_result,
    finishing,
    runlog,
)
from toft.dispatch.gateway import Elsewhere
from toft.dispatch.tally import Told
from toft.notebook import MODULE as NOTEBOOK

log = logging.getLogger("toft.session")
ANOTHER_LEVEL = "another level"  # as `tenant.elsewhere` calls one that it may not name
SWEEP = "storage.temp_sweep"  # what a session runs when it opens and when it closes
COLLECT = "runtimes.collect"  # what it runs as it opens and before each call: gone jobs
HELD = "sessions.held_jobs"  # where `current()` reads its running jobs, recording no run
HOLD = "storage.temp_hold"  # its lock, from its start: a session whose lock is free is gone
HAS = "artifacts.has"  # which of some ids another level has: a parcel's may be a tenant's own
RESUME = "sessions.resume"  # what a session runs as it opens: finish the one it carries on from
TENANT_MODULE = "tenant"  # the module of the tenant commands,
CREATE_TENANT = "tenant.create"  # and the one that makes the tenant it names
RUNS_MODULE = "runs"  # the module that keeps run history
COUNT_WAIT_MS = 500  # how long the global view waits for a level whose catalogs are locked
LAST = "@last"  # a token that names the tenant's most recent session

# what `toft.session()` was: removed, there is one way in
REMOVED = "session"
REMOVED_HINT = "toft.session() is removed: open a session with toft.init()"
# process variables and names a kernel tells its notebook by
JUPYTERLAB_NOTEBOOK = "JPY_SESSION_NAME"
VS_CODE_NOTEBOOK = "__vsc_ipynb_file__"


class NoSessionError(HandlerError, AttributeError):
    """NO_SESSION: `toft.<group>` before `toft.init()`. An AttributeError too, so `hasattr`,
    `dir()` walkers and Tab completion read it as "not there"."""


def no_session(what: str, more: str = "") -> NoSessionError:
    return NoSessionError(
        ErrorCategory.INVALID_INPUT,
        "NO_SESSION",
        f"{what} needs a session, and none is open",
        f"Open one first: toft.init(){more}",
    )


@dataclass(frozen=True)
class SessionInfo:
    """What `toft.current()` tells: the session's tenant, environment, token, when it expires
    (ISO 8601, UTC) and the runs of its running jobs (`toft runs cancel RUN_ID` stops one). A
    session that does not record itself (a CLI command's) has no token, no expiry and no
    jobs."""

    tenant: str
    environment: str | None
    token: str | None
    expires_at: str | None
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


def _shell() -> Any:
    """IPython's shell when this process is one of its own, else None."""
    get_ipython = getattr(sys.modules.get("IPython"), "get_ipython", None)
    return get_ipython() if get_ipython is not None else None


def notebook_path() -> str | None:
    """The notebook this kernel runs, when the kernel can tell: VS Code names it in the
    kernel's namespace, JupyterLab in a variable the kernel sets. None for a script."""
    found = (getattr(_shell(), "user_ns", None) or {}).get(VS_CODE_NOTEBOOK)
    if isinstance(found, str) and found:
        return found
    return os.environ.get(JUPYTERLAB_NOTEBOOK) or None


def _opened(kind: OpenedBy, notebook: str | None = None) -> Opener:
    is_typed = kind == "console" or (kind == "cli" and is_read())
    return Opener(kind=kind, notebook=notebook, typed=is_typed)


def _opener(opened_by: OpenedBy | None, notebook: str | None, *, record: bool) -> Opener:
    """What a session's runs keep of what opened it: a CLI command's session, which does not
    record itself, is the CLI's, also from a terminal in a notebook."""
    if opened_by is None:
        opened_by = "cli" if not record else "notebook" if notebook else "script"
    # VS Code may name a notebook on a remote of another system
    name = last_name(notebook) if notebook and opened_by == "notebook" else None
    return _opened(opened_by, name)


def notebook_tenant(home: Path, notebook: str | None) -> str | None:
    """The tenant whose notebooks folder (`files/notebooks/`, the notebook module's scope)
    holds `notebook`, by where it lies on disk (links followed); None for a script, or a
    notebook kept anywhere else."""
    if not notebook:
        return None
    try:
        place = locate(home, "", Path(notebook))  # no tenant is "": each one's folder is theirs
    except (OSError, ValueError):  # a name the OS refuses: no folder holds it
        return None
    parts = [part.casefold() for part in place.rest.split("/")]
    if place.area != "tenant" or len(parts) < 3 or parts[:2] != [FILES, str(NOTEBOOK.scope)]:
        return None
    return place.tenant


def folder_mismatch(belongs_to: str, wanted: str, *, locked: bool) -> HandlerError:
    """TENANT_MISMATCH: a notebook kept in `belongs_to`'s notebooks folder asked for
    `wanted`, by name or (`locked`) through `TOFT_TENANT`."""
    if locked:
        how = (
            f"{TENANT_VARIABLE} holds this process to {wanted}: open the notebook in a kernel "
            f"for {belongs_to} (toft --tenant {belongs_to} notebook start), or unset it."
        )
    else:
        how = (
            f"Leave the tenant out: toft.init() takes {belongs_to} from the notebook's folder. "
            f"To work in {wanted}, keep the notebook in {wanted}'s notebooks folder "
            f"(toft --tenant {wanted} notebook start opens it)."
        )
    return tenant_mismatch(
        f"this notebook is kept in {belongs_to}'s notebooks folder, so it", belongs_to, wanted, how
    )


@dataclass(frozen=True)
class SessionGroups:
    """The command groups a session reaches (`s.<group>`), each with its operations by name,
    and `cli_only`: the operations only the CLI runs (the tenant commands that need no tenant),
    by group, named so that asking a session for one says where it runs."""

    reached: Mapping[str, Mapping[str, OperationInfo]]
    cli_only: Mapping[str, Collection[str]] = MappingProxyType({})
    # group -> its module, for those that wrap their facade (`ModuleSpec.facade`)
    wrapped: Mapping[str, ModuleSpec] = MappingProxyType({})

    @classmethod
    def of(cls, ops: Sequence[OperationInfo], specs: Iterable[ModuleSpec] = ()) -> SessionGroups:
        """The groups of `ops`, each wrapped by its module's facade hook among `specs`, or
        FACADE_NAME_CLASH for one named like toft's own (`toft.RESERVED`) or a session's own,
        which `toft.<group>` or `s.<group>` would hide. A module with a hook has a group with no
        operation too: its face may do something by itself."""
        wrapped = {s.name: s for s in specs if s.facade is not None}
        reached = {**dict.fromkeys(wrapped, {}), **command_groups(ops, needs_tenant=True)}
        own = toft.RESERVED | SESSION_NAMES
        taken = sorted(set(reached) & own)
        if taken:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "FACADE_NAME_CLASH",
                f"command group {taken[0]!r} would hide toft.{taken[0]} or a session's own",
                f"Rename the `{taken[0]}.*` operations: these names are toft's own: "
                f"{', '.join(sorted(own))}.",
            )
        return cls(reached, command_groups(ops, needs_tenant=False), wrapped)

    def tables(self, operation: str) -> Mapping[str, Mapping[str, type]]:
        """The tables `operation`'s report holds (`Handler.tables`); none for one not here."""
        info = self.info(operation)
        return info.tables if info is not None else {}

    def info(self, operation: str) -> OperationInfo | None:
        """What `operation` declares, if a group here reaches it."""
        group, _, name = operation.partition(".")
        return self.reached.get(group, {}).get(name)

    def absent(self, name: str, what: str) -> str:
        """What `s.<name>` says when it is no group reached here: where a CLI-only group
        runs, else `what`, the closest group and every one."""
        if name in self.cli_only:
            return (
                f"the {name} commands run only without a tenant, so a session has none of them: "
                f"run them in a terminal (toft {name} --help)"
            )
        return with_names(what, name, self.reached, "Command groups")


def _registered(dispatcher: Dispatcher, specs: Iterable[ModuleSpec]) -> Dispatcher:
    """`dispatcher` with every one of `specs` registered; closed, and the refusal raised, when
    one breaks a rule."""
    try:
        for spec in specs:
            dispatcher.register(spec)
    except BaseException:
        _close_quietly(dispatcher)
        raise
    return dispatcher


def operations(specs: Iterable[ModuleSpec] | None = None) -> list[OperationInfo]:
    """Every operation of `specs` (main's modules, `toft.modules.MODULES`, by default) as a
    Dispatcher registers them, without a session or a tenant: the CLI's parser and shell
    completion read them. A spec that breaks a rule is refused here as in a session."""
    with _registered(Dispatcher(None, {}, NullRunStore()), modules.given(specs)) as dispatcher:
        return dispatcher.operations()


def as_it_stands(level: str, specs: Iterable[ModuleSpec] | None = None) -> Dispatcher:
    """A Dispatcher that reads `level` as a tenant reads personal, with nobody's session there: no
    catalog is made, brought up to date (CATALOG_OUTDATED) or written, and no history kept. The
    caller closes it. TENANT_LOCKED while `TOFT_TENANT` holds this process to another tenant;
    LEVEL_BEING_RESTORED, at once and with nothing settled; LEVEL_MISSING for one whose folder is
    not there: it is not empty."""
    locked = locked_tenant()
    if locked and level not in (locked, PERSONAL):
        raise locked_out(locked, f"Unset {TENANT_VARIABLE} to see the other tenants.")
    there = TenantContext.at(toft_home(), level, read_only=True)
    if is_restoring(there.root):
        raise being_restored(level)
    if there.missing:
        raise level_missing(there)
    return _registered(Dispatcher(there, {}, NullRunStore()), modules.given(specs))


def run_store_of(
    specs: Iterable[ModuleSpec], configs: Mapping[str, ModuleConfig], context: TenantContext
) -> RunStore:
    """`context`'s run history, from the module of `specs` that keeps it (`ModuleSpec.run_store`)
    with its config; a store that records nothing when none does."""
    history = next((s for s in specs if s.run_store is not None), None)
    if history is None or history.run_store is None:
        return NullRunStore()
    return history.run_store(context, configs.get(history.name) or history.config_cls())


def shortcuts_of(specs: Iterable[ModuleSpec]) -> dict[str, Shortcut]:
    """The shortcut words `specs` fill (`ModuleSpec.shortcuts`), each with what fills it."""
    return {word: found for spec in specs for word, found in spec.shortcuts.items()}


def filling(shortcuts: Mapping[str, Shortcut], word: str, complete: str | None) -> Shortcut | None:
    """What fills shortcut `word` in a field of `complete` type; None when nothing does (the
    shell offers it only then)."""
    found = shortcuts.get(word)
    return found if found is not None and complete in found.types else None


def not_available(word: str, complete: str, *, filled: bool) -> HandlerError:
    """NOT_AVAILABLE: shortcut `word` is `filled` by no module yet, or names no `complete`."""
    said = complete.replace("_", " ")
    if not filled:
        message = f"{word} is not available yet"
        why = f"{word} names the newest one once toft keeps a record of what runs touched."
    else:
        message, why = f"{word} names no {said}", ""
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "NOT_AVAILABLE",
        message,
        f"Pass the {said}'s name itself. {why}".strip(),
    )


def refuse_date_word(
    shortcuts: Mapping[str, Shortcut], word: str, complete: str, field: str
) -> None:
    """WRONG_WORD for a date word (`@today`) in the `field` for a name that a shortcut fills: it is
    no name there, and `@last` is what was meant, or its place is a pipeline's variable."""
    fills = next((w for w in shortcuts if filling(shortcuts, w, complete) is not None), None)
    if fills is None:
        return
    said = complete.replace("_", " ")
    raise wrong_word(
        word,
        f"`{field}` takes the name of a {said}",
        f"Give its name, or {fills}. A date word is a value of a pipeline's variable, as in "
        "toft pipeline run NAME --var 'day=@yesterday'.",
    )


def resolve_shortcuts(
    info: OperationInfo | None,
    params: Mapping[str, Any],
    dispatch: Callable[..., ExecutionResult] | None,
    shortcuts: Mapping[str, Shortcut],
    ops: Mapping[str, OperationInfo] | None = None,
) -> dict[str, Any]:
    """`params` with each shortcut word (`@last`, `@last-run`) in a field marked `complete`,
    alone or among the names of one that takes several, replaced by the name it stands for
    (`shortcuts`, through `dispatch`); NOT_AVAILABLE when nothing fills that word for the
    field's type, or there is no `dispatch` to ask with (a call without a tenant), and WRONG_WORD
    for a date word (`@today`) there. Other fields
    keep the words as they are. A `params_of` field (explain's `params`) holds the params of the
    operation another field names (`ops`): its words resolve as they would in that operation's
    own call."""
    if info is None:
        return dict(params)
    fields = describe(info.params_cls)
    marked = {f.name: f.complete for f in fields if f.complete}
    out = dict(params)
    for f in fields:
        inner, named = params.get(f.name), params.get(f.params_of or "")
        target = (ops or {}).get(named) if f.params_of and isinstance(named, str) else None
        if target is not None and isinstance(inner, Mapping):
            out[f.name] = resolve_shortcuts(target, inner, dispatch, shortcuts)

    def meant(word: Any, complete: str, of: str) -> Any:
        if not isinstance(word, str) or word not in SHORTCUT_WORDS:
            if isinstance(word, str) and date_word(word) is not None:
                refuse_date_word(shortcuts, word, complete, of)
            return word
        fills = filling(shortcuts, word, complete)
        if fills is None or dispatch is None:
            raise not_available(word, complete, filled=word in shortcuts)
        return fills.find(dispatch, complete)

    for key, complete in marked.items():
        if isinstance(value := params.get(key), list | tuple):
            out[key] = [meant(one, str(complete), key) for one in value]
        elif key in params:
            out[key] = meant(value, str(complete), key)
    return out


class _Facades:
    """The command groups of the operations a Dispatcher runs, each a facade made on first
    use (`s.sessions`): what a session and its personal level have in common. It steps the
    cursors its calls open (`CursorSteps`), which a `Cursor` it returns goes through."""

    def __init__(
        self, groups: SessionGroups, configs: Mapping[str, ModuleConfig] | None = None
    ) -> None:
        self._groups = groups
        self._module_configs = configs or {}
        self._facades: dict[str, Any] = {}  # a Facade, or what its module wraps it in

    @property
    def groups(self) -> frozenset[str]:
        """The command groups reached here: `s.<group>`."""
        return frozenset(self._groups.reached)

    def dispatch(
        self, operation: str, /, value: Any = None, *, from_cli: bool = False, **params: Any
    ) -> ExecutionResult:
        """Run `operation`; every failure is in the result, nothing is raised. `from_cli`
        takes the CLI's words for its params (`toft.core.params.cli_value`)."""
        raise NotImplementedError

    def next_batch(self, cursor_id: str, size: int | None = None) -> ExecutionResult:
        """The next batch of open cursor `cursor_id`; nothing is raised."""
        raise NotImplementedError

    def close_cursor(self, cursor_id: str) -> ExecutionResult:
        """Close open cursor `cursor_id`; nothing is raised."""
        raise NotImplementedError

    def release_cursor(self, cursor_id: str) -> None:
        """Close cursor `cursor_id` at the next safe point (safe in a finalizer)."""
        raise NotImplementedError

    def run(self, operation: str, /, value: Any = None, **params: Any) -> Any:
        """Run `operation`: its report as `Item` or `Rows`; a fetch's table itself
        (`pyarrow.Table`), or for `fetch_many` a `Cursor`. A failure raises `OperationError`
        (its code, message and hint); each warning is a Python warning."""
        result = self.dispatch(operation, value, **params)
        made = self._returned(operation, result)  # first: a cursor dropped here still closes
        raise_or_warn(result, stacklevel=2)
        return made

    def _run_method(self, operation: str, /, **params: Any) -> Any:
        """`run` for a facade's method: its warnings point at the method's caller."""
        result = self.dispatch(operation, **params)
        made = self._returned(operation, result)
        raise_or_warn(result, stacklevel=3)
        return made

    def _returned(self, operation: str, result: ExecutionResult) -> Any:
        """What the call returns, made before its warnings are raised: a warning made an
        error, or Ctrl-C, then drops a `Cursor` whose finalizer closes it."""
        return facade_result(result, self._groups.info(operation), self) if result.ok else None

    def __getattr__(self, name: str) -> Any:
        groups: SessionGroups = self.__dict__.get("_groups") or SessionGroups({})
        if name in groups.reached:
            facades = self.__dict__["_facades"]
            if name not in facades:
                facades[name] = self._made(name, groups)
            return facades[name]
        raise AttributeError(groups.absent(name, f"{type(self).__name__} has no {name!r}."))

    def _made(self, name: str, groups: SessionGroups) -> Any:
        """The facade of group `name`, as its module wraps it, with the module's config."""
        ops, spec = groups.reached[name].values(), groups.wrapped.get(name)
        cli_only = groups.cli_only.get(name, ())
        if spec is None or spec.facade is None:
            return Facade(name, ops, self._run_method, cli_only=cli_only)
        config = self._module_configs.get(name) or spec.config_cls()
        return spec.facade(Facade(name, ops, self._run_method, config, cli_only))

    def __dir__(self) -> list[str]:
        groups = self.__dict__.get("_groups")
        return [*super().__dir__(), *(groups.reached if groups is not None else ())]


class Call(Protocol):
    """A call of a session at one level: `call(operation, value, params, from_cli=...)`;
    `quiet` leaves recording off (`Session.read`)."""

    def __call__(
        self,
        operation: str,
        value: Any,
        params: dict[str, Any],
        *,
        from_cli: bool = False,
        quiet: bool = False,
    ) -> ExecutionResult: ...


class Personal(_Facades):
    """Personal as a session reaches it: read-only from a tenant session, its own level in a
    personal session. `call` runs a call of the session at personal; `read_only` tells
    whether personal is only read here. A cursor's steps go through `session`, which
    finds the Dispatcher that holds it."""

    def __init__(
        self,
        groups: SessionGroups,
        call: Call,
        read_only: Callable[[], bool],
        session: CursorSteps,
        configs: Mapping[str, ModuleConfig],
    ) -> None:
        super().__init__(groups, configs)
        self._personal_call = call
        self._read_only = read_only
        self._session = session

    def dispatch(
        self, operation: str, /, value: Any = None, *, from_cli: bool = False, **params: Any
    ) -> ExecutionResult:
        return self._personal_call(operation, value, params, from_cli=from_cli)

    def read(self, operation: str, /, *, from_cli: bool = False, **params: Any) -> ExecutionResult:
        """`Session.read` at personal."""
        return self._personal_call(operation, None, params, from_cli=from_cli, quiet=True)

    def next_batch(self, cursor_id: str, size: int | None = None) -> ExecutionResult:
        return self._session.next_batch(cursor_id, size)

    def close_cursor(self, cursor_id: str) -> ExecutionResult:
        return self._session.close_cursor(cursor_id)

    def release_cursor(self, cursor_id: str) -> None:
        self._session.release_cursor(cursor_id)

    def __repr__(self) -> str:
        how = ", read-only" if self._read_only() else ""
        return f"<toft personal level{how}: {', '.join(sorted(self.groups))}>"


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

    def resolve(
        self, home: Path, environment_now: str | None = None, *, belongs_to: str | None = None
    ) -> TenantContext:
        """The context a session opens in: the tenant as `resolve_tenant` chooses it, or
        `belongs_to`, the tenant whose notebooks folder holds the notebook (another one
        named, or set in `TOFT_TENANT`, is TENANT_MISMATCH); with this environment, or
        `environment_now` when the choice names none."""
        tenant = self.tenant
        if belongs_to is not None:
            wanted = tenant or locked_tenant()
            if wanted is not None and wanted != belongs_to:
                raise folder_mismatch(belongs_to, wanted, locked=tenant is None)
            tenant = belongs_to
        environment = self.environment if self.environment is not None else environment_now
        return dataclasses.replace(resolve_tenant(home, tenant), environment=environment)


class Session(_Facades):
    """One notebook's or script's time with toft: one tenant for its whole life, an
    environment, and a token. `toft.init()` opens one and makes it current; open one with
    `Session(...)` to keep it apart (the console's sessions). `with Session(...) as s:` and
    `with toft.init() as s:` close it at the end of the block.

    `record=False` opens a session that never records itself in the `sessions` catalog, so it
    has no token and is never resumed, nor resumes one: a CLI command's. `runs=False` records
    none of its runs either and sweeps no temp scopes: shell completion's, as a Tab press is
    no run. `specs` are the modules it registers, `toft.modules.MODULES` by default (a
    test's session, `toft.testing.inline_session`, adds its own).

    `resume` names the session this one carries on from: a token, or `@last` for the
    tenant's most recent one; None takes the notebook's own open session, if its kernel is
    gone. Its tenant and environment carry over (an environment named here wins).

    `opened_by="console"` is the console's: it is no notebook's, though the console was
    started from one, so it resumes none. By default what opened it is the notebook the
    kernel names, else a script (a CLI command, with `record=False`). Its record and each of
    its runs keep it."""

    def __init__(
        self,
        tenant: str | None = None,
        environment: str | None = None,
        *,
        configs: Mapping[str, ModuleConfig] | None = None,
        record: bool = True,
        runs: bool = True,
        specs: Sequence[ModuleSpec] | None = None,
        resume: str | None = None,
        opened_by: OpenedBy | None = None,
    ) -> None:
        named_environment = environment is not None  # it wins over the one carried on from
        if environment is None:
            environment = default_environment()
        choice = Choice(tenant, environment)
        self._home = toft_home()
        self._specs = modules.given(specs)
        self._configs = dict(configs or {})
        self._records = record
        self._keeps_runs = runs
        _refuse_unknown_modules(self._configs, self._specs)
        ops = operations(self._specs)
        self._ops = {o.name: o for o in ops}
        self._shortcuts = shortcuts_of(self._specs)
        super().__init__(SessionGroups.of(ops, self._specs), self._configs)
        self._notebook = None if opened_by == "console" else notebook_path()
        self._opener = _opener(opened_by, self._notebook, record=record)
        self._belongs_to = notebook_tenant(self._home, self._notebook)  # its folder's tenant
        self._lock = threading.RLock()
        self._called = False  # set by the first call: the tenant is fixed from then on
        self._told_of: set[str] = set()  # the runs whose job waits, in an archived tenant
        self._closed = False
        self._resumed: str | None = None  # the token of the session it carries on from
        self._reader: Dispatcher | None = None  # personal, read-only: made on first use
        self._running: dict[Dispatcher, int] = {}  # calls running, by Dispatcher
        # left by the session: closed after their calls, swept first when the value is True
        self._retired: dict[Dispatcher, bool] = {}
        self._personal = Personal(
            self._groups,
            functools.partial(self._call, personal=True),
            lambda: self.context.name != PERSONAL,
            self,
            self._configs,
        )
        with _PROCESS.lock:
            if record:  # the token's tenant first, then the notebook's folder holds it to its own
                choice = self._owner_choice(choice, resume)
            carry = _Carry(resume, keeps_environment=named_environment) if record else None
            self._open(choice.resolve(self._home, belongs_to=self._belongs_to), carry=carry)
        # the tee on sys.stderr from the session's start, so a stream bound before the first
        # call (`logging.basicConfig()`) is the tee and what it writes reaches the call's log
        self._holds_stderr = self._store.max_log_bytes > 0
        if self._holds_stderr:
            runlog.hold()

    # -- what it is ---------------------------------------------------------------------------

    @property
    def context(self) -> TenantContext:
        """The tenant the session runs in, with its environment."""
        return self._context

    @property
    def token(self) -> str | None:
        """The session's id, as its record in the tenant's `sessions` catalog holds it; None
        for a session that does not record itself (`record=False`)."""
        return self._token

    @property
    def resumed(self) -> str | None:
        """The token of the session this one finished and carries on from, or None."""
        return self._resumed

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
            jobs=self._jobs(),
        )

    def _jobs(self) -> tuple[str, ...]:
        """The runs of the jobs this session holds whose worker may still run
        (`sessions.held_jobs`); none when it can't tell."""
        if self._token is None or self._closed or HELD not in self._ops:
            return ()
        held = self._own.session_call(HELD)
        return tuple(held.report["jobs"]) if held.ok else ()

    def __repr__(self) -> str:
        if self._closed:
            state = "closed"
        else:
            state = "not recorded" if self._token is None else f"expires {self._expires_at}"
            state += f", resumed {self._resumed}" if self._resumed else ""
        return (
            f"<toft session {self.context.name}, environment {self.context.environment}, "
            f"token {self.token}, {state}; groups: {', '.join(sorted(self.groups))}>"
        )

    # -- calls --------------------------------------------------------------------------------

    def operations(self) -> list[OperationInfo]:
        """Every operation a call of this session may name (`s.<group>` reaches them), as its
        module declares it: what a form or a list of commands is built from. The hidden and
        the child-only ones, and those that need no tenant, are not there."""
        reached = self._groups.reached.values()
        return [info for group in reached for info in group.values()]

    def dispatch(
        self, operation: str, /, value: Any = None, *, from_cli: bool = False, **params: Any
    ) -> ExecutionResult:
        return self._call(operation, value, params, from_cli=from_cli, personal=False)

    def read(self, operation: str, /, *, from_cli: bool = False, **params: Any) -> ExecutionResult:
        """Run `operation`, a read, with recording off (`Dispatcher.read`): the console's own
        page loads and polls, so run history holds the owner's work. Any other call goes
        through `dispatch`: NOT_A_READ for one that does not say it only reads
        (`Handler.reads_only`), an S0 one that ends something (`sessions.finish`) included."""
        return self._call(operation, None, params, from_cli=from_cli, personal=False, quiet=True)

    def meant(self, operation: str, params: Mapping[str, Any]) -> dict[str, Any]:
        """`params` with each shortcut word (`@last`) as the name it stands for now: what a person
        is asked about is then what the call takes, whatever is opened meanwhile. NOT_AVAILABLE
        for a word that names nothing."""
        level = functools.partial(self._call_plain, personal=False)
        info = self._ops.get(operation)
        return resolve_shortcuts(info, params, level, self._shortcuts, self._ops)

    def _call(
        self,
        operation: str,
        value: Any,
        params: dict[str, Any],
        *,
        from_cli: bool = False,
        personal: bool,
        quiet: bool = False,
    ) -> ExecutionResult:
        """Run a call of the session at its own level, or at personal's: its shortcut words
        resolved at that level first, the first call fixes the tenant (and a current
        session's, the process's), and each call is recorded as its last."""
        level = functools.partial(self._call_plain, personal=personal)
        try:
            params = resolve_shortcuts(
                self._ops.get(operation), params, level, self._shortcuts, self._ops
            )
        except HandlerError as exc:
            return failed_result(operation, exc)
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
            own, used = self._own, self._begun(dispatcher)
            other = own if personal else self._reader
        try:
            if other is not None and other is not dispatcher:  # its dropped cursors close too
                other.close_released()
            self._collect(own)  # what a read of personal's left too: its job is this tenant's
            if quiet:
                result = dispatcher.read(operation, from_cli=from_cli, **params)
            else:
                result = dispatcher.dispatch(operation, value, from_cli=from_cli, **params)
        finally:
            self._ended(used)
        if warning is not None:
            result = dataclasses.replace(result, warnings=(*result.warnings, warning))
        return result

    # -- cursors ------------------------------------------------------------------------------

    def next_batch(self, cursor_id: str, size: int | None = None) -> ExecutionResult:
        """The next batch of the session's open cursor `cursor_id`, up to `size` rows (default:
        the cursor's own size), in `value`: what `Cursor.fetch_many` calls. The batch the
        source runs out in closes the cursor and finishes its run. Nothing is raised."""
        return self._cursor_step(cursor_id, lambda d: d.next_batch(cursor_id, size))

    def close_cursor(self, cursor_id: str) -> ExecutionResult:
        """Close the session's open cursor `cursor_id`: its source cancelled, its effects
        applied, its run finished. CURSOR_NOT_FOUND once it is closed. Nothing is raised."""
        return self._cursor_step(cursor_id, lambda d: d.close_cursor(cursor_id))

    def release_cursor(self, cursor_id: str) -> None:
        """Close cursor `cursor_id` at the session's next call, or when it ends: what a
        dropped `Cursor`'s finalizer calls. It only queues the id, so it is safe in the
        garbage collector and on any thread (no lock: it reads two attributes)."""
        for dispatcher in (self._own, self._reader):
            if dispatcher is not None:
                dispatcher.release_cursor(cursor_id)

    @property
    def cursor_idle_s(self) -> float:
        """After how many seconds without a request a cursor opened here may be closed: the
        shortest time that a module's config gives one (`cursor_idle_s`). A program that holds a
        cursor for a person closes it before, so that it can say so."""
        configs = (self._configs.get(spec.name) or spec.config_cls() for spec in self._specs)
        return min(getattr(config, "cursor_idle_s", math.inf) for config in configs)

    @finishes  # a press between the count and its end would keep what the session leaves open
    def close_released(self) -> None:
        """Do now what the session's next call does first: close the cursors that were dropped,
        and give back what released values and batches hold on disk (a batch's file)."""
        with self._lock:
            used = self._begun(self._own if self._reader is None else self._reader)
        try:
            for dispatcher in used:
                interruptible(dispatcher.close_released)()
        finally:
            self._ended(used)

    def interrupt(self) -> None:
        """End, from another thread, what this session waits for in a runtime, or in a query over
        the lakes, as Ctrl-C does in a terminal (`Dispatcher.interrupt`): a cursor's batch, its
        opening or its close. For good, so only for a session that is used for one thing and then
        closed (`close`, which drops the cursors still open)."""
        for dispatcher in (self._own, self._reader):
            if dispatcher is not None:
                dispatcher.interrupt()

    @finishes  # as `close_released`
    def _cursor_step(
        self, cursor_id: str, step: Callable[[Dispatcher], ExecutionResult]
    ) -> ExecutionResult:
        """A step of a cursor, through the Dispatcher that holds it (personal's when it was
        opened there), counted as a call running there so the session does not close it
        meanwhile."""
        with self._lock:
            reader = self._reader
            held = reader is not None and reader.has_cursor(cursor_id)
            dispatcher = reader if held and reader is not None else self._own
            used = self._begun(dispatcher)
        try:
            return interruptible(step)(dispatcher)
        finally:
            self._ended(used)

    def _call_plain(self, operation: str, /, *, personal: bool, **params: Any) -> ExecutionResult:
        """A call a shortcut makes to find a name: at the level of the call it serves."""
        return self._call(operation, None, params, personal=personal)

    def _begun(self, dispatcher: Dispatcher) -> tuple[Dispatcher, ...]:
        """Count a call through `dispatcher` as running (the session's lock held), in each
        Dispatcher it uses, for `_ended`: a read of personal's runs in the tenant's own runtime
        and temp scope, so the session's own stays open, unswept, until it ends too. In the
        order they close in."""
        used = (dispatcher,) if dispatcher is self._own else (dispatcher, self._own)
        for one in used:
            self._running[one] = self._running.get(one, 0) + 1
        return used

    def _ended(self, used: tuple[Dispatcher, ...]) -> None:
        """A call that uses these ended: close each the session left meanwhile. One at a time,
        so that personal's is closed before another thread's call can end the tenant's, whose
        temp scope its cursors hold; and the tenant's is closed whatever stops that (a Ctrl-C)."""
        dispatcher, *others = used
        try:
            with self._lock:
                self._running[dispatcher] -= 1
                if self._running[dispatcher]:
                    return
                del self._running[dispatcher]
                if dispatcher not in self._retired:
                    return
                sweep = self._retired.pop(dispatcher)
            interruptible(self._end)(dispatcher, sweep=sweep)  # it may take long: a press stops it
        finally:
            if others:
                self._ended(tuple(others))

    def _retire(self, dispatcher: Dispatcher | None, *, sweep: bool = False) -> None:
        """Close a Dispatcher the session left, now or when its last running call ends; sweep
        its session's temp scopes first when `sweep` (it closed in its tenant)."""
        if dispatcher is None:
            return
        with self._lock:
            if dispatcher in self._running:
                self._retired[dispatcher] = sweep
                return
        self._end(dispatcher, sweep=sweep)

    def _end(self, dispatcher: Dispatcher, *, sweep: bool) -> None:
        with one_wait():  # another thread may end it (`_ended`), with a bound of its own
            try:
                _close_cursors(dispatcher)  # before the sweep: an open cursor holds a temp scope
                if sweep:
                    self._sweep(dispatcher, closing=True)
            finally:
                _close_quietly(dispatcher)

    def _touch(self) -> Issue | None:
        """Record a call (`sessions.touch`); a warning for the call when that fails. A
        session that does not record itself records no call either."""
        if not self._records:
            return None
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
        self._works_here()
        return self

    def _works_here(self) -> None:
        """Note that the owner works in this level, when a notebook opened it: a script may run by
        itself (`toft.core.tenant.worked_in`)."""
        if self._notebook is not None:
            worked_in(self._home, self.context.name)

    def _switch_tenant(self, choice: Choice) -> None:
        """Close the session in its tenant and open it, with a new token, in the chosen one."""
        if self._called:
            raise tenant_locked(self.context.name, str(choice.tenant))
        context = choice.resolve(self._home, self.context.environment, belongs_to=self._belongs_to)
        own, reader = self._own, self._reader
        self._reader = None
        self._open(context)
        self._close_record(own)
        self._retire(reader)
        self._retire(own, sweep=True)

    def _switch_environment(self, environment: str | None) -> None:
        """Start the handlers again for `environment`, under the same token."""
        context = dataclasses.replace(self.context, environment=environment)
        own = self._build(context, self.token, self._store)
        self._hold(own)  # the new handlers hold the session's lock before the old let go
        self._expires_at = self._record_open(own)
        self._sweep(own, closing=False)
        old, reader = self._own, self._reader
        self._context, self._own, self._reader = context, own, None
        self._retire(reader)
        self._retire(old)

    # -- building, recording and closing ------------------------------------------------------

    @finishes
    @interruptible  # Ctrl-C stops it, and what is pressed after waits until it let go
    def _open(self, context: TenantContext, *, carry: _Carry | None = None) -> None:
        """Open the session in `context` with a new token, and record it; first, with
        `carry`, finish the session it carries on from and take its environment. Nothing of
        this session is recorded when that fails. Once the process's tenant is fixed, only
        that tenant opens."""
        _PROCESS.refuse_other(context.name)
        token = new_id() if self._records else None
        store = self._run_store(context)
        own = self._build(context, token, store)
        self._hold(own)
        if carry is not None:
            own = self._carry_on(own, context, store, carry)
            context = own_context(own, context)
        expires_at = self._record_open(own)
        try:
            self._sweep(own, closing=False)
            self._collect(own)
        except BaseException:  # Ctrl-C: it never opened, so it is not listed, and lets go
            self._close_record(own)
            _close_quietly(own)
            raise
        self._token, self._store, self._expires_at = token, store, expires_at
        self._context, self._own = context, own

    def _owner_choice(self, choice: Choice, resume: str | None) -> Choice:
        """`choice` with the tenant of session `resume` when a tenant holds it open: a
        session never changes tenant through a resume, so a tenant named here must be that
        one (TENANT_MISMATCH), and so must `TOFT_TENANT` (TENANT_LOCKED); and in a notebook
        kept in a tenant's notebooks folder, so must the folder's (TENANT_MISMATCH, told
        first: naming no tenant can't help there). What is no token
        (a tenant given where the token goes) is NOT_A_TOKEN."""
        if resume in (None, LAST):
            return choice
        token = str(resume)
        tenants = [t.name for t in read_tenants(self._home)]
        refuse_no_token(token, tenants)
        owner, unread = self._owner_of(token, tenants)
        if owner is None and unread and choice.tenant is None:
            raise sessions_unreadable(token, unread)
        if owner is None:
            return choice
        if self._belongs_to is not None and owner != self._belongs_to:
            raise token_of_another_folder(token, owner, self._belongs_to)
        if choice.tenant not in (None, owner):
            raise tenant_mismatch(
                f"session {resume}",
                owner,
                choice.tenant,
                f"A session never changes tenant. Leave the tenant out to resume it in {owner} "
                f"(toft.init(token)), or open a fresh session in {choice.tenant}: "
                f'toft.init(tenant="{choice.tenant}")',
            )
        locked = locked_tenant()
        if locked is not None and locked != owner:
            raise token_locked_out(str(resume), owner, locked)
        return Choice(owner, choice.environment)

    def _owner_of(self, token: str, tenants: list[str]) -> tuple[str | None, dict[str, Issue]]:
        """The tenant whose sessions catalog holds `token` open, read through each tenant's
        `sessions.list` on a read-only Dispatcher, so no catalog is made or changed (None
        when no tenant's does); and the tenants whose sessions could not be read, with why."""
        spec = next((s for s in self._specs if s.name == SESSIONS_MODULE), None)
        unread: dict[str, Issue] = {}
        if spec is None:
            return None, unread
        for name in tenants:
            context = TenantContext.at(self._home, name, read_only=True)
            with _registered(Dispatcher(context, {}, NullRunStore()), (spec,)) as reader:
                listed = reader.dispatch("sessions.list")
            if not listed.ok:
                unread[name] = listed.errors[0]
            elif any(r["token"] == token for r in listed.report["sessions"]):
                return name, unread
        return None, unread

    def _carry_on(
        self, own: Dispatcher, context: TenantContext, store: RunStore, carry: _Carry
    ) -> Dispatcher:
        """Finish the session this one carries on from (`sessions.resume`) through `own`;
        `own`, or one for the environment carried over. A refusal closes `own` and raises."""
        with one_wait(0):  # a start waits for no file that a session which is gone left open
            result = own.session_call(RESUME, token=carry.token, notebook=self._notebook)
        if not result.ok:
            _close_quietly(own)
            result.raise_for_error()
        for issue in result.warnings:  # what stays is the doctor's to report
            log.debug("finishing a session: %s: %s", issue.code, issue.message)
        resumed = result.report["resumed"]
        if resumed is None:
            return own
        self._resumed = str(resumed["token"])
        environment = resumed["environment"]
        if carry.keeps_environment or environment == context.environment:
            return own
        moved = self._build(
            dataclasses.replace(context, environment=environment), own.session_id, store
        )
        try:
            self._hold(moved)  # before `own`, whose handlers started for another environment,
        finally:  # lets go of it: the session's lock is never free while it lives
            _close_quietly(own)
        return moved

    def _run_store(self, context: TenantContext) -> RunStore:
        """The tenant's run history; a store that records nothing when the session keeps no
        runs (`runs=False`)."""
        if not self._keeps_runs:
            return NullRunStore()
        return run_store_of(self._specs, self._configs, context)

    def _build(
        self,
        context: TenantContext,
        token: str | None,
        store: RunStore,
        own: Dispatcher | None = None,
    ) -> Dispatcher:
        """A Dispatcher for `context` with every module, under the session's token. Its runs
        go to the session's tenant's history, also when `context` is personal read from it:
        then `own` is the session's own Dispatcher, in whose runtimes its calls run."""
        gateway = _Gateway(context, self._home, self._specs, self._configs, self._opener.kind)
        dispatcher = Dispatcher(
            context,
            self._configs,
            store,
            session_id=token,
            opener=self._opener,
            gateway=gateway,
            home=own,
        )
        return _registered(dispatcher, self._specs)

    def _personal_dispatcher(self) -> Dispatcher:
        if self.context.name == PERSONAL:
            return self._own
        if self._reader is None:
            records = read_tenants(self._home)
            if not any(r.name == PERSONAL for r in records):
                raise tenant_not_found(PERSONAL, [r.name for r in records])
            # a read's temp scopes are the session's own, in its tenant: none in personal
            reader = TenantContext.at(
                self._home,
                PERSONAL,
                self.context.environment,
                read_only=True,
                temp_home=self.context,
            )
            # the own one's id, which a session without a token has too: they share temp scopes
            session_id = self._own.session_id
            self._reader = self._build(reader, session_id, self._store, own=self._own)
        return self._reader

    def close(self) -> None:
        """Record the session closed and shut its handlers down. Closing again does nothing. Of all
        that it does only its own temp scopes are waited for, with one bound (`one_wait`)."""
        with _PROCESS.lock, self._lock, one_wait():
            if self._closed:
                return
            self._closed = True
            own, reader, self._reader = self._own, self._reader, None
            try:
                for dispatcher in (reader, own):  # their runs finish before the record closes
                    if dispatcher not in self._running:  # else once its calls end (`_end`)
                        _close_cursors(dispatcher)
                self._close_record(own)
            finally:
                self._retire(reader)
                self._retire(own, sweep=True)  # once its calls still running have ended
                _PROCESS.forget(self)
                if self._holds_stderr:
                    runlog.release()

    def _record_open(self, dispatcher: Dispatcher) -> str | None:
        """Run `sessions.open` through `dispatcher`, which records the session or brings its
        environment up to date: when the session expires (None when it does not record
        itself). A failure closes the Dispatcher and raises."""
        if not self._records:
            return None
        result = dispatcher.session_call(
            "sessions.open",
            notebook=self._notebook,
            opened_by=self._opener.kind,
            resumed=self._resumed,
        )
        if not result.ok:
            _close_quietly(dispatcher)
            result.raise_for_error()
        return str(result.report["expires_at"])

    def _hold(self, dispatcher: Dispatcher) -> None:
        """Take the session's lock in `dispatcher` (`storage.temp_hold`) before anything
        records the session, as a session whose lock is free is gone and may be finished.
        Every recorded session holds it; a failure closes the Dispatcher and raises."""
        if not self._records or HOLD not in self._ops:
            return
        held = dispatcher.session_call(HOLD, session=dispatcher.session_id)
        if not held.ok:
            _close_quietly(dispatcher)
            held.raise_for_error()

    def _sweep(self, dispatcher: Dispatcher, *, closing: bool) -> None:
        """`_sweep`, for a session that keeps runs."""
        if self._keeps_runs and SWEEP in self._ops:
            _sweep(dispatcher, closing=closing)

    def _collect(self, dispatcher: Dispatcher) -> None:
        """Finish the jobs whose worker and main are both gone (`runtimes.collect`): a job a
        restarted kernel left applies its result once, here, and the owner is told
        (`toft.dispatch.finishing`). In an archived tenant they wait, and that is told once.
        What fails goes to the debug log: it never stops the session, and the job is finished
        at the next try."""
        if not self._keeps_runs or COLLECT not in self._ops:
            return
        collected = dispatcher.session_call(COLLECT)
        for row in collected.report.get("collected", ()):
            finishing.say(finishing.finished(row))
        waiting = {row["run_id"] for row in collected.report.get("waiting", ())}
        if waiting - self._told_of:  # once, however many calls it makes
            self._told_of |= waiting
            assert dispatcher.tenant is not None  # a session's always has one
            finishing.say(finishing.waiting(len(waiting), dispatcher.tenant.name))
        for issue in (*collected.errors, *collected.warnings):
            log.debug("finishing jobs: %s: %s", issue.code, issue.message)

    def _close_record(self, dispatcher: Dispatcher) -> None:
        if not self._records:
            return
        closed = dispatcher.session_call("sessions.close")
        for issue in closed.errors:
            log.warning("closing the session's record: %s: %s", issue.code, issue.message)

    def __enter__(self) -> Session:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


class _Gateway:
    """The way from a call in tenant `here`'s session into personal, for the tenants module
    (`TenantGateway`): a session of personal's own, open for what one call does there. Each
    operation is recorded there as the owner's call, with nothing of where it came from: no
    environment and no notebook's name, which may both be the tenant's."""

    def __init__(
        self,
        here: TenantContext,
        home: Path,
        specs: Sequence[ModuleSpec],
        configs: Mapping[str, ModuleConfig],
        opened_by: OpenedBy,
    ) -> None:
        self._here = here
        self._home = home
        self._specs = specs
        self._configs = configs
        self._opener = dataclasses.replace(_opened(opened_by), through=True)

    @contextlib.contextmanager
    def open(self, level: str, *, dry_run: bool = False) -> Iterator[RunThere]:
        """LEVEL_OUT_OF_REACH for any way but a tenant's into personal; TENANT_LOCKED while
        `TOFT_TENANT` holds this process to its tenant: personal can be read there, and not
        written in. A dry run opens its catalogs to write too, so a restore waits for both."""
        self._refuse(level)
        context = TenantContext.at(self._home, level)
        kept = run_store_of(self._specs, self._configs, context)
        store = NullRunStore() if dry_run else kept
        opened = Dispatcher(context, self._configs, store, opener=self._opener)
        with _registered(opened, self._specs) as there:
            own = {info.name for info in there.operations()}
            if HOLD in own:  # its temp scopes are a live session's till it ends
                there.session_call(HOLD, session=there.session_id).raise_for_error()
            try:
                yield lambda operation, value, params: there.dispatch(operation, value, **params)
            finally:
                if SWEEP in own:
                    _sweep(there, closing=True)

    def tally(self, level: str, params: Mapping[str, Any]) -> list[Told]:
        """LEVEL_OUT_OF_REACH: only the tenant commands ask, which run in no level."""
        raise _out_of_reach()

    def elsewhere(self, ids: Sequence[str]) -> Elsewhere:
        """Every other level is asked as it stands, an archived one too: nothing is made, brought
        up to date or kept there. One that can't be read is counted; one that is in use for a
        moment (locked, being restored) raises, as it can be asked again. Neither says which: the
        caller may not know what the owner's other tenants are called.

        `TOFT_TENANT` holds no one back from it, though it keeps a process out of every other
        tenant: nothing is opened there for the caller, and a notebook takes parcels in too."""
        found: set[str] = set()
        unread = 0
        for record in read_tenants(self._home):
            if record.name == self._here.name:
                continue
            there = TenantContext.at(self._home, record.name, read_only=True)
            if is_restoring(there.root):
                raise being_restored(ANOTHER_LEVEL)
            if there.missing:
                unread += 1
                continue
            with _registered(Dispatcher(there, {}, NullRunStore()), self._specs) as asked:
                said = asked.dispatch(HAS, ids=list(ids))
            if said.ok:
                found.update(said.report["ids"])
            elif said.errors[0].code == "CATALOG_BUSY":  # its text names the file alone
                said.raise_for_error()
            elif said.errors[0].code == "LEVEL_BEING_RESTORED":  # since it was looked at
                raise being_restored(ANOTHER_LEVEL)
            else:
                unread += 1
        return Elsewhere(frozenset(found), unread)

    def _refuse(self, level: str) -> None:
        if level != PERSONAL or self._here.name == PERSONAL or self._here.read_only:
            raise _out_of_reach()
        locked = locked_tenant()
        if locked not in (None, PERSONAL):
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "TENANT_LOCKED",
                f"{TENANT_VARIABLE} holds this process to its tenant, so it writes nothing at "
                "personal",
                f"Run it in the console, or in a terminal where {TENANT_VARIABLE} is not set: "
                f"toft --tenant {self._here.name} ...",
            )
        records = read_tenants(self._home)
        if all(record.name != level for record in records):
            raise tenant_not_found(level, [record.name for record in records])


def _out_of_reach() -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "LEVEL_OUT_OF_REACH",
        "a call reaches no level but its own, and from a tenant personal",
        "Run it at the level it is about: toft --tenant NAME ...",
    )


class _ToCount:
    """The way from the tenant commands, which run in no level, into every one (`TenantGateway`):
    only to count what it holds, and for nothing else, as it stands (`as_it_stands`)."""

    def __init__(self, specs: Sequence[ModuleSpec]) -> None:
        self._specs = specs

    def open(self, level: str, *, dry_run: bool = False) -> contextlib.AbstractContextManager[Any]:
        """LEVEL_OUT_OF_REACH: no call of the tenant commands runs in a level."""
        raise _out_of_reach()

    def tally(self, level: str, params: Mapping[str, Any]) -> list[Told]:
        """The refusals of `as_it_stands`. What another program has locked is waited for briefly, as
        all other levels are told after it."""
        with brief_waits(COUNT_WAIT_MS), as_it_stands(level, self._specs) as asked:
            return asked.tallies(params)

    def elsewhere(self, ids: Sequence[str]) -> Elsewhere:
        """LEVEL_OUT_OF_REACH: with no level there is no other one."""
        raise _out_of_reach()


def _sweep(dispatcher: Dispatcher, *, closing: bool) -> None:
    """Discard the temp scopes of the sessions that are gone, and this session's own when it is
    `closing` (`storage.temp_sweep`). What fails or stays goes to the debug log: it never stops
    the session, and the doctor reports what stays. A start waits for no file that another program
    holds (`storage.temp_sweep` sees to it): every command of a day starts a session."""
    swept = dispatcher.session_call(SWEEP, session=dispatcher.session_id, closing=closing)
    for issue in (*swept.errors, *swept.warnings):
        log.debug("sweeping temp scopes: %s: %s", issue.code, issue.message)


def _close_cursors(dispatcher: Dispatcher | None) -> None:
    """Close the cursors still open in `dispatcher`, logging what their closes reported:
    closing never stops a session's end."""
    if dispatcher is None:
        return
    for issue in dispatcher.close_cursors():
        log.warning("closing a cursor: %s: %s", issue.code, issue.message)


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


@dataclass(frozen=True)
class _Carry:
    """What a session carries on from as it opens: the token named (a token, `@last`, or
    None for the notebook's own open session), and whether an environment named for it
    wins over the one carried."""

    token: str | None
    keeps_environment: bool


def own_context(dispatcher: Dispatcher, fallback: TenantContext) -> TenantContext:
    """The context `dispatcher` runs for (a session's always has one), else `fallback`."""
    tenant = dispatcher.tenant
    return tenant if isinstance(tenant, TenantContext) else fallback


def tenant_mismatch(what: str, belongs_to: str, wanted: str, hint: str) -> HandlerError:
    """TENANT_MISMATCH: `what` (a session to resume, a notebook kept in a tenant's notebooks
    folder) works in tenant `belongs_to`, and `wanted` was asked for. The one builder of that
    code: a session never changes tenant."""
    return HandlerError(
        ErrorCategory.PERMISSION,  # as TENANT_LOCKED: it guards the tenant's data
        "TENANT_MISMATCH",
        f"{what} works in {belongs_to}, not {wanted}",
        hint,
    )


def token_of_another_folder(token: str, owner: str, belongs_to: str) -> HandlerError:
    """TENANT_MISMATCH: session `token` is `owner`'s, and this notebook is kept in
    `belongs_to`'s notebooks folder. Leaving the tenant out can't help, so the hint never
    says to."""
    return tenant_mismatch(
        f"session {token} is {owner}'s, but this notebook is kept in {belongs_to}'s notebooks "
        "folder, so it",
        belongs_to,
        owner,
        f"A session never changes tenant: open a fresh session here with toft.init(), or carry "
        f"{token} on from a notebook in {owner}'s notebooks folder (toft --tenant {owner} "
        "notebook start opens it).",
    )


TOKEN = re.compile(r"[0-9A-Za-z]{26}")  # a session's token: a ULID


def refuse_no_token(text: str, tenants: Sequence[str]) -> None:
    """NOT_A_TOKEN for what can't be a session's token: a tenant (the old
    `toft.init("acme")`), with the keyword to use, or anything else, never repeated (it may
    be a secret pasted by mistake)."""
    if text in tenants:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NOT_A_TOKEN",
            f"{text!r} is a tenant, not a session's token, and toft.init's first argument is the "
            "token of a session to carry on from",
            f'To open a session in {text}: toft.init(tenant="{text}")',
        )
    if not TOKEN.fullmatch(text):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NOT_A_TOKEN",
            "toft.init's first argument is no session's token (26 letters and digits)",
            'Name a tenant by keyword: toft.init(tenant="NAME"). To carry on from a session, '
            'pass its token (toft sessions list shows them) or "@last".',
        )


def sessions_unreadable(token: str, unread: Mapping[str, Issue]) -> HandlerError:
    """SESSIONS_UNREADABLE: no tenant that could be read holds session `token`, and the
    sessions of `unread` could not be read: it may be there."""
    names = ", ".join(repr(name) for name in sorted(unread))
    why = "; ".join(f"{name}: {issue.code}" for name, issue in sorted(unread.items()))
    first = next(iter(unread.values()))
    return HandlerError(
        ErrorCategory.RESOURCE,
        "SESSIONS_UNREADABLE",
        f"session {token} is in no tenant whose sessions could be read; those of {names} "
        f"could not be ({why})",
        f"{first.hint or 'Run toft doctor.'} Or name the session's tenant: "
        'toft.init(token, tenant="NAME").',
    )


def token_locked_out(token: str, owner: str, locked: str) -> HandlerError:
    """TENANT_LOCKED: session `token` belongs to `owner`, and TOFT_TENANT holds this process
    to `locked`."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "TENANT_LOCKED",
        f"session {token} belongs to tenant {owner!r}, and {TENANT_VARIABLE} holds this "
        f"process to {locked!r}",
        f"Resume it from a process that works in {owner}; here, open a fresh session in "
        f"{locked}: toft.init()",
    )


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


def goes_on(read: Callable[..., Mapping[str, Any]]) -> dict[str, int]:
    """What archiving a level leaves to go on: how many of its runs are `running`, and how many
    jobs there have ended with their session gone and are `waiting` to be collected. `read` runs a
    read there and gives its report. A tenant command (this archive is one) is no work of the
    level's, so it is not counted."""
    counts = read("runs.counts", status="running")["counts"]
    runs = {(count["filter"], count["value"]): count["runs"] for count in counts}
    return {
        "running": runs[("total", None)] - runs.get(("module", TENANT_MODULE), 0),
        "waiting": len(read("sessions.waiting_jobs")["jobs"]),
    }


class _HistoryOfNamed:
    """The run store of the tenant commands, which run in no tenant: a command's run goes to the
    history of the tenant it names, as if that tenant's session had made it. So a tenant's
    history begins with its create, and says when it was archived and brought back.

    A command leaves no run where there is no history it belongs to: one that names no tenant
    (`tenant.list`), or a tenant that is not there (its error lists the others, which no history
    may hold), or one whose folder is gone, or while `TOFT_TENANT` is set any tenant but that one:
    personal can be seen from there, and not written in. A create belongs to the tenant it made, so
    its run is written once it made one: refused, it leaves none, also in the tenant that has the
    name it wanted. A read's is written at its end too, in one go: to open and close the history
    takes longer than all the rest of a read."""

    def __init__(self, history: Callable[[TenantContext], RunStore]) -> None:
        self._history = history
        # building one opens nothing; a log's size is asked for before a run names its tenant
        self.max_log_bytes = history(TenantContext.at(toft_home(), PERSONAL)).max_log_bytes
        self._of_run: dict[str, RunStore] = {}
        self._at_its_end: dict[str, tuple[RunStart, RunStore]] = {}

    def started(self, run: RunStart) -> None:
        name = run.params.get("name")
        if run.module != TENANT_MODULE or not isinstance(name, str) or not _may_record(name):
            return
        home = toft_home()
        creates = run.operation == CREATE_TENANT
        if not creates and all(r.name != name for r in read_tenants(home)):
            return
        level = TenantContext.at(home, name)
        if level.missing and not creates:
            return
        store = self._history(level)
        run = dataclasses.replace(
            run,
            tenant=name,
            level="personal" if name == PERSONAL else "tenant",
            started_at=run.started_at or ages.now(),
        )
        if creates or run.safety_tier == "S0":
            self._at_its_end[run.run_id] = (run, store)
            return
        store.started(run)
        self._of_run[run.run_id] = store

    def finished(
        self, result: ExecutionResult, *, log: RunLog | None = None, at: datetime | None = None
    ) -> None:
        result = _naming_no_other(result)
        # each is let go of last: the Dispatcher tries once more when it could not be written
        if (whole := self._at_its_end.get(result.run_id)) is not None:
            run, store = whole
            if result.ok or run.operation != CREATE_TENANT:
                with getattr(store, "kept_open", contextlib.nullcontext)():
                    store.started(run)
                    store.finished(result, log=log, at=at)
            del self._at_its_end[result.run_id]
        elif (kept := self._of_run.get(result.run_id)) is not None:
            kept.finished(result, log=log, at=at)
            del self._of_run[result.run_id]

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
        self._at_its_end.pop(run_id, None)
        if (kept := self._of_run.get(run_id)) is not None:
            kept.cancelled(run_id, reason, log=log, at=at, report=report, warnings=warnings)
            del self._of_run[run_id]  # last: the Dispatcher tries once more


def _naming_no_other(result: ExecutionResult) -> ExecutionResult:
    """`result` as a tenant's history keeps it: a TENANT_NOT_FOUND tells the caller the closest
    name and every tenant there is, and here it says only that a tenant was not there."""
    if all(e.code != "TENANT_NOT_FOUND" for e in result.errors):
        return result
    said = "a tenant that the command named does not exist"
    return dataclasses.replace(
        result,
        errors=tuple(
            dataclasses.replace(e, message=said, hint="toft tenant list shows them.")
            if e.code == "TENANT_NOT_FOUND"
            else e
            for e in result.errors
        ),
    )


def _may_record(name: str) -> bool:
    """Whether a tenant command of this process may leave a run in tenant `name`: a name by the
    rule, and while `TOFT_TENANT` is set, its tenant's alone."""
    locked = locked_tenant()
    return is_tenant_name(name) and (not locked or name == locked)


class TenantCommands:
    """What runs the operations that need no tenant, the tenant commands (`toft tenant ...`):
    a Dispatcher with no tenant and every module, which refuses the operations that need one
    (TENANT_REQUIRED). It is no session: it has no tenant to fix. Each command is recorded in
    the history of the tenant it is about (`_HistoryOfNamed`), with what opened this
    (`opened_by`, a CLI command by default). `specs` are its modules, as a `Session` takes
    them, and the module `tenant` is one of them (ValueError). A shortcut word names nothing
    here (NOT_AVAILABLE)."""

    def __init__(
        self,
        *,
        configs: Mapping[str, ModuleConfig] | None = None,
        opened_by: OpenedBy = "cli",
        specs: Sequence[ModuleSpec] | None = None,
    ) -> None:
        specs = self._specs = modules.given(specs)
        tenants = next((s for s in specs if s.name == TENANT_MODULE), None)
        if tenants is None:
            raise ValueError(f"specs has no module {TENANT_MODULE!r}, whose commands these are")
        config = tenants.config_cls(goes_on=self._goes_on)  # type: ignore[call-arg]
        configs = {TENANT_MODULE: config, **(configs or {})}
        _refuse_unknown_modules(configs, specs)
        store = _HistoryOfNamed(functools.partial(run_store_of, specs, configs))
        opener, gateway = _opened(opened_by), _ToCount(specs)
        dispatcher = Dispatcher(None, configs, store, opener=opener, gateway=gateway)
        self._dispatcher = _registered(dispatcher, specs)
        self._ops = {o.name: o for o in self._dispatcher.operations()}
        self._shortcuts = shortcuts_of(specs)

    def _goes_on(self, name: str) -> dict[str, int]:
        """`goes_on` in tenant `name`, read with recording off by the modules that know."""
        specs = [s for s in self._specs if s.name in (SESSIONS_MODULE, RUNS_MODULE)]
        reader = Dispatcher(TenantContext.at(toft_home(), name), {}, NullRunStore())
        with _registered(reader, specs):
            return goes_on(lambda op, **params: reader.read(op, **params).raise_for_error().report)

    def dispatch(
        self, operation: str, /, value: Any = None, *, from_cli: bool = False, **params: Any
    ) -> ExecutionResult:
        """Run `operation`; every failure is in the result, nothing is raised."""
        try:
            params = resolve_shortcuts(
                self._ops.get(operation), params, None, self._shortcuts, self._ops
            )
        except HandlerError as exc:
            return failed_result(operation, exc)
        return self._dispatcher.dispatch(operation, value, from_cli=from_cli, **params)

    def read(self, operation: str, /, **params: Any) -> ExecutionResult:
        """Run `operation`, a read, with recording off (`Dispatcher.read`): the console's page
        loads. NOT_A_READ for any other."""
        return self._dispatcher.read(operation, **params)

    def next_batch(self, cursor_id: str, size: int | None = None) -> ExecutionResult:
        """CURSOR_NOT_FOUND: nothing here opens a cursor (a fetch needs a tenant)."""
        return self._dispatcher.next_batch(cursor_id, size)

    def close_cursor(self, cursor_id: str) -> ExecutionResult:
        """CURSOR_NOT_FOUND: nothing here opens a cursor (a fetch needs a tenant)."""
        return self._dispatcher.close_cursor(cursor_id)

    def close(self) -> None:
        """Shut the handlers down. Closing again does nothing."""
        _close_quietly(self._dispatcher)

    def __enter__(self) -> TenantCommands:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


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


def _the_current(what: str, more: str = "") -> Session:
    session = _PROCESS.current
    if session is None:
        raise no_session(what, more)
    return session


def init(
    token: str | None = None,
    *,
    tenant: str | None = None,
    environment: str | None = None,
    **module_configs: ModuleConfig,
) -> Session:
    """Open a session and make it the process's current one: `toft.<group>` reaches it. The
    current session before it is closed. Once a current session made a call, any other tenant
    is TENANT_LOCKED (restart the kernel).

    It carries on from a session whose process is gone, finishing it and taking its tenant
    and environment: `token`'s, the tenant's most recent one for `"@last"`, and with no
    token the notebook's own open session, if its kernel is gone (else it opens fresh). An
    expired session is never resumed (SESSION_EXPIRED), nor a live one (SESSION_LIVE)."""
    with _PROCESS.lock:  # no call of the previous session runs between the new one and its close
        session = Session(tenant, environment, configs=module_configs, resume=token)
        previous, _PROCESS.current = _PROCESS.current, session
        if previous is not None:
            previous.close()
    session._works_here()
    show_tables(_shell())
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
    groups = SessionGroups.of(operations(), modules.MODULES)
    if name in (session.groups if session is not None else groups.reached):
        only = f". Its other commands run in a terminal (toft {name} --help)"
        more = only if name in groups.cli_only else ""
        return getattr(_the_current(f"toft.{name}", more), name)
    try:
        return plain()
    except AttributeError:
        raise AttributeError(groups.absent(name, f"toft has no {name!r}.")) from None


def namespace_names() -> list[str]:
    """What `dir(toft)` adds: the current session's command groups, and personal."""
    session = _PROCESS.current
    return [*session.groups, "personal"] if session is not None else []
