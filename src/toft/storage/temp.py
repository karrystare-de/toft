"""Temp scopes: one folder per call that needs scratch space, `temp/scopes/<id>/`, made and
thrown away by storage's hidden, child-only operations (the design, "Temp scopes").

Each temp scope belongs to the module it was made for and the session that made it. A
session holds an OS lock on `temp/sessions/<session>.lock` from its first temp operation
until storage shuts down with the session, and the OS drops it when the process dies. A
sweep discards the temp scopes of every session whose lock nobody holds (it ended or
crashed), and the sweeping session's own when it closes. It never decides by a process id:
a lock another process holds is a session that is open.

Everything is deleted through scoped paths (`toft.core.scoped_paths`), so a deletion acts in
a folder it holds and never follows a link: a link or junction is removed as itself, and one
swapped in for a folder while it is emptied is refused. A folder the OS will not delete yet
(a file still open on Windows) keeps its row, marked `discard_failed` with the problem, for
the next sweep; `storage.doctor` lists it with the fix. The sweep also removes what no row
owns: a folder in `temp/scopes/` without a row (a row is written before its folder and
deleted after it, so nothing will claim it) and `temp/inline/`, where earlier versions kept
a call's files.
"""

from __future__ import annotations

import contextlib
import os
import re
import stat
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.locks import drop, try_lock, wait_for
from toft.core.paths import TEMP, held_open, locate, make_private_folder
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext, toft_home
from toft.storage.catalog import ScopeRow, StorageCatalog, TempRow, now
from toft.storage.scopes import temp_managed, tree_size, validate_text

SCOPES = "scopes"  # temp/scopes/<name>/: the temp scopes
SESSIONS = "sessions"  # temp/sessions/<session>.lock: each session's lock
INLINE = "inline"  # temp/inline/: where earlier versions kept a call's files
SESSION = re.compile(r"^[0-9A-Za-z]{1,64}$")  # a session id is a name, never a path
NAME = re.compile(r"^[0-9a-z]{26}$")  # a temp scope is named by its id, in lower case
OWNER = "storage"  # the only module that changes a temp scope's row or removes its folder
LOCK_WAIT = 2.0  # seconds `hold` retries a lock a sweep is testing or a session releasing

BUSY = "TEMP_BUSY"
ACCESS_DENIED = "TEMP_ACCESS_DENIED"
BAD_NAME = "TEMP_BAD_NAME"
DISCARD_FAILED = "TEMP_DISCARD_FAILED"
NOT_REMOVED = "TEMP_NOT_REMOVED"
# why a temp scope stayed, by the problem its discard had
WHY = {
    BUSY: "a file in it is still open",
    ACCESS_DENIED: "toft may not delete a file in it",
    BAD_NAME: "its row names it the way toft never names one, so nothing was deleted for it",
    DISCARD_FAILED: "deleting it failed",
}
BUSY_FIX = "Close the session that holds it; the next toft command sweeps it."


# -- sessions ---------------------------------------------------------------------------------


def check_session(session: str) -> str:
    """`session` when it is a session id; INVALID_PARAMS otherwise, never repeating it."""
    if not SESSION.fullmatch(session):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "`session` must be a session id (letters and digits), not a path",
            "Pass the calling Dispatcher's session_id.",
        )
    return session


def not_this_session(message: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "SESSION_MISMATCH",
        message,
        "A session makes, discards and sweeps only its own temp scopes: pass its "
        "Dispatcher's session_id. Another session's go at a sweep once it has ended.",
    )


def check_use(row: TempRow, caller: str | None, session: str) -> None:
    """Refuse temp scope `row` to anyone but the module it was made for, in its session."""
    if row.made_for != caller:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "SCOPE_OWNED",
            f"temp scope {row.name} was made for the {row.made_for} module",
            "Only the module a temp scope was made for uses or discards it; the session's "
            "sweep removes the rest.",
        )
    if row.session_id != session:
        raise not_this_session(f"temp scope {row.name} belongs to another session")


