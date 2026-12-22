"""The rest of a project's life, run from main through storage (the design's "Storage as the
Makefile"): approving the secrets it asks for (`approve_secrets`), a debug run VS Code
attaches to (`debug`), where it stands (`project_status`), a rebuilt venv
(`project_reset`), its distributions (`build`), main's escape hatch (`command`) and opening
it in VS Code (`open`). `project_update` is in `updating.py`.

Every one refuses a scope that is not a project (`NOT_A_PROJECT`), a runtime included. A
process each starts in the project gets the clean set of variables (`projects.
clean_variables`); a debug run gets the approved secrets too, as a task does."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import sysconfig
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path, PurePath, PureWindowsPath
from typing import Any

from toft.contracts import Issue, Status
from toft.core import jupyter
from toft.core.checkout import LOCK
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Outcome, Request
from toft.storage import scopes, temp_problems, template, tree, uv
from toft.storage.catalog import ScopeRow, StorageCatalog, read_catalog
from toft.storage.configs import split_command
from toft.storage.copying import ask, interactive
from toft.storage.packages import PackageHandler
from toft.storage.projects import (
    APPROVE,
    KEPT_TASKS,
    PROJECT_FIELD,
    PYPROJECT,
    ProjectFolder,
    ProjectHandler,
    RunParams,
    ScopeParams,
    Variables,
    find_uv,
    git_command,
    git_output,
    git_variables,
    launcher_folder,
    link_tool,
    not_installed,
    path_key,
    port_taken,
    project_debug_port,
    read_toml,
    refuse_config_commands,
    rest_field,
    run_variables,
    without_own_venv,
)
from toft.storage.uv import DIST, VENV
from toft.storage.writing import invalid_params

# -- approve_secrets ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class ApproveParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    confirm: bool = field(
        default=False,
        metadata={"help": "Approve without the question (needed off a terminal)."},
    )


def _pairs(approvals: dict[str, str], names: set[str] | list[str]) -> list[dict[str, str]]:
    return [{"name": name, "profile": approvals[name]} for name in sorted(names)]


class ApproveSecrets(ProjectHandler):
    """Approve the secrets the project's pyproject.toml asks for; its runs then get them.

    By variable prefix and vault profile: from then on its tasks, tests and debug runs get
    them, until its pyproject.toml asks for others. A terminal shows them and asks; elsewhere
    pass --confirm. A profile this session can't use (missing, or for another environment) is
    a warning."""

    name = "storage.approve_secrets"
    params_cls = ApproveParams
    history_keys = ("added", "removed")

    def on_handle(self, request: Request) -> Outcome:
        p: ApproveParams = request.params
        row = self.project(p.scope)
        self.refuse_changes()
        wanted = self.settings(row).secrets
        with StorageCatalog.for_tenant(self.tenant) as cat:
            before = cat.approvals(row.id)
        added = {name for name, profile in wanted.items() if before.get(name) != profile}
        removed = {name for name, profile in before.items() if wanted.get(name) != profile}
        if (added or removed) and not p.confirm:
            self.confirmed(row.name, wanted)
        if added or removed:
            with StorageCatalog.for_tenant(self.tenant) as cat, cat.transaction():
                cat.approve(row.id, wanted)
        report: dict[str, Any] = {
            "scope": row.name,
            "approved": dict(sorted(wanted.items())),
            "added": _pairs(dict(wanted), added),
            "removed": _pairs(before, removed),
        }
        # approved all the same: the profile may be added, or the run made in its environment
        return Outcome(report=report, warnings=tuple(self.profile_issues(wanted)))

    def confirmed(self, scope: str, wanted: Mapping[str, str]) -> None:
        """Show what the project asks for and ask the person at the terminal: CONFIRM_REQUIRED
        off a terminal, NOT_APPROVED for anything but yes."""
        again = f"{APPROVE.format(scope=scope)} --confirm"
        if not interactive():
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "CONFIRM_REQUIRED",
                "approving a project's secrets needs a confirmation",
                f"Run it in a terminal to be asked, or pass --confirm (confirm=True): {again}",
            )
        lines = [f"  {name} -> vault profile {profile}" for name, profile in sorted(wanted.items())]
        print(
            f"{scope} asks for these secrets (its pyproject.toml, which its own code can change):",
            *(lines or ["  (none: any approval it has is dropped)"]),
            sep="\n",
            file=sys.stderr,
        )
        if ask("Approve them? [y/N] ").strip().lower() not in ("y", "yes"):
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "NOT_APPROVED",
                "the secrets were not approved",
                f"Nothing changed. Answer y to approve them, or: {again}",
            )


# -- debug ---------------------------------------------------------------------------------------

# a task's first word that is Python itself: debugpy runs the rest (`-m mod`, `file.py`, `-c`)
PYTHON_WORD = re.compile(r"^python(3(\.\d+)?)?(\.exe)?$", re.IGNORECASE)


USER_PORTS = range(1024, 65536)  # a port a program may listen on without the system's rights
NO_DEBUGPY = "No module named debugpy"
CANT_LISTEN = "Can't listen for client connections"  # debugpy's words when its port is taken
TAIL_LINES = 40  # the last lines of a debug run's output, read for these words


@dataclass(frozen=True, kw_only=True)
class DebugParams(RunParams):
    port: int | None = field(
        default=None,
        metadata={
            "help": "The port to wait on, 1024-65535 (default: the project's, which its "
            "launch.json's Attach connects to)."
        },
    )
    args: tuple[str, ...] = field(
        default=(), metadata=rest_field("Words passed on to the task, e.g. -- -k name.")
    )


def debug_words(command: Sequence[str], listen: str) -> list[str]:
    """A task's command run under debugpy, which waits on `listen` for a client: Python's own
    words go to debugpy as they are (`python -m p` debugs `-m p`); any other program is run
    as the module of its name (`pytest -x` debugs `-m pytest -x`)."""
    first, *rest = command
    head = ["python", "-m", "debugpy", "--listen", listen, "--wait-for-client"]
    if PYTHON_WORD.match(PurePath(first).name):
        return [*head, *rest]
    return [*head, "-m", first, *rest]


def port_busy(port: int) -> HandlerError:
    """DEBUG_PORT_BUSY: something on this machine holds 127.0.0.1:`port` (another debug run,
    say), so debugpy can't wait there."""
    return HandlerError(
        ErrorCategory.CONFLICT,
        "DEBUG_PORT_BUSY",
        f"{template.DEBUG_HOST}:{port}, where a debug run waits, is taken",
        "End the other debug run (in VS Code: stop it, or let it finish), or the program "
        f"holding the port, then retry; or wait on another port with --port. VS Code's "
        f'"{template.ATTACH}" connects to the project\'s own port.',
    )


