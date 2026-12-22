"""The plugin's module, made from the kits of the checkout toft runs from (`module_of`)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from toft.core.checkout import checkout, plugin_projects
from toft.core.config import ConnectorConfig, ModuleConfig
from toft.dispatch import ModuleSpec, connector_schema_handler
from toft_toolkit.catalog import catalog_of
from toft_toolkit.kits import MODULE as NAME
from toft_toolkit.kits import Kits, kits_of
from toft_toolkit.running import operations_of


@dataclass(frozen=True, kw_only=True)
class ToolkitConfig(ModuleConfig):
    """The toolkit needs no config: what a kit is told is its params and its profile."""


@dataclass(frozen=True, kw_only=True)
class KitConnectorConfig(ConnectorConfig):
    """A kit's platform has no knobs: a profile's settings are the kit's own."""


def module_of(root: Path | None) -> ModuleSpec:
    """The module for the kits of checkout `root`: an operation each, and the platforms their
    profiles are on, except one another plugin has (a kit then uses that plugin's
    profiles)."""
    kits = kits_of(root)
    own = {k.marks.platform for k in kits if k.marks is not None and k.marks.platform == k.name}
    platforms = {str(p): KitConnectorConfig for p in sorted(own - _elsewhere(root, own))}
    handlers = (*catalog_of(kits, root), *operations_of(kits))
    if platforms:
        handlers = (*handlers, connector_schema_handler(NAME))
    return ModuleSpec(NAME, ToolkitConfig, handlers, owns_scope=True, connector_configs=platforms)


def _elsewhere(root: Path | None, platforms: set[str | None]) -> set[str | None]:
    """The ones of `platforms` that are another plugin's: it has an extra of the name, which a
    platform's runtime feature is."""
    if root is None or not platforms:
        return set()
    held: set[str | None] = set()
    for plugin in plugin_projects(root):
        extras = plugin.project.get("optional-dependencies")
        if plugin.name != NAME and isinstance(extras, dict):
            held |= platforms & extras.keys()
    return held


MODULE = module_of(checkout())

__all__ = ["MODULE", "Kits", "ToolkitConfig", "module_of"]
