"""Looking at projects without a run (the console's Projects screen, ticket 50): the level's
projects (`storage.projects`), where git stands in each (`storage.projects_git`), one project
(`storage.project_look`) and one folder of its files (`storage.project_files`).

Each only reads (`reads_only`): no network, nothing written. So git runs with its optional locks
off (`git status` would rewrite `.git/index`), and which packages are outdated is what the last
`storage.outdated` found. What a project says is read as `storage.project_status` reads it: both
use `Standing`. A part that can't be read is a warning with its fix, and the rest shows."""

from __future__ import annotations

import subprocess
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.checkout import LOCK, normal
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Outcome, Request
from toft.storage import scopes, temp_folders, template, uv
from toft.storage.browsing import listed_in, place_of, shown_entry
from toft.storage.catalog import ScopeRow, read_catalog
from toft.storage.configs import ProjectKind
from toft.storage.projects import (
    GIT_READS,
    GIT_SAFE,
    GIT_TIMEOUT,
    KEPT_TASKS,
    PROJECT_FIELD,
    PYPROJECT,
    ProjectHandler,
    ScopeParams,
    Settings,
    clean_variables,
    git_command,
    git_folder,
    git_output,
    known_debug_port,
    read_toml,
    refuse_config_commands,
)
from toft.storage.reading import SKIP_DIRS
from toft.storage.updating import template_gaps
from toft.storage.uv import VENV

VENV_CONFIG = f"{VENV}/pyvenv.cfg"  # the venv's Python: `version_info` (uv), `version` (venv)
README_MAX = 200_000  # bytes of a README that a page shows
README_NAMES = ("README.md", "readme.md", "Readme.md", "README.markdown")
CHANGES_MAX = 500  # changed files that are named; all are counted
AT_ONCE = 4  # projects whose git is asked at the same time
SHOWN = 500  # entries of a folder in one answer, unless asked for more
MOST = 5_000
# what git was doing when it stopped to wait for the owner: the file or folder it keeps then
WAITING = (
    ("MERGE_HEAD", "merge"),
    ("rebase-merge", "rebase"),
    ("rebase-apply", "rebase"),
    ("CHERRY_PICK_HEAD", "cherry-pick"),
    ("REVERT_HEAD", "revert"),
    ("BISECT_LOG", "bisect"),
)
# what `git status --porcelain=v2` says of a file, in the words a page shows
CHANGED = {"A": "new", "D": "deleted", "R": "renamed", "C": "new"}


def issue_of(e: HandlerError) -> Issue:
    return Issue.from_error(e)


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


class Standing(ProjectHandler):
    """What `storage.project_status` and the looks here say of a project, read from its own
    files each time. A part that can't be read adds why to `problems`, and is None."""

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

    def last_results(self, row: ScopeRow) -> dict[str, dict[str, Any] | None]:
        with read_catalog(self.tenant) as cat:
            kept = {} if cat is None else cat.task_results(row.id)
        return {task: kept[task].report() if task in kept else None for task in KEPT_TASKS}


# -- git ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Commit:
    id: str  # its first characters, as git shortens it
    at: str
    subject: str

    def report(self) -> dict[str, str]:
        return {"id": self.id, "at": self.at, "subject": self.subject}


@dataclass(frozen=True)
class GitState:
    """Where git stands in a project: its branch (None on no branch), whether it waits in the
    middle of something (`doing`: a merge), every changed file with how it changed, and the last
    commit (None before the first one, and where it was not asked for)."""

    branch: str | None
    doing: str | None
    changes: tuple[tuple[str, str], ...]
    last: Commit | None

    def report(self) -> dict[str, Any]:
        named = [{"path": path, "what": what} for path, what in self.changes[:CHANGES_MAX]]
        return {
            "branch": self.branch,
            "doing": self.doing,
            "changed": len(self.changes),
            "changes": named,
            "last": None if self.last is None else self.last.report(),
        }


