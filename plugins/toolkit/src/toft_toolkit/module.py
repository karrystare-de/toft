"""The plugin's module, made from the kits of the checkout toft runs from (`module_of`)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from toft.core.checkout import checkout, indexed_plugin_extras
from toft.core.config import ConnectorConfig, ModuleConfig, ProfileForm, ProfileSetting
from toft.dispatch import ModuleSpec, NameSource, connector_schema_handler
from toft_toolkit.cache import CACHE
from toft_toolkit.catalog import catalog_of
from toft_toolkit.kept_zips import ZIPS
from toft_toolkit.kits import MODULE as NAME
from toft_toolkit.kits import Kit, kits_of
from toft_toolkit.params import optional
from toft_toolkit.running import operations_of
from toft_toolkit.script import script_of
from toft_toolkit.zips import KEPT_ZIP


@dataclass(frozen=True, kw_only=True)
class ToolkitConfig(ModuleConfig):
    """The toolkit needs no config: what a kit is told is its params and its profile."""


@dataclass(frozen=True, kw_only=True)
class KitConnectorConfig(ConnectorConfig):
    """A kit's platform has no knobs: a profile's settings are the kit's own, which its script
    says, so it is loaded when a profile is made or changed."""

    kit: ClassVar[Kit]

    @classmethod
    def profile_settings(cls) -> Mapping[str, str]:
        return {n: f.metadata.get("help", "") for n, f in script_of(cls.kit).settings.items()}

    @classmethod
    def profile_form(cls) -> ProfileForm:
        script = script_of(cls.kit)
        kinds = {n: optional(script.config_types[f.name]) for n, f in script.settings.items()}
        return ProfileForm(
            settings=tuple(
                ProfileSetting(n, said, number={int: True, str: False}.get(kinds[n]))
                for n, said in cls.profile_settings().items()
            )
        )


def module_of(root: Path | None) -> ModuleSpec:
    """The module for the kits of checkout `root`: an operation each, and the platforms their
    profiles are on, except one another plugin has (a kit then uses that plugin's
    profiles)."""
    kits = kits_of(root)
    own = {k.name for k in kits if k.marks is not None and k.marks.platform == k.name}
    if root is not None and own:
        own -= indexed_plugin_extras(root, but=NAME)  # another plugin's platform
    platforms = {p: _platform(kits.by_name[p]) for p in sorted(own)}
    handlers = (*catalog_of(kits, root), *operations_of(kits))
    if platforms:
        handlers = (*handlers, connector_schema_handler(NAME))
    zips = NameSource("toolkit.zips", key="zips", field="file", beside="last_day", said="zip")
    return ModuleSpec(
        NAME, ToolkitConfig, handlers,
        owns_scope=True, made_again=(CACHE, ZIPS),
        connector_configs=platforms, names={KEPT_ZIP: zips},
    )  # fmt: skip


def _platform(kit: Kit) -> type[ConnectorConfig]:
    """The config class of `kit`'s own platform."""
    made = type("KitConnectorConfig", (KitConnectorConfig,), {"kit": kit, "__module__": __name__})
    return dataclass(frozen=True, kw_only=True)(made)


MODULE = module_of(checkout())

__all__ = ["MODULE", "ToolkitConfig", "module_of"]
