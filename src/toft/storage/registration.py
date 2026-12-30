"""Each scope a person makes (a folder, a project or a lake) and each module's own scope is an
artifact, of the type its kind gives (`ScopeRow.artifact_type`), under the scope's own id.
Storage keeps it in step through child dispatch to the artifacts module: it registers it,
renames it, keeps its classification and purpose (as its description), and archives it when
the scope goes to the trash. toft's own scopes (a runtime, a store, a temp scope) have no
artifact type: each function here leaves them alone.

The scope is written first and its artifact second (the design, "Steps that touch several
catalogs"). When registering a new scope fails, the scope is undone (its row, its lake.toml,
the folders it made) and the failure is the call's; when the undo fails too, the scope stays
and the run warns ARTIFACT_MISSING. Any other artifact update that fails is a warning
(ARTIFACT_STALE, ARTIFACT_ORPHANED); `toft artifacts doctor --repair` fixes each, asking
storage to bring a scope's artifact in step again (`storage.sync_artifact`)."""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.interrupts import unbroken
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext
from toft.storage import moves, scopes
from toft.storage.catalog import ScopeRow, StorageCatalog

REPAIR = "Fix it: toft artifacts doctor --repair"
GONE = "gone"  # why storage archives a scope's artifact: its scope went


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
        register(context, row)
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


def module_scope_made(context: HandlerContext, row: ScopeRow) -> tuple[Issue, ...]:
    """Register a module's own scope, just made by its first write; a failure is a warning,
    as the write it serves goes on."""
    try:
        register(context, row)
    except HandlerError as exc:
        return (
            _warning("ARTIFACT_MISSING", f"scope {row.name}'s artifact was not registered", exc),
        )
    return ()


def register(context: HandlerContext, row: ScopeRow, *, dry_run: bool = False) -> None:
    """Register `row`'s artifact. A name an orphaned artifact holds (its scope gone, while it
    stayed active: a crash between the two steps) is taken over: that one is archived. With
    `dry_run` it only refuses what it would refuse."""
    if row.artifact_type is None:
        return
    params: dict[str, Any] = {
        "id": row.id,
        "type": row.artifact_type,
        "name": row.name,
        "classification": row.classification,
        "description": row.purpose,
        "dry_run": dry_run,
    }
    try:
        context.dispatch("artifacts.register", **params)
    except HandlerError as exc:
        orphan = _orphan(context, row) if exc.code == "ARTIFACT_EXISTS" else None
        if orphan is None:
            raise
        if not dry_run:
            archive(context, orphan)
            context.dispatch("artifacts.register", **params)


def _orphan(context: HandlerContext, row: ScopeRow) -> str | None:
    """The artifact holding `row`'s name when doctor finds it orphaned (the rule has one home:
    `artifacts.doctor`)."""
    holder = context.dispatch("artifacts.get", type=row.artifact_type, name=row.name, check=False)
    if not holder.ok:
        return None
    found = context.dispatch("artifacts.doctor").report["findings"]
    orphans = {f["id"] for f in found if f["code"] == "ARTIFACT_ORPHANED"}
    return holder.report["id"] if holder.report["id"] in orphans else None


class InStep:
    """A block that makes `scope`, or that sets `changes` of it, and then has its artifact follow.
    A Ctrl-C can stop it between the commit of the one and of the other, and nobody else would
    bring them in step. So it is done as the block is left: a search finds the scope, and as it is.
    What fails then is what doctor finds."""

    def __init__(
        self, context: HandlerContext, scope: str, changes: Mapping[str, Any] | None = None
    ) -> None:
        self._context, self._scope, self._changes = context, scope, changes

    def __enter__(self) -> None:
        pass

    @unbroken  # it takes some ms, and only where the call was stopped
    def __exit__(self, _kind: object, exc: BaseException | None, _where: object) -> None:
        if exc is None or isinstance(exc, Exception):
            return
        with contextlib.suppress(HandlerError):
            with StorageCatalog.for_tenant(self._context.tenant) as cat:
                row = cat.scope(self._scope)
            if row is None or row.artifact_type is None:
                return
            if self._changes is None:
                sync(self._context, row)
            elif all(getattr(row, key) == value for key, value in self._changes.items()):
                follow(self._context, row, dict(self._changes))  # they are committed