def git_state(tenant: TenantContext, row: ScopeRow, *, last: bool = True) -> GitState:
    """Where git stands in project `row`, with nothing its own git config names run and nothing
    written. NOT_INSTALLED, NOT_A_REPOSITORY, GIT_CONFIG_RUNS_COMMAND or GIT_FAILED otherwise."""
    git, root, env = git_to_read(tenant, row)
    # `dirty`: to look for changes in a submodule, git would run what its own config names
    said = git_output(
        git, root, env, "status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all",
        "--ignore-submodules=dirty",
    )  # fmt: skip
    if said is None:
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "GIT_FAILED",
            f"git could not read the state of {row.name}",
            f"See git's own message: toft storage git {row.name} -- status",
        )
    heads, changes = _status(said)
    head = heads.get("branch.head")
    begun = heads.get("branch.oid") not in (None, "(initial)")
    kept = git_folder(root)
    doing = next((what for name, what in WAITING if kept and (kept / name).exists()), None)
    return GitState(
        branch=None if head == "(detached)" else head,
        doing=doing,
        changes=tuple(sorted(changes)),
        last=_last_commit(git, root, env) if begun and last else None,
    )


def git_to_read(tenant: TenantContext, row: ScopeRow) -> tuple[str, Path, dict[str, str]]:
    """git, the project's folder and the clean variables, for calls that only read: no temp
    folder is made for them."""
    git = git_command()
    root = scopes.checked_folder(tenant, row.name)
    if not root.is_dir():
        raise scopes.folder_missing(row.name)
    if git_folder(root) is None:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "NOT_A_REPOSITORY",
            f"{row.name} has no git repository",
            f"Make one: toft storage git {row.name} init. Then commit its files.",
        )
    env = clean_variables(tenant.temp / temp_folders.PROJECTS / row.id)
    env["GIT_CEILING_DIRECTORIES"] = str(root.parent)
    refuse_config_commands(git, root, env, row.name, submodules=False)
    return git, root, env


def _status(said: str) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """`git status --porcelain=v2 --branch -z`: what it says of the branch, and each changed
    path with how it changed."""
    heads: dict[str, str] = {}
    changes: list[tuple[str, str]] = []
    lines = iter(said.split("\0"))
    for line in lines:
        kind, _, rest = line.partition(" ")
        if kind == "#":
            key, _, value = rest.partition(" ")
            heads[key] = value
        elif kind == "?":
            changes.append((rest, "new"))
        elif kind == "u":  # XY sub m1 m2 m3 mW h1 h2 h3 path
            changes.append((rest.split(" ", 9)[-1], "conflict"))
        elif kind == "1":  # XY sub mH mI mW hH hI path
            changes.append((rest.split(" ", 7)[-1], _change(rest[:2])))
        elif kind == "2":  # XY sub mH mI mW hH hI X100 path, then the path it had
            changes.append((rest.split(" ", 8)[-1], _change(rest[:2])))
            next(lines, None)
    return heads, changes


def _change(marks: str) -> str:
    """How a file changed, from its two marks (in the index, then in the folder)."""
    if marks[1] == "D":
        return CHANGED["D"]
    return CHANGED.get(marks[0]) or CHANGED.get(marks[1], "changed")


def _last_commit(git: str, root: Path, env: Mapping[str, str]) -> Commit | None:
    asked = ("log", "-1", "--no-show-signature", "--format=%h%x00%cI%x00%s")
    said = (git_output(git, root, env, *asked) or "").rstrip("\n").split("\0")
    return Commit(*said) if len(said) == 3 else None


def ignored(tenant: TenantContext, row: ScopeRow, paths: list[str]) -> set[str]:
    """Those of `paths` (in project `row`) that git leaves out and does not hold already."""
    if not paths:
        return set()
    git, root, env = git_to_read(tenant, row)
    try:
        done = subprocess.run(
            [git, "-C", str(root), *GIT_SAFE, "check-ignore", "--stdin", "-z"],
            env={**env, **GIT_READS},
            input="\0".join(paths).encode("utf-8", "surrogateescape"),
            capture_output=True,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        done = None
    if done is None or done.returncode not in (0, 1):  # 1: none of them
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "GIT_FAILED",
            f"git could not say which files of {row.name} it leaves out",
            f"See git's own message: toft storage git {row.name} -- status",
        )
    return set(done.stdout.decode("utf-8", "surrogateescape").split("\0"))


# -- the projects of a level ---------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class NoParams(Params):
    pass


class LevelLook(Standing):
    """A look at every project of the level."""

    params_cls = NoParams
    safety_tier = "S0"
    reads_only = True
    hidden = True
    recorded = False

    def rows(self) -> list[ScopeRow]:
        with read_catalog(self.tenant) as cat:
            return [] if cat is None else cat.scopes(kind="project")


