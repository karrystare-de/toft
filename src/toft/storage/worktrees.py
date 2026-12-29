"""The git worktrees of a project whose folder was moved, and what mends them.

Git writes a repository's whole path into each worktree's `.git`, and each worktree's into the
repository (`.git/worktrees/ID/gitdir`). So after a move the worktrees don't find the repository,
nor it the ones that moved with it. `git worktree repair` mends both, when it is told where each of
those is now. toft only says so: a worktree is a folder of the person's, often no scope of toft's.

Only names are read, and only in the project: a path that git wrote may lie on a disk that is away.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePath

from toft.contracts import Issue
from toft.core import shell
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.storage import scopes
from toft.storage.catalog import ScopeRow

LEFT = "GIT_WORKTREES_LEFT"
HELD = ".git/worktrees"
SHOWN = 3


def left_behind(tenant: TenantContext, row: ScopeRow | None) -> tuple[Issue, ...]:
    """A line for the scope `row`, just moved, when it is a project whose repository has worktrees
    that don't find it now: the command that mends them. Nothing for any other."""
    if row is None or row.kind != "project":
        return ()
    try:
        files = scopes.scoped(tenant, row, writable=False)
        ids = sorted(os.listdir((files / HELD).os_path_to_read()))
    except (OSError, HandlerError):  # no repository, none with worktrees, or one toft can't read
        return ()
    inside: list[str] = []
    outside = 0
    for name in ids:
        recorded = _text(files, f"{HELD}/{name}/gitdir")
        if recorded is None:
            continue
        here = _in_project(files, PurePath(recorded).parent, name)
        if here is None:
            outside += _may_be_there(files, recorded)
        elif not _finds(files, here, name):
            inside.append(here)
    many = len(inside) + outside
    if not many:
        return ()
    named = [*inside[:SHOWN], *([f"{len(inside) - SHOWN} more"] if len(inside) > SHOWN else [])]
    named += [f"{outside} outside it"] if outside else []
    paths = "".join(f" {shell.word(path)}" for path in inside)
    ones = f"{many} git worktree{'s' if many > 1 else ''} of {row.name}"
    return (
        Issue(
            LEFT,
            f"{ones} can't find it where it is now: {', '.join(named)}",
            f"Tell them where it is: toft storage git {row.name} -- worktree repair{paths} , which "
            "changes no file of yours.",
            ErrorCategory.CONFLICT,
        ),
    )


def _text(files: ScopedPath, path: str) -> str | None:
    try:
        return (files / path).read_text("utf-8").strip() or None
    except (OSError, ValueError, HandlerError):
        return None


def _in_project(files: ScopedPath, recorded: PurePath, name: str) -> str | None:
    """Where in the project the worktree `name` is now: the longest end of the path that git has
    of it (`recorded`), under the project's old folder, which leads to a worktree of that name."""
    parts = recorded.parts
    for start in range(1, len(parts)):
        here = "/".join(parts[start:])
        said = _text(files, f"{here}/.git")
        if said is not None and said.startswith("gitdir:") and PurePath(said).name == name:
            return here
    return None


def _finds(files: ScopedPath, here: str, name: str) -> bool:
    """Whether the worktree at `here` names the repository where it is now."""
    said = _text(files, f"{here}/.git") or ""
    root = Path(files.os_path_to_read())
    held = os.path.normcase(os.path.abspath(root / here / said.removeprefix("gitdir:").strip()))
    return held == os.path.normcase(os.path.abspath(root / HELD / name))


def _may_be_there(files: ScopedPath, recorded: str) -> bool:
    """False for one that was deleted by hand, which git still names. One on another disk is only
    counted: looking for it could wait for a computer that is away."""
    path = Path(recorded)
    same_disk = path.drive.lower() == Path(files.os_path_to_read()).drive.lower()
    return not same_disk or os.path.lexists(path)