def changed(context: HandlerContext, row: ScopeRow, changes: dict[str, Any]) -> tuple[Issue, ...]:
    """After a scope's change committed, bring its artifact in step. A failure can't be
    undone here: it is a warning that doctor fixes."""
    if row.artifact_type is None:
        return ()
    try:
        follow(context, row, changes)
    except HandlerError as exc:
        code = "ARTIFACT_MISSING" if exc.code == "ARTIFACT_NOT_FOUND" else "ARTIFACT_STALE"
        return (_warning(code, f"scope {row.name} changed, its artifact did not", exc),)
    return ()


def follow(context: HandlerContext, row: ScopeRow, changes: dict[str, Any]) -> None:
    """Apply a scope's `changes` (name, classification, purpose) to its artifact: `rename`,
    `set_classification` and `describe`."""
    if "name" in changes:
        context.dispatch("artifacts.rename", id=row.id, name=changes["name"])
    if "classification" in changes:
        context.dispatch("artifacts.set_classification", id=row.id, level=changes["classification"])
    if "purpose" in changes:
        context.dispatch("artifacts.describe", id=row.id, text=changes["purpose"] or "")


def trashed(context: HandlerContext, row: ScopeRow) -> tuple[Issue, ...]:
    """Archive the artifact of scope `row`, which went to the trash; it frees the name. A
    scope with no artifact has nothing to archive."""
    if row.artifact_type is None:
        return ()
    try:
        archive(context, row.id)
    except HandlerError as exc:
        if exc.code == "ARTIFACT_NOT_FOUND":
            return ()
        return (_warning("ARTIFACT_ORPHANED", f"scope {row.name} went, its artifact did not", exc),)
    return ()


def restored(context: HandlerContext, row: ScopeRow) -> tuple[Issue, ...]:
    """Make the artifact of scope `row`, back from the trash, active again under the name it
    came back with. A failure can't be undone here: it is a warning that doctor fixes."""
    try:  # renamed first: its old name may be a newer scope's by now
        sync(context, row)
        context.dispatch("artifacts.set_status", id=row.id, status="active")
    except HandlerError as exc:
        code = "ARTIFACT_MISSING" if exc.code == "ARTIFACT_NOT_FOUND" else "ARTIFACT_STALE"
        return (_warning(code, f"scope {row.name} came back, its artifact did not", exc),)
    return ()


def caught_up(context: HandlerContext) -> tuple[Issue, ...]:
    """Bring the artifacts in step of the scopes whose trash, restore or new name was finished for
    a process that was killed in it (`moves.finished`): it never came to that. Once for each: what
    fails then is what doctor finds."""
    tenant = context.tenant
    if tenant.read_only or tenant.archived:  # it waits: nothing changes there now
        return ()
    issues: list[Issue] = []
    for note, move in moves.finished(tenant):
        was = move.scope
        assert was is not None  # `finished` gives those of whole scopes
        with StorageCatalog.for_tenant(tenant) as cat:
            row = cat.scope_with_id(was.id)
        if row is None:
            issues += trashed(context, was)
        elif move.what is moves.What.RESTORE:
            issues += restored(context, row)
        else:
            issues += changed(context, row, {"name": row.name})
        with contextlib.suppress(OSError):  # it is held: once more at the next sweep
            note.unlink(missing_ok=True)
    return tuple(issues)


def archive(context: HandlerContext, artifact_id: str) -> None:
    """Archive a scope's artifact because its scope went: doctor makes it active again if
    the scope comes back, never one a person archived."""
    context.dispatch("artifacts.set_status", id=artifact_id, status="archived", because=GONE)


def sync(context: HandlerContext, row: ScopeRow) -> str:
    """Bring scope `row`'s artifact in step with it: register it when it has none, else set
    its name and classification. Says what it did."""
    found = context.dispatch("artifacts.get", id=row.id, check=False)
    if not found.ok:
        if found.errors[0].code != "ARTIFACT_NOT_FOUND":
            found.raise_for_error()
        register(context, row)
        return "registered it"
    have = found.report
    changes = {
        key: value
        for key, value in (("name", row.name), ("classification", row.classification))
        if value != have[key]
    }
    follow(context, row, changes)
    return f"set its {' and '.join(changes)}" if changes else "nothing: it is in step"


def _warning(code: str, message: str, exc: HandlerError) -> Issue:
    return Issue(code, f"{message} ({exc.code})", REPAIR)
