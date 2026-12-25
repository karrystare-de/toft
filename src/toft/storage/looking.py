"""Looking at projects without a run (the console's Projects screen, ticket 50): the level's
projects (`storage.projects`), where git stands in each (`storage.projects_git`), one project
(`storage.project_look`) and one folder of its files (`storage.project_files`).

Each only reads (`reads_only`): no network, nothing written. So git runs with its optional locks
off (`git status` would rewrite `.git/index`), and which packages are outdated is what the last
`storage.outdated` found. What a project says is read as `storage.project_status` reads it: both
use `Standing`. A part that can't be read is a warning with its fix, and the rest shows."""

from __future__ import annotations

import contextlib
import os
import subprocess
from collections.abc import Iterable, Iterator, Mapping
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
from toft.storage.catalog import OutdatedThen, ScopeRow, TaskResult, read_catalog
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
    may_hold_submodules,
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


@contextlib.contextmanager
def the_rest_shows(row: ScopeRow, problems: list[Issue]) -> Iterator[None]:
    """Why a part of project `row` can't be read is added to `problems`: its other parts, and the
    other projects, show all the same."""
    try:
        yield
    except HandlerError as e:
        problems.append(issue_of(e))
    except OSError:  # a folder of it that the system does not let toft into, say
        problems.append(issue_of(scopes.unreadable(row.name)))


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
        with the_rest_shows(row, problems):
            pinned = self.python(row)
        with the_rest_shows(row, problems):
            config = scopes.scoped(self.tenant, row, VENV_CONFIG, writable=False)
            # `python -m venv` writes it in the computer's own code page
            with contextlib.suppress(FileNotFoundError):  # outdated says so, and how to make it
                venv = venv_version(config.read_bytes().decode("utf-8", errors="replace"))
        return {"pinned": pinned, "venv": venv}

    def packages(self, row: ScopeRow, problems: list[Issue]) -> list[dict[str, str]] | None:
        before = len(problems)
        found = None
        with the_rest_shows(row, problems):
            lock = scopes.scoped(self.tenant, row, LOCK, writable=False)
            found = read_toml(lock, f"Lock it again: toft storage lock {row.name}")
        if len(problems) > before:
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
            return last_results({} if cat is None else cat.task_results(row.id))


def last_results(kept: Mapping[str, TaskResult]) -> dict[str, dict[str, Any] | None]:
    """How the last run of each task whose results are kept ended; None for one that never ran."""
    return {task: kept[task].report() if task in kept else None for task in KEPT_TASKS}


# -- git ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Commit:
    id: str  # its first characters, as git shortens it
    at: str
    subject: str

    def report(self) -> dict[str, str]:
        return {"id": self.id, "at": self.at, "subject": self.subject}


@dataclass(frozen=True, order=True)
class Change:
    """A changed file, with git's two marks for it: how it changed in the index, and since then
    (`.`: it did not). A renamed one is under its new name (`was`: the one it had)."""

    path: str
    marks: str
    was: str | None = None

    @property
    def what(self) -> str:
        if self.marks == "??":
            return "new"
        if "U" in self.marks or self.marks in ("AA", "DD"):
            return "conflict"
        if self.marks[1] == "D":
            return CHANGED["D"]
        return CHANGED.get(self.marks[0]) or CHANGED.get(self.marks[1], "changed")

    @property
    def line(self) -> str:
        """As `git status --short` says it."""
        named = self.path if self.was is None else f"{self.was} -> {self.path}"
        return f"{self.marks.replace('.', ' ')} {named}"


@dataclass(frozen=True)
class GitState:
    """Where git stands in a project: its branch (None on no branch), whether it waits in the
    middle of something (`doing`: a merge), every changed file, and the last commit (None before
    the first one, and where it was not asked for). `unseen`: why a changed file in a submodule
    of its does not show; None when each does."""

    branch: str | None
    doing: str | None
    changes: tuple[Change, ...]
    unseen: Issue | None
    last: Commit | None

    def report(self) -> dict[str, Any]:
        named = [{"path": one.path, "what": one.what} for one in self.changes[:CHANGES_MAX]]
        return {
            **self.brief(),
            "changes": named,
            "last": None if self.last is None else self.last.report(),
        }

    def brief(self) -> dict[str, Any]:
        return {
            "branch": self.branch,
            "doing": self.doing,
            "changed": len(self.changes),
            "unseen": None if self.unseen is None else self.unseen.to_dict(),
        }


