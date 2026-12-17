"""Why a temp scope stayed, and how it goes: one table of the problems a discard can have
(`PROBLEMS`), read by the warning a call gets (`not_removed`) and by `storage.doctor`
(`kept`). A message never carries the OS's own text: it can quote paths outside toft."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.paths import held_open
from toft.core.tenant import TenantContext
from toft.storage.catalog import StorageCatalog, TempRow
from toft.storage.temp_folders import folder_of, shown

BUSY = "TEMP_BUSY"
ACCESS_DENIED = "TEMP_ACCESS_DENIED"
BAD_NAME = "TEMP_BAD_NAME"
DISCARD_FAILED = "TEMP_DISCARD_FAILED"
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
    DISCARD_FAILED: Problem("deleting it failed", _failed),
}


def problem_of(exc: OSError | HandlerError) -> str:
    """The problem a refused deletion had. A HandlerError is a link swapped in, or a name toft
    cannot serve: nothing was deleted through it."""
    if isinstance(exc, HandlerError):
        return DISCARD_FAILED
    if held_open(exc):
        return BUSY
    if isinstance(exc, PermissionError):
        return ACCESS_DENIED
    return DISCARD_FAILED


def _known(problem: str | None) -> str:
    return problem if problem in PROBLEMS else DISCARD_FAILED


def hint_for(tenant: TenantContext, row: TempRow, problem: str) -> str:
    """How temp scope `row`, kept for `problem`, goes."""
    folder = folder_of(tenant, row.name)
    problem = BAD_NAME if folder is None else _known(problem)
    return PROBLEMS[problem].hint(tenant, row, folder)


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
