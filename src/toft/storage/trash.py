"""The trash: a whole scope, or a path in one, moved to the tenant's `temp/trash/<id>/data`
with a row in the trash table, and `origin.json` beside it saying where it came from, for who
looks there by hand. The scope's row goes with it (`snapshot`): a whole scope comes back with it,
and a path's level is read from it. The row and the move are made both or neither, also when the
process is killed between the two (`moves`).

The trash folder is reached through `temp_folders`, checked, and a slot, its `data` or its
`origin.json` that is a link toft did not put there (a trashed link is the one) is never
restored through (TRASH_LINKED): nothing moves into a scope from where a link leads.

`restore` puts an item back where it was (or under a new last name), through the same gates
as a write there; `gc` empties what is older than the trash keeps things, through the guarded
delete (`tree.remove_tree`): a slot is first renamed `<id>.deleting`, so one that can't be
removed all at once is never restored half, and the next gc finishes it."""

from __future__ import annotations

import dataclasses
import difflib
import json
import math
import os
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core import ages
from toft.core.ages import stamp
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.paths import held_open, when_let_go, write_atomic
from toft.core.scoped_paths import ScopedPath, relative_parts
from toft.core.sizes import human_size
from toft.core.tenant import TenantContext
from toft.dispatch import Where, Whereabouts
from toft.storage import moves, temp_folders
from toft.storage.catalog import ScopeRow, StorageCatalog, TrashKind, TrashRow, now
from toft.storage.moves import DATA, ORIGIN, TRASH
from toft.storage.scopes import (
    CLOSE_HINT,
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
    named_folder,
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
    row, src, report = _to_go(cat, tenant, scope, relative, who)
    try:
        report["bytes"] = tree_size(src)
    except OSError as exc:  # no right to a folder in it, or the disk fails: nor could gc empty it
        raise unreadable(scope, exc) from None
    if dry_run:
        return {**report, "dry_run": True}
    trash_id = new_id()
    slot = temp_folders.made(tenant, TRASH) / trash_id
    slot.mkdir()
    origin = {k: report[k] for k in ("scope", "path", "kind")}
    place = slot.os_path_to_write()
    write_atomic(place / ORIGIN, json.dumps(origin).encode())

    def go() -> None:
        try:
            when_let_go(lambda: os.rename(src, place / DATA))
        except OSError as exc:
            what = f"scope {scope!r}" if relative is None else "the path"
            raise move_error(exc, what) from exc

    try:
        with moves.moving(cat, tenant) as mover:
            row, src, known = _to_go(cat, tenant, scope, relative, who)  # nobody moves it now
            report |= known
            entry = TrashRow(
                id=trash_id,
                scope=scope,
                relative_path=report["path"],
                kind=report["kind"],
                # only the dataset module trashes inside a lake, and that is a table
                lake_table=int(relative is not None and row.is_lake),
                deleted_at=now(),
                bytes=report["bytes"],
                snapshot=json.dumps(row.report()),
            )
            move = moves.Move(moves.What.TRASH, entry, row if relative is None else None)
            if os.path.lexists(src):
                mover.make(move, go)
            else:  # a scope whose folder is gone: its row goes
                move.write(cat)
    except BaseException:
        moves.tidy(tenant, trash_id)
        raise
    return {"trash_id": trash_id, **report, "restore": f"toft storage restore {trash_id}"}


def _to_go(
    cat: StorageCatalog, tenant: TenantContext, scope: str, relative: str | None, who: Requester
) -> tuple[ScopeRow, Path, dict[str, Any]]:
    """What goes to the trash: its scope's row, where it is, and what the report says of it. All
    that is refused about it is refused here."""
    row = find_scope(cat, validate_scope_name(scope))
    refuse_temp(row, "trashing")
    if relative is None:
        refuse_whole(row, who, "trash")
        src = folder_to_change(tenant, scope, who, "trashing a scope")
        return row, src, {"scope": scope, "kind": TrashKind.SCOPE, "path": None}
    refuse_non_owner(row, who, "trashing a path")
    parts = relative_parts(relative)
    if not parts:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "the path is the scope's own folder",
            f"Leave out the path to trash the whole scope: toft storage trash {scope}",
        )
    # the folder holding it is resolved and checked; the entry itself is not followed: a link at
    # its name goes, never what it leads to. In the runtimes folder only the runtimes module gets
    # a path to write (`runtimes remove`), whoever got past above.
    holder = scoped(
        tenant, row, "/".join(parts[:-1]), writable=True, runtime_writer=who
    ).os_path_to_write()
    src = holder / parts[-1]
    if not os.path.lexists(src):
        raise file_not_found(holder, parts[-1], scope)
    return row, src, {"scope": scope, "kind": _kind(src), "path": "/".join(parts)}