# -- the tenant's temp folder -----------------------------------------------------------------


def _checked(tenant: TenantContext, folder: Path, rest: str) -> Path:
    """`folder`, which must lie in the tenant's temp folder at `rest`, by that name: a link
    on the way (at `temp/` itself too) that leads elsewhere is PATH_OUTSIDE_SCOPE."""
    where = locate(toft_home(), tenant.name, folder)
    if where.area != TEMP or where.rest.casefold() != rest.casefold():
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "PATH_OUTSIDE_SCOPE",
            "the tenant's temp folder, or a folder in it, leads elsewhere through a link",
            "Remove the link (or junction) at the tenant's temp folder or in it, then run "
            "the command again.",
        )
    return folder


def _folder(tenant: TenantContext, *names: str) -> ScopedPath | None:
    """`temp/<names>` as a path storage acts in, checked; None when it is not there."""
    folder = tenant.temp.joinpath(*names)
    if not os.path.isdir(folder):
        return None
    return ScopedPath(scope=TEMP, folder=_checked(tenant, folder, "/".join(names)), writable=True)


def _made(tenant: TenantContext, *names: str) -> ScopedPath:
    """`temp/<names>`, made (0700) with the folders above it in `temp/` when they are missing
    (a user may have deleted the tenant's temp folder to free space): each made through the
    checked one above it, so nothing is made through a link that leads elsewhere."""
    with contextlib.suppress(FileExistsError):  # made meanwhile by another session
        if not os.path.isdir(tenant.temp):
            make_private_folder(tenant.temp)
    top = ScopedPath(scope=TEMP, folder=_checked(tenant, tenant.temp, ""), writable=True)
    for depth in range(1, len(names) + 1):
        with contextlib.suppress(FileExistsError):
            top.joinpath(*names[:depth]).mkdir(exist_ok=True)
    folder = tenant.temp.joinpath(*names)
    return ScopedPath(scope=TEMP, folder=_checked(tenant, folder, "/".join(names)), writable=True)


def folder_of(tenant: TenantContext, name: str) -> Path | None:
    """Where temp scope `name`'s folder is; None for a name toft never gives one, which is
    never joined to a path."""
    return tenant.temp / SCOPES / name if NAME.fullmatch(name) else None


# -- the session locks ------------------------------------------------------------------------

_held: dict[Path, list[Any]] = {}  # this process's session locks: path -> [handle, holders]
# Re-entrant: gc can run a finalizer (a dropped session releasing its lock) on a thread that
# is inside the guard. Nothing waits while holding it: a slow take holds its path's gate.
_guard = threading.RLock()
_gates: dict[Path, threading.Lock] = {}  # one taker per lock path; the others wait for it


def lock_path(tenant: TenantContext, session: str) -> Path:
    return tenant.temp / SESSIONS / f"{check_session(session)}.lock"


def hold(tenant: TenantContext, session: str) -> Path:
    """Hold `session`'s lock in this process (counted: each holder releases once). Taking it
    can wait up to LOCK_WAIT; meanwhile other sessions' locks come and go freely."""
    path = lock_path(tenant, session)
    with _guard:
        if _count_in(path):
            return path
        gate = _gates.setdefault(path, threading.Lock())
    with gate:  # a second holder waits here for the first one's take
        with _guard:
            if _count_in(path):
                return path
        fh = _take(tenant, path, session)
        with _guard:
            _held[path] = [fh, 1]
    return path


def _count_in(path: Path) -> bool:
    """One more holder of a lock this process holds already (call it inside the guard)."""
    held = _held.get(path)
    if held is None:
        return False
    held[1] += 1
    return True


def release(path: Path) -> None:
    """One holder lets go; the last one releases the lock and removes its file."""
    with _guard:
        held = _held.get(path)
        if held is None:
            return
        held[1] -= 1
        if held[1] > 0:
            return
        del _held[path]
    drop(held[0], path)


