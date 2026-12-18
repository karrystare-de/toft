"""Why a temp scope stayed, and how it goes: one table of the problems a discard can have
(`PROBLEMS`), read by the warning a call gets (`not_removed`) and by `storage.doctor`
(`kept`, `linked`). A message never carries the OS's own text: it can quote paths outside
toft. A fix never names a folder to delete that leads elsewhere through a link: it names the
link to remove instead."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.paths import TEMP, held_open
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.storage import temp_folders, tree
from toft.storage.catalog import StorageCatalog, TempRow
from toft.storage.temp_folders import (
    ENVS,
    INLINE,
    PROJECTS,
    SCOPES,
    SESSIONS,
    checked,
    folder_of,
    link_on_the_way,
    remove_link,
    shown,
)

BUSY = "TEMP_BUSY"
ACCESS_DENIED = "TEMP_ACCESS_DENIED"
BAD_NAME = "TEMP_BAD_NAME"
DISCARD_FAILED = "TEMP_DISCARD_FAILED"
READ_ONLY_LINK = "TEMP_READ_ONLY_LINK"
OUTSIDE = "PATH_OUTSIDE_SCOPE"  # a link on its way leads elsewhere: nothing went through it
LINKED = "TEMP_LINKED"  # the doctor's finding: a folder of temp/ is a link
LEFTOVER = "TEMP_LEFTOVER"  # the doctor's finding: what no row owns, which the sweep left
BACKLOG = "TEMP_BACKLOG"  # the doctor's finding: the last sweep ran out of time
NOT_REMOVED = "TEMP_NOT_REMOVED"  # the warning's code; its message names the problem
BUSY_FIX = "Close the session that holds it; the next toft command sweeps it."


@dataclass(frozen=True)
class Problem:
    """Why a temp scope stayed, and how it goes: `hint(tenant, row, folder)`, `folder` being
    where its folder is (None for a name toft never gives one)."""

    why: str
    hint: Callable[[TenantContext, TempRow, Path | None], str]


def _busy(tenant: TenantContext, row: TempRow, folder: Path | None) -> str:
    return f"{folder} holds a file still in use. {BUSY_FIX}"


def _denied(tenant: TenantContext, row: TempRow, folder: Path | None) -> str:
    return (
        f"Check that you may delete the files in {folder} (their permissions); the next "
        "toft command tries again."
    )


def _bad_name(tenant: TenantContext, row: TempRow, folder: Path | None) -> str:
    return (
        "toft never names a temp scope like this, so it deletes nothing for it: remove its "
        f"row, the temp scope whose id is {row.id!r}, from the scopes table of "
        f"{tenant.catalog_path('storage')}."
    )


def _read_only_link(tenant: TenantContext, row: TempRow, folder: Path | None) -> str:
    return (
        f"A read-only file in {folder} is a hard link: its read-only mark is the other "
        "file's too, so toft won't clear it. Windows 10 1809 or later, on NTFS, deletes it "
        "as it is: there the next toft command removes it. Otherwise delete it by hand "
        "(`del /f` on the file), knowing that clears the other file's read-only mark too."
    )


def _outside(tenant: TenantContext, row: TempRow, folder: Path | None) -> str:
    return (
        "A link (or junction) inside it led elsewhere, and toft deleted nothing through it. "
        "The next toft command removes that link as a link."
    )


def _failed(tenant: TenantContext, row: TempRow, folder: Path | None) -> str:
    return (
        f"The next toft command tries again; if {folder} stays, close what uses it and "
        "delete it by hand."
    )


PROBLEMS = {
    BUSY: Problem("a file in it is still open", _busy),
    ACCESS_DENIED: Problem("toft may not delete a file in it", _denied),
    BAD_NAME: Problem(
        "its row names it the way toft never names one, so nothing was deleted for it",
        _bad_name,
    ),
    OUTSIDE: Problem(
        "a link on its way leads elsewhere, so nothing was deleted through it", _outside
    ),
    DISCARD_FAILED: Problem("deleting it failed", _failed),
    READ_ONLY_LINK: Problem(
        "a read-only file in it is a hard link, which this Windows can't delete as it is",
        _read_only_link,
    ),
}


def problem_of(exc: OSError | HandlerError) -> str:
    """The problem a refused deletion had. A HandlerError is a link that leads elsewhere, or a
    name toft cannot serve: nothing was deleted through it."""
    if isinstance(exc, HandlerError):
        return OUTSIDE if exc.code == OUTSIDE else DISCARD_FAILED
    if held_open(exc):
        return BUSY
    if isinstance(exc, tree.ReadOnlyLink):
        return READ_ONLY_LINK
    if isinstance(exc, PermissionError):
        return ACCESS_DENIED
    return DISCARD_FAILED


def _known(problem: str | None) -> str:
    return problem if problem in PROBLEMS else DISCARD_FAILED


def hint_for(tenant: TenantContext, row: TempRow, problem: str) -> str:
    """How temp scope `row`, kept for `problem`, goes: first, whatever its problem was, the
    link on its way that leads elsewhere, if there is one now."""
    folder = folder_of(tenant, row.name)
    if folder is None:
        return PROBLEMS[BAD_NAME].hint(tenant, row, None)
    link = link_on_the_way(tenant, SCOPES, row.name)
    if link is not None:
        return remove_link(link)
    try:
        checked(tenant, folder, f"{SCOPES}/{row.name}")
    except HandlerError as exc:  # it leads elsewhere above temp/: never deleted by hand
        return exc.hint or PROBLEMS[OUTSIDE].hint(tenant, row, folder)
    return PROBLEMS[_known(problem)].hint(tenant, row, folder)


def not_removed(tenant: TenantContext, row: TempRow, problem: str) -> Issue:
    """The warning a call gets for a temp scope that stayed."""
    why = PROBLEMS[_known(problem)].why
    return Issue(
        NOT_REMOVED,
        f"temp scope {shown(row.name)} was not removed ({problem}): {why}",
        hint_for(tenant, row, problem),
    )


def leftover_not_removed(where: str, problem: str) -> Issue:
    """The warning for `temp/<where>`, which no row owns, when it stays."""
    return Issue(
        NOT_REMOVED,
        f"the leftover temp/{where} was not removed ({problem}): {PROBLEMS[_known(problem)].why}",
        "The next toft command tries again; if it stays, close what uses it and delete it by hand.",
    )


# what toft does not do while a folder of temp/ is a link that leads elsewhere
LINK_STOPS = {
    SCOPES: "temp scopes are neither made nor swept there",
    SESSIONS: "temp scopes are neither made nor swept there",
    PROJECTS: "temp scopes are neither made nor swept there",
    ENVS: "runtimes are neither built nor tested while it is there (it is uv's temp folder "
    "for them)",
}


def linked(tenant: TenantContext) -> tuple[list[str], list[Issue]]:
    """The folders of `temp/` that are links leading elsewhere (`temp/` itself, or its
    `scopes/`, `sessions/`, `projects/` and `envs/`), and a finding for each: toft makes and
    deletes nothing through one, so the sweep, or a runtime's uv, can't work until it goes.
    A link at `temp/` is the only one."""
    top = link_on_the_way(tenant)
    if top is not None:
        found = [(top, LINK_STOPS[SCOPES])]
    else:
        found = [(p, stops) for n, stops in LINK_STOPS.items() if (p := link_on_the_way(tenant, n))]
    findings = [
        Issue(
            LINKED,
            f"{_in_temp(tenant, path)} is a link that leads elsewhere: {stops}",
            remove_link(path),
        )
        for path, stops in found
    ]
    return [str(path) for path, _ in found], findings


def leftovers(cat: StorageCatalog, tenant: TenantContext) -> tuple[list[str], list[Issue]]:
    """What no row owns in `temp/scopes/` and `temp/projects/`, and `temp/inline/`, that the
    sweep left (it could not remove it), and a finding for each. Nothing is listed through a
    folder of `temp/` that leads elsewhere: `linked` reports that."""
    owners = (
        (SCOPES, "temp scope", [row.name for row in cat.temps()]),
        (PROJECTS, "project", [row.id for row in cat.scopes(kind="project")]),
    )
    found: list[tuple[Path, str]] = []
    for name, owner, rows in owners:
        root = _unlinked(tenant, name)
        if root is not None:
            listed = sorted(os.listdir(root.os_path_to_read()))
            found += [(tenant.temp / name / n, owner) for n in temp_folders.unowned(listed, rows)]
    if _unlinked(tenant) is not None and os.path.lexists(tenant.temp / INLINE):
        found.append((tenant.temp / INLINE, "temp scope"))
    findings = [
        Issue(LEFTOVER, f"{_in_temp(tenant, path)} belongs to no {owner} and is still there",
              _leftover_fix(path))
        for path, owner in found
    ]  # fmt: skip
    return [str(path) for path, _ in found], findings


def _unlinked(tenant: TenantContext, *names: str) -> ScopedPath | None:
    """`temp/<names>`, or None when it is not there or leads elsewhere (`linked` reports
    that one: nothing is listed through it)."""
    try:
        return temp_folders.folder(tenant, *names)
    except HandlerError:
        return None


def backlog(tenant: TenantContext) -> tuple[str | None, list[Issue]]:
    """When the last sweep ran out of time (`temp/backlog`), and a finding, while no sweep
    has finished since; None and none otherwise."""
    try:
        top = temp_folders.folder(tenant)
        at = None if top is None else top.joinpath(temp_folders.BACKLOG).read_text("utf-8")
    except (OSError, HandlerError):  # none, or temp/ leads elsewhere: `linked` says so
        return None, []
    if at is None:
        return None, []
    at = at.strip()
    return at, [
        Issue(
            BACKLOG,
            f"the sweep when a session opened ({at}) had more to remove than it could in about "
            "a second, so the rest waits for the next sweep",
            "Nothing to do: a session sweeps with no time limit when it closes, so this goes "
            "once this session or any toft command ends. Run toft doctor again to see it gone.",
        )
    ]


def _leftover_fix(path: Path) -> str:
    if temp_folders.is_link(path):
        return remove_link(path)
    return (
        f"The next toft command tries again; if {path} stays, close what uses it and delete "
        "it by hand."
    )


def _in_temp(tenant: TenantContext, path: Path) -> str:
    """`path` in `temp/` as a message shows it: `temp`, `temp/scopes`."""
    return Path(TEMP, path.relative_to(tenant.temp)).as_posix()


def kept(cat: StorageCatalog, tenant: TenantContext) -> tuple[list[dict[str, Any]], list[Issue]]:
    """The temp scopes whose discard failed, each with its problem and fix, and a finding for
    each: what `storage.doctor` reports."""
    rows, findings = [], []
    for row in cat.temps(kept=True):
        problem = _known(row.discard_problem)
        folder = folder_of(tenant, row.name)
        repair = hint_for(tenant, row, problem)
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
        message = f"temp scope {shown(row.name)} was kept: {PROBLEMS[problem].why}"
        findings.append(Issue(problem, message, repair))
    return rows, findings
