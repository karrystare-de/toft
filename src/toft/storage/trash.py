"""The trash: a whole scope, or a path in one, moved to the tenant's `temp/trash/<id>/data`
with a row in the trash table, and `origin.json` beside it saying where it came from, so an
item with no row is still found. The scope's row goes with it (`snapshot`): a whole scope
comes back with it, and a path's level is read from it.

The trash folder is reached through `temp_folders`, checked, and a slot, its `data` or its
`origin.json` that is a link toft did not put there (a trashed link is the one) is never
restored through (TRASH_LINKED): nothing moves into a scope from where a link leads.

`restore` puts an item back where it was (or under a new last name), through the same gates
as a write there; `gc` empties what is older than the trash keeps things, through the guarded
delete (`tree.remove_tree`): a slot is first renamed `<id>.deleting`, so one that can't be
removed all at once is never restored half, and the next gc finishes it."""

from __future__ import annotations

import contextlib
import dataclasses
import difflib
import json
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.paths import write_atomic
from toft.core.scoped_paths import ScopedPath, relative_parts
from toft.core.sizes import human_size
from toft.core.tenant import TenantContext
from toft.storage import temp_folders
from toft.storage.catalog import ScopeRow, StorageCatalog, TrashKind, TrashRow, now
from toft.storage.scopes import (
    LAKE_OWNER,
    Requester,
    busy_error,
    file_not_found,
    find_scope,
    folder_to_change,
    free_names,
    free_places,
    make_folders,
    move_error,
    refuse_non_owner,
    refuse_out_of_shape,
    refuse_placement,
    refuse_temp,
    refuse_whole,
    refuse_write,
    scoped,
    taken,
    tree_size,
    undo_folders,
    unreadable,
    validate_scope_name,
    write_lake_toml,
)
from toft.storage.tree import remove_tree
from toft.storage.writing import (
    check_names,
    free_beside,
    level_check,
    refuse_file_on_the_way,
    refuse_writing,
    written,
)

ORIGIN = "origin.json"
TRASH = "trash"  # temp/trash/: one slot per item
DATA = "data"  # in a slot: what went, as it was


def trash(
    cat: StorageCatalog,
    tenant: TenantContext,
    scope: str,
    relative: str | None,
    *,
    dry_run: bool,
    who: Requester,
) -> dict[str, Any]:
    """Move scope `scope`, or `relative` in it, to the trash; with `dry_run` only say what
    would go. The move is one rename: all of it goes, or nothing does."""
    row = find_scope(cat, validate_scope_name(scope))
    refuse_temp(row, "trashing")
    if relative is None:
        refuse_whole(row, who, "trash")
        src = folder_to_change(tenant, scope, who, "trashing a scope")
        report: dict[str, Any] = {"scope": scope, "kind": TrashKind.SCOPE, "path": None}
    else:
        refuse_non_owner(row, who, "trashing a path")
        parts = relative_parts(relative)
        if not parts:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "the path is the scope's own folder",
                f"Leave out the path to trash the whole scope: toft storage trash {scope}",
            )
        # the folder holding it is resolved and checked; the entry itself is not followed:
        # a link at its name goes, never what it leads to. In the runtimes folder only the
        # runtimes module gets a path to write (`runtimes remove`), whoever got past above.
        holder = scoped(
            tenant, row, "/".join(parts[:-1]), writable=True, runtime_writer=who
        ).os_path_to_write()
        src = holder / parts[-1]
        if not os.path.lexists(src):
            raise file_not_found(holder, parts[-1], scope)
        kind = _kind(src)
        report = {"scope": scope, "kind": kind, "path": "/".join(parts)}
    # only the dataset module trashes inside a lake, and what it trashes there is a table
    lake_table = int(relative is not None and row.is_lake)
    try:
        report["bytes"] = tree_size(src)
    except OSError:  # no right to a folder in it, or the disk fails: gc could not empty it either
        raise unreadable(scope) from None
    if dry_run:
        return {**report, "dry_run": True}
    trash_id = new_id()
    slot = temp_folders.made(tenant, TRASH) / trash_id
    slot.mkdir()
    origin = {k: report[k] for k in ("scope", "path", "kind")}
    place = slot.os_path_to_write()
    write_atomic(place / ORIGIN, json.dumps(origin).encode())
    data = place / DATA
    moved = False
    try:
        with cat.transaction():
            cat.trashed(
                TrashRow(
                    id=trash_id,
                    scope=scope,
                    relative_path=report["path"],
                    kind=report["kind"],
                    lake_table=lake_table,
                    deleted_at=now(),
                    bytes=report["bytes"],
                    snapshot=json.dumps(row.report()),
                )  # fmt: skip
            )
            if relative is None:
                cat.removed(scope)
            if os.path.lexists(src):
                try:
                    os.rename(src, data)  # last: a refused move rolls the rows back
                except OSError as exc:
                    what = f"scope {scope!r}" if relative is None else "the path"
                    raise move_error(exc, what) from exc
                moved = True
    except BaseException as exc:
        if moved:  # moved, then the rows failed: put it back
            _move_back(data, src, exc)
        (slot / ORIGIN).unlink(missing_ok=True)
        with contextlib.suppress(OSError, HandlerError):
            slot.rmdir()
        raise
    return {"trash_id": trash_id, **report, "restore": f"toft storage restore {trash_id}"}