def _kind(path: os.PathLike[str]) -> TrashKind:
    """What `path` is, a link (or junction) as itself, never what it leads to."""
    if os.path.islink(path) or os.path.isjunction(path):
        return TrashKind.LINK
    return TrashKind.FOLDER if os.path.isdir(path) else TrashKind.FILE


# -- restore ---------------------------------------------------------------------------------

TRASH_ID = re.compile(r"^[0-9A-Za-z]{26}$")  # an id is a name, never a path
DELETING = ".deleting"  # a slot gc is emptying: never restored
LIST_ALL = "toft storage trash"  # with no scope, it lists what is there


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
    whose level its scope must still hold (`allow` lets stricter data through once). Its slot is
    the caller's to tidy, once the artifact is in step."""
    item = _item(cat, tenant, trash_id)
    if as_ is not None:
        _check_as(as_)
    data = _data(tenant, item)
    row: ScopeRow | None = None
    if item.kind == TrashKind.SCOPE:
        report = _restore_scope(cat, tenant, item, data, as_, who)
        row = find_scope(cat, report["scope"])
    else:
        report = _restore_path(cat, tenant, item, data, as_, who, allow)
    return {"trash_id": item.id, "kind": str(item.kind), **report}, row


def _item(cat: StorageCatalog, tenant: TenantContext, trash_id: str) -> TrashRow:
    """Trash item `trash_id`'s row: TRASH_NOT_FOUND, with the closest id, when there is none
    or gc is emptying it."""
    found = cat.trash_item(trash_id.upper()) if TRASH_ID.fullmatch(trash_id) else None
    if found is None:
        ids = [r.id for r in cat.trash_items()]
        raise not_in_trash(difflib.get_close_matches(trash_id.upper(), ids, n=1))
    holder = temp_folders.folder(tenant, TRASH)
    if holder is not None and (holder / f"{found.id}{DELETING}").lexists():
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "TRASH_NOT_FOUND",
            f"trash item {found.id} is being emptied by gc",
            f"It can't be restored any more; see what the trash holds: {LIST_ALL}",
        )
    return found


def not_in_trash(near: list[str] | None = None) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "TRASH_NOT_FOUND",
        "no such item in the trash",
        (f"Did you mean `{near[0]}`? " if near else "")
        + f"See what the trash holds: {LIST_ALL} (gc may have emptied it)",
    )


def _data(tenant: TenantContext, item: TrashRow) -> ScopedPath:
    """Where trash item `item` lies, through the checked trash folder: a trash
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
    return data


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


@dataclass(frozen=True)
class Standing:
    """What has the place of a trashed entry now: the scope of its name, by when it was made, or
    the file, folder or link there, by when it last changed. Only a file says its size: a folder's
    takes as long as it has files."""

    kind: TrashKind
    at: str
    bytes: int | None = None

    def __str__(self) -> str:
        """`a file of 96.0 KiB, changed 2026-11-03 16:20`, in local time."""
        size = f" of {human_size(self.bytes)}" if self.bytes is not None else ""
        done = "made" if self.kind == TrashKind.SCOPE else "changed"
        when = datetime.fromisoformat(self.at).astimezone()
        return f"a {self.kind}{size}, {done} {when:%Y-%m-%d %H:%M}"


def _standing(path: os.PathLike[str] | str) -> Standing:
    kind, found = _kind(path), os.lstat(path)  # type: ignore[arg-type]
    at = datetime.fromtimestamp(found.st_mtime, UTC).isoformat(timespec="seconds")
    return Standing(kind, at, found.st_size if kind == TrashKind.FILE else None)


def _scope_standing(cat: StorageCatalog, files: Path, name: str) -> Standing:
    """What `taken` found at scope `name`'s place."""
    row = cat.scope(name)
    if row is not None:
        return Standing(TrashKind.SCOPE, row.created_at)
    return _standing(named_folder(files, name))


