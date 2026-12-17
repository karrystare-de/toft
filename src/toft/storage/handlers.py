"""Storage's operations on scopes: create, show, list, mark, rename, move, trash and path.
Each opens the tenant's storage catalog for the call; a read opens it only if it exists, so a
read of personal from a tenant session makes nothing there."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import validate_segment
from toft.core.params import Params
from toft.core.paths import personal_read_only
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, Outcome, Request, tenant_archived
from toft.storage import scopes
from toft.storage.catalog import Kind, ScopeRow, Status, StorageCatalog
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

    @property
    def tenant(self) -> TenantContext:
        return self.context.tenant

    def reserved(self) -> dict[str, str]:
        """Every module's own scope name -> the module (`ModuleSpec.owns_scope`)."""
        specs = self.context.dispatcher.modules()
        return {spec.scope: spec.name for spec in specs if spec.owns_scope}

    def on_handle(self, request: Request) -> Outcome:
        with StorageCatalog.for_tenant(self.tenant) as cat:
            return self.run(cat, request.params, request)

    def run(self, cat: StorageCatalog, p: Any, request: Request) -> Outcome:
        raise NotImplementedError


class _Read(_Storage):
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        cat = StorageCatalog.existing(self.tenant)
        if cat is None:
            return self.run(None, request.params, request)  # type: ignore[arg-type]
        with cat:
            return self.run(cat, request.params, request)


class Create(_Storage):
    """Create a scope: a folder (the default), a project or a lake, under the tenant's files."""

    name = "storage.create"
    params_cls = CreateParams

    def run(self, cat: StorageCatalog, p: CreateParams, request: Request) -> Outcome:
        report = scopes.create(
            cat, self.tenant, p.scope, p.kind, alias=p.alias, classification=p.classification,
            purpose=p.purpose, caller=request.caller, reserved=self.reserved(),
        )  # fmt: skip
        return Outcome(report=report)


class Show(_Read):
    """Show a scope: its kind, status, classification, purpose, owner and folder."""

    name = "storage.show"
    params_cls = ShowParams

    def run(self, cat: StorageCatalog | None, p: ShowParams, request: Request) -> Outcome:
        return Outcome(report=scopes.show(cat, self.tenant, p.scope, p.size))


class ListScopes(_Read):
    """List the scopes, by kind, status or group, with when each last changed."""

    name = "storage.list"
    params_cls = ListParams

    def run(self, cat: StorageCatalog | None, p: ListParams, request: Request) -> Outcome:
        return Outcome(report={"scopes": scopes.list_scopes(cat, p.kind, p.status, p.under)})


class Mark(_Storage):
    """Set a scope's status, classification or purpose, or a lake's alias."""

    name = "storage.mark"
    params_cls = MarkParams

    def run(self, cat: StorageCatalog, p: MarkParams, request: Request) -> Outcome:
        if p.kind is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "KIND_FIXED",
                "a scope's kind is set when it is created and never changes",
                "Create a scope of that kind (toft storage create NAME --kind lake) and move "
                "what you need into it.",
            )
        changes = _changes(p)
        report = scopes.mark(cat, self.tenant, p.scope, changes, caller=request.caller)
        return Outcome(report=report)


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

    def run(self, cat: StorageCatalog, p: RenameParams, request: Request) -> Outcome:
        validate_segment(p.new, "new last segment")
        group = scopes.check_scope(p.scope).rpartition("/")[0]
        new = f"{group}/{p.new}" if group else p.new
        report = scopes.relocate(
            cat, self.tenant, p.scope, new, dry_run=p.dry_run, under=None,
            caller=request.caller, reserved=self.reserved(),
        )  # fmt: skip
        return Outcome(report=report)


class Move(_Storage):
    """Move a scope into another group (or the top level), keeping its last segment."""

    name = "storage.move"
    params_cls = MoveParams

    def run(self, cat: StorageCatalog, p: MoveParams, request: Request) -> Outcome:
        last = scopes.check_scope(p.scope).rpartition("/")[2]
        under = p.under.rstrip("/")
        new = f"{scopes.check_scope(under)}/{last}" if under else last
        report = scopes.relocate(
            cat, self.tenant, p.scope, new, dry_run=p.dry_run, under=under,
            caller=request.caller, reserved=self.reserved(),
        )  # fmt: skip
        return Outcome(report=report)


class Trash(_Storage):
    """Move a scope, or a file or folder in one, to the trash; it prints how to restore it."""

    name = "storage.trash"
    params_cls = TrashParams

    def run(self, cat: StorageCatalog, p: TrashParams, request: Request) -> Outcome:
        report = trash(cat, self.tenant, p.scope, p.path, dry_run=p.dry_run, caller=request.caller)
        return Outcome(report=report)


class ResolvePath(_Storage):
    """Give a scoped path inside a scope: to read, or (`--write`) to write for its owner."""

    name = "storage.path"
    params_cls = PathParams
    safety_tier = "S0"  # a read; a path to write is refused below where the tenant is

    def on_handle(self, request: Request) -> Outcome:
        p: PathParams = request.params
        scope = scopes.check_scope(p.scope)
        if p.write and self.tenant.read_only:
            raise personal_read_only(self.tenant.name, f"{self.name} --write")
        if p.write and self.tenant.archived:
            raise tenant_archived(self.tenant.name, f"{self.name} --write")
        module = self.reserved().get(scope)
        # the module's own scope is made on its first use, but never in a level only read
        if module is not None and module == request.caller and not self._frozen():
            with StorageCatalog.for_tenant(self.tenant) as cat:
                row = scopes.module_scope(cat, self.tenant, module, scope)
        else:
            row = self._existing(scope)
        if p.write:
            scopes.gate(row, request.caller, "writing")
            folder = scopes.place(self.tenant, row.name)
            scopes.make_folders(self.tenant.files_root, folder)
        path = scopes.scoped(self.tenant, row, p.relative, writable=p.write)
        report = {
            "scope": row.name,
            "relative": path.relative,
            "kind": row.kind,
            "writable": path.writable,
            "path": str(path.os_path),
        }
        return Outcome(report=report, value=path)

    def _frozen(self) -> bool:
        """Whether the tenant may not change: personal read from a tenant session, or an
        archived tenant."""
        return self.tenant.read_only or self.tenant.archived

    def _existing(self, scope: str) -> ScopeRow:
        cat = StorageCatalog.existing(self.tenant)
        if cat is None:
            return scopes.get(None, scope)
        with cat:
            return scopes.get(cat, scope)


HANDLERS = (Create, Show, ListScopes, Mark, Rename, Move, Trash, ResolvePath)
