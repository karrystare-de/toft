"""The artifacts module: the catalog of what each module made (artifacts), the links between
them, saved views, `toft artifacts ...` and `@last` (see README.md)."""

from __future__ import annotations

from collections.abc import Callable

from toft.artifacts.catalog import ArtifactCatalog
from toft.artifacts.doctor import Doctor
from toft.artifacts.handlers import HANDLERS as _CORE
from toft.artifacts.views import Views
from toft.contracts import ExecutionResult
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import ModuleSpec, NameSource, Shortcut

HANDLERS = (*_CORE, Views, Doctor)

# a `complete` type @last fills -> the artifact types it names (None: any, by id)
LAST: dict[str, tuple[str, ...] | None] = {
    "artifact": None,
    "scope": ("scope", "project", "lake"),
}


def last_artifact(dispatch: Callable[..., ExecutionResult], complete: str) -> str:
    """`@last`: the artifact of the field's type the latest runs at the call's level touched,
    by id in an artifact field, by name in another; NO_ARTIFACTS when none did."""
    types = LAST[complete]
    params = {"type": ",".join(types)} if types else {}
    found = dispatch("artifacts.recent", limit=1, **params).raise_for_error()
    rows = found.report["artifacts"]
    if not rows:
        what = "artifact" if types is None else " or ".join(types)
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "NO_ARTIFACTS",
            f"@last names no {what}: no run here touched one yet",
            "Pass its name, or find it first: toft artifacts find"
            + ("" if types is None else f" --type {types[0]}"),
        )
    return str(rows[0]["id" if types is None else "name"])


MODULE = ModuleSpec(
    "artifacts",
    ModuleConfig,
    HANDLERS,
    names={
        "artifact": NameSource("artifacts.names", key="artifacts"),
        "artifact_type": NameSource("artifacts.types", key="types", field="type"),
    },
    shortcuts={"@last": Shortcut(frozenset(LAST), last_artifact)},
)

__all__ = ["MODULE", "ArtifactCatalog", "last_artifact"]