def debug_port(tenant: TenantContext, row: ScopeRow, asked: int | None) -> int:
    """The port a debug run of project `row` waits on: `asked`, or the project's own."""
    if asked is None:
        return project_debug_port(tenant, row)
    if asked not in USER_PORTS:
        raise invalid_params(
            f"port {asked} is not one a debug run can wait on",
            f"Give a port from {USER_PORTS.start} to {USER_PORTS.stop - 1}, or leave --port "
            "out for the project's own.",
        )
    return asked


class Debug(ProjectHandler):
    """Run a project task under debugpy, waiting on 127.0.0.1 for VS Code to attach.

    It waits on the project's own port, which its launch.json's "Attach to a debug run toft
    started" connects to, so two projects debug at once. The run gets the project's
    approved secrets, as a task does."""

    name = "storage.debug"
    params_cls = DebugParams
    history_keys = ("task", "listen", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: DebugParams = request.params
        row = self.project(p.scope)
        port = debug_port(self.tenant, row, p.port)
        listen = f"{template.DEBUG_HOST}:{port}"
        if port_taken(port):
            raise port_busy(port)
        ready = self.ready_task(row, p.task)
        argv = [ready.project.uv, "run", "--no-sync", "--project", str(ready.project.root), "--"]
        words = [*argv, *debug_words(split_command(ready.command), listen), *p.args]
        print(
            f"toft: {p.task} of {row.name} waits on {listen} for VS Code to attach: run "
            f'"{template.ATTACH}" in its Run and Debug view.',
            file=sys.stderr,
            flush=True,
        )
        tail: deque[str] = deque(maxlen=TAIL_LINES)
        code = self.spawn_in(ready.project.root, words, ready.env, tail=tail, secrets=ready.secrets)
        report = {
            "scope": row.name,
            "task": p.task,
            "command": ready.command,
            "listen": listen,
            "exit_code": code,
        }
        warnings = ready.project.warnings
        if code == 0:
            return Outcome(report=report, warnings=warnings)
        failed = debug_failure(row, p.task, code, port, "\n".join(tail))
        return Outcome(status=Status.FAILED, report=report, errors=(failed,), warnings=warnings)


def debug_failure(row: ScopeRow, task: str, code: int, port: int, output: str) -> Issue:
    """Why a debug run failed, as its output says: debugpy could not listen (its port was
    taken after the check, by a run started at the same time), debugpy is missing, or the
    task itself failed."""
    if CANT_LISTEN in output:
        return issue_of(port_busy(port))
    again = f"toft storage debug {row.name} {task}"
    hint = f"Its output is above; fix it, then debug it again: {again}."
    if NO_DEBUGPY in output:
        hint = (
            f"The project's venv has no debugpy: add it to the dev group, toft storage uv "
            f"{row.name} -- add --dev debugpy, then debug it again: {again}."
        )
    return Issue(
        "TASK_FAILED",
        f"task {task} of {row.name} exited with code {code} under the debugger",
        hint,
        ErrorCategory.EXTERNAL,
    )


# -- project_status ------------------------------------------------------------------------------

VENV_CONFIG = f"{VENV}/pyvenv.cfg"  # the venv's Python: `version_info` (uv), `version` (venv)


def issue_of(e: HandlerError) -> Issue:
    return Issue(e.code, e.message, e.hint, e.category)


def venv_version(text: str) -> str | None:
    """The Python version a venv's `pyvenv.cfg` names."""
    found = dict(
        (key.strip().lower(), value.strip())
        for key, sep, value in (line.partition("=") for line in text.splitlines())
        if sep
    )
    return found.get("version_info") or found.get("version")


def locked_packages(lock: dict[str, Any]) -> list[dict[str, str]]:
    """The packages a `uv.lock` holds (`uv.lock_packages`), name and version, by name: the
    project's own (an editable or virtual source, with no version) left out."""
    found = []
    for package in uv.lock_packages(lock):
        source = package.get("source")
        if "version" not in package or (
            isinstance(source, Mapping) and {"editable", "virtual"} & source.keys()
        ):
            continue
        found.append({"name": str(package["name"]), "version": str(package["version"])})
    return sorted(found, key=lambda p: p["name"].lower())


class ProjectStatus(ProjectHandler):
    """Show where the project stands: Python, packages, outdated ones, git, last lint and test.

    Its Python, its locked packages and the outdated ones, its git branch and changes, and
    how the last lint and test toft ran ended. It reads the project's own files each time, so
    a package added from VS Code's terminal shows."""

    name = "storage.project_status"
    params_cls = ScopeParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        p: ScopeParams = request.params
        row = self.project(p.scope)
        root = scopes.checked_folder(self.tenant, row.name)
        problems: list[Issue] = []
        report = {
            "scope": row.name,
            "python": self.python_state(row, problems),
            "packages": self.packages(row, problems),
            "outdated": self.outdated(row, problems),
            "git": self.git_state(row, root, problems),
            "last": self.last_results(row),
        }
        return Outcome(report=report, warnings=tuple(problems))

    def python_state(self, row: ScopeRow, problems: list[Issue]) -> dict[str, str | None]:
        """The Python its `.python-version` pins, and the one its venv has (None before a
        sync made it)."""
        pinned = venv = None
        try:
            pinned = self.python(row)
        except HandlerError as e:
            problems.append(issue_of(e))
        try:
            config = scopes.scoped(self.tenant, row, VENV_CONFIG, writable=False)
            venv = venv_version(config.read_text())
        except FileNotFoundError:
            pass  # no venv yet: outdated says so, with how to make it
        except HandlerError as e:  # a link out of the project, say
            problems.append(issue_of(e))
        return {"pinned": pinned, "venv": venv}

    def packages(self, row: ScopeRow, problems: list[Issue]) -> list[dict[str, str]] | None:
        lock = scopes.scoped(self.tenant, row, LOCK, writable=False)
        try:
            found = read_toml(lock, f"Lock it again: toft storage lock {row.name}")
        except HandlerError as e:
            problems.append(issue_of(e))
            return None
        if found is None:
            problems.append(
                Issue(
                    "NOT_LOCKED",
                    f"{row.name} has no {LOCK} yet",
                    f"Lock its packages: toft storage lock {row.name}",
                    ErrorCategory.NOT_FOUND,
                )
            )
            return None
        return locked_packages(found)

    def outdated(self, row: ScopeRow, problems: list[Issue]) -> list[dict[str, Any]] | None:
        """`storage.outdated`'s packages, or None, with its reason, when it failed."""
        result = self.context.dispatch("storage.outdated", scope=row.name, check=False)
        if result.status is Status.SUCCESS:
            return list(result.report["packages"])
        problems.extend(result.errors)
        return None

    def git_state(self, row: ScopeRow, root: Path, problems: list[Issue]) -> dict[str, Any] | None:
        """Its branch and its changes (`git status --porcelain`), with nothing the project's
        own git config names run."""
        try:
            git = git_command()
            env = git_variables(self.tenant, row, root)
            refuse_config_commands(git, root, env, row.name)
        except HandlerError as e:
            problems.append(issue_of(e))
            return None
        branch = git_output(git, root, env, "branch", "--show-current")
        listed = git_output(git, root, env, "status", "--porcelain", "--untracked-files=all")
        if branch is None or listed is None:
            problems.append(
                Issue(
                    "GIT_FAILED",
                    f"git could not read the state of {row.name}",
                    f"See git's own message: toft storage git {row.name} -- status",
                    ErrorCategory.EXTERNAL,
                )
            )
            return None
        return {"branch": branch.strip() or None, "changes": listed.splitlines()}

    def last_results(self, row: ScopeRow) -> dict[str, dict[str, Any] | None]:
        with read_catalog(self.tenant) as cat:
            kept = {} if cat is None else cat.task_results(row.id)
        return {task: kept[task].report() if task in kept else None for task in KEPT_TASKS}


# -- project_reset and build ---------------------------------------------------------------------

TOP_CACHES = (VENV, ".pytest_cache", ".ruff_cache")  # at the project's top
CACHE = "__pycache__"  # anywhere in it
NOT_WALKED = (".git", *TOP_CACHES)


def caches(files: ScopedPath) -> list[str]:
    """The caches in a project's folder (`files`), by path: its venv, pytest's and ruff's at
    its top, and each `__pycache__` in it. A link is one as itself, never followed."""
    found = [name for name in TOP_CACHES if (files / name).lexists()]
    pending = [(files, "")]
    while pending:
        folder, at = pending.pop()
        for entry in folder.iterdir():
            path = f"{at}/{entry.name}" if at else entry.name
            if entry.name == CACHE:
                found.append(path)
            elif path not in NOT_WALKED and not entry.is_link() and entry.is_dir():
                pending.append((entry, path))
    return sorted(found)


@dataclass(frozen=True, kw_only=True)
class ResetParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    dry_run: bool = field(
        default=False, metadata={"help": "List the caches it would remove, and remove nothing."}
    )


# how a cache toft could not remove goes, by the problem it had (temp_problems.problem_of)
RESET_FIXES = {
    temp_problems.BUSY: "A program holds a file in it (VS Code's Python, a terminal or a "
    "kernel on the venv?): close it",
    temp_problems.ACCESS_DENIED: "Check that you may delete the files in it (their "
    "permissions, or a read-only folder)",
    temp_problems.READ_ONLY_LINK: "A read-only file in it is a hard link, whose mark is the "
    "other file's too: delete that file by hand (`del /f`)",
    temp_problems.OUTSIDE: "A link in it led elsewhere, and toft followed none: delete the "
    "link by hand",
}


def reset_blocked(scope: str, path: str, e: OSError | HandlerError) -> HandlerError:
    """RESET_BLOCKED: cache `path` (relative to the project) could not be removed; the
    message says why, the hint how to free it. No full path: the project names it."""
    problem = temp_problems.problem_of(e)
    why = temp_problems.PROBLEMS[problem].why if problem in temp_problems.PROBLEMS else ""
    fix = RESET_FIXES.get(problem, "Close what uses it, or delete it by hand")
    return HandlerError(
        ErrorCategory.RESOURCE,
        "RESET_BLOCKED",
        f"{path} of {scope} could not be removed: {why or 'deleting it failed'}",
        f"{fix}, then retry: toft storage project_reset {scope}",
    )


class ProjectReset(ProjectHandler):
    """Clear the project's caches and make its venv again from uv.lock.

    The caches: its venv, pytest's, ruff's and each __pycache__. The venv is made again by
    toft's own sync; --dry-run lists the caches and removes nothing."""

    name = "storage.project_reset"
    asks_first = "The project's caches and its venv are deleted; then the venv is made again."
    params_cls = ResetParams
    history_keys = ("dry_run", "removed", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: ResetParams = request.params
        row = self.project(p.scope)
        root = scopes.checked_folder(self.tenant, row.name)
        report: dict[str, Any] = {"scope": row.name, "dry_run": p.dry_run}
        if p.dry_run:
            files = scopes.scoped(self.tenant, row, writable=False)
            return Outcome(report={**report, "removed": caches(files)})
        project = self.prepare(row, root)
        report["removed"] = self.removed(project)
        try:
            report["exit_code"] = uv.sync(self, project)
        except uv.UvFailed as e:
            failed = {**report, "exit_code": e.exit_code}
            return Outcome(
                status=Status.FAILED, report=failed, errors=(e.issue(),), warnings=project.warnings
            )
        return Outcome(report=report, warnings=project.warnings)

    def removed(self, project: uv.Project) -> list[str]:
        """Remove each cache of the project: RESET_BLOCKED at the first that stays, before
        any sync over a venv half removed."""
        found = caches(project.files)
        for path in found:
            holder, _, name = path.rpartition("/")
            try:
                tree.remove_tree(project.files / holder if holder else project.files, name)
            except OSError as e:
                raise reset_blocked(project.scope, path, e) from None
        return found


class Build(PackageHandler):
    """Build the project's distributions into dist/, offline, without main's index variables.

    An sdist and a wheel, with the build backend toft's sync puts in its venv, as the
    project's own code builds there."""

    name = "storage.build"
    params_cls = ScopeParams
    history_keys = ("built", "exit_code")

    def before(self, p: ScopeParams, row: ScopeRow, folder: ProjectFolder) -> None:
        pyproject = folder.top / PYPROJECT
        if "build-system" not in (read_toml(pyproject, f"Fix its {PYPROJECT}.") or {}):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "BUILD_SETTING_MISSING",
                f"{row.name} says nothing of how it is built: its {PYPROJECT} has no "
                "[build-system]",
                f"Add the template's: toft storage project_update {row.name} (see what it "
                "adds first with --dry-run).",
            )

    def act(self, p: ScopeParams, project: uv.Project, first: None) -> dict[str, Any]:
        failed = partial(uv.uv_failed, project.scope, "build")

        def build() -> int:
            # the venv's own Python, which the sync before this has just made
            words = [
                "build", str(project.root), "--python", str(self.venv_python(project)),
                "--out-dir", str(project.root / DIST), "--offline", "--no-build-isolation",
            ]  # fmt: skip
            return uv.run_uv(self, project, words, failed, index=False)

        was = written(project.files / DIST)
        code = uv.sync(self, project, with_backends=build)
        now = written(project.files / DIST)
        built = sorted(f"{DIST}/{name}" for name, at in now.items() if was.get(name) != at)
        return {"built": built, "exit_code": code}


def written(folder: ScopedPath) -> dict[str, int]:
    """When each file in `folder` was last written, by name (none when it is missing)."""
    if not folder.is_dir() or folder.is_link():
        return {}
    return {f.name: f.stat().st_mtime_ns for f in folder.iterdir() if f.is_file()}


# -- command -------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class CommandParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    args: tuple[str, ...] = field(
        default=(),
        metadata=rest_field(
            "A program and its words, e.g. -- python -m pip --version. The program is one on "
            "PATH or a path in the project."
        ),
    )


