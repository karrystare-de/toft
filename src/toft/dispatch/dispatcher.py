"""The Dispatcher: the one gate every call passes through, for one tenant.

- Modules register their handlers through a ModuleSpec; `register` refuses a spec that breaks
  a rule, and then registers nothing of it.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import Any, Protocol

from toft.contracts import ExecutionResult
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import GLOBAL_FLAG_NAMES, global_flag_clashes
from toft.dispatch.handler import Handler, Tenant
from toft.dispatch.module import ModuleSpec

SAFETY_TIERS = ("S0", "S1", "S2")
RUNS_IN = ("main", "runtime")
SESSION_CALLER = "session"  # the caller of what a session runs for itself (its temp sweep)


class RunStore(Protocol):
    """Run history (the `runs` module keeps it). `params` arrive sanitized (secret fields and
    bind values redacted); in-process values never reach the store."""

    def started(
        self,
        *,
        run_id: str,
        operation: str,
        module: str,
        safety_tier: str,
        caller: str | None,
        parent_run_id: str | None,
        environment: str | None,
        params: dict[str, Any],
    ) -> None: ...

    def finished(self, result: ExecutionResult) -> None: ...

    def cancelled(self, run_id: str, reason: str) -> None: ...


class NullRunStore:
    """Records nothing: what a Dispatcher uses until the runs module keeps run history."""

    def started(self, **run: Any) -> None:
        pass

    def finished(self, result: ExecutionResult) -> None:
        pass

    def cancelled(self, run_id: str, reason: str) -> None:
        pass


def _internal(code: str, message: str, hint: str) -> HandlerError:
    """A refusal of a module that breaks a rule: a bug in the module, not in the call."""
    return HandlerError(ErrorCategory.INTERNAL, code, message, hint)


class Dispatcher:
    def __init__(
        self,
        tenant: Tenant | None,
        configs: Mapping[str, ModuleConfig],
        run_store: RunStore,
    ) -> None:
        self.tenant = tenant
        self._configs = dict(configs)
        self._store = run_store
        self._lock = threading.RLock()
        self._specs: dict[str, ModuleSpec] = {}
        self._ops: dict[str, type[Handler]] = {}

    # -- registry ---------------------------------------------------------------------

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

    def executor_module(self) -> str | None:
        """The name of the module whose spec provides the executor, if any."""
        with self._lock:
            return next((s.name for s in self._specs.values() if s.executor is not None), None)


def _check_handler(h: type[Handler], module: str) -> None:
    """Refuse a handler that does not declare what every handler must."""
    if getattr(h, "module", None) != module:
        raise _internal(
            "HANDLER_MODULE_MISMATCH",
            f"handler {h.__name__} has module {getattr(h, 'module', None)!r}",
            f"Set `module = {module!r}` on {h.__name__}.",
        )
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
    clash = global_flag_clashes(h.params_cls)
    if clash:
        name, flag = clash[0], "--" + clash[0].rstrip("_")
        raise _internal(
            "PARAM_NAME_RESERVED",
            f"{h.name} has a param `{name}`, which the CLI would read as its global {flag} flag",
            f"Rename `{name}` in {h.params_cls.__name__} (e.g. `{name.rstrip('_')}_name`). "
            "The CLI keeps "
            + ", ".join("--" + n for n in GLOBAL_FLAG_NAMES)
            + "; only an option block (a Config field) may share one of these names, and the "
            "CLI shows it as --<name>-opts.",
        )