def _conflict(trash_id: str, what: str, there: Standing, free: list[str]) -> HandlerError:
    fix = f"toft storage restore {trash_id} --as {free[0]}" if free else "--as NAME"
    return HandlerError(
        ErrorCategory.CONFLICT,
        "RESTORE_CONFLICT",
        f"{what} is taken again, by {there}",
        f"Restore it under a free name: {fix}; or move what is there away first.",
    )


def _place_of_scope(
    cat: StorageCatalog, tenant: TenantContext, item: TrashRow, as_: str | None, who: Requester
) -> tuple[ScopeRow, str | None]:
    """The row that trashed scope `item` comes back with, and what is another than it was, for
    the user. A runtime or the store comes back only for the runtimes module, and only at its own
    shape; any scope goes back only where the placement guard takes it and nothing is."""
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
        raise _scope_conflict(cat, tenant, item, new, who, _scope_standing(cat, files, new))
    note = None
    alias = old.alias
    if alias is not None and cat.alias_user(alias) is not None:
        alias = free_names(alias, lambda a: cat.alias_user(a) is not None, 1)[0]
        note = f"the alias {old.alias!r} is taken, so the lake's alias is now {alias!r}"
    return dataclasses.replace(old, name=new, alias=alias, updated_at=now()), note


def _scope_conflict(
    cat: StorageCatalog,
    tenant: TenantContext,
    item: TrashRow,
    new: str,
    who: Requester,
    there: Standing,
) -> HandlerError:
    kind = ScopeRow(**json.loads(item.snapshot or "{}")).kind
    free = free_places(cat, tenant.files_root, new, who, kind=kind)
    return _conflict(item.id, f"scope {new!r}", there, [f.rpartition("/")[2] for f in free])


def _restore_scope(
    cat: StorageCatalog,
    tenant: TenantContext,
    item: TrashRow,
    data: ScopedPath,
    as_: str | None,
    who: Requester,
) -> dict[str, Any]:
    """A whole scope back, its row first, then its folder, or neither."""
    files = tenant.files_root
    made: list[Path] = []

    def go() -> None:
        try:
            when_let_go(lambda: os.rename(Path(data.os_path_itself()), dst))
        except OSError as exc:
            if os.path.lexists(dst):  # another program made it a moment ago
                there = _standing(dst)
                raise _scope_conflict(cat, tenant, item, row.name, who, there) from exc
            raise move_error(exc, f"scope {row.name!r}") from exc

    try:
        with moves.moving(cat, tenant) as mover:  # no other restore, and no new scope, until then
            _item(cat, tenant, item.id)
            row, note = _place_of_scope(cat, tenant, item, as_, who)
            dst = folder_to_change(tenant, row.name, who, "restoring a scope")
            made = make_folders(files, dst.parent) if dst.parent != files else []
            move = moves.Move(moves.What.RESTORE, item, row)
            if data.lexists():
                mover.make(move, go)
            else:  # it had no folder when it was trashed
                move.write(cat)
                made += make_folders(files, dst)
            if row.is_lake:
                write_lake_toml(tenant, row)
    except BaseException:
        undo_folders(made)
        raise
    report: dict[str, Any] = {"scope": row.name, "path": None}
    if note:
        report["note"] = note
    return report


def _place_of_path(
    cat: StorageCatalog,
    tenant: TenantContext,
    item: TrashRow,
    as_: str | None,
    who: Requester,
    allow: Classification | None,
) -> tuple[ScopedPath, dict[str, str] | None]:
    """Where `item`, a file, folder or link, goes back into its scope, and the level that `allow`
    let through, by the gate and the level rule a write takes there: a lake's table only by the
    dataset module, and only into a lake; never into a runtime or the store, a temp scope or a
    module's scope but its own."""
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
    return path, level_check(row, was, allow)


def _restore_path(
    cat: StorageCatalog,
    tenant: TenantContext,
    item: TrashRow,
    data: ScopedPath,
    as_: str | None,
    who: Requester,
    allow: Classification | None,
) -> dict[str, Any]:
    """A file, folder or link back into its scope, only where nothing is: also not what another
    restore, or another program, put there a moment ago."""

    def conflict() -> HandlerError:
        there = _standing(path.os_path_itself())
        return _conflict(item.id, f"{path.scope}:{path.relative}", there, free_beside(path, 1))

    with moves.moving(cat, tenant) as mover:  # no other restore until it is in its place
        _item(cat, tenant, item.id)
        path, override = _place_of_path(cat, tenant, item, as_, who, allow)
        if not data.lexists():
            raise _no_data(item.id)
        refuse_file_on_the_way(path)
        move = moves.Move(moves.What.RESTORE, item, to=path.relative)
        try:
            mover.make(move, lambda: written(path, lambda p: p.create_from(data.os_path_itself())))
        except OSError as exc:
            raise move_error(exc, "the item") from exc
        except HandlerError as exc:
            if exc.code == "FILE_EXISTS" and path.lexists():
                raise conflict() from exc
            raise
    report: dict[str, Any] = {"scope": path.scope, "path": path.relative}
    if override:
        report["classification_override"] = override
    return report


