"""The trash: a whole scope, or a path in one, moved to the tenant's `temp/trash/<id>/data`
with a row in the trash table, and `origin.json` beside it saying where it came from, so an
item with no row is still found. A whole scope's row goes with it (`snapshot`), for restore."""

from __future__ import annotations

import contextlib
import difflib
import json
import os
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.paths import write_atomic
from toft.core.scoped_paths import relative_parts
from toft.core.tenant import TenantContext
from toft.storage.catalog import StorageCatalog, TrashKind, TrashRow, now
from toft.storage.scopes import (
    Requester,
    find_scope,
    folder_to_change,
    move_error,
    refuse_non_owner,
    refuse_temp,
    refuse_whole,
    scoped,
    tree_size,
    validate_scope_name,
)

ORIGIN = "origin.json"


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
        snapshot: str | None = json.dumps(row.report())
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
            raise _not_found(holder, parts[-1], scope)
        kind = _kind(src)
        report = {"scope": scope, "kind": kind, "path": "/".join(parts)}
        snapshot = None
    report["bytes"] = tree_size(src)
    if dry_run:
        return {**report, "dry_run": True}
    trash_id = new_id()
    slot = tenant.temp / "trash" / trash_id
    os.makedirs(slot, mode=0o700)
    data = slot / "data"
    origin = {k: report[k] for k in ("scope", "path", "kind")}
    write_atomic(slot / ORIGIN, json.dumps(origin).encode())
    moved = False
    try:
        with cat.transaction():
            cat.trashed(
                TrashRow(
                    id=trash_id,
                    scope=scope,
                    relative_path=report["path"],
                    kind=report["kind"],
                    lake_table=0,
                    deleted_at=now(),
                    bytes=report["bytes"],
                    snapshot=snapshot,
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
        with contextlib.suppress(OSError):
            slot.rmdir()
        raise
    return {"trash_id": trash_id, **report}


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


def _not_found(folder: os.PathLike[str], name: str, scope: str) -> HandlerError:
    near: list[str] = []
    with contextlib.suppress(OSError):
        near = difflib.get_close_matches(name, os.listdir(folder), n=1)
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "FILE_NOT_FOUND",
        f"no such file or folder in scope {scope!r}",
        (f"Did you mean `{near[0]}`? " if near else "")
        + f"See what it holds in its folder: toft storage show {scope}",
    )
