"""Storage's operations on scopes: create, show, list, mark, rename, move, trash and path;
the temp scope operations (temp_create, temp_discard, temp_sweep, temp_finish); and doctor.
Each opens the tenant's storage catalog for the call; a read opens it only if it exists
(`read_catalog`), so a read of personal from a tenant session makes nothing there."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any, ClassVar, Literal

from toft.contracts import Issue
from toft.core.ages import parse_age
from toft.core.classification import DEFAULT_LEVEL, Classification, strictest
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.names import validate_segment
from toft.core.params import Params
from toft.core.personal import (
    PERSONAL,
    PREFIX,
    from_tenant,
    personal_catalog,
    personal_part,
    personal_read_only,
    refuse_change,
)
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import (
    HandlerContext,
    Outcome,
    Request,
    refuse_unless_caller,
    refuse_unless_session,
    refuse_unless_sessions_module,
)
from toft.storage import (
    begun,
    buttons,
    doctor,
    env_files,
    envgc,
    moves,
    projects,
    registration,
    scopes,
    temp,
    temp_locks,
    temp_sweep,
    worktrees,
)
from toft.storage.base import SCOPE_FIELD, StorageHandler
from toft.storage.catalog import Kind, ScopeRow, Status, StorageCatalog, TempRow, read_catalog
from toft.storage.configs import ProjectConfig
from toft.storage.source import checked_source
from toft.storage.temp_folders import check_session
from toft.storage.temp_problems import hint_for, not_removed
from toft.storage.trash import gc, not_in_trash, place, restore, trash, trash_list

type Report = dict[str, Any]

# opens personal's catalog where it can be written, which brings it up to date
UPGRADE = f"toft --tenant {PERSONAL} storage list"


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
        metadata={
            "help": "folder (the default), project or lake; fixed once created. runtime and "
            "store are made by the runtimes module (toft runtimes create NAME), temp by toft "
            "for a call that needs one."
        },
    )
    alias: str | None = field(
        default=None,
        metadata={"help": "A lake's name in queries (default: its last segment, dots as _)."},
    )
    classification: Classification | None = field(
        default=None, metadata={"help": "How sensitive its data is."}
    )
    purpose: str | None = field(default=None, metadata={"help": "What the scope is for."})
    project: ProjectConfig | dict[str, Any] | None = field(
        default=None,
        metadata={
            "help": "A project's settings, as JSON: python, dependencies, tasks, env, secrets, "
            "purpose, classification and kind (library, component, prototype, experiment, "
            'benchmark or script), e.g. {"kind": "script", "dependencies": ["httpx>=0.27"]}.'
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Only say whether the scope would be made."}
    )
    id: str | None = field(
        default=None,
        metadata={
            "help": "The id it gets, which the module that asks chose and kept before: asked "
            "again, this is the scope that has it.",
            "internal": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class ShowParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)
    size: bool = field(
        default=False,
        metadata={"help": "Also count its bytes; it reads the whole folder, so it takes a while."},
    )


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    kind: Kind | None = field(
        default=None,
        metadata={"help": "Only scopes of this kind (temp scopes are listed only by it)."},
    )
    status: Status | None = field(default=None, metadata={"help": "Only scopes with this status."})
    under: str | None = field(
        default=None,
        metadata={"help": "Only scopes in this group, e.g. work.", "complete": "scope"},
    )


@dataclass(frozen=True, kw_only=True)
class MarkParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)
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
    scope: str = field(metadata=SCOPE_FIELD)
    new: str = field(
        metadata={"help": "Its new last segment: work/a to work/b is `b`.", "positional": True}
    )
    dry_run: bool = field(default=False, metadata={"help": "Only say what would change."})


@dataclass(frozen=True, kw_only=True)
class MoveParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)
    under: str = field(
        default="",
        metadata={
            "help": "The group to move it into (default: the top level).",
            "ask": False,
            "complete": "scope",
            "makes": True,
        },
    )
    dry_run: bool = field(default=False, metadata={"help": "Only say what would change."})


@dataclass(frozen=True, kw_only=True)
class TrashParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)
    path: str | None = field(
        default=None,
        metadata={
            "help": "A file or folder in the scope, e.g. raw/a.csv (default: the whole scope).",
            "positional": True,
            "complete": "scope_path",
        },
    )
    dry_run: bool = field(default=False, metadata={"help": "Only list what would go."})


@dataclass(frozen=True, kw_only=True)
class RestoreParams(Params):
    trash_id: str = field(
        metadata={"help": "The trash id trash reported, e.g. 01J9ZK3M7TQ8V5R2X4N6B1C0DE.",
                  "positional": True, "complete": "restorable"}
    )  # fmt: skip
    as_: str | None = field(
        default=None,
        metadata={"help": "Restore it under this last name instead, e.g. q3-old or a-2.csv."},
    )
    allow_classification: Classification | None = field(
        default=None,
        metadata={
            "help": "Restore data up to this classification into a scope that is laxer now, once."
        },
    )


@dataclass(frozen=True, kw_only=True)
class GcParams(Params):
    older_than: str | None = field(
        default=None,
        metadata={
            "help": "Empty what went to the trash at least this long ago, e.g. 7d, 12h, 30m "
            "or 0s (default: 7d)."
        },
    )
    only: tuple[str, ...] | None = field(
        default=None,
        metadata={
            "help": "Of those, only the entries with these trash ids, as toft storage trash "
            "lists them; one that was restored meanwhile is skipped.",
            "complete": "trashed",
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Only list what would go, with sizes; delete nothing."}
    )


@dataclass(frozen=True, kw_only=True)
class ReadPathParams(Params):
    write: ClassVar[bool] = False
    scope: str = field(metadata=SCOPE_FIELD)
    relative: str = field(
        default="",
        metadata={
            "help": "A path inside the scope, e.g. raw/a.csv.",
            "positional": True,
            "complete": "scope_path",
        },
    )


@dataclass(frozen=True, kw_only=True)
class PathParams(ReadPathParams):
    write: bool = field(
        default=False,
        metadata={
            "help": "A path to write: only for the scope's owner (a module in its own scope, "
            "you in yours)."
        },
    )


class Create(StorageHandler):
    """Create a scope: a folder (the default), a project or a lake, under the tenant's files.
    A project gets the connected project template and a first git commit.

    A folder that is there already is taken over with what it holds. So to go on with a project that
    you have, clone it into the tenant's files (`toft storage create NAME --kind project --dry-run`
    says where, as `path`), then create a scope of its name with --kind project: it keeps its files,
    its history and its own package."""

    # as its value, from a program: the files a project is made of, each path to its text, in
    # place of the template's (promote's copy of one). History keeps none of them

    name = "storage.create"
    params_cls = CreateParams

    def on_handle(self, request: Request) -> Outcome:
        p: CreateParams = request.params
        if p.id is not None and (made_before := self.with_id(p.id)) is not None:
            return made_before
        purpose, classification, config = p.purpose, p.classification, None
        source = self._source(p, request.value)
        if p.kind == "project":
            config = projects.project_config(p.project)
            purpose = purpose if purpose is not None else config.purpose
            classification = classification or config.classification
            found = projects.tools()
        elif p.project is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"`project` is only for a project, not a {p.kind}",
                "Add --kind project, or drop --project.",
            )
        who = self.requester(request)
        if p.dry_run:
            with StorageCatalog.for_tenant(self.tenant) as cat:
                row, folder = scopes.planned(
                    cat, self.tenant, p.scope, p.kind, alias=p.alias,
                    classification=classification, purpose=purpose, who=who,
                )  # fmt: skip
            if source is not None:
                projects.refuse_filled(row, folder)
            registration.register(self.context, row, dry_run=True)
            shown = scopes.describe(self.tenant, row)
            for made in ("id", "created_at", "updated_at"):  # no scope has them
                del shown[made]
            return Outcome(report={**shown, "dry_run": True})
        made, in_step = scopes.Made(), registration.InStep(self.context, p.scope)
        with in_step, StorageCatalog.for_tenant(self.tenant) as cat:
            setup = what = None
            if config is not None and p.id is not None:
                to_be, _ = scopes.planned(
                    cat, self.tenant, p.scope, p.kind, alias=p.alias,
                    classification=classification, purpose=purpose, who=who, id_=p.id,
                )  # fmt: skip
                what = begun.begin(cat, self.tenant, to_be, config, source)
            if config is not None:
                setup = partial(
                    projects.scaffold, tenant=self.tenant, config=config, found=found, cat=cat,
                    source=source, what=what,
                )  # fmt: skip
            report = scopes.create(
                cat, self.tenant, p.scope, p.kind, alias=p.alias,
                classification=classification, purpose=purpose, who=who, setup=setup, made=made,
                id_=p.id,
            )  # fmt: skip
            row = scopes.find_scope(cat, report["name"])
            warnings = registration.created(self.context, cat, self.tenant, row, made)
        made_one = row.artifact_type is not None and not warnings
        if config is not None:  # a folder taken over may hold a .env that git would take
            there, unsaid = env_files.asked(self.tenant, row)
            warnings = (*warnings, *env_files.issues(row, there), *unsaid)
        return Outcome(report=report, warnings=warnings, artifacts=(row.id,) if made_one else ())

    def with_id(self, id_: str) -> Outcome | None:
        """The scope that an earlier call made under `id_`, its artifact with it if that call was
        killed before it had one; None when there is none."""
        if not is_id(id_):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "`id` is not an id that toft makes",
                "Pass one of toft.core.ids.new_id().",
            )
        with read_catalog(self.tenant) as cat:
            row = None if cat is None else cat.scope_with_id(id_)
        if row is None:
            return None
        registration.sync(self.context, row)
        return Outcome(report=scopes.describe(self.tenant, row), artifacts=(row.id,))

    @staticmethod
    def _source(p: CreateParams, value: Any) -> dict[str, str] | None:
        """The files a project is made of, when the call gives them (`toft.storage.source`)."""
        if value is None:
            return None
        if p.kind != "project" or p.project is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "only a project is made of given files, and they hold its settings",
                "Leave the value out, or pass kind='project' without `project`.",
            )
        return checked_source(value)


class Show(StorageHandler):
    """Show a scope: its kind, status, classification, purpose, owner and folder."""

    name = "storage.show"
    params_cls = ShowParams
    safety_tier = "S0"
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        p: ShowParams = request.params
        with read_catalog(self.tenant) as cat:
            held = None if cat is None else cat.temp(p.scope)
            name = p.scope if held is not None else scopes.validate_scope_name(p.scope)
            row = scopes.find_scope(cat, name)
        # counting the bytes may take minutes: the catalog is closed
        if held is not None:
            report = temp.show(self.tenant, row, held, p.size)
            if held.discard_failed:
                report["fix"] = hint_for(self.tenant, held, held.discard_problem or "")
            return Outcome(report=report)
        report = scopes.describe(self.tenant, row)
        if not p.size:
            return Outcome(report=report)
        size, warnings = scopes.sized(self.tenant, row)
        return Outcome(report=report | size, warnings=warnings)


class ListScopes(StorageHandler):
    """List the scopes, by kind, status or group, with when each last changed."""

    name = "storage.list"
    params_cls = ListParams
    safety_tier = "S0"
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        p: ListParams = request.params
        warnings: tuple[Issue, ...] = ()
        with read_catalog(self.tenant) as cat:
            listed = scopes.list_scopes(cat, p.kind, p.status, p.under)
            if p.under is not None and not listed:
                warnings = scopes.group_not_there(cat, p.under)
        return Outcome(report={"scopes": listed}, warnings=warnings)


class Mark(StorageHandler):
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
        with registration.InStep(self.context, p.scope, changes):
            with StorageCatalog.for_tenant(self.tenant) as cat:
                report, warnings = scopes.mark(cat, self.tenant, p.scope, changes)
                row = scopes.find_scope(cat, report["name"])
            done = self.synced(report, row, changes)
        return replace(done, warnings=(*warnings, *done.warnings))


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


def _moved(done: Outcome, tenant: TenantContext, row: ScopeRow, old: str) -> Outcome:
    """`done`, the outcome of a change that gave `row`, `old` before, another name and folder: with
    what that changed in it, and what it left."""
    more, left = buttons.renamed(tenant, row, old, row.name)
    return replace(
        done,
        report={**done.report, **more},
        warnings=(*done.warnings, *left, *worktrees.left_behind(tenant, row)),
    )


class Rename(StorageHandler):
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
            row = scopes.find_scope(cat, p.scope if p.dry_run else new)
        if p.dry_run:
            more, left = buttons.renamed(self.tenant, row, p.scope, new, dry_run=True)
            return Outcome(report=report | more, warnings=left)
        return _moved(self.synced(report, row, {"name": new}), self.tenant, row, p.scope)


class Move(StorageHandler):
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
            row = scopes.find_scope(cat, p.scope if p.dry_run else new)
        if p.dry_run:
            more, left = buttons.renamed(self.tenant, row, p.scope, new, dry_run=True)
            return Outcome(report=report | more, warnings=left)
        return _moved(self.synced(report, row, {"name": new}), self.tenant, row, p.scope)


class Trash(StorageHandler):
    """Move a scope, or a file or folder in one, to the trash.

    In a terminal, toft storage trash with nothing after it lists what is in it."""

    name = "storage.trash"
    full_help = True
    asks_first = (
        "It goes to the trash. toft storage restore puts it back, until the trash is emptied "
        "(toft storage gc)."
    )
    params_cls = TrashParams
    history_keys = ("trash_id",)  # what takes it back, for the page of its run

    def on_handle(self, request: Request) -> Outcome:
        p: TrashParams = request.params
        with StorageCatalog.for_tenant(self.tenant) as cat:
            name = scopes.validate_scope_name(p.scope)
            whole = scopes.find_scope(cat, name) if p.path is None else None
            report = trash(
                cat, self.tenant, p.scope, p.path, dry_run=p.dry_run, who=self.requester(request)
            )
            warnings: list[Issue] = []
            if whole is not None and whole.kind == "runtime":  # only its owner trashes one
                more, left = envgc.forget(cat, self.tenant, whole.name, dry_run=p.dry_run)
                report, warnings = {**report, **more}, [*left]
        if whole is None or p.dry_run:
            return Outcome(report=report, warnings=tuple(warnings))
        if whole.kind == "project":
            left = projects.discard_temp(self.tenant, whole)  # caches: a restore makes new ones
            warnings += [left] if left else []
        if whole.artifact_type is None:
            return Outcome(report=report, warnings=tuple(warnings))
        warnings += registration.trashed(self.context, whole)
        moves.followed(self.tenant, moves.What.TRASH, whole.id)
        return Outcome(report=report, warnings=tuple(warnings), artifacts=(whole.id,))


class Restore(StorageHandler):
    """Put a trashed scope, file or folder back where it was, or under --as NAME."""

    name = "storage.restore"
    params_cls = RestoreParams
    history_keys = ("trash_id", "kind", "scope", "path")

    def on_handle(self, request: Request) -> Outcome:
        p: RestoreParams = request.params
        with StorageCatalog.for_tenant(self.tenant) as cat:
            who = self.requester(request)
            names = {item.id: item.scope for item in cat.trash_items()}  # before it is put back
            report, row = restore(
                cat, self.tenant, p.trash_id, p.as_, who=who, allow=p.allow_classification
            )
        done = Outcome(report=report)
        if row is not None and row.artifact_type is not None:
            warnings = registration.restored(self.context, row)
            moves.followed(self.tenant, moves.What.RESTORE, row.id)
            done = Outcome(report=report, warnings=warnings, artifacts=(row.id,))
        moves.tidy(self.tenant, report["trash_id"])  # last: it may wait, and toft be ended then
        before = names.get(report["trash_id"], "")
        return done if row is None or row.name == before else _moved(done, self.tenant, row, before)


class Gc(StorageHandler):
    """Empty the trash of what is older than --older-than (default: 7 days)."""

    name = "storage.gc"
    asks_first = "What has been in the trash longer than older_than is deleted for good."
    deletes_for_good = ("items",)
    params_cls = GcParams
    history_keys = ("total_bytes", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p: GcParams = request.params
        days = self.context.config.trash_days
        given = p.older_than if p.older_than is not None else f"{days}d"
        older = parse_age(p.older_than, "older_than") if p.older_than else timedelta(days=days)
        with StorageCatalog.for_tenant(self.tenant) as cat:
            report, issues = gc(cat, self.tenant, older, given, p.dry_run, p.only)
        return Outcome(report=report, warnings=tuple(issues))


@dataclass(frozen=True, kw_only=True)
class TrashListParams(Params):
    pass


class TrashList(StorageHandler):
    """List what is in the trash, oldest first, and the days that each entry is still kept.

    In a terminal, toft storage trash with nothing after it does the same. One whose days have
    run out goes with the next toft storage gc, and never before: toft empties nothing by
    itself."""

    name = "storage.trash_list"
    full_help = True
    params_cls = TrashListParams
    safety_tier = "S0"
    reads_only = True
    recorded = False  # a look, as `runs.list`: whoever types it did nothing
    tables = {
        "trash": {
            "trash_id": str, "scope": str, "path": str, "kind": str, "bytes": int,
            "size": str, "deleted_at": str, "age": str, "lake_table": bool, "lake": str,
            "scope_id": str, "days_left": int, "restored_by": str,
        }
    }  # fmt: skip

    def on_handle(self, request: Request) -> Outcome:
        days = self.context.config.trash_days
        with read_catalog(self.tenant) as cat:
            items = [] if cat is None else trash_list(cat, timedelta(days=days))
        return Outcome(report={"trash": items, "trash_days": days}, metrics={"items": len(items)})


@dataclass(frozen=True, kw_only=True)
class TrashPlaceParams(Params):
    trash_id: str = field(metadata={"help": "The trash id, as toft storage trash lists it."})


class TrashPlace(StorageHandler):
    """What helps where a trash entry can't be put back, for the page that offers it: a free name,
    and its scope when that is in the trash too."""

    name = "storage.trash_place"
    params_cls = TrashPlaceParams
    safety_tier = "S0"
    reads_only = True
    recorded = False
    hidden = True

    def on_handle(self, request: Request) -> Outcome:
        p: TrashPlaceParams = request.params
        with read_catalog(self.tenant) as cat:
            if cat is None:
                raise not_in_trash()
            return Outcome(report=place(cat, self.tenant, p.trash_id, self.requester(request)))


class ResolvePath(StorageHandler):
    """Give a scoped path inside a scope: to read, or (`--write`) to write for its owner.

    The report says the scope's kind and level (`scope_level`), and the level of what is under
    the path (`level`): no scope lies inside another, so they are one level, a scope nobody
    classified (and a temp scope) internal. A reader rates its rows by them.

    From a tenant, a module also reads its own scope of personal's (`personal:<its scope>`)."""

    name = "storage.path"
    params_cls = PathParams
    safety_tier = "S0"  # a read; a path to write is refused below where the tenant is
    changes_with = ("--write",)
    warns_caller = True  # that the scope it made has no artifact: its caller asked for a folder

    def on_handle(self, request: Request) -> Outcome:
        p: PathParams | ReadPathParams = request.params
        who = self.requester(request)
        theirs = personal_part(p.scope) if from_tenant(self.tenant) else None
        if request.caller is not None and who.reserved.get(theirs or "") == request.caller:
            return self.in_personal(theirs or "", p, who)
        scope = scopes.validate_scope_name(p.scope)
        if p.write:
            self.refuse_changes(f"{self.name} --write")
        module = who.reserved.get(scope)
        warnings: tuple[Issue, ...] = ()
        if p.write and module is not None and module == request.caller:
            # a module's own scope is made on its first write; a read makes nothing
            in_step = registration.InStep(self.context, scope)
            with in_step, StorageCatalog.for_tenant(self.tenant) as cat:
                first = cat.scope(scope) is None
                row = scopes.module_scope(cat, self.tenant, who, scope)
                if first:
                    warnings = registration.module_scope_made(self.context, row)
        else:
            with read_catalog(self.tenant) as cat:
                row = scopes.find_scope(cat, scope, who.reserved)
                held = cat.temp(row.name) if cat is not None and row.kind == "temp" else None
            if held is not None:
                path, folder = self.in_temp(held, p, request)
                report = _where(held.name, "temp", DEFAULT_LEVEL, path, folder)
                return Outcome(report=report, value=path)
        if p.write:
            scopes.refuse_write(row, who, "writing")
            folder = scopes.folder_to_change(self.tenant, row.name, who, "writing inside it")
            if not folder.is_dir():  # another in its place would hide where it went
                raise scopes.folder_missing(row.name)
        path = scopes.scoped(self.tenant, row, p.relative, writable=p.write)
        folder = scopes.named_folder(self.tenant.files_root, row.name)
        report = _where(row.name, row.kind, strictest(row.classification), path, folder)
        return Outcome(report=report, value=path, warnings=warnings)

    def in_personal(
        self, scope: str, p: PathParams | ReadPathParams, who: scopes.Requester
    ) -> Outcome:
        """The calling module's own scope of personal, read from a tenant: for what the module
        shows the tenant of personal's (a saved query's SQL). Any other scope of personal's
        stays INVALID_NAME, so a param that names a scope never takes personal's files into
        a tenant's job."""
        refuse_change(p.write, f"{self.name} --write")
        personal = TenantContext.at(toft_home(), PERSONAL, read_only=True)
        catalog = personal_catalog(StorageCatalog, UPGRADE)
        with catalog or contextlib.nullcontext() as cat:
            row = scopes.find_scope(cat, scope, who.reserved)
        path = scopes.scoped(personal, row, p.relative, writable=False)
        folder = scopes.named_folder(personal.files_root, row.name)
        level = strictest(row.classification)
        return Outcome(report=_where(PREFIX + row.name, row.kind, level, path, folder), value=path)

    def in_temp(
        self, held: TempRow, p: PathParams | ReadPathParams, request: Request
    ) -> tuple[ScopedPath, Path]:
        """A path in a temp scope, and its folder: only for the module it was made for, in its
        session."""
        if request.caller is None:
            raise scopes.temp_managed(held.name, "a path in")
        temp.check_use(held, request.caller, self.context.dispatcher.session_id)
        return temp.scoped(self.tenant, held, p.relative, writable=p.write)