def _gone(cat: StorageCatalog, item: TrashRow, code: str, what: str) -> HandlerError:
    if (now := _renamed(cat, item)) is not None:
        group, _, last = item.scope.rpartition("/")
        beside = now.name.rpartition("/")[0] == group
        way = (
            f"toft storage rename {now.name} {last}" if beside else "toft storage move, and rename"
        )
        return HandlerError(
            ErrorCategory.NOT_FOUND,
            code,
            f"the {what} {item.scope} it came from is called {now.name} now",
            f"An entry goes back to the name it came from: give the {what} that one again ({way}), "
            f"restore this, and call it {now.name} once more.",
        )
    first = _its_scope(cat, item)
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        code,
        f"the {what} {item.scope} it came from is gone",
        f"It is in the trash too. Restore the {what} first: toft storage restore {first}; then "
        f"this: toft {'dataset' if item.lake_table else 'storage'} restore {item.id}"
        if first is not None
        else f"Create the {what} again (toft storage create {item.scope}), then restore this.",
    )


def _renamed(cat: StorageCatalog, item: TrashRow) -> ScopeRow | None:
    """The very scope that `item` came from, when it is there under another name: renamed since, or
    restored under one."""
    row = cat.scope_with_id(_scope_id(item) or "")
    return row if row is not None and row.name != item.scope else None


def _its_scope(cat: StorageCatalog, item: TrashRow) -> str | None:
    """The trash id of the scope that `item` came from, when that is in the trash too: the very
    scope, by its id, or else the last one of its name."""
    scopes = [r for r in cat.trash_items() if r.kind == TrashKind.SCOPE and r.id != item.id]
    very = [r.id for r in scopes if _scope_id(r) == _scope_id(item)]
    named = [r.id for r in scopes if r.scope == item.scope]
    return next(iter([*very, *reversed(named)]), None)


def place(
    cat: StorageCatalog, tenant: TenantContext, trash_id: str, who: Requester
) -> dict[str, Any]:
    """What helps where `restore` of trash entry `trash_id` is refused: a free last name, when its
    own is taken and another is of use, and the trash id of its scope, when that has to come back
    first. A look only: `restore` tests all of it again."""
    item = _item(cat, tenant, trash_id)
    free: list[str] = []
    first: str | None = None
    row = cat.scope(item.scope)
    if item.kind == TrashKind.SCOPE:
        files, old = tenant.files_root, ScopeRow(**json.loads(item.snapshot or "{}"))
        # the very scope, which a backup brought back, is there once under whatever name
        if cat.scope_with_id(old.id) is None and taken(cat, files, item.scope):
            places = free_places(cat, files, item.scope, who, kind=old.kind)
            free = [name.rpartition("/")[2] for name in places]
    elif row is None:  # one that is there under another name is no scope to restore first
        first = _its_scope(cat, item) if _renamed(cat, item) is None else None
    else:
        path = scoped(tenant, row, item.relative_path or "", writable=False)
        if path.lexists() and not item.lake_table:  # a table keeps its name
            free = free_beside(path, 1)
    return {
        "trash_id": item.id,
        "free": free[0] if free else None,
        "scope_trash_id": first,
    }


# -- gc ------------------------------------------------------------------------------------


def _kept_for(row: TrashRow, keeps: timedelta, moment: datetime) -> timedelta:
    """How long `row` is still kept at `moment` by a trash that keeps things for `keeps`: gc takes
    it once that is nothing, and `trash_list` counts its days."""
    return datetime.fromisoformat(row.deleted_at) + keeps - moment.replace(microsecond=0)


