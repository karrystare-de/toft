"""Every module main registers: toft's managing modules, then its first-party plugins.

`MANAGING` holds toft's own modules. `MODULES` adds the first-party plugins, which main
installs with its `main` extra. Each is built when it is first read, so to import this module
imports none of them. A runtime installs toft with no extras and only the plugins its call uses:
its worker asks `managing` for a module of toft's own, and loads a plugin by its name, each only
when its ticket names it. To import them all takes longer than a short call does.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from toft.core.checkout import INSTALL
from toft.core.errors import ErrorCategory, HandlerError

if TYPE_CHECKING:
    from toft.dispatch import ModuleSpec

    MANAGING: tuple[ModuleSpec, ...]
    MODULES: tuple[ModuleSpec, ...]

# The managing modules by name, each with its package `toft.<package>`, in the order main
# registers them.
OWN: dict[str, str] = {
    "tenant": "tenants",
    "sessions": "sessions",
    "runs": "runs",
    "storage": "storage",
    "artifacts": "artifacts",
    "notebook": "notebook",
    "vault": "vault",
    "runtimes": "runtimes",
}
# The plugins main installs with its `main` extra, by module name (package `toft_<name>`).
FIRST_PARTY: tuple[str, ...] = (
    "backup",
    "dataset",
    "day",
    "db",
    "docs",
    "files",
    "httpapi",
    "inbox",
    "lookups",
    "mail",
    "parcel",
    "pipeline",
    "query",
    "schedule",
    "toolkit",
    "transfer",
    "work",
)


def managing(name: str) -> ModuleSpec | None:
    """The MODULE of toft's own module `name`, imported now, and no other; None when toft has no
    such module."""
    return importlib.import_module(f"toft.{OWN[name]}").MODULE if name in OWN else None


def given(specs: Iterable[ModuleSpec] | None) -> tuple[ModuleSpec, ...]:
    """The modules that a call has: `specs`, or `MODULES`, read no sooner than now, when whoever
    makes the call gives none."""
    if specs is not None:
        return tuple(specs)
    return globals().get("MODULES") or __getattr__("MODULES")


def __getattr__(name: str) -> Any:
    """`MANAGING`: toft's own modules. `MODULES`: these and the first-party plugins. Each is
    imported on the first read."""
    if name == "MANAGING":
        listed = tuple(
            importlib.import_module(f"toft.{package}").MODULE for package in OWN.values()
        )
    elif name == "MODULES":
        own = globals().get("MANAGING") or __getattr__("MANAGING")
        listed = (*own, *(_plugin(p) for p in FIRST_PARTY))
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = listed  # later reads find it here, without this hook
    return listed


def _plugin(name: str) -> ModuleSpec:
    """The MODULE of first-party plugin `name` (package `toft_<name>`); NOT_INSTALLED, with how
    to install it, when main was installed without it."""
    package = f"toft_{name}"
    try:
        return importlib.import_module(package).MODULE
    except ModuleNotFoundError as exc:
        if exc.name != package:  # the plugin is there; something it imports is not
            raise
    raise HandlerError(
        ErrorCategory.UNSUPPORTED,
        "NOT_INSTALLED",
        f"the {name} plugin (toft-{name}) is not installed",
        INSTALL,
    )