def _take(tenant: TenantContext, path: Path, session: str) -> Any:
    fh = wait_for(lambda: _lock(tenant, path), wait_s=LOCK_WAIT)
    if fh is None:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "SESSION_IN_USE",
            f"the lock of session {session} is held by another toft process",
            "Each session sweeps with its own id (its Dispatcher's session_id); open a new "
            "session if this one was copied from another process.",
        )
    return fh


def _lock(tenant: TenantContext, path: Path) -> Any:
    """The lock on `path` in `temp/sessions/`, or None when someone holds it."""
    try:
        _made(tenant, SESSIONS)
        return try_lock(path)
    except OSError as exc:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "TEMP_LOCK_FAILED",
            f"the session's lock could not be opened ({type(exc).__name__})",
            f"Check free disk space and the permissions of {tenant.temp}, then run the "
            "command again.",
        ) from None


def _held_here(path: Path) -> bool:
    with _guard:
        return path in _held


# -- making and removing ----------------------------------------------------------------------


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
        _made(tenant, SCOPES).joinpath(name).mkdir()
        folder = _checked(tenant, tenant.temp / SCOPES / name, f"{SCOPES}/{name}")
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


def scoped(tenant: TenantContext, row: TempRow, relative: str, *, writable: bool) -> ScopedPath:
    """A path to `relative` in temp scope `row`, for the module it was made for."""
    folder = folder_of(tenant, row.name)
    if folder is None:
        raise temp_managed(repr(row.name), "using")
    checked = _checked(tenant, folder, f"{SCOPES}/{row.name}")
    return ScopedPath(scope=row.name, folder=checked, relative=relative, writable=writable)


def discard(cat: StorageCatalog, tenant: TenantContext, row: TempRow) -> str | None:
    """Delete a temp scope's folder, then its row; None once both are gone. A folder that
    stays keeps the row, marked `discard_failed` with the problem, which comes back (its
    warning is `not_removed`)."""
    if not NAME.fullmatch(row.name):  # never a path: only toft names temp scopes
        cat.discard_failed(row.name, BAD_NAME)
        return BAD_NAME
    try:
        _remove(tenant, SCOPES, row.name)
    except (OSError, HandlerError) as exc:
        problem = _problem(exc)
        cat.discard_failed(row.name, problem)
        return problem
    cat.removed(row.name)
    return None


def _problem(exc: OSError | HandlerError) -> str:
    """The problem a refused deletion had. A HandlerError is a link swapped in, or a name toft
    cannot serve: nothing was deleted through it."""
    if isinstance(exc, HandlerError):
        return DISCARD_FAILED
    if held_open(exc):
        return BUSY
    if isinstance(exc, PermissionError):
        return ACCESS_DENIED
    return DISCARD_FAILED


def _remove(tenant: TenantContext, *names: str) -> None:
    """Remove `temp/<names>`; one that is not there is fine."""
    holder = _folder(tenant, *names[:-1])
    if holder is not None:
        _remove_entry(holder, names[-1])


def _remove_entry(holder: ScopedPath, name: str) -> None:
    """Remove `name` in the folder `holder`: a link (or junction) or a file as itself, never
    what a link leads to; a folder with everything in it. What is gone already (another
    session's sweep removed it meanwhile) is fine."""
    place = Path(holder.os_path_to_read()) / name
    if not os.path.lexists(place):
        return
    entry = holder / name
    if os.path.islink(place) or os.path.isjunction(place) or not os.path.isdir(place):
        _delete(entry, lambda: entry.unlink(missing_ok=True))
        return
    # emptied through a path whose own folder is this one: a link swapped in for any folder
    # in it that leads out of it is refused at its use, never followed
    inside = ScopedPath(scope=holder.scope, folder=place, writable=True)
    if os.path.normcase(inside.os_path_to_read()) != os.path.normcase(place):
        _delete(entry, lambda: entry.unlink(missing_ok=True))  # a link swapped in meanwhile
        return
    _empty(inside)
    _delete(entry, entry.rmdir)