ON_PATH = (
    "Name a program on PATH (toft's own folders are left off it), or one in the project by "
    "its path (tools/fix.cmd)."
)


class Command(ProjectHandler):
    """Run one program in the project's folder with the clean variables: main's escape hatch.

    None of the project's secrets. The run and its exit code are recorded, its words are
    not."""

    name = "storage.command"
    asks_first = (
        "The program runs on this machine with your rights, and toft can't take back what it does."
    )
    params_cls = CommandParams
    safety_tier = "S2"
    history_keys = ("program", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: CommandParams = request.params
        row = self.project(p.scope)
        if not p.args:
            raise invalid_params(
                "no program given",
                f"Name the program, then its words: toft storage command {row.name} -- "
                "python -m pip --version",
            )
        self.refuse_changes()
        root = scopes.checked_folder(self.tenant, row.name)
        variables = run_variables(self.tenant, row, list(filter(None, [find_uv()])))
        first, *words = p.args
        exe = self.program(row, root, first, variables.env)
        code = self.spawn_in(root, [exe, *words], variables.env)
        report = {"scope": row.name, "program": program_name(first), "exit_code": code}
        if code == 0:
            return Outcome(report=report, warnings=variables.warnings)
        failed = Issue(
            "COMMAND_FAILED",
            f"{program_name(first)} exited with code {code} in {row.name}",
            "Its own output is above; fix what it says, then run it again.",
            ErrorCategory.EXTERNAL,
        )
        return Outcome(
            status=Status.FAILED, report=report, errors=(failed,), warnings=variables.warnings
        )

    def program(self, row: ScopeRow, root: Path, first: str, env: dict[str, str]) -> str:
        """The program `first` names: one on the run's PATH by its name, or a file in the
        project by its path. COMMAND_NOT_FOUND, or COMMAND_REFUSED for a path out of the
        project (toft's own programs among them)."""
        name = program_name(first)
        named = PureWindowsPath(first)
        if named.drive and not named.root:  # `C:x`: x in the current folder of drive C:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "COMMAND_REFUSED",
                f"{first} names a program in the current folder of drive {named.drive}, which "
                "is main's own, not the project's",
                ON_PATH,
            )
        if not any(sep in first for sep in ("/", "\\")):
            found = find_on_path(first, env.get(path_key(env), ""))
            if found is None:
                raise HandlerError(
                    ErrorCategory.NOT_FOUND,
                    "COMMAND_NOT_FOUND",
                    f"no program {name} on the PATH a run in {row.name} has",
                    ON_PATH,
                )
            return found
        refused = HandlerError(
            ErrorCategory.PERMISSION,
            "COMMAND_REFUSED",
            f"{name} is not in {row.name}: a path names a program in the project",
            ON_PATH,
        )
        relative = in_folder(root, first)
        if relative is None:
            raise refused
        try:
            exe = scopes.scoped(self.tenant, row, relative, writable=False)
            found_file = exe.is_file()
        except HandlerError:  # `..`, or a link out of the project
            raise refused from None
        if not found_file:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "COMMAND_NOT_FOUND",
                f"no program {relative} in {row.name}",
                ON_PATH,
            )
        return str(exe.os_path_to_read())