class Projects(LevelLook):
    """The level's projects: what each is, its Python, how its last lint and test ended, and the
    parts of the template it lacks. Git is asked beside it (`storage.projects_git`)."""

    name = "storage.projects"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"projects": [self.line(row) for row in self.rows()]})

    def line(self, row: ScopeRow) -> dict[str, Any]:
        """One project. `problem`: the first thing that kept a part of it from being read."""
        problems: list[Issue] = []
        python, kind, missing = None, None, None
        try:
            _refuse_missing(self.tenant, row)
            python = self.python_state(row, problems)["pinned"]
            kind = project_kind(self.toml(row))
            missing = template_gaps(self.tenant, row)
        except HandlerError as e:
            problems.append(issue_of(e))
        with read_catalog(self.tenant) as cat:
            outdated = None if cat is None else cat.outdated(row.id)
        return {
            **about(row),
            "kind": kind,
            "python": python,
            "missing": missing,
            "last": self.last_results(row),
            "outdated": None if outdated is None else outdated.report(),
            "problem": problems[0].to_dict() if problems else None,
        }

    def toml(self, row: ScopeRow) -> dict[str, Any]:
        return _pyproject(self.tenant, row)


class ProjectsGit(LevelLook):
    """Where git stands in each of the level's projects."""

    name = "storage.projects_git"

    def on_handle(self, request: Request) -> Outcome:
        def state(row: ScopeRow) -> dict[str, Any]:
            try:
                found = git_state(self.tenant, row, last=False)
            except HandlerError as e:
                said = {"branch": None, "doing": None, "changed": None}
                return {"scope": row.name, **said, "problem": issue_of(e).to_dict()}
            said = {"branch": found.branch, "doing": found.doing, "changed": len(found.changes)}
            return {"scope": row.name, **said, "problem": None}

        with ThreadPoolExecutor(AT_ONCE) as pool:  # each waits for git, a process
            return Outcome(report={"projects": list(pool.map(state, self.rows()))})


def about(row: ScopeRow) -> dict[str, Any]:
    """What a project's row says of it."""
    classification = None if row.classification is None else str(row.classification)
    return {
        "id": row.id,
        "scope": row.name,
        "status": row.status,
        "purpose": row.purpose,
        "classification": classification,
        "updated_at": row.updated_at,
    }


def project_kind(meta: Mapping[str, Any]) -> str | None:
    """The kind of project its `pyproject.toml` says it is; None when it says none toft knows."""
    tool = meta.get("tool")
    toft = tool.get("toft") if isinstance(tool, Mapping) else None
    kind = toft.get("kind") if isinstance(toft, Mapping) else None
    return kind if kind in set(ProjectKind) else None


def _pyproject(tenant: TenantContext, row: ScopeRow) -> dict[str, Any]:
    path = scopes.scoped(tenant, row, PYPROJECT, writable=False)
    return read_toml(path, f"Fix its {PYPROJECT}, then retry.") or {}


def _refuse_missing(tenant: TenantContext, row: ScopeRow) -> None:
    if not scopes.checked_folder(tenant, row.name).is_dir():
        raise scopes.folder_missing(row.name)


# -- one project -----------------------------------------------------------------------------------