def _kind(path: os.PathLike[str]) -> TrashKind:
    """What `path` is, a link (or junction) as itself, never what it leads to."""
    if os.path.islink(path) or os.path.isjunction(path):
        return TrashKind.LINK
    return TrashKind.FOLDER if os.path.isdir(path) else TrashKind.FILE


def _move_back(data: os.PathLike[str], src: os.PathLike[str], exc: BaseException) -> None:
    try:
        os.rename(data, src)
    except OSError:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "TRASH_STRANDED",
            f"it was moved to {data}, and moving it back failed",
            f"Move {data} back to {src} by hand.",
        ) from exc


# -- restore ---------------------------------------------------------------------------------

TRASH_ID = re.compile(r"^[0-9A-Za-z]{26}$")  # an id is a name, never a path
DELETING = ".deleting"  # a slot gc is emptying: never restored
LIST_ALL = "toft storage gc --dry-run --older-than 0s"  # lists everything in the trash


def restore(
    cat: StorageCatalog,
    tenant: TenantContext,
    trash_id: str,
    as_: str | None,
    *,
    who: Requester,
    allow: Classification | None = None,
) -> tuple[dict[str, Any], ScopeRow | None]:
    """Put trash item `trash_id` back where it was, or under the last name `as_`: a whole
    scope (its row and folder; the row is given back, for its artifact) or a path in one,
    whose level its scope must still hold (`allow` lets stricter data through once)."""
    item = _item(cat, tenant, trash_id)
    if as_ is not None:
        _check_as(as_)
    slot, data = _slot(tenant, item)
    row: ScopeRow | None = None
    if item.kind == TrashKind.SCOPE:
        report = _restore_scope(cat, tenant, item, data, as_, who)
        row = find_scope(cat, report["scope"])
    else:
        report = _restore_path(cat, tenant, item, data, as_, who, allow)
    (slot / ORIGIN).unlink(missing_ok=True)
    with contextlib.suppress(OSError, HandlerError):
        slot.rmdir()
    return {"trash_id": item.id, "kind": str(item.kind), **report}, row


def _item(cat: StorageCatalog, tenant: TenantContext, trash_id: str) -> TrashRow:
    """Trash item `trash_id`'s row: TRASH_NOT_FOUND, with the closest id, when there is none
    or gc is emptying it."""
    found = cat.trash_item(trash_id.upper()) if TRASH_ID.fullmatch(trash_id) else None
    if found is None:
        ids = [r.id for r in cat.trash_items()]
        near = difflib.get_close_matches(trash_id.upper(), ids, n=1)
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "TRASH_NOT_FOUND",
            "no such item in the trash",
            (f"Did you mean `{near[0]}`? " if near else "")
            + f"See what the trash holds: {LIST_ALL} (gc may have emptied it)",
        )
    holder = temp_folders.folder(tenant, TRASH)
    if holder is not None and (holder / f"{found.id}{DELETING}").lexists():
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "TRASH_NOT_FOUND",
            f"trash item {found.id} is being emptied by gc",
            f"It can't be restored any more; see what the trash holds: {LIST_ALL}",
        )
    return found