UNFILLED = re.compile(r"%[^%]+%")  # a variable nothing filled in: `%TOOLS%`


def find_on_path(name: str, path: str) -> str | None:
    """Program `name` in the folders of `path` (a PATH value) alone, with the extensions
    `PATHEXT` names on Windows. Not `shutil.which`, which looks in main's own current folder
    first there. An entry that is no folder of its own is skipped: a relative one (`bin`,
    `.`: main's current folder), one holding a variable nothing filled in (`%TOOLS%`), and
    on Windows one without a drive (`\\tools`, on the current drive)."""
    endings = [""]
    if os.name == "nt":
        known = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
        if not any(name.lower().endswith(e.lower()) for e in known):
            endings = known
    for folder in path.split(os.pathsep):
        if not os.path.isabs(folder) or UNFILLED.search(folder):
            continue
        if os.name == "nt" and not PureWindowsPath(folder).drive:
            continue
        for ending in endings:
            candidate = os.path.join(folder, name + ending)
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
    return None


def in_folder(root: Path, path: str) -> str | None:
    """`path` relative to the folder `root` (an absolute one only when it is in it), with
    `/`; None when it is not in it by its name."""
    if not os.path.isabs(path) and not PurePath(path).drive:
        return path.replace("\\", "/")
    try:
        relative = os.path.relpath(path, root)
    except ValueError:  # another drive
        return None
    if relative == os.pardir or relative.startswith(os.pardir + os.sep):
        return None
    return relative.replace(os.sep, "/")