class ResolveReadPath(ResolvePath):
    """`storage.path` for an operation that only reads (`reads_only`): never a path to write, so
    it says that it only reads too, and a page that asks for the operation leaves no run of
    either."""

    name = "storage.read_path"
    changes_with = ()
    params_cls = ReadPathParams
    reads_only = True
    hidden = True
    child_only = True


def _where(
    scope: str, kind: str, level: Classification, path: ScopedPath, folder: Path
) -> dict[str, Any]:
    """What `storage.path` says of `path` in `scope` (of `kind`, at `level`), whose folder is
    `folder`."""
    return {
        "scope": scope,
        "relative": path.relative,
        "kind": kind,
        "scope_level": level,
        "level": level,  # what is under the path: its scope's, as no scope holds another
        "writable": path.writable,
        # where it is, for people: a library gets one of the path's two forms instead
        "path": str(folder.joinpath(*path.relative.split("/")) if path.relative else folder),
    }


# -- temp scopes ------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class TempCreateParams(Params):
    purpose: str = field(metadata={"help": "What the call is, e.g. `echo.say run <run id>`."})
    session: str = field(metadata={"help": "The calling session's id (Dispatcher.session_id)."})


@dataclass(frozen=True, kw_only=True)
class TempDiscardParams(Params):
    scope: str = field(metadata={"help": "The temp scope, as temp_create named it."})