def _slot(tenant: TenantContext, item: TrashRow) -> tuple[ScopedPath, ScopedPath]:
    """Trash item `item`'s slot and its data, through the checked trash folder: a trash
    folder that leads elsewhere is PATH_OUTSIDE_SCOPE; a slot, its data or its origin that is
    a link is TRASH_LINKED, but for the data of a trashed link, which is the link."""
    holder = temp_folders.folder(tenant, TRASH)
    if holder is None:
        raise _no_data(item.id)
    slot = holder / item.id
    if slot.is_link():
        raise _linked(item.id, slot)
    if not slot.lexists():
        raise _no_data(item.id)
    data = slot / DATA
    if (slot / ORIGIN).is_link() or (data.is_link() and item.kind != TrashKind.LINK):
        raise _linked(item.id, data if data.is_link() else slot / ORIGIN)
    return slot, data


def _linked(trash_id: str, where: ScopedPath) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "TRASH_LINKED",
        f"trash item {trash_id} can't be restored: its {where.name} in the trash is a link "
        "or junction, which toft never put there",
        f"Remove the link at {where.os_path_itself()} itself, never what it leads to; toft "
        "moves nothing through it. The item is lost from the trash; gc drops its row.",
    )


def _check_as(as_: str) -> None:
    """INVALID_NAME unless `as_` is one name a write takes."""
    if "/" in as_ or "\\" in as_ or as_ in ("", ".", ".."):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_NAME",
            "--as is one name, not a path",
            "Give a new last name, e.g. --as orders-2.csv.",
        )
    check_names(as_)


def _no_data(trash_id: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "TRASH_NOT_FOUND",
        f"trash item {trash_id} has no files left (its folder was removed by hand)",
        "Nothing to restore; gc drops the item: toft storage gc --older-than 0s",
    )


def _conflict(trash_id: str, what: str, free: list[str]) -> HandlerError:
    fix = f"toft storage restore {trash_id} --as {free[0]}" if free else "--as NAME"
    return HandlerError(
        ErrorCategory.CONFLICT,
        "RESTORE_CONFLICT",
        f"{what} is taken again",
        f"Restore it under a free name: {fix}; or move what is there away first.",
    )


def _restore_scope(
    cat: StorageCatalog,
    tenant: TenantContext,
    item: TrashRow,
    data: ScopedPath,
    as_: str | None,
    who: Requester,
) -> dict[str, Any]:
    """A whole scope back, its row first, then its folder, or neither. A runtime or the store
    comes back only for the runtimes module, and only at its own shape; any scope goes back
    only where the placement guard takes it."""
    old = ScopeRow(**json.loads(item.snapshot or "{}"))
    refuse_whole(old, who, "restore")
    group = old.name.rpartition("/")[0]
    new = old.name if as_ is None else f"{group}/{as_}".lstrip("/")
    validate_scope_name(new)
    files = tenant.files_root
    if old.is_sealed:
        refuse_out_of_shape(old.kind, new)
    refuse_placement(cat, files, new, who, kind=old.kind)
    if (same := cat.scope_with_id(old.id)) is not None:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "RESTORE_CONFLICT",
            f"scope {same.name!r} is this very scope, as a backup had it: a restore of the level "
            "brought it back",
            f"Trash that one first, then take this one out: toft storage trash {same.name}; toft "
            f"storage restore {item.id}",
        )
    if taken(cat, files, new):
        free = free_places(cat, files, new, who, kind=old.kind)
        raise _conflict(item.id, f"scope {new!r}", [f.rpartition("/")[2] for f in free])
    note = None
    alias = old.alias
    if alias is not None and cat.alias_user(alias) is not None:
        alias = free_names(alias, lambda a: cat.alias_user(a) is not None, 1)[0]
        note = f"the alias {old.alias!r} is taken, so the lake's alias is now {alias!r}"
    row = dataclasses.replace(old, name=new, alias=alias, updated_at=now())
    dst = folder_to_change(tenant, new, who, "restoring a scope")
    made: list[Path] = []
    moved: Path | None = None
    try:
        with cat.transaction():
            cat.untrashed(item.id)
            cat.add(row)
            made = make_folders(files, dst.parent) if dst.parent != files else []
            if data.lexists():
                moved = Path(data.os_path_itself())
                try:
                    os.rename(moved, dst)
                except OSError as exc:
                    moved = None
                    raise move_error(exc, f"scope {new!r}") from exc
            else:  # it had no folder when it was trashed
                made += make_folders(files, dst)
            if row.is_lake:
                write_lake_toml(tenant, row)
    except BaseException as exc:
        if moved is not None:
            _move_back(dst, moved, exc)
        undo_folders(made)
        raise
    report: dict[str, Any] = {"scope": new, "path": None}
    if note:
        report["note"] = note
    return report


