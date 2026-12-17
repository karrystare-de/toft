"""ModuleSpec: what every module and plugin exports as `MODULE`."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

from toft.core.config import ConnectorConfig, ModuleConfig
from toft.dispatch.handler import Handler, HandlerContext, Tenant

if TYPE_CHECKING:
    from toft.dispatch.dispatcher import RunStore
    from toft.dispatch.executor import Executor


@dataclass(frozen=True)
class ModuleSpec:
    name: str
    config_cls: type[ModuleConfig]
    handlers: tuple[type[Handler], ...]
    owns_scope: bool = False
    scope: str | None = None  # its scope's top-level name when owns_scope; None: its name
    artifact_types: tuple[str, ...] = ()
    # platform -> its engine's config; the plugin that holds a platform owns its feature
    connector_configs: Mapping[str, type[ConnectorConfig]] = MappingProxyType({})
    # the module that keeps run history (runs): its tenant -> its RunStore (the session
    # injects it into the Dispatcher)
    run_store: Callable[[Tenant], RunStore] | None = None
    # the one module that runs runtime operations (runtimes): its context -> the executor. A
    # second module that sets it is refused with EXECUTOR_EXISTS.
    executor: Callable[[HandlerContext], Executor] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "scope", self.scope or self.name)
        object.__setattr__(
            self, "connector_configs", MappingProxyType(dict(self.connector_configs))
        )
