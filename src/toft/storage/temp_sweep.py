"""The sweep: a session discards the temp scopes of every session that is gone (ended or
crashed), and its own when it closes. A session is gone when nobody holds its lock
(`temp_locks`): this process skips its own open sessions, and a lock another process holds
fails to take. It never decides by a process id.

It also removes what no row owns: anything in `temp/scopes/` without a row, by any name (a
row is written before its folder and deleted after it, so nothing will claim it; toft puts
nothing else there), each through the guarded delete, a link as a link; the lock files of
sessions that ended with nothing left, and `temp/inline/`, where earlier versions kept a
call's files."""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.locks import drop
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.storage import temp_folders, temp_locks, tree
from toft.storage.catalog import StorageCatalog, TempRow
from toft.storage.temp import discard
from toft.storage.temp_folders import INLINE, SCOPES, SESSION, SESSIONS
from toft.storage.temp_problems import NOT_REMOVED, leftover_not_removed, not_removed, problem_of


@dataclass
class Swept:
    """What a sweep did: the temp scopes it discarded and those it left, how many gone
    sessions it took, and a warning for each thing that stayed."""

    discarded: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)
    sessions_gone: int = 0
    issues: list[Issue] = field(default_factory=list)

    def report(self) -> dict[str, Any]:
        return {"discarded": self.discarded, "left": self.left, "sessions_gone": self.sessions_gone}

    def discard(self, cat: StorageCatalog, tenant: TenantContext, rows: Iterable[TempRow]) -> None:
        for row in rows:
            problem = discard(cat, tenant, row)
            if problem is None:
                self.discarded.append(row.name)
            else:
                self.left.append(row.name)
                self.issues.append(not_removed(tenant, row, problem))


def sweep(tenant: TenantContext, session: str, closing: bool) -> Swept:
    """Discard the temp scopes of sessions that are gone, and `session`'s own when it is
    closing; then remove what no row owns."""
    swept = Swept()
    owners = _sweep_rows(tenant, session, closing, swept)
    _remove_free_locks(tenant, owners | {session})
    swept.issues += _remove_leftovers(tenant)
    return swept


def _sweep_rows(tenant: TenantContext, session: str, closing: bool, swept: Swept) -> set[str]:
    """Sweep each session's temp scopes; the sessions that have any."""
    catalog = StorageCatalog.existing(tenant)  # none yet: no temp scope was ever made
    if catalog is None:
        return set()
    with catalog as cat:
        groups: dict[str, list[TempRow]] = {}
        for row in cat.temps():
            groups.setdefault(row.session_id or "", []).append(row)
        for owner, rows in groups.items():
            if owner == session:
                if closing:
                    swept.discard(cat, tenant, rows)
            else:
                _sweep_other(cat, tenant, owner, rows, swept)
    return set(groups)


def _sweep_other(
    cat: StorageCatalog, tenant: TenantContext, owner: str, rows: list[TempRow], swept: Swept
) -> None:
    """Discard another session's temp scopes when it is gone, holding its lock meanwhile."""
    if not SESSION.fullmatch(owner):  # no session can hold it: nobody comes back
        swept.discard(cat, tenant, rows)
        return
    path = temp_locks.lock_path(tenant, owner)
    if temp_locks.held_here(path):
        return
    handle = temp_locks.take_free(tenant, path)
    if handle is None:  # open in another process
        return
    swept.sessions_gone += 1
    try:
        swept.discard(cat, tenant, rows)
    finally:
        drop(handle, path)


def _remove_free_locks(tenant: TenantContext, known: set[str]) -> None:
    """The lock files of sessions that ended with no temp scope left, removed when free."""
    folder = temp_folders.folder(tenant, SESSIONS)
    if folder is None:
        return
    for found in sorted(Path(folder.os_path_to_read()).glob("*.lock")):
        path = tenant.temp / SESSIONS / found.name
        if path.stem in known or not SESSION.fullmatch(path.stem) or temp_locks.held_here(path):
            continue
        handle = temp_locks.take_free(tenant, path)
        if handle is not None:
            drop(handle, path)


def _remove_leftovers(tenant: TenantContext) -> list[Issue]:
    """What no row owns: anything in `temp/scopes/` without a row, and `temp/inline/`. The
    rows are read after the folder is listed: a row is written before its folder and deleted
    after it, so what is listed first and then found without a row is nobody's."""
    issues: list[Issue] = []
    try:
        root = temp_folders.folder(tenant, SCOPES)
    except HandlerError as exc:  # it leads elsewhere: nothing is removed through it
        root = None
        link = temp_folders.link_on_the_way(tenant, SCOPES)
        message = f"nothing in temp/{SCOPES} was removed ({exc.code}): {exc.message}"
        hint = exc.hint if link is None else temp_folders.remove_link(link)
        issues.append(Issue(NOT_REMOVED, message, hint))
    if root is not None:
        for name in _unowned(tenant, root):
            issues += _removed_or_issue(root, name, f"{SCOPES}/{name}")
    top = temp_folders.folder(tenant)
    if top is not None and os.path.lexists(tenant.temp / INLINE):
        issues += _removed_or_issue(top, INLINE, INLINE)
    return issues


def _unowned(tenant: TenantContext, root: ScopedPath) -> list[str]:
    """What is in `temp/scopes/` that no row owns, by any name, listed before the rows are
    read."""
    listed = sorted(os.listdir(root.os_path_to_read()))
    if not listed:
        return []
    catalog = StorageCatalog.existing(tenant)
    if catalog is None:
        return listed
    with catalog as cat:
        return temp_folders.unowned(listed, (row.name for row in cat.temps()))


def _removed_or_issue(holder: ScopedPath, name: str, where: str) -> list[Issue]:
    try:
        tree.remove_tree(holder, name)
    except (OSError, HandlerError) as exc:
        return [leftover_not_removed(where, problem_of(exc))]
    return []