@dataclass(frozen=True, kw_only=True)
class TempSweepParams(Params):
    session: str = field(metadata={"help": "The sweeping session's id (Dispatcher.session_id)."})
    closing: bool = field(
        default=False, metadata={"help": "The session is closing: its own temp scopes go too."}
    )


@dataclass(frozen=True, kw_only=True)
class TempHoldParams(Params):
    session: str = field(metadata={"help": "The session's id (Dispatcher.session_id)."})


@dataclass(frozen=True, kw_only=True)
class TempFinishParams(Params):
    session: str = field(metadata={"help": "The session being finished, one that is gone."})


@dataclass(frozen=True, kw_only=True)
class TempTakeOverParams(Params):
    scope: str = field(metadata={"help": "The job's temp scope, as its grant record names it."})


JOB_TEMPS = "sessions.job_temps"  # the temp scopes of the jobs that run or are untold
ENDED_JOBS = "sessions.jobs_to_collect"  # the jobs whose worker and main are both gone
GONE_ALREADY = "it was gone already"  # what a discard or a takeover says of no temp scope


class _Temp(StorageHandler):
    """Temp scopes, for the modules that need scratch space and the session only (the design,
    "Temp scopes"). A session makes, discards and sweeps its own temp scopes only, but for the
    job it finishes for a session that is gone, whose temp scope it takes over first. The
    handler holds the lock of the session it served until it shuts down with it, so a sweep
    in another process sees the session is open."""

    hidden = True
    child_only = True
    safety_tier = "S0"  # a call's scratch: a fetch still runs on an archived tenant
    recorded = False  # part of the call that needs it, not a run of its own

    def on_init(self, context: HandlerContext) -> None:
        self._sessions: dict[str, Path] = {}
        self._holding = threading.Lock()

    @property
    def temp_tenant(self) -> TenantContext:
        """The tenant whose temp holds this session's temp scopes."""
        return self.tenant.session_tenant

    def own(self, session: str) -> str:
        """`session`, when it is this Dispatcher's: a session holds no other session's lock.
        Its temp folder is a write, so a read-only tenant with no temp home of its own has
        none."""
        if self.tenant.read_only and self.tenant.temp_home is None:
            raise personal_read_only(self.tenant.name, self.name)
        mine = self.context.dispatcher.session_id
        if check_session(session) != mine:
            raise temp.not_this_session(f"session {session} is not this session ({mine})")
        return session

    def finisher(self, request: Request) -> str:
        """This session, finishing another of its own tenant for the sessions module: never
        from a read-only tenant, whose temp is not its own (personal read from a tenant)."""
        refuse_unless_sessions_module(request, self.name)
        if self.tenant.read_only:
            raise personal_read_only(self.tenant.name, self.name)
        return self.own(self.context.dispatcher.session_id)

    def job_temps(self) -> frozenset[str]:
        """The temp scopes of the jobs still running, or whose end is still to be told, which
        every sweep keeps (the sessions catalog lists them; a Dispatcher without the sessions
        module runs no job)."""
        modules = self.context.dispatcher.modules()
        if not any(h.name == JOB_TEMPS for m in modules for h in m.handlers):
            return frozenset()
        found = self.context.dispatch(JOB_TEMPS)
        return frozenset(found.report["scopes"])

    def hold(self, session: str) -> None:
        with self._holding:
            if session not in self._sessions:
                self._sessions[session] = temp_locks.hold(self.temp_tenant, session)

    def on_shutdown(self) -> None:
        for path in getattr(self, "_sessions", {}).values():  # a partial init holds none
            temp_locks.release(path)
        self._sessions = {}
        # a finish its session never let go of (it failed between temp_finish and release)
        for path in temp_locks.claims_of(temp_locks.claimer(self.context.dispatcher)):
            temp_locks.unclaim(path, temp_locks.claimer(self.context.dispatcher))