def program_name(first: str) -> str:
    """A program's name, without its folder: what run history keeps of a command."""
    return os.path.basename(first.replace("\\", "/")) or first


# -- open ----------------------------------------------------------------------------------------

CODE_HINT = (
    "Install VS Code (https://code.visualstudio.com/), then put its `code` command on PATH: in "
    "VS Code, run Shell Command: Install 'code' command in PATH from the Command Palette (on "
    "Windows its installer does it). Every other project operation works without it; the "
    "project's folder is toft storage path {scope}."
)
TOFT = "toft"
NOT_FOR_CODE = ("VIRTUAL_ENV", "UV")  # with every TOFT_* and UV_*: main's, not VS Code's


def main_toft() -> str | None:
    """Main's own venv's `toft` command, or None (a toft run from no venv, or without it)."""
    if sys.prefix == sys.base_prefix:
        return None
    return find_on_path(TOFT, sysconfig.get_path("scripts"))


def code_variables(tenant: TenantContext, row: ScopeRow) -> Variables:
    """What VS Code gets: main's variables but toft's own (a session's token among them) and
    main's venv (`VIRTUAL_ENV`, uv's, its folders on PATH), so its terminals and Python find
    the project's venv. Its buttons call `toft` by name: when main's venv held the only one,
    PATH starts with a folder holding that launcher alone (`projects.launcher_folder`)."""
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith(("TOFT_", "UV_")) and name.upper() not in NOT_FOR_CODE
    }
    key = path_key(env)
    path = without_own_venv(env.get(key, ""))
    if find_on_path(TOFT, path) is None:
        launcher = main_toft()
        if launcher is None:
            return Variables({**env, key: path}, (no_toft(row),))
        folder = launcher_folder(tenant, row)
        link_tool(Path(launcher), folder)
        path = os.pathsep.join(filter(None, (str(folder), path)))
    return Variables({**env, key: path})