def _empty(folder: ScopedPath) -> None:
    """Delete everything in `folder`: each link and file as itself, each folder emptied."""
    try:
        with os.scandir(folder.os_path_to_read()) as listing:
            found = [
                (e.name, e.is_dir(follow_symlinks=False) and not e.is_junction()) for e in listing
            ]
    except FileNotFoundError:
        return  # removed meanwhile
    for name, is_folder in found:
        entry = folder / name
        if is_folder:
            _empty(entry)
            _delete(entry, entry.rmdir)
        else:
            _delete(entry, lambda e=entry: e.unlink(missing_ok=True))


def _delete(entry: ScopedPath, act: Callable[[], None]) -> None:
    """`act()`, the deletion of `entry`; once more after making `entry` writable when it was
    refused for being read-only (Windows refuses to delete a read-only file; git writes its
    objects read-only). A link is never changed: that would change what it leads to. An
    entry that is gone already is fine."""
    try:
        try:
            act()
        except PermissionError:
            found = os.lstat(Path(entry.parent.os_path_to_read()) / entry.name)  # not followed
            link = stat.S_ISLNK(found.st_mode) or bool(getattr(found, "st_reparse_tag", 0))
            if link or found.st_mode & stat.S_IWRITE:
                raise
            os.chmod(entry.os_path_to_write(), stat.S_IMODE(found.st_mode) | stat.S_IWRITE)
            act()
    except FileNotFoundError:
        pass  # removed meanwhile, or the folder holding it was


# -- the sweep --------------------------------------------------------------------------------


def sweep(tenant: TenantContext, session: str, closing: bool) -> tuple[dict[str, Any], list[Issue]]:
    """Discard the temp scopes of sessions that are gone, and `session`'s own when it is
    closing. A session is gone when nobody holds its lock: this process skips its own open
    sessions, and a lock another process holds fails to take."""
    discarded: list[str] = []
    left: list[str] = []
    issues: list[Issue] = []
    gone = 0
    owners: set[str] = set()
    catalog = StorageCatalog.existing(tenant)  # none yet: no temp scope was ever made
    if catalog is not None:
        with catalog as cat:
            groups: dict[str, list[TempRow]] = {}
            for row in cat.temps():
                groups.setdefault(row.session_id or "", []).append(row)
            owners = set(groups)

            def drop_all(rows: list[TempRow]) -> None:
                for row in rows:
                    problem = discard(cat, tenant, row)
                    (discarded if problem is None else left).append(row.name)
                    if problem is not None:
                        issues.append(not_removed(tenant, row, problem))

            for owner, rows in groups.items():
                if owner == session:
                    if closing:
                        drop_all(rows)
                    continue
                if not SESSION.fullmatch(owner):  # no session can hold it: nobody comes back
                    drop_all(rows)
                    continue
                path = lock_path(tenant, owner)
                if _held_here(path):
                    continue
                fh = _lock(tenant, path)
                if fh is None:  # open in another process
                    continue
                gone += 1
                try:
                    drop_all(rows)
                finally:
                    drop(fh, path)
    _remove_free_locks(tenant, owners | {session})
    issues += _remove_leftovers(tenant)
    return {"discarded": discarded, "left": left, "sessions_gone": gone}, issues


def _remove_free_locks(tenant: TenantContext, known: set[str]) -> None:
    """The lock files of sessions that ended with no temp scope left, removed when free."""
    folder = _folder(tenant, SESSIONS)
    if folder is None:
        return
    for path in sorted(Path(folder.os_path_to_read()).glob("*.lock")):
        path = tenant.temp / SESSIONS / path.name
        if path.stem in known or not SESSION.fullmatch(path.stem) or _held_here(path):
            continue
        fh = _lock(tenant, path)
        if fh is not None:
            drop(fh, path)