class TempCreate(_Temp):
    """Make a temp scope for a call that needs scratch space; its value is a path to write in
    it."""

    name = "storage.temp_create"
    params_cls = TempCreateParams

    def on_handle(self, request: Request) -> Outcome:
        p: TempCreateParams = request.params
        self.hold(self.own(p.session))
        with StorageCatalog.for_tenant(self.temp_tenant) as cat:
            report, path = temp.create(cat, self.temp_tenant, p.purpose, p.session, request.caller)
        return Outcome(report=report, value=path)


class TempDiscard(_Temp):
    """Delete a temp scope, its folder then its row (the module it was made for only)."""

    name = "storage.temp_discard"
    params_cls = TempDiscardParams

    def on_handle(self, request: Request) -> Outcome:
        p: TempDiscardParams = request.params
        session = self.own(self.context.dispatcher.session_id)
        with read_catalog(self.temp_tenant) as cat:
            if cat is None or cat.scope(p.scope) is None:
                return Outcome(report={"scope": p.scope, "discarded": False, "note": GONE_ALREADY})
        with StorageCatalog.for_tenant(self.temp_tenant) as cat:
            row = cat.temp(p.scope)
            if row is None:
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "NOT_A_TEMP_SCOPE",
                    f"{p.scope} is not a temp scope",
                    f"temp_discard deletes temp scopes only; trash a scope with: toft storage "
                    f"trash {p.scope}",
                )
            temp.check_use(row, request.caller, session)
            problem = temp.discard(cat, self.temp_tenant, row)
        report: dict[str, Any] = {"scope": p.scope, "discarded": problem is None}
        if problem is None:
            return Outcome(report=report)
        warning = not_removed(self.temp_tenant, row, problem)
        return Outcome(report={**report, "problem": problem}, warnings=(warning,))