def no_toft(row: ScopeRow) -> Issue:
    return Issue(
        "TOFT_NOT_ON_PATH",
        "VS Code's buttons call toft by name, and its PATH holds no toft command",
        "Install toft's command into main's venv (uv sync in toft's checkout), then open "
        f"the project again: toft storage open {row.name}.",
    )


class Open(ProjectHandler):
    """Open the project in VS Code, with its `code` command.

    VS Code gets main's variables but toft's own and main's venv (`code_variables`)."""

    name = "storage.open"
    params_cls = ScopeParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        p: ScopeParams = request.params
        row = self.project(p.scope)
        root = scopes.checked_folder(self.tenant, row.name)
        code = jupyter.find_code()
        if code is None:
            raise not_installed("VS Code's `code` command", CODE_HINT.format(scope=row.name))
        variables = code_variables(self.tenant, row)
        launch_code(code, root, variables.env, row)
        return Outcome(report={"scope": row.name, "path": str(root)}, warnings=variables.warnings)


def launch_code(code: str, root: Path, env: dict[str, str], row: ScopeRow) -> None:
    """`code .` in the project's folder: one constant argument, the folder as cwd, since
    `code` is a batch file on Windows, where a path in its arguments could be read as
    commands. OPEN_FAILED when it can't start, does not end, or ends with an error."""
    path = f"toft storage path {row.name} gives it"
    try:
        exit_code = jupyter.launch([code, "."], cwd=root, env=env)
    except subprocess.TimeoutExpired:
        raise open_failed(
            f"VS Code's `code` command did not end within {jupyter.LAUNCH_TIMEOUT} seconds",
            f"If no VS Code window shows the project, run `code .` in its folder to see why "
            f"({path}).",
        ) from None
    except OSError as e:
        raise open_failed(
            f"VS Code's `code` command could not start: {e.strerror or e}",
            f"Check that `code --version` runs; reinstall its shell command if it does not. "
            f"Or open the folder from VS Code (File > Open Folder): {path}.",
        ) from None
    if exit_code != 0:
        raise open_failed(
            f"VS Code's `code` command ended with exit code {exit_code}",
            f"Run `code .` in the project's folder to see why, or open it from VS Code "
            f"(File > Open Folder): {path}.",
        )


def open_failed(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.EXTERNAL, "OPEN_FAILED", message, hint)


HANDLERS = (ApproveSecrets, Debug, ProjectStatus, ProjectReset, Build, Command, Open)