class ProjectLook(Standing):
    """One project as its page shows it: what `storage.project_status` says, but for which packages
    are outdated, which asks the network (the last answer is shown, with when it was); and its
    tasks, the secrets it asks for (names only), its debug port, the parts of the template it lacks
    and its README."""

    name = "storage.project_look"
    params_cls = ScopeParams
    safety_tier = "S0"
    reads_only = True
    hidden = True
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        p: ScopeParams = request.params
        row = self.project_row(p.scope)
        _refuse_missing(self.tenant, row)
        problems: list[Issue] = []
        packages = self.packages(row, problems)

        def part[T](read: Any) -> Any:
            try:
                return read()
            except HandlerError as e:
                problems.append(issue_of(e))
                return None

        settings: Settings | None = part(lambda: self.settings(row))
        meta = part(lambda: _pyproject(self.tenant, row))
        state = part(lambda: git_state(self.tenant, row))
        report = {
            **about(row),
            "kind": None if meta is None else project_kind(meta),
            "python": self.python_state(row, problems),
            "packages": packages,
            "outdated": self.outdated_then(row, packages),
            "git": None if state is None else state.report(),
            "last": self.last_results(row),
            "tasks": None if settings is None else _tasks(settings),
            "secrets": None if settings is None else self.asked_secrets(row, settings),
            "port": known_debug_port(self.tenant, row),
            "missing": part(lambda: template_gaps(self.tenant, row)),
            "readme": part(lambda: _readme(self.tenant, row)),
        }
        # the same file may fail more than one part, in the same words but for the fix
        said = {(one.code, one.message): one for one in reversed(problems)}
        return Outcome(report=report, warnings=tuple(reversed(said.values())))

    def asked_secrets(self, row: ScopeRow, settings: Settings) -> list[dict[str, Any]]:
        """The secrets it asks for, by name: never a value, which only the vault has."""
        with read_catalog(self.tenant) as cat:
            approved = {} if cat is None else cat.approvals(row.id)
        return [
            {"name": name, "profile": profile, "approved": approved.get(name) == profile}
            for name, profile in sorted(settings.secrets.items())
        ]

    def outdated_then(
        self, row: ScopeRow, packages: list[dict[str, str]] | None
    ) -> dict[str, Any] | None:
        """What the last `storage.outdated` found, without the packages that `uv.lock` has at
        another version since; None when it never ran."""
        with read_catalog(self.tenant) as cat:
            kept = None if cat is None else cat.outdated(row.id)
        if kept is None:
            return None
        report = kept.report()
        if packages is not None:
            now = {normal(p["name"]): p["version"] for p in packages}
            still = [p for p in kept.packages if now.get(normal(p["name"])) == p["installed"]]
            report["packages"] = still
        return report


def _tasks(settings: Settings) -> list[dict[str, Any]]:
    return [
        {"name": name, "command": command, "default": name in template.DEFAULT_TASKS}
        for name, command in sorted(settings.tasks.items())
    ]


def _readme(tenant: TenantContext, row: ScopeRow) -> dict[str, Any] | None:
    """The start of its README, as text; None when it has none."""
    for name in README_NAMES:
        path = scopes.scoped(tenant, row, name, writable=False)
        if not path.is_file():
            continue
        with path.open("rb") as file:
            data = file.read(README_MAX + 1)
        text = data[:README_MAX].decode("utf-8", errors="ignore").removeprefix("\ufeff")
        return {"name": path.name, "text": text, "more": len(data) > README_MAX}
    return None


# -- its files -------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class FilesParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    dir: str = field(
        default="", metadata={"help": "The folder in the project (default: its top folder)."}
    )
    limit: int = field(
        default=SHOWN, metadata={"help": f"At most this many entries, up to {MOST:,}."}
    )


class ProjectFiles(ProjectHandler):
    """What is in one folder of a project, its folders first: what git keeps or would keep.

    `.git`, `.venv` and other rebuildable folders are left out, and so is what git ignores
    (`left_out` counts them). A link is listed as one, and never followed out of the project."""

    name = "storage.project_files"
    params_cls = FilesParams
    safety_tier = "S0"
    reads_only = True
    hidden = True
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        p: FilesParams = request.params
        if not 1 <= p.limit <= MOST:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"`limit` must be from 1 to {MOST}",
                "Open the project in VS Code to look through a longer folder.",
            )
        row = self.project_row(p.scope)
        folder = scopes.scoped(self.tenant, row, p.dir, writable=False)
        if SKIP_DIRS & set(folder.relative.split("/")):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "FOLDER_LEFT_OUT",
                "git's own folder, a venv and caches are not shown here",
                f"Open the project itself: toft storage open {row.name}",
            )
        found = sorted(listed_in(folder, row.name), key=place_of)
        kept = [entry for entry in found if entry.name not in SKIP_DIRS]
        warnings: tuple[Issue, ...] = ()
        try:
            out = ignored(self.tenant, row, [_in(folder, entry.name) for entry in kept])
            kept = [entry for entry in kept if _in(folder, entry.name) not in out]
        except HandlerError as e:  # git can't say: the files show all the same
            warnings = (issue_of(e),)
        report = {
            "scope": row.name,
            "dir": folder.relative,
            "entries": [shown_entry(entry) for entry in kept[: p.limit]],
            "total": len(kept),
            "more": len(kept) > p.limit,
            "left_out": len(found) - len(kept),
        }
        return Outcome(report=report, warnings=warnings)


def _in(folder: ScopedPath, name: str) -> str:
    return f"{folder.relative}/{name}" if folder.relative else name


HANDLERS: Iterable[type[ProjectHandler]] = (Projects, ProjectsGit, ProjectLook, ProjectFiles)