class TempTakeOver(_Temp):
    """Take over the temp scope of a job that ended after its session was gone.

    The session that finishes such a job (the runtimes module's collect) runs it before it
    takes the job's end: the scope, and the files the job staged there, are then its own to
    move into place and to discard. SESSION_LIVE while the session it belongs to is open
    (or another one took it over), JOB_NOT_ENDED for a scope of no job that ended."""

    name = "storage.temp_take_over"
    params_cls = TempTakeOverParams

    def on_handle(self, request: Request) -> Outcome:
        p: TempTakeOverParams = request.params
        refuse_unless_caller(
            request,
            self.name,
            ("runtimes",),
            "Nothing to do here: a session takes over what it needs as it finishes a job whose "
            "kernel is gone. See the running jobs with: toft sessions list",
        )
        session = self.own(self.context.dispatcher.session_id)
        gone = {"scope": p.scope, "taken": False, "note": GONE_ALREADY}
        with read_catalog(self.temp_tenant) as cat:
            row = None if cat is None else cat.temp(p.scope)
        if row is None:
            return Outcome(report=gone)
        temp.refuse_other_module(row, request.caller)
        self._refuse_unless_ended(row.name)
        self.hold(session)
        with StorageCatalog.for_tenant(self.temp_tenant) as cat:
            if not temp.take_over(cat, self.temp_tenant, row, session):
                return Outcome(report=gone)
        report = {"scope": row.name, "taken": True, "from_session": row.session_id}
        return Outcome(report=report)

    def _refuse_unless_ended(self, scope: str) -> None:
        """JOB_NOT_ENDED unless `scope` is that of a job whose worker and main are both gone
        and whose end is still to be told, of this session's tenant and environment."""
        ended = self.context.dispatch(ENDED_JOBS).report["jobs"]
        if not any(job["temp_scope"] == scope for job in ended):
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "JOB_NOT_ENDED",
                f"temp scope {scope} is of no job that ended and waits to be finished here",
                "A session takes over the temp scope of a job whose worker and kernel are both "
                "gone, in the job's own tenant and environment. See the running jobs with: "
                "toft sessions list",
            )


