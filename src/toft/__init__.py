"""toft: a personal, local-first workspace for data engineering.

`toft.init()` opens a session and makes it the process's current one; then `toft.<group>`
reaches its operations (`toft.sessions.list()`), `toft.use(...)` changes its tenant or
environment, and `toft.current()` tells what it is. See src/toft/sessions/README.md.
"""

from __future__ import annotations

import importlib
import sys
import types
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from toft.core.config import ModuleConfig
    from toft.session import Session, SessionInfo

__version__ = version("toft")

__all__ = ["__version__", "current", "init", "use"]

# what `toft` holds as such, its functions and its packages: never a session's command group
_OWN = frozenset(
    {
        *__all__,
        *("core", "dispatch", "contracts", "cli", "api", "console", "modules", "worker"),
        "testing",
    }
)


def _session() -> types.ModuleType:
    # imported when first needed, so `import toft` stays light; by name, since `toft.session`
    # is hidden on this module (there is no `toft.session()`)
    return importlib.import_module("toft.session")


def init(
    tenant: str | None = None, environment: str | None = None, **module_configs: ModuleConfig
) -> Session:
    """Open a session and make it the process's current one; `toft.<group>` then reaches it.

    The tenant is `tenant`, else `TOFT_TENANT`, else the only employer tenant (personal is
    not counted). `environment` decides which profiles apply. `module_configs` are typed
    configs by module name: `toft.init(sessions=ModuleConfig())`. Use it as `with
    toft.init() as s:` in a script to close the session at the end of the block."""
    return _session().init(tenant, environment, **module_configs)


def use(*, tenant: str | None = None, environment: str | None = None) -> Session:
    """Switch the current session's tenant (only before its first call) or its environment
    (at any time)."""
    return _session().use(tenant=tenant, environment=environment)


def current() -> SessionInfo:
    """The current session's tenant, environment, token, expiry and running jobs."""
    return _session().current()


class _Toft(types.ModuleType):
    """`toft` itself: `toft.<group>` is the current session's command group, ahead of a
    package of the same name (`toft.sessions` is the sessions facade, not the package)."""

    def __getattribute__(self, name: str) -> Any:
        if name.startswith("_") or name in _OWN:
            return super().__getattribute__(name)
        return _session().namespace_attribute(
            name, lambda: super(_Toft, self).__getattribute__(name)
        )

    def __dir__(self) -> list[str]:
        return sorted({*super().__dir__(), *_session().namespace_names()} - {"session"})


sys.modules[__name__].__class__ = _Toft
