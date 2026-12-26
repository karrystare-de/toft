"""Every module main registers: toft's managing modules, then its first-party plugins.

`MANAGING` holds toft's own modules. `MODULES` adds the first-party plugins, which main
installs with its `main` extra. A runtime installs toft with no extras and only the plugins
its call uses, so the worker reads `MANAGING` and loads a plugin by its name: reading
`MANAGING` imports no plugin, because `MODULES` is built when it is first read.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import ModuleSpec
from toft.notebook import MODULE as NOTEBOOK
from toft.runs import MODULE as RUNS
from toft.runtimes import MODULE as RUNTIMES
from toft.sessions import MODULE as SESSIONS
from toft.storage import MODULE as STORAGE
from toft.tenants import MODULE as TENANTS
from toft.vault import MODULE as VAULT

# Each managing module's MODULE, as its ticket builds it.
MANAGING: tuple[ModuleSpec, ...] = (
    TENANTS,
    SESSIONS,
    RUNS,
    STORAGE,
    ARTIFACTS,
    NOTEBOOK,
    VAULT,
    RUNTIMES,
)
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
    "pipeline",
    "query",
    "schedule",
    "toolkit",
    "transfer",
    "work",
)

if TYPE_CHECKING:
    MODULES: tuple[ModuleSpec, ...]


def __getattr__(name: str) -> Any:
    """`MODULES`: `MANAGING` and the first-party plugins, imported on the first read."""
    if name != "MODULES":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    listed = (*MANAGING, *(_plugin(p) for p in FIRST_PARTY))
    globals()["MODULES"] = listed  # later reads find it here, without this hook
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
        "Main installs its first-party plugins with the `main` extra: uv sync --extra main "
        "(in a checkout: uv sync --all-packages --extra all).",
    )