class TempSweep(_Temp):
    """Discard the temp scopes of sessions that are gone, and the session's own when it
    closes (the session, when it opens and when it closes). Then bring the artifacts in step of
    the scopes whose move was finished for a process that is gone."""

    name = "storage.temp_sweep"
    params_cls = TempSweepParams
    session_runs = True  # Dispatcher.session_call runs it

    def on_handle(self, request: Request) -> Outcome:
        p: TempSweepParams = request.params
        refuse_unless_session(
            request,
            self.name,
            "Nothing to do: a session sweeps when it opens and when it closes. To see what "
            "stayed, run: toft doctor",
        )
        self.hold(self.own(p.session))
        swept = temp_sweep.sweep(self.temp_tenant, p.session, p.closing, self.job_temps())
        followed = registration.caught_up(self.context)
        return Outcome(report=swept.report(), warnings=(*swept.issues, *followed))


class TempHold(_Temp):
    """Take the session's own lock as it starts, before anything records it.

    A session whose lock is free is gone, and may be finished: so a session holds its lock
    from its start until it shuts down (the session itself runs it)."""

    name = "storage.temp_hold"
    params_cls = TempHoldParams
    session_runs = True  # Dispatcher.session_call runs it

    def on_handle(self, request: Request) -> Outcome:
        p: TempHoldParams = request.params
        refuse_unless_session(
            request, self.name, "Nothing to do: a session holds its lock from its start."
        )
        self.hold(self.own(p.session))
        return Outcome(report={"session": p.session, "held": True})


