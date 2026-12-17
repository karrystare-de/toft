"""Storage's operations on scopes: create, show, list, mark, rename, move, trash and path.
Each opens the tenant's storage catalog for the call; a read opens it only if it exists
(`read_catalog`), so a read of personal from a tenant session makes nothing there."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from toft.contracts import Issue
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import validate_segment
from toft.core.params import Params
from toft.core.personal import personal_read_only
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, Outcome, Request, tenant_archived
from toft.storage import registration, scopes
from toft.storage.catalog import Kind, ScopeRow, Status, StorageCatalog, read_catalog
from toft.storage.trash import trash

type Report = dict[str, Any]

_SCOPE = {"help": "The scope's name, e.g. work/2026-q3.", "positional": True, "complete": "scope"}


@dataclass(frozen=True, kw_only=True)
class CreateParams(Params):
    scope: str = field(
        metadata={
            "help": "The new scope's name: up to 8 '/'-separated segments of lower-case "
            "letters, digits, `_`, `.` and `-`, e.g. work/2026-q3.",
            "positional": True,
        }
    )
    kind: Kind = field(
        default="folder",
        metadata={"help": "folder (the default), project or lake; fixed once created."},
    )
    alias: str | None = field(
        default=None,
        metadata={"help": "A lake's name in queries (default: its last segment, dots as _)."},
    )
    classification: Classification | None = field(
        default=None, metadata={"help": "How sensitive its data is."}
    )
    purpose: str | None = field(default=None, metadata={"help": "What the scope is for."})


@dataclass(frozen=True, kw_only=True)
class ShowParams(Params):
    scope: str = field(metadata=_SCOPE)
    size: bool = field(
        default=False,
        metadata={"help": "Also count its bytes; it reads the whole folder, so it takes a while."},
    )


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    kind: Kind | None = field(default=None, metadata={"help": "Only scopes of this kind."})
    status: Status | None = field(default=None, metadata={"help": "Only scopes with it."})
    under: str | None = field(
        default=None,
        metadata={"help": "Only scopes in this group, e.g. work.", "complete": "scope"},
    )


@dataclass(frozen=True, kw_only=True)
class MarkParams(Params):
    scope: str = field(metadata=_SCOPE)
    status: Status | None = field(default=None, metadata={"help": "open, done or archived."})
    alias: str | None = field(default=None, metadata={"help": "A lake's new alias."})
    classification: Classification | Literal[""] | None = field(
        default=None, metadata={"help": "How sensitive its data is ('' clears it)."}
    )
    purpose: str | None = field(
        default=None, metadata={"help": "What the scope is for ('' clears it)."}
    )
    kind: str | None = field(
        default=None, metadata={"help": "A scope's kind never changes; see the error."}
    )


@dataclass(frozen=True, kw_only=True)
class RenameParams(Params):
    scope: str = field(metadata=_SCOPE)
    new: str = field(
        metadata={"help": "Its new last segment: work/a to work/b is `b`.", "positional": True}
    )
    dry_run: bool = field(default=False, metadata={"help": "Only say what would change."})


@dataclass(frozen=True, kw_only=True)
class MoveParams(Params):
    scope: str = field(metadata=_SCOPE)
    under: str = field(
        default="",
        metadata={"help": "The group to move it into (default: the top level).", "ask": False},
    )
    dry_run: bool = field(default=False, metadata={"help": "Only say what would change."})


@dataclass(frozen=True, kw_only=True)
class TrashParams(Params):
    scope: str = field(metadata=_SCOPE)
    path: str | None = field(
        default=None,
        metadata={
            "help": "A file or folder in the scope, e.g. raw/a.csv (default: the whole scope).",
            "positional": True,
        },
    )
    dry_run: bool = field(default=False, metadata={"help": "Only list what would go."})


@dataclass(frozen=True, kw_only=True)
class PathParams(Params):
    scope: str = field(metadata=_SCOPE)
    relative: str = field(
        default="",
        metadata={"help": "A path inside the scope, e.g. raw/a.csv.", "positional": True},
    )
    write: bool = field(
        default=False,
        metadata={
            "help": "A path to write: only for the scope's owner (a module in its own scope, "
            "you in yours)."
        },
    )


class _Storage(Handler):
    module = "storage"
    safety_tier = "S1"

    def synced(self, report: dict[str, Any], row: ScopeRow, changes: Mapping[str, Any]) -> Outcome:
        """The outcome of a change to scope `row` that committed, its artifact brought in
        step (`changes`, when there is an artifacts module)."""
        if row.artifact_type is None:
            return Outcome(report=report)
        warnings = registration.changed(self.context, row, dict(changes))
        return Outcome(report=report, warnings=warnings, artifacts=(row.id,))

    @property
    def tenant(self) -> TenantContext:
        return self.context.tenant

    def requester(self, request: Request) -> scopes.Requester:
        """Who asks: the calling module; every module's own scope name -> the module
        (`ModuleSpec.owns_scope`); and each module's operations that change things (S1 and
        S2), which a refusal names."""
        specs = self.context.dispatcher.modules()
        reserved = {spec.scope: spec.name for spec in specs if spec.owns_scope}
        operations = {
            spec.name: tuple(sorted(h.name for h in spec.handlers if h.safety_tier != "S0"))
            for spec in specs
        }
        return scopes.Requester(request.caller, reserved, operations)


class Create(_Storage):
    """Create a scope: a folder (the default), a project or a lake, under the tenant's files."""

    name = "storage.create"
    params_cls = CreateParams

    def on_handle(self, request: Request) -> Outcome:
        p: CreateParams = request.params
        made: list[Path] = []
        with StorageCatalog.for_tenant(self.tenant) as cat:
            report = scopes.create(
                cat, self.tenant, p.scope, p.kind, alias=p.alias,
                classification=p.classification, purpose=p.purpose, who=self.requester(request),
                made=made,
            )  # fmt: skip
            row = scopes.find_scope(cat, report["name"])
            warnings = registration.created(self.context, cat, self.tenant, row, made)
        return Outcome(report=report, warnings=warnings, artifacts=() if warnings else (row.id,))