def _restore_path(
    cat: StorageCatalog,
    tenant: TenantContext,
    item: TrashRow,
    data: ScopedPath,
    as_: str | None,
    who: Requester,
    allow: Classification | None,
) -> dict[str, Any]:
    """A file, folder or link back into its scope, through the gate and the level rule a
    write takes there: a lake's table only by the dataset module, and only into a lake;
    never into a runtime or the store, a temp scope or a module's scope but its own."""
    rel = item.relative_path or ""
    if as_ is not None:
        rel = f"{rel.rpartition('/')[0]}/{as_}".lstrip("/")
    row = cat.scope(item.scope)
    if item.lake_table:
        if who.caller != LAKE_OWNER:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "LAKE_READ_ONLY",
                f"trash item {item.id} is a table of lake {item.scope}; only the "
                f"{LAKE_OWNER} module restores a table",
                "Restore it with the dataset module, which registers the table again.",
            )
        if row is None or not row.is_lake:
            raise _gone(cat, item, "LAKE_NOT_FOUND", "lake")
        refuse_write(row, who, "restoring a table")
    elif row is None:
        raise _gone(cat, item, "SCOPE_NOT_FOUND", "scope")
    else:
        refuse_writing(row, who, "restoring a file")
    path = scoped(tenant, row, rel, writable=True)
    was = json.loads(item.snapshot).get("classification") if item.snapshot else None
    override = level_check(row, was, allow)
    if not data.lexists():
        raise _no_data(item.id)
    refuse_file_on_the_way(path)
    if path.lexists():
        raise _conflict(item.id, f"{item.scope}:{rel}", free_beside(path, 1))
    with cat.transaction():  # a move refused keeps the item in the trash
        cat.untrashed(item.id)
        try:
            written(path, lambda p: p.replace_from(data.os_path_itself()))
        except OSError as exc:
            raise move_error(exc, "the item") from exc
    report: dict[str, Any] = {"scope": row.name, "path": rel}
    if override:
        report["classification_override"] = override
    return report


def _gone(cat: StorageCatalog, item: TrashRow, code: str, what: str) -> HandlerError:
    in_trash = any(r.kind == TrashKind.SCOPE and r.scope == item.scope for r in cat.trash_items())
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        code,
        f"the {what} {item.scope} it came from is gone",
        f"Restore the {what} first (it is in the trash: {LIST_ALL}), then this item."
        if in_trash
        else f"Create the {what} again (toft storage create {item.scope}), then restore this.",
    )


# -- gc ------------------------------------------------------------------------------------