class TempFinish(_Temp):
    """Take the lock of a session that is gone, and discard every temp scope it left.

    The sessions module runs it as it finishes the session, and lets the lock go with
    temp_release when the finish is done; SESSION_LIVE while someone holds it."""

    name = "storage.temp_finish"
    params_cls = TempFinishParams

    def on_handle(self, request: Request) -> Outcome:
        p: TempFinishParams = request.params
        mine = self.finisher(request)
        if check_session(p.session) == mine:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "SESSION_CURRENT",  # as the sessions module says it
                f"session {mine} would finish itself",
                "A session never finishes itself: close it instead (s.close(), or the end of "
                "its `with` block).",
            )
        self.hold(mine)
        path = temp_locks.lock_path(self.tenant, p.session)
        by = temp_locks.claimer(self.context.dispatcher)
        if temp_locks.claim(self.tenant, p.session, by) is None:
            raise temp_locks.session_live(self.tenant, p.session)
        try:
            swept = temp_sweep.finish(self.tenant, p.session, self.job_temps())
        except BaseException:
            temp_locks.unclaim(path, by)
            raise
        report = {
            "session": p.session,
            "discarded": swept.discarded,
            "left": swept.left,
        }
        return Outcome(report=report, warnings=tuple(swept.issues))


class TempRelease(_Temp):
    """Let go of the lock of a session this one finished (temp_finish took it)."""

    name = "storage.temp_release"
    params_cls = TempFinishParams

    def on_handle(self, request: Request) -> Outcome:
        p: TempFinishParams = request.params
        self.finisher(request)
        path = temp_locks.lock_path(self.tenant, p.session)
        released = temp_locks.unclaim(path, temp_locks.claimer(self.context.dispatcher))
        return Outcome(report={"session": p.session, "released": released})


