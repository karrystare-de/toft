"""Helpers for tests of toft and its plugins.

`inline_session` is how a plugin's unit tests run its operations: through the Dispatcher and
the whole ticket path (planner, ticket, stand-ins, grants, effects, run history), in this
process, with no runtime to build. See plugins/README.md, "Tests".

What it can't prove: the job runs in the test's process, so a handler that keeps a context
in a global, or finds main's Dispatcher through `gc`, can reach main's Dispatcher here and
call past its ticket. A real runtime runs the job in a worker process where main's
Dispatcher does not exist, so only there is that path closed. A green inline test shows the
operation keeps to its ticket when it asks through its own context.
"""

from __future__ import annotations

from collections.abc import Sequence

from toft import modules as known_modules
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import validate_tenant_name
from toft.core.tenant import read_tenants, toft_home
from toft.dispatch import HandlerContext, ModuleSpec
from toft.dispatch._inline import InlineExecutor
from toft.session import Session, TenantCommands

EXECUTOR_MODULE = "runtimes"


def inline_session(
    tenant: str = "t",
    *,
    modules: Sequence[ModuleSpec] = (),
    environment: str | None = None,
    **configs: ModuleConfig,
) -> Session:
    """A session for `tenant` (created in TOFT_HOME if missing) with every module
    `toft.modules` lists, `modules`, and a stand-in `runtimes` module whose executor runs
    every runtime call inline (`InlineExecutor`, toft's own: no module may import it). A
    module in both (a first-party plugin's MODULE) is registered once; another module with a
    listed name is MODULE_EXISTS. `configs` are per-module configs, as for `toft.init()`.

        with inline_session(modules=(toft_echo.MODULE,)) as s:
            assert s.dispatch("echo.say", text="hi").report["text"] == "hi"
    """
    validate_tenant_name(tenant)
    if environment is not None:
        validate_tenant_name(environment, "environment name")
    # the stand-in replaces the real runtimes module, which is never registered here
    managing = tuple(m for m in known_modules.MODULES if m.name != EXECUTOR_MODULE)
    specs = _with_modules(managing, modules)  # before the tenant: a refusal leaves none
    if tenant not in {r.name for r in read_tenants(toft_home())}:
        TenantCommands().dispatch("tenant.create", name=tenant).raise_for_error()

    def executor(context: HandlerContext) -> InlineExecutor:
        return InlineExecutor(context, specs)

    runtimes = ModuleSpec(EXECUTOR_MODULE, ModuleConfig, (), executor=executor)
    return Session(tenant, environment, configs=configs, specs=(*specs, runtimes))


def _with_modules(
    listed: Sequence[ModuleSpec], modules: Sequence[ModuleSpec]
) -> tuple[ModuleSpec, ...]:
    """`listed`, then each of `modules` not in it yet. The same spec again is skipped (a
    plugin's tests pass its MODULE, which toft.modules lists too); a different spec with a
    name already taken would replace a real module, so it is refused."""
    specs = list(listed)
    for spec in modules:
        taken = next((s for s in specs if s.name == spec.name), None)
        if taken is None:
            specs.append(spec)
        elif taken is not spec:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "MODULE_EXISTS",
                f"inline_session already has a module {spec.name!r}, and this is another one",
                f"toft.modules lists {spec.name!r}: pass its own MODULE or leave it out, and "
                f"set its config with inline_session({spec.name}=...). A test module needs a "
                "name of its own.",
            )
    return tuple(specs)