def gc(
    cat: StorageCatalog, tenant: TenantContext, older_than: timedelta, given: str, dry_run: bool
) -> tuple[dict[str, Any], list[Issue]]:
    """Empty what went to the trash `older_than` ago or before (`given` as the caller said
    it); with `dry_run`, only list it with its sizes. Each slot is renamed `<id>.deleting`,
    its row dropped, then its files removed through the guarded delete; a slot another
    program holds a file in stays, with a warning, and what stays of an emptied one goes
    with the next gc."""
    moment = datetime.now(UTC)
    cutoff = (moment - older_than).isoformat(timespec="seconds")
    items = [_listed(r, moment) for r in cat.trash_items(cutoff)]
    report: dict[str, Any] = {"older_than": given}
    if dry_run:
        total = sum(i["bytes"] for i in items)
        return {**report, "items": items, "total_bytes": total, "size": human_size(total),
                "dry_run": True}, []  # fmt: skip
    issues: list[Issue] = []
    holder = temp_folders.folder(tenant, TRASH)
    if holder is not None:
        for name in sorted(os.listdir(holder.os_path_to_read())):  # an earlier gc stopped
            if name.endswith(DELETING):
                _remove(holder, name, issues)
    emptied: list[dict[str, Any]] = []
    for item in items:
        slot, doomed = f"{item['trash_id']}", f"{item['trash_id']}{DELETING}"
        if holder is not None and os.path.lexists(Path(holder.os_path_to_read(), slot)):
            try:
                place = holder.os_path_to_write()
                os.rename(Path(place, slot), Path(place, doomed))
            except OSError as exc:
                busy = busy_error(exc, f"trash item {slot}")
                if busy is None:
                    raise
                issues.append(Issue("TRASH_NOT_EMPTIED", busy.message, busy.hint, busy.category))
                continue
        cat.untrashed(item["trash_id"])
        if holder is not None:
            _remove(holder, doomed, issues)
        emptied.append(item)
    total = sum(i["bytes"] for i in emptied)
    return {**report, "emptied": emptied, "total_bytes": total, "size": human_size(total),
            "dry_run": False}, issues  # fmt: skip


def _remove(holder: ScopedPath, name: str, issues: list[Issue]) -> None:
    """Remove `name` in the trash through the guarded delete; one that stays is a warning,
    and the next gc tries again."""
    try:
        remove_tree(holder, name)
    except (OSError, HandlerError) as exc:
        why = exc.code if isinstance(exc, HandlerError) else type(exc).__name__
        issues.append(
            Issue(
                "TRASH_NOT_EMPTIED",
                f"part of {name.removesuffix(DELETING)} stayed in the trash ({why})",
                "Close the program using it; the next toft storage gc removes the rest.",
                ErrorCategory.RESOURCE,
            )
        )


def trash_list(cat: StorageCatalog) -> list[dict[str, Any]]:
    """Every trash item, oldest first, as gc lists one, whether it is a dropped lake table
    (only the dataset module restores one), and the id of the scope it is, or was in: a name
    can be used again."""
    moment = datetime.now(UTC)
    return [
        {**_listed(r, moment), "lake_table": bool(r.lake_table), "scope_id": _scope_id(r)}
        for r in cat.trash_items()
    ]


def holds_scope(cat: StorageCatalog, scope_id: str) -> bool:
    """Whether the whole scope with that id is in the trash."""
    return any(r.kind == TrashKind.SCOPE and _scope_id(r) == scope_id for r in cat.trash_items())


def _scope_id(row: TrashRow) -> str | None:
    return json.loads(row.snapshot or "{}").get("id")


def _listed(row: TrashRow, moment: datetime) -> dict[str, Any]:
    """What gc lists of an item: where it came from, what it is, its size and age."""
    age = (moment - datetime.fromisoformat(row.deleted_at)).total_seconds()
    return {
        "trash_id": row.id,
        "scope": row.scope,
        "path": row.relative_path,
        "kind": str(row.kind),
        "bytes": row.bytes,
        "size": human_size(row.bytes),
        "deleted_at": row.deleted_at,
        "age": _age(age),
    }


def _age(seconds: float) -> str:
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{int(seconds // size)}{unit}"
    return f"{max(int(seconds), 0)}s"