def gc(
    cat: StorageCatalog,
    tenant: TenantContext,
    older_than: timedelta,
    given: str,
    dry_run: bool,
    only: Collection[str] | None = None,
) -> tuple[dict[str, Any], list[Issue]]:
    """Empty what went to the trash `older_than` ago or before (`given` as the caller said
    it), and with `only` nothing but the entries with these ids, whatever came in since they were
    listed; with `dry_run`, only list it with its sizes. Each slot is renamed `<id>.deleting`,
    its row dropped, then its files removed through the guarded delete; a slot another
    program holds a file in stays, with a warning, and what stays of one that was taken out goes
    with the next gc. `emptied` are those that are wholly gone, and `total_bytes` theirs."""
    moment = ages.now()
    rows = cat.trash_items()
    wanted = {r.id for r in rows} if only is None else {i.upper() for i in only}
    items = [
        _listed(r, moment)
        for r in rows
        if r.id in wanted and _kept_for(r, older_than, moment) <= timedelta()
    ]
    # of the ids given: restored or emptied since, or not old enough
    skipped = 0 if only is None else len(wanted) - len(items)
    report: dict[str, Any] = {"older_than": given, "skipped": skipped}
    issues = [] if only is None else _left_out(rows, wanted, skipped, given)
    if dry_run:
        total = sum(i["bytes"] for i in items)
        return {**report, "items": items, "total_bytes": total, "size": human_size(total),
                "dry_run": True}, issues  # fmt: skip
    holder = temp_folders.folder(tenant, TRASH)
    if holder is not None:
        others = {r.id for r in rows} - wanted
        for name in sorted(os.listdir(holder.os_path_to_read())):  # an earlier gc stopped
            if name.endswith(DELETING) and name.removesuffix(DELETING) not in others:
                _remove(holder, name, issues)
    emptied: list[dict[str, Any]] = []
    taken = 0
    for at, item in enumerate(items):
        entry = item["trash_id"]
        try:
            ours = _doomed(cat, holder, entry)
        except OSError as exc:
            issues.append(_stayed(entry, exc))
            continue
        except HandlerError as exc:
            if not taken:
                raise
            what = f"what was left ({len(items) - at}) stayed in the trash: {exc.message}"
            issues.append(Issue("TRASH_NOT_EMPTIED", what, exc.hint, exc.category))
            break
        if not ours:
            report["skipped"] += 1
            continue
        taken += 1
        if holder is None or _remove(holder, f"{entry}{DELETING}", issues):
            emptied.append(item)
    total = sum(i["bytes"] for i in emptied)
    return {**report, "emptied": emptied, "total_bytes": total, "size": human_size(total),
            "dry_run": False}, issues  # fmt: skip


CLOSE = 0.85  # how alike two ids are of which one is the other with a slip: three letters or so


def _left_out(rows: Sequence[TrashRow], wanted: set[str], skipped: int, given: str) -> list[Issue]:
    """Why gc leaves `skipped` of the ids it was given: nothing in the trash has them, or it went
    there too short a time ago. The closest id is that of a slip alone, with what it is: whoever
    takes the hint deletes that for good."""
    held = {r.id: r for r in rows}
    unknown = sorted(wanted - held.keys())
    issues = []
    if unknown:
        what = (
            "nothing in the trash has the id given"
            if len(wanted) == 1
            else f"nothing in the trash has {len(unknown)} of the {len(wanted)} ids given"
        )
        others = [i for i in held if i not in wanted]
        near = [n for i in unknown for n in difflib.get_close_matches(i, others, n=1, cutoff=CLOSE)]
        meant = f"Did you mean `{near[0]}` ({_place_of(held[near[0]])})? " if near else ""
        fix = f"{meant}See what the trash holds: {LIST_ALL}"
        issues.append(Issue("TRASH_NOT_FOUND", what, fix, ErrorCategory.NOT_FOUND))
    if kept := skipped - len(unknown):
        what = f"{kept} {'entry' if kept == 1 else 'entries'} given went to the trash after that"
        fix = (
            f"This takes what is {given} old, and leaves the rest. For all of them: --older-than 0s"
        )
        issues.append(Issue("TRASH_KEPT", what, fix, ErrorCategory.CONFLICT))
    return issues


def _place_of(row: TrashRow) -> str:
    return f"{row.scope} {row.relative_path}" if row.relative_path else row.scope