class TempHeld(_Temp):
    """The other sessions that have this tenant open now, in any process: whose lock somebody
    holds. No catalog is asked, so it says so of a tenant whose catalogs are damaged too."""

    name = "storage.temp_held"
    level_may_be_gone = True

    def on_handle(self, request: Request) -> Outcome:
        refuse_unless_caller(
            request,
            self.name,
            ("backup",),
            "Nothing to do here: a restore asks it. toft sessions list shows the open sessions.",
        )
        mine = self.context.dispatcher.session_id
        held = temp_locks.held_sessions(self.tenant)
        return Outcome(report={"sessions": [s for s in held if s != mine]})


class Doctor(StorageHandler):
    """List temp scopes that stayed, and lakes and projects that are out of step, with the fix.

    A project whose git has a .env file is ENV_FILE_IN_GIT."""

    name = "storage.doctor"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        with read_catalog(self.tenant) as cat:
            report, findings = doctor.examine(cat, self.tenant)
        return Outcome(report=report, warnings=tuple(findings))


@dataclass(frozen=True, kw_only=True)
class SyncParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)


class SyncArtifact(StorageHandler):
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


HANDLERS = (
    Create,
    Show,
    ListScopes,
    Mark,
    Rename,
    Move,
    Trash,
    Restore,
    Gc,
    ResolvePath,
    ResolveReadPath,
)
HANDLERS += (TrashList, TrashPlace)
HANDLERS += (TempCreate, TempDiscard, TempHold, TempSweep, TempFinish, TempRelease)
HANDLERS += (TempTakeOver, TempHeld)
HANDLERS += (Doctor, SyncArtifact)
