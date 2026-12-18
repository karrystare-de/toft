"""Helpers for tests of toft and its plugins.

`inline_session` is how a plugin's unit tests run its operations: through the Dispatcher and
the whole ticket path (planner, ticket, stand-ins, grants, effects, run history), in this
process, with no runtime to build. See plugins/README.md, "Tests".

What it can't prove: the job runs in the test's process, so a handler that keeps a context
in a global, or finds main's Dispatcher through `gc`, can reach main's Dispatcher here and
call past its ticket. A real runtime runs the job in a worker process where main's
Dispatcher does not exist, so only there is that path closed. A green inline test shows the
operation keeps to its ticket when it asks through its own context.

Its vault keeps secrets in a `MemorySecrets`, never the OS keyring; `add_profile` adds a
connection profile through `vault.add`, as a person would.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from toft import modules as known_modules
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import validate_tenant_name
from toft.core.tenant import read_tenants, toft_home
from toft.dispatch import HandlerContext, ModuleSpec
from toft.dispatch._inline import InlineExecutor
from toft.session import Session, TenantCommands

EXECUTOR_MODULE = "runtimes"
VAULT_MODULE = "vault"


class Secrets(Protocol):
    """Where the vault keeps secrets: `toft.vault.store.SecretStore`, restated because
    toft.testing reaches the vault only through its MODULE."""

    def get(self, service: str, key: str) -> str | None: ...

    def set(self, service: str, key: str, value: str) -> None: ...

    def delete(self, service: str, key: str) -> None: ...

    def unusable(self) -> str | None: ...


class MemorySecrets:
    """A vault `SecretStore` in memory: `entries` maps (service, key) to the secret, for a
    test to look at. Share one between sessions to keep their secrets."""

    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], str] = {}

    def __repr__(self) -> str:  # never a value
        return f"MemorySecrets({len(self.entries)} entries)"

    def __deepcopy__(self, memo: dict[int, Any]) -> MemorySecrets:
        return self  # one store: a config copied (asdict) keeps the same secrets

    def get(self, service: str, key: str) -> str | None:
        return self.entries.get((service, key))

    def set(self, service: str, key: str, value: str) -> None:
        self.entries[(service, key)] = value

    def delete(self, service: str, key: str) -> None:
        self.entries.pop((service, key), None)

    def unusable(self) -> str | None:
        return None  # memory always keeps


def inline_session(
    tenant: str = "t",
    *,
    modules: Sequence[ModuleSpec] = (),
    environment: str | None = None,
    secrets: Secrets | None = None,
    **configs: ModuleConfig,
) -> Session:
    """A session for `tenant` (created in TOFT_HOME if missing) with every module
    `toft.modules` lists, `modules`, and a stand-in `runtimes` module whose executor runs
    every runtime call inline (`InlineExecutor`, toft's own: no module may import it). A
    module in both (a first-party plugin's MODULE) is registered once; another module with a
    listed name is MODULE_EXISTS. `configs` are per-module configs, as for `toft.init()`.
    The vault keeps its secrets in `secrets` (a `SecretStore`; default a new `MemorySecrets`)
    unless its config names a store (both is a TypeError).

        with inline_session(modules=(toft_echo.MODULE,)) as s:
            assert s.dispatch("echo.say", text="hi").report["text"] == "hi"
    """
    validate_tenant_name(tenant)
    if environment is not None:
        validate_tenant_name(environment, "environment name")
    # the stand-in replaces the real runtimes module, which is never registered here
    managing = tuple(m for m in known_modules.MODULES if m.name != EXECUTOR_MODULE)
    specs = _with_modules(managing, modules)  # before the tenant: a refusal leaves none
    configs = _with_secrets(dict(configs), specs, secrets)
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


def _with_secrets(
    configs: dict[str, ModuleConfig], specs: Sequence[ModuleSpec], secrets: Secrets | None
) -> dict[str, ModuleConfig]:
    """`configs`, with the vault's store set to `secrets` (or a new MemorySecrets) when its
    config names none."""
    vault = next((s for s in specs if s.name == VAULT_MODULE), None)
    if vault is None:
        return configs
    config = configs.get(VAULT_MODULE) or vault.config_cls()
    if getattr(config, "secret_store", None) is not None:
        if secrets is not None:
            raise TypeError("give the vault's store once: `secrets=` or its config's")
        return configs
    store = MemorySecrets() if secrets is None else secrets
    configs[VAULT_MODULE] = dataclasses.replace(config, secret_store=store)
    return configs


def add_profile(
    session: Session,
    name: str,
    platform: str,
    *,
    secret: str | None = None,
    settings: Mapping[str, Any] | None = None,
    connector: Mapping[str, Any] | None = None,
    tag: str | None = None,
    **params: Any,
) -> Mapping[str, Any]:
    """Add connection profile `name` on `platform` through `vault.add`; its report (never the
    secret). A platform is owned by a registered module (`ModuleSpec.connector_configs`)."""
    return (
        session.dispatch(
            "vault.add",
            name=name,
            platform=platform,
            secret=secret,
            settings=dict(settings or {}),
            connector=dict(connector or {}),
            tag=tag,
            **params,
        )
        .raise_for_error()
        .report
    )