class Show(_Storage):
    """Show a scope: its kind, status, classification, purpose, owner and folder."""

    name = "storage.show"
    params_cls = ShowParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        p: ShowParams = request.params
        with read_catalog(self.tenant) as cat:
            return Outcome(report=scopes.show(cat, self.tenant, p.scope, p.size))


class ListScopes(_Storage):
    """List the scopes, by kind, status or group, with when each last changed."""

    name = "storage.list"
    params_cls = ListParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        p: ListParams = request.params
        with read_catalog(self.tenant) as cat:
            return Outcome(report={"scopes": scopes.list_scopes(cat, p.kind, p.status, p.under)})


class Mark(_Storage):
    """Set a scope's status, classification or purpose, or a lake's alias."""

    name = "storage.mark"
    params_cls = MarkParams

    def on_handle(self, request: Request) -> Outcome:
        p: MarkParams = request.params
        if p.kind is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "KIND_FIXED",
                "a scope's kind is set when it is created and never changes",
                "Create a scope of that kind (toft storage create NAME --kind lake) and move "
                "what you need into it.",
            )
        changes = _changes(p)
        with StorageCatalog.for_tenant(self.tenant) as cat:
            report = scopes.mark(cat, self.tenant, p.scope, changes)
            row = scopes.find_scope(cat, report["name"])
        return self.synced(report, row, changes)


def _changes(p: MarkParams) -> Mapping[str, Any]:
    keys = ("status", "alias", "classification", "purpose")
    changes = {k: getattr(p, k) for k in keys if getattr(p, k) is not None}
    for k in ("classification", "purpose"):  # '' clears an optional field
        if changes.get(k) == "":
            changes[k] = None
    if not changes:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "nothing to change",
            "Pass --status, --alias, --classification or --purpose.",
        )
    return changes


class Rename(_Storage):
    """Rename a scope's last segment: its folder moves with it."""

    name = "storage.rename"
    params_cls = RenameParams

    def on_handle(self, request: Request) -> Outcome:
        p: RenameParams = request.params
        validate_segment(p.new, "new last segment")
        group = scopes.validate_scope_name(p.scope).rpartition("/")[0]
        new = f"{group}/{p.new}" if group else p.new
        with StorageCatalog.for_tenant(self.tenant) as cat:
            report = scopes.relocate(
                cat, self.tenant, p.scope, new, dry_run=p.dry_run, under=None,
                who=self.requester(request),
            )  # fmt: skip
            if p.dry_run:
                return Outcome(report=report)
            row = scopes.find_scope(cat, new)
        return self.synced(report, row, {"name": new})


