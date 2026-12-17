"""Each scope storage makes for a person (a folder, a project or a lake) and each module's own
scope is an artifact, under the scope's own id: storage registers it, renames it, keeps its
classification and purpose (as its description) and archives it when the scope goes to the
trash, all through child dispatch to the artifacts module, when one is there.

The scope is written first and its artifact second (the design, "Steps that touch several
catalogs"). When registering a new scope fails, the scope is undone (its row, its lake.toml,
the folders it made) and the failure is the call's; when the undo fails too, the scope stays
and the run warns ARTIFACT_MISSING. Any other artifact update that fails is a warning
(ARTIFACT_STALE, ARTIFACT_ORPHANED); `toft artifacts doctor --repair` fixes each."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext
from toft.storage import scopes
from toft.storage.catalog import ScopeRow, StorageCatalog

# a scope's kind -> its artifact's type; toft's own kinds (runtime, store, temp) are none
ARTIFACT_TYPES = {"folder": "scope", "project": "project", "lake": "lake"}
REPAIR = "Fix it: toft artifacts doctor --repair"


def present(context: HandlerContext) -> bool:
    """Whether an artifacts module is there to register with."""
    return any(
        h.name == "artifacts.register"
        for spec in context.dispatcher.modules()
        for h in spec.handlers
    )


def is_artifact(row: ScopeRow) -> bool:
    return row.kind in ARTIFACT_TYPES


def created(
    context: HandlerContext,
    cat: StorageCatalog,
    tenant: TenantContext,
    row: ScopeRow,
    made: list[Path],
) -> tuple[Issue, ...]:
    """Register new scope `row`. When that fails, undo the scope and raise the failure; when
    the undo fails too, the scope stays, with an ARTIFACT_MISSING warning."""
    try:
        register(context, cat, row)
    except HandlerError as exc:
        try:
            scopes.undo_create(cat, tenant, row, made)
        except (HandlerError, OSError) as undo:
            code = undo.code if isinstance(undo, HandlerError) else type(undo).__name__
            return (
                Issue(
                    "ARTIFACT_MISSING",
                    f"scope {row.name} was made, but registering its artifact failed "
                    f"({exc.code}), and so did undoing the scope ({code})",
                    REPAIR,
                ),
            )
        raise
    return ()


def module_scope_made(
    context: HandlerContext, cat: StorageCatalog, row: ScopeRow
) -> tuple[Issue, ...]:
    """Register a module's own scope, just made by its first write; a failure is a warning,
    as the write it serves goes on."""
    try:
        register(context, cat, row)
    except HandlerError as exc:
        return (
            _warning("ARTIFACT_MISSING", f"scope {row.name}'s artifact was not registered", exc),
        )
    return ()


def register(context: HandlerContext, cat: StorageCatalog, row: ScopeRow) -> None:
    """Register `row`'s artifact; a name an orphaned artifact holds is taken over."""
    params: dict[str, Any] = {
        "id": row.id,
        "type": ARTIFACT_TYPES[row.kind],
        "name": row.name,
        "classification": row.classification,
        "description": row.purpose,
    }
    try:
        context.dispatch("artifacts.register", **params)
    except HandlerError as exc:
        if exc.code != "ARTIFACT_EXISTS" or not take_over(context, cat, params):
            raise
        context.dispatch("artifacts.register", **params)


def take_over(context: HandlerContext, cat: StorageCatalog, params: dict[str, Any]) -> bool:
    """Archive the artifact holding the name when it is an orphan (doctor's rule: an active
    storage artifact whose scope is gone), left by a crash between a scope's change and its
    artifact's. Whether it did."""
    got = context.dispatch("artifacts.get", type=params["type"], name=params["name"], check=False)
    other = got.report if got.ok else {}
    if other.get("module") != "storage" or other.get("status") != "active":
        return False
    if cat.scope_with_id(str(other["id"])) is not None:
        return False
    context.dispatch("artifacts.set_status", id=other["id"], status="archived")
    return True


def changed(context: HandlerContext, row: ScopeRow, changes: dict[str, Any]) -> tuple[Issue, ...]:
    """After a scope's change committed, bring its artifact in step: `rename` (name),
    `set_classification` (level) and `describe` (text). A failure can't be undone here: it
    is a warning that doctor fixes."""
    if not is_artifact(row):
        return ()
    steps = []
    if "name" in changes:
        steps.append(("artifacts.rename", {"name": changes["name"]}))
    if "classification" in changes:
        steps.append(("artifacts.set_classification", {"level": changes["classification"]}))
    if "purpose" in changes:
        steps.append(("artifacts.describe", {"text": changes["purpose"] or ""}))
    for operation, params in steps:
        try:
            context.dispatch(operation, id=row.id, **params)
        except HandlerError as exc:
            code = "ARTIFACT_MISSING" if exc.code == "ARTIFACT_NOT_FOUND" else "ARTIFACT_STALE"
            return (_warning(code, f"scope {row.name} changed, its artifact did not", exc),)
    return ()


def trashed(context: HandlerContext, row: ScopeRow) -> tuple[Issue, ...]:
    """Archive the artifact of scope `row`, which went to the trash; it frees the name. A
    scope with no artifact has nothing to archive."""
    if not is_artifact(row):
        return ()
    try:
        context.dispatch("artifacts.set_status", id=row.id, status="archived")
    except HandlerError as exc:
        if exc.code == "ARTIFACT_NOT_FOUND":
            return ()
        return (_warning("ARTIFACT_ORPHANED", f"scope {row.name} went, its artifact did not", exc),)
    return ()


def _warning(code: str, message: str, exc: HandlerError) -> Issue:
    return Issue(code, f"{message} ({exc.code})", REPAIR)