def _doomed(cat: StorageCatalog, holder: ScopedPath | None, entry: str) -> bool:
    """Take `entry` out of the trash: its slot renamed `<id>.deleting`, and its row dropped, both
    or neither. False when it is not there any more: restored, or taken by another gc."""
    with cat.transaction():  # a restore, or another gc, has it or this one, never two
        if cat.trash_item(entry) is None:
            return False
        cat.untrashed(entry)
        if holder is not None and (holder / entry).lexists():
            place = holder.os_path_to_write()
            doomed = Path(place, f"{entry}{DELETING}")
            when_let_go(lambda: os.rename(Path(place, entry), doomed))
    return True


def _stayed(entry: str, exc: OSError) -> Issue:
    why = busy_error(exc, f"trash item {entry}") or HandlerError(
        ErrorCategory.RESOURCE,
        "TRASH_NOT_EMPTIED",
        f"trash item {entry} stayed in the trash ({exc.strerror or type(exc).__name__})",
        "Nothing of it was deleted; the next toft storage gc tries again.",
    )
    return Issue("TRASH_NOT_EMPTIED", why.message, why.hint, why.category)


def _remove(holder: ScopedPath, name: str, issues: list[Issue]) -> bool:
    """Remove `name` in the trash through the guarded delete: whether all of it went. One that
    stays is a warning, and the next gc tries again."""
    try:
        remove_tree(holder, name)
    except (OSError, HandlerError) as exc:
        first = ""
        if isinstance(exc, HandlerError):
            why, first = exc.message, f"{exc.hint} " if exc.hint else ""
        elif held_open(exc):
            why, first = "open in another program", f"{CLOSE_HINT}. "
        else:
            why = exc.strerror or type(exc).__name__
        issues.append(
            Issue(
                "TRASH_NOT_EMPTIED",
                f"part of trash item {name.removesuffix(DELETING)} is on the disk yet ({why})",
                f"{first}The next toft storage gc removes the rest.".lstrip(),
                ErrorCategory.RESOURCE,
            )
        )
        return False
    return True


def trash_list(cat: StorageCatalog, keeps: timedelta) -> list[dict[str, Any]]:
    """Every entry of the trash, oldest first, as gc lists one; whether it is a dropped lake table,
    and the alias of its lake; the id of the scope it is, or was in, as a name can be used again;
    the days until a gc of what is older than `keeps` takes it, a day that has begun among them,
    none once it would; and the module whose `restore` brings it back for the user."""
    moment = ages.now()
    items = []
    for r in cat.trash_items():
        was = json.loads(r.snapshot or "{}")  # its scope's row, as it was
        items.append(
            {
                **_listed(r, moment),
                "lake_table": bool(r.lake_table),
                "lake": was.get("alias") if r.lake_table else None,
                "scope_id": was.get("id"),
                "days_left": max(0, math.ceil(_kept_for(r, keeps, moment) / timedelta(days=1))),
                "restored_by": _restored_by(r, was),
            }
        )
    return items


def _restored_by(row: TrashRow, was: Mapping[str, Any]) -> str | None:
    """`dataset` for a table of a lake, `storage` for the user's own and for a whole lake; None
    for what is a module's, or a runtime's, and only that module brings back."""
    if row.lake_table:
        return LAKE_OWNER
    return None if was.get("owner") is not None and was.get("kind") != "lake" else "storage"


def holds_scope(cat: StorageCatalog, scope_id: str) -> bool:
    """Whether the whole scope with that id is in the trash."""
    return any(r.kind == TrashKind.SCOPE and _scope_id(r) == scope_id for r in cat.trash_items())


def whereabouts(cat: StorageCatalog, keeps: timedelta) -> dict[str, Whereabouts]:
    """Where each thing in the trash is, which keeps things for `keeps`: by the id of its entry, and
    a whole scope by its own id and its name too, a lake by `lake:ALIAS`, and anything in a scope by
    `SCOPE/PATH`. Of two that had one name, the newer."""
    held: dict[str, Whereabouts] = {}
    for row in cat.trash_items():  # oldest first
        until = stamp(datetime.fromisoformat(row.deleted_at) + keeps)
        was = json.loads(row.snapshot or "{}")
        back = _restored_by(row, was)
        restore = None if back is None else f"toft {back} restore {row.id}"
        keys = [row.id]
        if row.kind == TrashKind.SCOPE:
            keys += [row.scope, was.get("id", "")]
            keys += [f"lake:{was['alias']}"] if was.get("alias") else []
        else:
            keys.append(f"{row.scope}/{row.relative_path}")
        held |= dict.fromkeys(keys, Whereabouts(Where.TRASH, until, restore))
    return held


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