class Move(_Storage):
    """Move a scope into another group (or the top level), keeping its last segment."""

    name = "storage.move"
    params_cls = MoveParams

    def on_handle(self, request: Request) -> Outcome:
        p: MoveParams = request.params
        last = scopes.validate_scope_name(p.scope).rpartition("/")[2]
        under = p.under.rstrip("/")
        new = f"{scopes.validate_scope_name(under)}/{last}" if under else last
        with StorageCatalog.for_tenant(self.tenant) as cat:
            report = scopes.relocate(
                cat, self.tenant, p.scope, new, dry_run=p.dry_run, under=under,
                who=self.requester(request),
            )  # fmt: skip
            if p.dry_run:
                return Outcome(report=report)
            row = scopes.find_scope(cat, new)
        return self.synced(report, row, {"name": new})


class Trash(_Storage):
    """Move a scope, or a file or folder in one, to the trash."""

    name = "storage.trash"
    params_cls = TrashParams

    def on_handle(self, request: Request) -> Outcome:
        p: TrashParams = request.params
        with StorageCatalog.for_tenant(self.tenant) as cat:
            row = scopes.find_scope(cat, scopes.validate_scope_name(p.scope))
            report = trash(
                cat, self.tenant, p.scope, p.path, dry_run=p.dry_run, who=self.requester(request)
            )
        whole = p.path is None and not p.dry_run
        if not whole or row.artifact_type is None:
            return Outcome(report=report)
        warnings = registration.trashed(self.context, row)
        return Outcome(report=report, warnings=warnings, artifacts=(row.id,))


class ResolvePath(_Storage):
    """Give a scoped path inside a scope: to read, or (`--write`) to write for its owner."""

    name = "storage.path"
    params_cls = PathParams
    safety_tier = "S0"  # a read; a path to write is refused below where the tenant is

    def on_handle(self, request: Request) -> Outcome:
        p: PathParams = request.params
        scope = scopes.validate_scope_name(p.scope)
        if p.write and self.tenant.read_only:
            raise personal_read_only(self.tenant.name, f"{self.name} --write")
        if p.write and self.tenant.archived:
            raise tenant_archived(self.tenant.name, f"{self.name} --write")
        who = self.requester(request)
        module = who.reserved.get(scope)
        warnings: tuple[Issue, ...] = ()
        if p.write and module is not None and module == request.caller:
            # a module's own scope is made on its first write; a read makes nothing
            with StorageCatalog.for_tenant(self.tenant) as cat:
                first = cat.scope(scope) is None
                row = scopes.module_scope(cat, self.tenant, module, scope)
                if first:
                    warnings = registration.module_scope_made(self.context, row)
        else:
            with read_catalog(self.tenant) as cat:
                row = scopes.find_scope(cat, scope, who.reserved)
        if p.write:
            scopes.refuse_non_owner(row, who, "writing")
            folder = scopes.checked_folder(self.tenant, row.name)
            scopes.make_folders(self.tenant.files_root, folder)
        path = scopes.scoped(self.tenant, row, p.relative, writable=p.write)
        folder = scopes.named_folder(self.tenant.files_root, row.name)
        report = {
            "scope": row.name,
            "relative": path.relative,
            "kind": row.kind,
            "writable": path.writable,
            # where it is, for people: a library gets one of the path's two forms instead
            "path": str(folder.joinpath(*path.relative.split("/")) if path.relative else folder),
        }
        return Outcome(report=report, value=path, warnings=warnings)


@dataclass(frozen=True, kw_only=True)
class SyncParams(Params):
    scope: str = field(metadata=_SCOPE)


class SyncArtifact(_Storage):
    """Register a scope's artifact, or bring its name and classification in step with the
    scope: what `artifacts.doctor --repair` asks storage for, as only storage changes them."""

    name = "storage.sync_artifact"
    params_cls = SyncParams
    hidden = True
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        p: SyncParams = request.params
        with read_catalog(self.tenant) as cat:
            row = scopes.find_scope(cat, scopes.validate_scope_name(p.scope))
        if row.artifact_type is None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"{row.name} is a {row.kind} scope, which is no artifact",
                "Pass a folder, project or lake scope.",
            )
        done = registration.sync(self.context, row)
        return Outcome(report={"id": row.id, "scope": row.name, "done": done}, artifacts=(row.id,))


HANDLERS = (Create, Show, ListScopes, Mark, Rename, Move, Trash, ResolvePath, SyncArtifact)