def git_state(tenant: TenantContext, row: ScopeRow, *, last: bool = True) -> GitState:
    """Where git stands in project `row`, with nothing its own git config names run and nothing
    written. NOT_INSTALLED, NOT_A_REPOSITORY, GIT_CONFIG_RUNS_COMMAND or GIT_FAILED otherwise."""
    git, root, env = git_to_read(tenant, row)
    unseen = _unseen(git, root, env, row.name)
    said = git_output(
        git, root, env, "status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all",
        f"--ignore-submodules={'none' if unseen is None else 'dirty'}",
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
        unseen=unseen,
        last=_last_commit(git, root, env) if begun and last else None,
    )


def _unseen(git: str, root: Path, env: Mapping[str, str], scope: str) -> Issue | None:
    """Why git is not asked for the changed files in the project's submodules: it would run what
    the config of one of them names. None when it is asked, and where there is no submodule."""
    if not may_hold_submodules(root):
        return None
    try:
        refuse_config_commands(git, root, env, scope)
    except HandlerError as e:
        return issue_of(e)
    return None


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


def _status(said: str) -> tuple[dict[str, str], list[Change]]:
    """`git status --porcelain=v2 --branch -z`: what it says of the branch, and each changed
    file."""
    heads: dict[str, str] = {}
    changes: list[Change] = []
    lines = iter(said.split("\0"))
    for line in lines:
        kind, _, rest = line.partition(" ")
        if kind == "#":
            key, _, value = rest.partition(" ")
            heads[key] = value
        elif kind == "?":
            changes.append(Change(rest, "??"))
        elif kind == "u":  # XY sub m1 m2 m3 mW h1 h2 h3 path
            changes.append(Change(rest.split(" ", 9)[-1], rest[:2]))
        elif kind == "1":  # XY sub mH mI mW hH hI path
            changes.append(Change(rest.split(" ", 7)[-1], rest[:2]))
        elif kind == "2":  # XY sub mH mI mW hH hI X100 path, then the path it had
            changes.append(Change(rest.split(" ", 8)[-1], rest[:2], next(lines, None)))
    return heads, changes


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


@dataclass(frozen=True, kw_only=True)
class ProjectsParams(Params):
    brief: bool = field(
        default=False,
        metadata={"help": "Only what toft keeps of each: no file of a project is read."},
    )


@dataclass(frozen=True)
class Kept:
    """What the level's catalog keeps of its projects, read once for all of them."""

    rows: tuple[ScopeRow, ...] = ()
    results: Mapping[str, Mapping[str, TaskResult]] = field(default_factory=dict)
    outdated: Mapping[str, OutdatedThen] = field(default_factory=dict)
    ports: Mapping[str, int] = field(default_factory=dict)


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
    params_cls = ProjectsParams

    def on_handle(self, request: Request) -> Outcome:
        p: ProjectsParams = request.params
        kept = self.kept()
        lines = [self.kept_line(row, kept) for row in kept.rows]
        if not p.brief:
            with ThreadPoolExecutor(AT_ONCE) as pool:  # each waits for the disk
                read = pool.map(lambda row: self.read(row, kept), kept.rows)
                lines = [{**line, **more} for line, more in zip(lines, read, strict=True)]
        return Outcome(report={"projects": lines})

    def kept(self) -> Kept:
        with read_catalog(self.tenant) as cat:
            if cat is None:
                return Kept()
            return Kept(
                tuple(cat.scopes(kind="project")),
                cat.every_task_result(),
                cat.every_outdated(),
                cat.every_debug_port(),
            )

    def kept_line(self, row: ScopeRow, kept: Kept) -> dict[str, Any]:
        outdated = kept.outdated.get(row.id)
        return {
            **about(row),
            "last": last_results(kept.results.get(row.id, {})),
            "outdated": None if outdated is None else outdated.report(),
        }

    def read(self, row: ScopeRow, kept: Kept) -> dict[str, Any]:
        """What its own files say. `problem`: the first thing that kept a part from being read."""
        problems: list[Issue] = []
        python, kind, missing = None, None, None
        with the_rest_shows(row, problems):
            _refuse_missing(self.tenant, row)
            with the_rest_shows(row, problems):
                python = self.python(row)
            kind = project_kind(_pyproject(self.tenant, row))
            missing = template_gaps(self.tenant, row, kept.ports.get(row.id))
        return {
            "kind": kind,
            "python": python,
            "missing": missing,
            "problem": problems[0].to_dict() if problems else None,
        }


