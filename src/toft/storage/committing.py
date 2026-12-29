"""The machine's git in a project's folder (`storage.git`): any of its commands, with nothing of the
repository's own run. One that puts files into git says when a `.env` is among what git has."""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import unbroken
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft.storage import env_files, halfway, scopes
from toft.storage.projects import (
    DIFFING,
    GIT_PASS,
    GIT_SAFE,
    NO_DIFF_COMMANDS,
    PROJECT_FIELD,
    ProjectHandler,
    find_uv,
    git_command,
    git_folder,
    git_variables,
    refuse_config_commands,
    rest_field,
    run_variables,
)

KEEPING = frozenset({"add", "stage", "commit"})  # what puts files into git


@dataclass(frozen=True, kw_only=True)
class GitParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    args: tuple[str, ...] = field(
        default=(), metadata=rest_field("A git command and its words, e.g. status, or -- log -3.")
    )


class Git(ProjectHandler):
    """Run the machine's git in the project's folder, with its hooks and fsmonitor off."""

    name = "storage.git"
    asks_first = "git can drop commits and changes, and toft can't bring them back."
    params_cls = GitParams
    history_keys = ("command", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: GitParams = request.params
        row = self.project(p.scope)
        if not p.args or p.args[0].startswith("-"):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "the first word must be a git command, not an option"
                if p.args
                else "no git command given",
                f"Name the command first, its options after it: toft storage git {row.name} -- "
                "status --short. An option before the command (-c, -C) is refused, so "
                "nothing can switch the hooks back on.",
            )
        self.refuse_changes()
        git = git_command()
        root = scopes.checked_folder(self.tenant, row.name)
        if not root.is_dir():
            raise scopes.folder_missing(row.name)
        env = git_variables(self.tenant, row, root)
        refuse_config_commands(git, root, env, row.name)
        variables = run_variables(self.tenant, row, [git, *filter(None, [find_uv()])])
        env.update(variables.env)
        env.update({k: v for k, v in os.environ.items() if k.upper() in GIT_PASS})
        args = list(p.args)
        if args[0] in DIFFING:  # a diff driver or textconv the attributes name runs nothing
            args[1:1] = NO_DIFF_COMMANDS
        files = scopes.scoped(self.tenant, row, writable=True)
        locks = halfway.GitLocks(files, root, git_folder(root))
        keeps = None if args[0] in halfway.STOPPABLE else halfway.GIT_GOES_ON
        try:
            code = self.spawn_in(root, [git, "-C", str(root), *GIT_SAFE, *args], env, keeps=keeps)
        except Exception:
            raise
        except BaseException:  # it was ended part way
            unbroken(locks.drop)(args[0])
            raise
        if code != 0:
            raise git_failed(row.name, p.args[0], code, locks.in_the_way())
        report = {"scope": row.name, "command": p.args[0], "exit_code": code}
        warnings = variables.warnings
        if p.args[0] in KEEPING:
            warnings = (*warnings, *env_files.now_held(self.tenant, row))
        return Outcome(report=report, warnings=warnings)


def git_failed(scope: str, command: str, code: int, locks: Sequence[str]) -> HandlerError:
    """GIT_FAILED; with `locks`, files that say another git is at work, which one and what to do."""
    said, hint = "", "git's own message is above; fix what it says, then run it again."
    if locks:
        said = f": {' and '.join(locks)} was there already"
        hint = (
            "Another git at work in the project makes that file (VS Code's, a terminal's): wait "
            "for it to end, then run this again. With none at work, one that was ended left it: "
            f"delete it in the project's folder (toft storage show {scope} gives it)."
        )
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "GIT_FAILED",
        f"git {command} exited with code {code} in {scope}{said}",
        hint,
    )


HANDLERS = (Git,)
