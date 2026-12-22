"""Temp scopes: one folder per call that needs scratch space, `temp/scopes/<id>/`, made and
thrown away by storage's hidden, child-only operations (the design, "Temp scopes").

Each temp scope belongs to the module it was made for and the session that made it, which
holds its session lock (`temp_locks`) until storage shuts down with it. One thing changes
its session: a job outlives the kernel that started it, and the session that finishes it once
both are gone takes its temp scope over (`take_over`), to move what it staged. A row is written
before its folder and deleted after it, so a crash leaves a row for the sweep
(`temp_sweep`), never a folder nobody knows about. Everything is deleted through scoped paths
(`tree`). A folder the OS will not delete yet (a file still open on Windows) keeps its row,
marked `discard_failed` with the problem (`temp_problems`), for the next sweep;
`storage.doctor` lists it with the fix.
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.storage import temp_folders, temp_locks, tree
from toft.storage.catalog import ScopeRow, StorageCatalog, TempRow, now
from toft.storage.scopes import temp_managed, tree_size, validate_text
from toft.storage.temp_folders import NAME, SCOPES, checked, folder_of
from toft.storage.temp_problems import BAD_NAME, problem_of
from toft.storage.tree import NO_LIMIT, Deadline

OWNER = "storage"  # the only module that changes a temp scope's row or removes its folder


def not_this_session(message: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "SESSION_MISMATCH",
        message,
        "A session makes, discards and sweeps only its own temp scopes: pass its "
        "Dispatcher's session_id. Another session's go at a sweep once it has ended.",
    )


def refuse_other_module(row: TempRow, caller: str | None) -> None:
    """SCOPE_OWNED for any module but the one temp scope `row` was made for."""
    if row.made_for != caller:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "SCOPE_OWNED",
            f"temp scope {row.name} was made for the {row.made_for} module",
            "Only the module a temp scope was made for uses or discards it; the session's "
            "sweep removes the rest.",
        )


def check_use(row: TempRow, caller: str | None, session: str) -> None:
    """Refuse temp scope `row` to anyone but the module it was made for, in its session."""
    refuse_other_module(row, caller)
    if row.session_id != session:
        raise not_this_session(f"temp scope {row.name} belongs to another session")


def create(
    cat: StorageCatalog, tenant: TenantContext, purpose: str, session: str, made_for: str
) -> tuple[dict[str, Any], ScopedPath]:
    """A new temp scope for module `made_for` in `session`, and a path to write in it. Its row
    comes first, so a crash leaves a row to sweep, never a folder nobody knows about."""
    validate_text(purpose, "purpose")
    ident = new_id()
    name, moment = ident.lower(), now()
    row = ScopeRow(
        id=ident, name=name, kind="temp", status="open", alias=None, classification=None,
        purpose=purpose, owner=OWNER, created_at=moment, updated_at=moment,
    )  # fmt: skip
    cat.add_temp(row, made_for, session)
    try:
        temp_folders.made(tenant, SCOPES).joinpath(name).mkdir()
        folder = checked(tenant, tenant.temp / SCOPES / name, f"{SCOPES}/{name}")
    except (OSError, HandlerError) as exc:
        cat.removed(name)
        why = exc.code if isinstance(exc, HandlerError) else type(exc).__name__
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "TEMP_NOT_CREATED",
            f"the call's temp scope was not created ({why})",
            f"Check free disk space and the permissions of {tenant.temp}, and that no link "
            "or junction replaced a folder in it; then run the call again.",
        ) from None
    report = {"scope": name, "path": str(folder)}
    return report, ScopedPath(scope=name, folder=folder, writable=True)


def scoped(
    tenant: TenantContext, row: TempRow, relative: str, *, writable: bool
) -> tuple[ScopedPath, Path]:
    """A path to `relative` in temp scope `row`, for the module it was made for, and the temp
    scope's folder (checked)."""
    folder = folder_of(tenant, row.name)
    if folder is None:
        raise temp_managed(repr(row.name), "using")
    folder = checked(tenant, folder, f"{SCOPES}/{row.name}")
    return ScopedPath(scope=row.name, folder=folder, relative=relative, writable=writable), folder


def discard(
    cat: StorageCatalog, tenant: TenantContext, row: TempRow, deadline: Deadline = NO_LIMIT
) -> str | None:
    """Delete a temp scope's folder, then its row; None once both are gone. A folder that
    stays keeps the row, marked `discard_failed` with the problem, which comes back (its
    warning is `temp_problems.not_removed`). Past `deadline` it stops (`tree.OutOfTime`)
    and leaves the row as it was, for the next sweep."""
    if not NAME.fullmatch(row.name):  # never a path: only toft names temp scopes
        cat.discard_failed(row.name, BAD_NAME)
        return BAD_NAME
    try:
        holder = temp_folders.folder(tenant, SCOPES)
        if holder is not None:
            tree.remove_tree(holder, row.name, deadline)
    except (OSError, HandlerError) as exc:
        problem = problem_of(exc)
        cat.discard_failed(row.name, problem)
        return problem
    cat.removed(row.name)
    return None


def take_over(cat: StorageCatalog, tenant: TenantContext, row: TempRow, session: str) -> bool:
    """Make temp scope `row` the scope of `session`, whose lock the caller holds; False when
    it is gone. The session it belongs to must be gone (SESSION_LIVE, and nothing changed):
    its lock is held as the row changes hands, so a sweep never discards it meanwhile, and of
    two sessions at once the second finds it the first one's."""
    now_owned: TempRow | None = row
    while now_owned is not None and now_owned.session_id != session:
        owner = now_owned.session_id
        hand = functools.partial(cat.hand_temp, row.name, owner, session)
        if not temp_locks.while_gone(tenant, owner, hand):
            raise temp_locks.session_live(tenant, str(owner))
        now_owned = cat.temp(row.name)  # this session's now, or who had it meanwhile
    return now_owned is not None


def show(tenant: TenantContext, scope: ScopeRow, row: TempRow, size: bool) -> dict[str, Any]:
    """What `storage.show` says of temp scope `row`: its row, the module it was made for,
    its session and its discard, and its folder."""
    folder = folder_of(tenant, row.name)
    report: dict[str, Any] = {
        **scope.report(),
        "made_for": row.made_for,
        "session_id": row.session_id,
        "discard_failed": row.discard_failed,
        "discard_problem": row.discard_problem,
        "scoped_path": f"{row.name}:",
        "path": None if folder is None else str(folder),
    }
    if size:
        inside = None if folder is None else checked(tenant, folder, f"{SCOPES}/{row.name}")
        report["bytes"] = 0 if inside is None else tree_size(inside)
    return report