class ProjectsGit(LevelLook):
    """Where git stands in each of the level's projects."""

    name = "storage.projects_git"

    def on_handle(self, request: Request) -> Outcome:
        def state(row: ScopeRow) -> dict[str, Any]:
            problems: list[Issue] = []
            said: dict[str, Any] = dict.fromkeys(("branch", "doing", "changed", "unseen"))
            with the_rest_shows(row, problems):
                said = git_state(self.tenant, row, last=False).brief()
            problem = problems[0].to_dict() if problems else None
            return {"scope": row.name, **said, "problem": problem}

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

        settings, kind, state, missing, readme = None, None, None, None, None
        with the_rest_shows(row, problems):
            settings = self.settings(row)
        with the_rest_shows(row, problems):
            kind = project_kind(_pyproject(self.tenant, row))
        with the_rest_shows(row, problems):
            state = git_state(self.tenant, row)
            problems += [state.unseen] if state.unseen else []
        with the_rest_shows(row, problems):
            missing = template_gaps(self.tenant, row)
        with the_rest_shows(row, problems):
            readme = _readme(self.tenant, row)
        report = {
            **about(row),
            "kind": kind,
            "python": self.python_state(row, problems),
            "packages": packages,
            "outdated": self.outdated_then(row, packages),
            "git": None if state is None else state.report(),
            "last": self.last_results(row),
            "tasks": None if settings is None else _tasks(settings),
            "secrets": None if settings is None else self.asked_secrets(row, settings),
            "port": known_debug_port(self.tenant, row),
            "missing": missing,
            "readme": readme,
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


# -- a place for a new one -------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class PlaceParams(Params):
    scope: str = field(metadata={"help": "The name of the new project, e.g. work/fx."})


class ProjectPlace(ProjectHandler):
    """What is at the place of a project that is not made yet.

    What `storage.create` refuses of its name is refused here too (`SCOPE_EXISTS`). A folder that is
    there already becomes the project's: `holds` counts what is in it, `git` says whether it is a
    repository. Nothing is made."""

    name = "storage.project_place"
    params_cls = PlaceParams
    safety_tier = "S0"
    reads_only = True
    hidden = True
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        p: PlaceParams = request.params
        name = scopes.validate_scope_name(p.scope)
        with read_catalog(self.tenant) as cat:
            if cat is None:  # no scope was ever made here
                folder = scopes.checked_folder(self.tenant, name)
            else:
                _, folder = scopes.planned(
                    cat, self.tenant, name, "project", alias=None, classification=None,
                    purpose=None, who=self.requester(request),
                )  # fmt: skip
        try:
            held = os.listdir(folder)
        except FileNotFoundError:
            held = None
        except OSError:
            raise scopes.unreadable(name) from None
        there = held is not None
        report = {
            "scope": name,
            "there": there,
            "holds": len(held or ()),
            "git": ".git" in (held or ()),
        }
        return Outcome(report=report)


HANDLERS: Iterable[type[ProjectHandler]] = (
    Projects, ProjectsGit, ProjectLook, ProjectFiles, ProjectPlace,
)  # fmt: skip
