"""A project's venv made again (`storage.project_reset`), with the old one kept until the new one is
whole: without a network, or with a mistake in `uv.lock`, there is no new one, and the old one goes
on working.

The old venv is moved to the project's temp folder first (`temp/projects/<scope id>/reset`), which
Windows refuses, before anything has changed, while a program holds a file in it. It comes back when
the new one can't be made and when the call is ended part way; when the process dies, the next
operation on the project brings it back (`put_back_left`)."""

from __future__ import annotations

import contextlib
import errno
import os
import sys
from collections.abc import Iterator
from typing import IO

from toft.contracts import Issue
from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import unbroken
from toft.core.scoped_paths import ScopedPath
from toft.storage import scopes, temp_problems, tree
from toft.storage.uv import VENV

HOLDER = "lock"  # held by the process that makes the new one
OLD = "venv"  # the old venv, while there is no whole new one
DONE = "old"  # the same, once there is: it only waits to be deleted

# how what a reset could not remove goes, by the problem it had (temp_problems.problem_of)
FIXES = {
    temp_problems.BUSY: "A program holds a file in it (VS Code's Python, a terminal or a "
    "kernel on the venv?): close it",
    temp_problems.ACCESS_DENIED: "Check that you may delete the files in it (their "
    "permissions, or a read-only folder)",
    temp_problems.READ_ONLY_LINK: "A read-only file in it is a hard link, whose mark is the "
    "other file's too: delete that file by hand (`del /f`)",
    temp_problems.OUTSIDE: "A link in it led elsewhere, and toft followed none: delete the "
    "link by hand",
}


def blocked(
    scope: str, path: str, e: OSError | HandlerError, *, moved: bool = False
) -> HandlerError:
    """RESET_BLOCKED: cache `path` (relative to the project) could not be removed, or the venv
    moved out of the way (`moved`); the message says why, the hint how to free it. No full path:
    the project names it."""
    problem = temp_problems.problem_of(e)
    if moved and sys.platform == "win32" and isinstance(e, PermissionError):
        problem = temp_problems.BUSY  # Windows moves no folder while a file in it is open
    why = temp_problems.PROBLEMS[problem].why if problem in temp_problems.PROBLEMS else ""
    fix = FIXES.get(problem, "Close what uses it, or delete it by hand")
    done = "moved out of the way" if moved else "removed"
    return HandlerError(
        ErrorCategory.RESOURCE,
        "RESET_BLOCKED",
        f"{path} of {scope} could not be {done}: {why or 'the system refused'}",
        f"{fix}, then retry: toft storage project_reset {scope}",
    )


@contextlib.contextmanager
def venv_anew(
    scope: str, files: ScopedPath, kept: ScopedPath, issues: list[Issue]
) -> Iterator[bool]:
    """The block makes project `scope`'s venv, in its folder `files`, where there is none: the old
    one is in `kept` meanwhile, and is deleted after it (one that can't be is told in `issues`).
    When the block fails, or is ended, the old one is back. Whether there was one."""
    held = _hold(scope, kept)
    try:
        with contextlib.suppress(OSError, HandlerError):  # what an earlier reset could not
            tree.remove_tree(kept, DONE)
        there = (files / VENV).lexists()
        if there:
            _move_out(scope, files, kept)
        try:
            yield there
        except BaseException:
            unbroken(_put_back)(scope, files, kept)
            raise
        if there:
            _rename(kept / OLD, kept / DONE)
            _drop_old(scope, kept, issues)
    finally:
        locks.unlock(held)


def put_back_left(scope: str, files: ScopedPath, kept: ScopedPath) -> None:
    """The old venv of project `scope` brought back from `kept`, when the process whose reset put
    it there died: RESET_RUNNING while that still runs."""
    if not (kept / OLD).lexists():
        return
    held = _hold(scope, kept)
    try:
        if (kept / OLD).lexists():
            _bring_back(files, kept)
    except (OSError, HandlerError) as e:
        raise blocked(scope, VENV, e) from None
    finally:
        locks.unlock(held)


def _hold(scope: str, kept: ScopedPath) -> IO[bytes]:
    held = locks.try_lock((kept / HOLDER).os_path_to_write())
    if held is None:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "RESET_RUNNING",
            f"{scope} is being reset, and its venv is not made yet",
            "Wait for that to end, then run this again.",
        )
    return held


def _move_out(scope: str, files: ScopedPath, kept: ScopedPath) -> None:
    try:
        _rename(files / VENV, kept / OLD)
    except OSError as e:
        if e.errno == errno.EXDEV:
            raise scopes.move_error(e, f"the venv of {scope}") from None
        raise blocked(scope, VENV, e, moved=True) from None


def _put_back(scope: str, files: ScopedPath, kept: ScopedPath) -> None:
    if not (kept / OLD).lexists():
        return
    try:
        _bring_back(files, kept)
    except (OSError, HandlerError):
        said = (
            "is kept, and the next call on it puts it back: a program holds a file in the new one"
        )
    else:
        said = "is as it was before the reset"
    sys.stderr.write(f"toft: the venv of {scope} {said}\n")


def _bring_back(files: ScopedPath, kept: ScopedPath) -> None:
    tree.remove_tree(files, VENV)  # what was made of the new one
    _rename(kept / OLD, files / VENV)


def _drop_old(scope: str, kept: ScopedPath, issues: list[Issue]) -> None:
    try:
        tree.remove_tree(kept, DONE)
    except (OSError, HandlerError) as e:
        problem = temp_problems.problem_of(e)
        why = temp_problems.PROBLEMS[problem].why
        fix = "It is out of the project, and only takes room: the next reset deletes it."
        issues.append(Issue("OLD_VENV_LEFT", f"the old venv of {scope} is still there: {why}", fix))


def _rename(one: ScopedPath, to: ScopedPath) -> None:
    os.rename(one.os_path_itself(), to.os_path_itself())
