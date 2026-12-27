"""toft: a personal, local-first data-engineering workbench.

`toft.init()` opens a session and makes it the process's current one; then `toft.<group>`
reaches its operations (`toft.sessions.list()`), `toft.use(...)` changes its tenant or
environment, and `toft.current()` tells what it is. See src/toft/sessions/README.md.
"""

from __future__ import annotations

import importlib
import sys
import types
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from toft.core.config import ModuleConfig
    from toft.session import Session, SessionInfo

    __version__: str

__all__ = ["__version__", "current", "init", "use"]

# toft's core packages, and its roots: the modules that may import any module, through its
# cli, facade or MODULE. The one list of them: scripts/architecture.py reads these two.
CORE_PACKAGES = ("core", "dispatch", "contracts")
ROOTS = (
    "cli", "api", "session", "console", "capture", "modules", "worker", "testing", "__main__",
)  # fmt: skip
# what `toft.<name>` is without any session: no command group may take one of these names
RESERVED = frozenset(
    name
    for name in (*__all__, "personal", *CORE_PACKAGES, *ROOTS)
    if not name.startswith("_")  # no group can be named so
)
# the reserved names `toft.session` answers: `toft.personal`, and the removed `toft.session()`
_SESSION_ANSWERS = frozenset({"personal", "session"})


def _keep_platform_from_wmi() -> None:
    """Python 3.12's `platform` asks Windows' WMI for the system's name (`_wmi`). When WMI is
    slow, `_wmi` gives up, but its helper thread goes on, in memory that is the caller's again,
    and closes whatever handle has the number it finds there. One that Windows loads DLLs by went
    so: no compiled module could be imported any more in that process. Without WMI, `platform`
    says the same by the ways it had before. Its function is replaced, not `_wmi` hidden: a
    notebook's kernel has imported `platform` before anyone imports toft."""
    import platform

    def no_answer(*_: str) -> NoReturn:
        raise OSError("toft keeps platform from asking WMI")  # platform goes on without it

    platform._wmi_query = no_answer


# CPython mended it for 3.13 and later alone (gh-134313): this goes when toft leaves 3.12
if sys.platform == "win32" and sys.version_info < (3, 13):
    _keep_platform_from_wmi()


def __getattr__(name: str) -> str:
    """`toft.__version__`, read when it is first asked for: that imports a fifth of a second's
    worth, and the capture window has to be there in less than one."""
    if name != "__version__":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib.metadata import version

    globals()[name] = version("toft")
    return globals()[name]


def _session() -> types.ModuleType:
    # imported when first needed, so `import toft` stays light; by name, since `toft.session`
    # is hidden on this module (there is no `toft.session()`)
    return importlib.import_module("toft.session")


def init(
    token: str | None = None,
    *,
    tenant: str | None = None,
    environment: str | None = None,
    **module_configs: ModuleConfig,
) -> Session:
    """Open a session and make it the process's current one; `toft.<group>` then reaches it.

    In a notebook whose kernel restarted, it carries on from the notebook's open session:
    that one is finished and its tenant and environment carry over. `token` names the
    session to carry on from instead (one opened in another notebook, say), and `"@last"`
    the tenant's most recent one; an expired session (no call for 12 hours) is never
    resumed. Otherwise the tenant is `tenant`, else `TOFT_TENANT`, else the only employer
    tenant (personal is not counted). `environment` decides which profiles apply.
    `module_configs` are typed configs by module name: `toft.init(sessions=ModuleConfig())`.
    Use it as `with toft.init() as s:` in a script to close the session at the end of the
    block."""
    return _session().init(token, tenant=tenant, environment=environment, **module_configs)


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
        if name.startswith("_") or name.isupper() or name in RESERVED - _SESSION_ANSWERS:
            return super().__getattribute__(name)  # a group's name is lower case
        return _session().namespace_attribute(
            name, lambda: super(_Toft, self).__getattribute__(name)
        )

    def __dir__(self) -> list[str]:
        names = {*super().__dir__(), *__all__, *_session().namespace_names()}
        return sorted(names - {"session"})


sys.modules[__name__].__class__ = _Toft
