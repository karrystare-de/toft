"""The sweep: a session discards the temp scopes of every session that is gone (ended or
crashed), and its own when it closes. A session is gone when nobody holds its lock
(`temp_locks`): this process skips its own open sessions, and a lock another process holds
fails to take. It never decides by a process id.

The sweep when a session opens stops after about a second (`OPEN_BUDGET_S`), between two
deletions, so a big temp scope never holds up a session's start: the rest waits, its rows as
they were, for the next sweep, and `temp/backlog` says when that happened until a sweep
finishes. The sweep when a session closes has no limit.

It also removes what no row owns: anything in `temp/scopes/` without a row, by any name (a
row is written before its folder and deleted after it, so nothing will claim it; toft puts
nothing else there), each through the guarded delete, a link as a link; the lock files of
sessions that ended with nothing left, and `temp/inline/`, where earlier versions kept a
call's files.

Every sweep keeps the temp scopes of the jobs still running (`keep`: the sessions catalog
lists them), whatever session made them: a job outlives the kernel that started it.

Finishing a session that is gone (`finish`, for the sessions module) discards its temp scopes
the same way, with no time limit, while the finisher holds its lock (`temp_locks.claim`); a
session whose lock is held is open or being finished, and is SESSION_LIVE."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.locks import drop
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.storage import temp_folders, temp_locks, tree
from toft.storage.catalog import StorageCatalog, TempRow, now
from toft.storage.temp import discard
from toft.storage.temp_folders import BACKLOG, INLINE, PROJECTS, SCOPES, SESSION, SESSIONS
from toft.storage.temp_problems import NOT_REMOVED, leftover_not_removed, not_removed, problem_of

OPEN_BUDGET_S = 1.0  # how long the sweep when a session opens may take
clock = time.monotonic  # what the time is read from, before each deletion


@dataclass
class Swept:
    """What a sweep did: the temp scopes it discarded and those it left, how many gone
    sessions it took, and a warning for each thing that stayed."""

    discarded: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)
    handed: list[str] = field(default_factory=list)  # running jobs' kept for the finisher
    sessions_gone: int = 0
    issues: list[Issue] = field(default_factory=list)
    deadline: tree.Deadline = tree.NO_LIMIT
    backlog: bool = False  # it ran out of time: the rest waits for the next sweep

    def report(self) -> dict[str, Any]:
        return {
            "discarded": self.discarded,
            "left": self.left,
            "sessions_gone": self.sessions_gone,
            "backlog": self.backlog,
        }

    def discard(self, cat: StorageCatalog, tenant: TenantContext, rows: Iterable[TempRow]) -> None:
        for row in rows:
            problem = discard(cat, tenant, row, self.deadline)
            if problem is None:
                self.discarded.append(row.name)
            else:
                self.left.append(row.name)
                self.issues.append(not_removed(tenant, row, problem))


def sweep(
    tenant: TenantContext, session: str, closing: bool, keep: frozenset[str] = frozenset()
) -> Swept:
    """Discard the temp scopes of sessions that are gone, and `session`'s own when it is
    closing, but those in `keep` (running jobs'); then remove what no row owns. Not closing,
    it stops after OPEN_BUDGET_S."""
    swept = Swept(deadline=tree.Deadline.within(None if closing else OPEN_BUDGET_S, clock))
    try:
        owners = _sweep_rows(tenant, session, closing, swept, keep)
        _remove_free_locks(tenant, owners | {session})
        swept.issues += _remove_leftovers(tenant, swept.deadline)
    except tree.OutOfTime:
        swept.backlog = True
    swept.issues += _note_backlog(tenant, swept.backlog)
    return swept


def _note_backlog(tenant: TenantContext, backlog: bool) -> list[Issue]:
    """`temp/backlog` says when the last sweep ran out of time, for the doctor; a sweep that
    finishes removes it. A note that can't be written is a warning, never a failed sweep."""
    top = temp_folders.folder(tenant)
    if top is None or not (backlog or os.path.lexists(tenant.temp / BACKLOG)):
        return []
    try:
        if backlog:
            top.joinpath(BACKLOG).write_text(now(), encoding="utf-8")
        else:
            top.joinpath(BACKLOG).unlink(missing_ok=True)
    except OSError as exc:
        return [
            Issue(
                "TEMP_BACKLOG_NOT_NOTED",
                f"the sweep could not note in temp/{BACKLOG} whether it has more to remove "
                f"({type(exc).__name__})",
                f"Check the permissions of {tenant.temp}; until then toft doctor may say "
                "nothing of a backlog, or of one that is gone.",
            )
        ]
    return []


def _sweep_rows(
    tenant: TenantContext, session: str, closing: bool, swept: Swept, keep: frozenset[str]
) -> set[str]:
    """Sweep each session's temp scopes but those in `keep`; the sessions that have any."""
    catalog = StorageCatalog.existing(tenant)  # none yet: no temp scope was ever made
    if catalog is None:
        return set()
    with catalog as cat:
        groups: dict[str, list[TempRow]] = {}
        for row in cat.temps():
            groups.setdefault(row.session_id or "", []).append(row)
        for owner, all_rows in groups.items():
            rows = [r for r in all_rows if r.name not in keep]
            if not rows:
                continue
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

    def gone() -> None:
        swept.sessions_gone += 1
        swept.discard(cat, tenant, rows)

    _while_gone(tenant, owner, gone)


def _while_gone(tenant: TenantContext, owner: str, work: Callable[[], None]) -> bool:
    """Run `work` holding the lock of session `owner` when nobody holds it, as it is gone;
    False, and nothing run, when it is open in this process or another."""
    path = temp_locks.lock_path(tenant, owner)
    if temp_locks.held_here(path):
        return False
    handle = temp_locks.take_free(tenant, path)
    if handle is None:  # open in another process
        return False
    try:
        work()
    finally:
        drop(handle, path)
    return True


def finish(
    tenant: TenantContext, owner: str, keep: frozenset[str] = frozenset(), to: str = ""
) -> Swept:
    """Discard every temp scope of session `owner`, which is gone and whose lock the caller
    claimed (`temp_locks.claim`), with no time limit: what finishing it needs. Those in
    `keep` (its jobs still running) stay, now held by session `to`, the finishing one."""
    swept = Swept()
    catalog = StorageCatalog.existing(tenant)  # none yet: no temp scope was ever made
    if catalog is None:
        return swept
    with catalog as cat:
        rows = [r for r in cat.temps() if r.session_id == owner]
        for row in rows:
            if row.name in keep:
                cat.temp_held_by(row.name, to)
                swept.handed.append(row.name)
        swept.discard(cat, tenant, [r for r in rows if r.name not in keep])
    return swept


def session_live(session: str, where: str) -> HandlerError:
    """SESSION_LIVE: session `session` holds its lock in `where`, so it is open there."""
    return HandlerError(
        ErrorCategory.CONFLICT,
        "SESSION_LIVE",
        f"session {session} is held in {where}: it is open there, or being finished",
        "Only a session whose process is gone can be finished: close it where it runs "
        "(s.close()), or restart that kernel first. toft sessions list shows the open "
        "sessions.",
    )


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


def _remove_leftovers(tenant: TenantContext, deadline: tree.Deadline) -> list[Issue]:
    """What no row owns: anything in `temp/scopes/` that no temp scope's row names, anything
    in `temp/projects/` that no project's row names, and `temp/inline/`."""
    issues: list[Issue] = []
    for name, owners in ((SCOPES, _temp_scopes), (PROJECTS, _projects)):
        issues += _remove_unowned(tenant, name, owners, deadline)
    top = temp_folders.folder(tenant)
    if top is not None and os.path.lexists(tenant.temp / INLINE):
        issues += _removed_or_issue(top, INLINE, INLINE, deadline)
    return issues


def _remove_unowned(
    tenant: TenantContext,
    name: str,
    owners: Callable[[TenantContext], list[str]],
    deadline: tree.Deadline,
) -> list[Issue]:
    """Remove what is in `temp/<name>/` that no row owns, by any name. The rows are read
    after the folder is listed: a row is there before its folder and goes after it, so what
    is listed first and then found without a row is nobody's."""
    try:
        root = temp_folders.folder(tenant, name)
    except HandlerError as exc:  # it leads elsewhere: nothing is removed through it
        link = temp_folders.link_on_the_way(tenant, name)
        message = f"nothing in temp/{name} was removed ({exc.code}): {exc.message}"
        hint = exc.hint if link is None else temp_folders.remove_link(link)
        return [Issue(NOT_REMOVED, message, hint)]
    if root is None:
        return []
    listed = sorted(os.listdir(root.os_path_to_read()))
    if not listed:
        return []
    issues: list[Issue] = []
    for entry in temp_folders.unowned(listed, owners(tenant)):
        issues += _removed_or_issue(root, entry, f"{name}/{entry}", deadline)
    return issues


def _temp_scopes(tenant: TenantContext) -> list[str]:
    """The temp scopes' names: each row is committed before its folder is made."""
    catalog = StorageCatalog.existing(tenant)
    if catalog is None:
        return []
    with catalog as cat:
        return [row.name for row in cat.temps()]


def _projects(tenant: TenantContext) -> list[str]:
    """The projects' ids. `storage.create` makes a project's temp folder (its first commit)
    before its row is committed, so they are read under the catalog's write lock: a project
    being made is waited for, and its row seen."""
    catalog = StorageCatalog.existing(tenant)
    if catalog is None:
        return []
    with catalog as cat, cat.transaction():
        return [row.id for row in cat.scopes(kind="project")]


def _removed_or_issue(
    holder: ScopedPath, name: str, where: str, deadline: tree.Deadline
) -> list[Issue]:
    try:
        tree.remove_tree(holder, name, deadline)
    except (OSError, HandlerError) as exc:
        return [leftover_not_removed(where, problem_of(exc))]
    return []