def _remove_leftovers(tenant: TenantContext) -> list[Issue]:
    """What no row owns: a folder in `temp/scopes/` without a row, and `temp/inline/`. The
    rows are read after the folders are listed: a row is written before its folder and
    deleted after it, so a folder listed first and then found without a row is nobody's."""
    issues: list[Issue] = []
    try:
        root = _folder(tenant, SCOPES)
    except HandlerError as exc:  # it leads elsewhere: nothing is removed through it
        root = None
        message = f"nothing in temp/{SCOPES} was removed ({exc.code}): {exc.message}"
        issues.append(Issue(NOT_REMOVED, message, exc.hint))
    listed = [] if root is None else sorted(os.listdir(root.os_path_to_read()))
    listed = [name for name in listed if NAME.fullmatch(name)]
    if root is not None and listed:
        catalog = StorageCatalog.existing(tenant)
        if catalog is None:
            owned: set[str] = set()
        else:
            with catalog as cat:
                owned = {name for name in listed if cat.temp(name) is not None}
        for name in listed:
            if name not in owned:
                issues += _removed_or_issue(root, name, f"{SCOPES}/{name}")
    top = _folder(tenant)
    if top is not None and os.path.lexists(tenant.temp / INLINE):
        issues += _removed_or_issue(top, INLINE, INLINE)
    return issues


def _removed_or_issue(holder: ScopedPath, name: str, shown: str) -> list[Issue]:
    try:
        _remove_entry(holder, name)
    except (OSError, HandlerError) as exc:
        problem = _problem(exc)
        return [
            Issue(
                NOT_REMOVED,
                f"the leftover temp/{shown} was not removed ({problem}): {WHY[problem]}",
                "The next toft command tries again; if it stays, close what uses it and "
                "delete it by hand.",
            )
        ]
    return []


# -- what stays: warnings and the doctor ------------------------------------------------------


def fix(tenant: TenantContext, row: TempRow, problem: str) -> str:
    """How temp scope `row`, kept for `problem`, goes."""
    folder = folder_of(tenant, row.name)
    if problem == BAD_NAME or folder is None:
        catalog = tenant.catalog_path("storage")
        return (
            "toft never names a temp scope like this, so it deletes nothing for it: remove "
            f"its row, the temp scope whose id is {row.id!r}, from the scopes table of "
            f"{catalog}."
        )
    if problem == BUSY:
        return f"{folder} holds a file still in use. {BUSY_FIX}"
    if problem == ACCESS_DENIED:
        return (
            f"Check that you may delete the files in {folder} (their permissions); the next "
            "toft command tries again."
        )
    return (
        f"The next toft command tries again; if {folder} stays, close what uses it and "
        "delete it by hand."
    )


def _shown(name: str) -> str:
    """A temp scope's name as a message shows it: quoted when toft never gives it."""
    return name if NAME.fullmatch(name) else repr(name)


def not_removed(tenant: TenantContext, row: TempRow, problem: str) -> Issue:
    """The warning a call gets for a temp scope that stayed (never the OS's message: it can
    quote paths outside toft)."""
    return Issue(
        NOT_REMOVED,
        f"temp scope {_shown(row.name)} was not removed ({problem}): {WHY[problem]}",
        fix(tenant, row, problem),
    )


def kept(cat: StorageCatalog, tenant: TenantContext) -> tuple[list[dict[str, Any]], list[Issue]]:
    """The temp scopes whose discard failed, each with its problem and fix, and a finding for
    each: what `storage.doctor` reports."""
    rows, findings = [], []
    for row in cat.temps(kept=True):
        problem = row.discard_problem if row.discard_problem in WHY else DISCARD_FAILED
        folder = folder_of(tenant, row.name)
        repair = fix(tenant, row, problem)
        rows.append(
            {
                "scope": row.name,
                "path": None if folder is None else str(folder),
                "made_for": row.made_for,
                "session_id": row.session_id,
                "failed_at": row.discard_failed,
                "problem": problem,
                "fix": repair,
            }
        )
        message = f"temp scope {_shown(row.name)} was kept: {WHY[problem]}"
        findings.append(Issue(problem, message, repair))
    return rows, findings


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
        checked = None if folder is None else _checked(tenant, folder, f"{SCOPES}/{row.name}")
        report["bytes"] = 0 if checked is None else tree_size(checked)
    return report
