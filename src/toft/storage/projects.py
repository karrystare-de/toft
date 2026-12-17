"""Projects: a scope of kind `project` holds the owner's own code and venv, worked on in VS
Code. Storage writes its template and first commit (`scaffold`) and runs what it needs (its
tasks, lint, format, test and git), each with a clean set of variables
(`clean_variables`): no `TOFT_*`, toft not on the path, none of main's variables but the
system variables uv and git need. Nothing in the project can reach toft.

The boundary prevents mistakes, not hostile code: project code runs as the same OS user,
unsandboxed. Every process toft starts in a project starts in `spawn`, from an argv list,
never through a shell."""

from __future__ import annotations

import contextlib
import difflib
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.redact import redact
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import (
    HOME_VARIABLE,
    TenantContext,
    default_tenant,
    read_tenants,
    toft_home,
)
from toft.dispatch import Outcome, Request
from toft.storage import scopes, temp_folders, temp_problems, template, tree, uv
from toft.storage.base import StorageHandler
from toft.storage.catalog import ScopeRow, read_catalog
from toft.storage.configs import (
    ENV_ALLOW,
    ENV_NAME,
    PROXY_VARIABLES,
    PYTHON_VERSION,
    TASK_NAME,
    UV_INDEX_VARIABLES,
    ProjectConfig,
    check_env_names,
    check_task,
    split_command,
)
from toft.storage.template import Template

TEMP_VARIABLES = ("TEMP", "TMP", "TMPDIR")
TOFT_COMMANDS = ("toft", "toft.exe", "toft.cmd", "toft.bat")
# The repository's own config could name commands git runs (fsmonitor, hooks): never them.
GIT_SAFE = ("-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}")
# The first commit is toft's, made the same on every machine: toft's name, no signing, and
# the files stored as written (LF), whatever the owner's line-end settings.
FIRST_COMMIT_SETTINGS = (
    "-c", "user.name=toft", "-c", "user.email=toft@localhost", "-c", "commit.gpgsign=false",
    "-c", "core.autocrlf=false", "-c", "core.safecrlf=false",
)  # fmt: skip
FIRST_COMMIT = "New project from toft's template"
GIT_TIMEOUT = 60
# what `storage.git` adds to the clean variables, so push and pull use the owner's own SSH
# agent: a socket's path, no secret
GIT_PASS = ("SSH_AUTH_SOCK",)
# Keys of a repository's own config that make git run a command: (section, subsection: True
# required, False none, None either, variables: None any). Git never reads them from a
# project's config here (GIT_CONFIG_RUNS_COMMAND); the owner's own global config stays trusted.
COMMAND_KEYS: tuple[tuple[str, bool | None, frozenset[str] | None], ...] = (
    ("core", False, frozenset({
        "sshcommand", "pager", "editor", "askpass", "fsmonitor", "hookspath", "gitproxy",
        "alternaterefscommand",
    })),
    ("diff", False, frozenset({"external"})),
    ("diff", True, frozenset({"textconv", "command"})),
    ("filter", True, frozenset({"clean", "smudge", "process"})),
    ("merge", True, frozenset({"driver"})),
    ("remote", True, frozenset({"uploadpack", "receivepack"})),
    ("credential", None, frozenset({"helper"})),
    ("gpg", None, frozenset({"program"})),
    ("sequence", False, frozenset({"editor"})),
    ("alias", False, None),  # `!cmd`, or options such as `-c core.pager=...`
    ("pager", False, None),
    ("difftool", True, frozenset({"cmd"})),
    ("mergetool", True, frozenset({"cmd"})),
    ("interactive", False, frozenset({"difffilter"})),
    ("protocol", None, frozenset({"allow"})),  # `ext::` runs a command
)  # fmt: skip
INCLUDES = ("include", "includeif")  # a file of config: refused when it is outside the repo
BOOLEANS = frozenset({"", "true", "false", "yes", "no", "on", "off", "1", "0"})
# commands that would run a diff driver or textconv the repository's attributes name
DIFFING = frozenset({"diff", "log", "show"})
NO_DIFF_COMMANDS = ("--no-ext-diff", "--no-textconv")
GIT_HINT = "Install git (https://git-scm.com/downloads) so `git` is on PATH, then retry."
UV_HINT = "Install uv (https://docs.astral.sh/uv/getting-started/installation/), then retry."
NEW_PROJECT = "Create one: toft storage create NAME --kind project"
PYPROJECT = "pyproject.toml"
PYTHON_FILE = ".python-version"
UV_TOML = "uv.toml"
VENV = ".venv"
# what uv writes in a project: each must be the project's own, never a link out of it
UV_WRITES = (VENV, "uv.lock", "dist")
TOOLS_FOLDER = "bin"  # in a project's temp: the uv and git toft found, when PATH lost them
TAIL_LINES = 40  # lines of uv's output kept for its reason, which is at the end
# the variables whose values a run's output hides: an entry (`name=URL` in UV_INDEX: its
# URL alone), a URL in one, and a login (`user:password@`, with or without a scheme)
NETWORK_VARIABLES = UV_INDEX_VARIABLES | PROXY_VARIABLES
ENTRY = re.compile(r"[\s,]+")
NAMED = re.compile(r"^[A-Za-z0-9_.-]+=")
INDEX_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s,]+")
URL_LOGIN = re.compile(r"(?:^|(?<=://))([^/@\s]+)@")


# -- the tools -------------------------------------------------------------------------------


def find_uv() -> str | None:
    """The uv toft uses: the one on main's PATH."""
    return shutil.which("uv")


def find_git() -> str | None:
    """The git on main's PATH."""
    return shutil.which("git")


def not_installed(tool: str, hint: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED, "NOT_INSTALLED", f"{tool} is not installed", hint
    )


def uv_command() -> str:
    uv = find_uv()
    if uv is None:
        raise not_installed("uv", UV_HINT)
    return uv


def git_command() -> str:
    git = find_git()
    if git is None:
        raise not_installed("git", GIT_HINT)
    return git


def buttons_template(tenant: TenantContext, row: ScopeRow, config: ProjectConfig) -> Template:
    """What a project's files are made from. VS Code's buttons name the tenant only when toft
    would not take it by default, and `TOFT_HOME` only when it is set."""
    home = toft_home()
    default = default_tenant(read_tenants(home))
    return Template(
        scope=row.name,
        config=config,
        tenant=None if default == tenant.name else tenant.name,
        toft_home=home if os.environ.get(HOME_VARIABLE) else None,
    )


# -- the clean set of variables ----------------------------------------------------------------


def clean_variables(temp: Path) -> dict[str, str]:
    """The variables every run toft starts in a project gets: main's system variables in
    `ENV_ALLOW` and nothing else (no `TOFT_*`, no `VIRTUAL_ENV`, no `PYTHONPATH`, no
    session token), toft's venv and every folder holding a `toft` command taken off
    `PATH`, `TEMP`, `TMP` and `TMPDIR` set to `temp`, and `UV_NO_CONFIG=1`, so no user's
    `uv.toml` moves the project's installs."""
    env = {
        name: value
        for name, value in os.environ.items()
        if name.upper() in ENV_ALLOW and name.upper() not in TEMP_VARIABLES
    }
    key = path_key(env)
    env[key] = without_toft(env.get(key, ""))
    for name in TEMP_VARIABLES:
        env[name] = str(temp)
    env["UV_NO_CONFIG"] = "1"
    return env


def path_key(env: Mapping[str, str]) -> str:
    """The name PATH has in `env` (Windows keeps its case as given)."""
    return next((name for name in env if name.upper() == "PATH"), "PATH")


def without_toft(path: str) -> str:
    """`path` (a PATH value) without toft's own venv, nor any folder holding a `toft` command
    (a uv tool or pipx install of it)."""
    return os.pathsep.join(split_path(path)[0])


def split_path(path: str) -> tuple[list[str], list[str]]:
    """The folders of `path` (a PATH value) a project's runs keep, and those left off because
    they hold a `toft` command, toft's own venv aside (nothing of the owner's is there). A
    toft run from a Python that is no venv has no venv of its own to drop: its prefix may be
    `/usr`, which every program needs."""
    own = _normal(sys.prefix) if sys.prefix != sys.base_prefix else None
    kept: list[str] = []
    dropped: list[str] = []
    for entry in path.split(os.pathsep):
        if not entry:
            continue
        full = _normal(entry)
        if own is not None and (full == own or full.startswith(own.rstrip(os.sep) + os.sep)):
            continue
        if any(os.path.isfile(os.path.join(entry, name)) for name in TOFT_COMMANDS):
            dropped.append(entry)
            continue
        kept.append(entry)
    return kept, dropped


def _normal(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


@dataclass(frozen=True)
class Variables:
    """A run's variables, and the warnings about what PATH lost."""

    env: dict[str, str]
    warnings: tuple[Issue, ...] = ()


def run_variables(tenant: TenantContext, row: ScopeRow, tools: Sequence[str]) -> Variables:
    """The clean variables of a run in project `row`. When PATH lost the folder of a tool
    toft found (`tools`: its uv and git) because that folder holds a `toft` command, the run
    gets the tool through `bin/` in the project's temp, and a PATH_FOLDER_DROPPED warning
    names the folder: its other programs are gone from the run too."""
    env = clean_variables(project_temp(tenant, row))
    key = path_key(env)
    kept, dropped = split_path(os.environ.get(key, ""))
    on_path = {_normal(folder) for folder in kept}
    lost = [tool for tool in tools if _normal(os.path.dirname(tool)) not in on_path]
    if lost:
        # made and checked as the temp folder is; the links go in it by its real path
        folder = _temp_folder(tenant, row.id, TOOLS_FOLDER)
        for tool in lost:
            link_tool(Path(tool), folder)
        env[key] = os.pathsep.join([str(folder), *kept])
    return Variables(env, tuple(_path_dropped(folder, row.name) for folder in dropped))


def _path_dropped(folder: str, scope: str) -> Issue:
    return Issue(
        "PATH_FOLDER_DROPPED",
        f"{folder} is left off the PATH of runs in {scope}: it holds a toft command, so no "
        "program in it reaches the project",
        "uv and git still reach the project, through toft's own folder in its temp. To give "
        "the project the folder's other programs, keep toft's command in a folder of its "
        "own, and put that folder on PATH.",
    )


def link_tool(tool: Path, folder: Path) -> None:
    """`tool` in `folder` under its own name: a link where the system allows one, a copy
    otherwise. One already there that is the same file, or a copy of it, stays."""
    target = folder / tool.name
    if target.exists() and _same_tool(target, tool):
        return
    stage = folder / f".{tool.name}.{os.getpid()}.part"
    with contextlib.suppress(FileNotFoundError):
        stage.unlink()
    for make in (os.symlink, os.link):
        try:
            make(tool, stage)
            break
        except OSError:  # no right to make a link here, or another drive
            continue
    else:
        shutil.copy2(tool, stage)
    os.replace(stage, target)


def _same_tool(target: Path, tool: Path) -> bool:
    if os.path.samefile(target, tool):
        return True
    a, b = target.stat(), tool.stat()
    return (a.st_size, a.st_mtime_ns) == (b.st_size, b.st_mtime_ns)


def index_variables() -> dict[str, str]:
    """Main's uv index variables, for toft's own uv calls only."""
    return {k: v for k, v in os.environ.items() if k.upper() in UV_INDEX_VARIABLES}


def network_secrets(env: Mapping[str, str]) -> tuple[str, ...]:
    """What spawn hides of the index and proxy variables in `env` (others are left alone):
    each entry whole (a `name=URL` entry's URL, so the index's name still shows), each URL
    in one, with its login and without it as uv shows it (a token may sit in its path), and
    each login, with its password alone, wherever a program shows it. Longest first, so a
    longer one goes whole."""
    found: set[str] = set()
    for name, value in env.items():
        if name.upper() not in NETWORK_VARIABLES:
            continue
        for entry in ENTRY.split(value):
            entry = NAMED.sub("", entry).rstrip("/")
            urls = [url.rstrip("/") for url in INDEX_URL.findall(entry)]
            for text in (entry, *urls, *(URL_LOGIN.sub("", url) for url in urls)):
                if len(text) >= 4:  # a shorter one would hide every match of it
                    found.add(text)
            for login in URL_LOGIN.findall(entry):
                found.add(login + "@")
                secret = login.partition(":")[2] or login
                if len(secret) >= 4:
                    found.add(secret)
    return tuple(sorted(found, key=len, reverse=True))


def unwritten_index(index: Mapping[str, str]) -> dict[str, str]:
    """Main's index variables `index` as `uv add` takes them without writing them down: it
    writes an index given as UV_DEFAULT_INDEX or UV_INDEX into the project's pyproject.toml
    (`[[tool.uv.index]]`, which git keeps), never one given as UV_INDEX_URL or
    UV_EXTRA_INDEX_URL (uv 0.13.1). The same indexes, in the same order; a UV_INDEX entry's
    name is dropped."""
    given = {k.upper(): v for k, v in index.items()}
    default = given.get("UV_DEFAULT_INDEX") or given.get("UV_INDEX_URL")
    named = [NAMED.sub("", e) for e in ENTRY.split(given.get("UV_INDEX", "")) if e]
    extra = [*named, *(e for e in ENTRY.split(given.get("UV_EXTRA_INDEX_URL", "")) if e)]
    out = {"UV_INDEX_URL": default} if default else {}
    return out | ({"UV_EXTRA_INDEX_URL": " ".join(extra)} if extra else {})


def project_temp(tenant: TenantContext, row: ScopeRow) -> Path:
    """Where a project's runs keep their temporary files: `temp/projects/<scope id>` in the
    tenant's folder, made on first use."""
    return _temp_folder(tenant, row.id)


def _temp_folder(tenant: TenantContext, *names: str) -> Path:
    """`temp/projects/<names>`, made (0700) each folder through the checked one above it
    (`temp_folders.made`), as its real path, for the processes a run starts. A link on the
    way that leads elsewhere (at `temp/` too) is PATH_OUTSIDE_SCOPE, whose fix names it:
    nothing is made through it."""
    try:
        made = temp_folders.made(tenant, temp_folders.PROJECTS, *names)
    except HandlerError as exc:
        link = temp_folders.link_on_the_way(tenant, temp_folders.PROJECTS, *names)
        if link is None:
            raise
        hint = temp_folders.remove_link(link)
        raise HandlerError(exc.category, exc.code, exc.message, hint) from None
    return made.os_path_to_write()


# -- processes ---------------------------------------------------------------------------------


def spawn(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    hide: Sequence[str] = (),
    tail: deque[str] | None = None,
    stdout: IO[bytes] | None = None,
) -> int:
    """Run `argv` (a list, never a shell string) in `cwd` with exactly `env`, and give its
    exit code. Its output, stdout and stderr together, is copied to toft's stderr line by
    line, each text in `hide` shown as `***`, so it reaches the terminal and the run's log,
    and `--json` keeps stdout for the result. Nothing is read from stdin. `tail` keeps the
    last lines shown, for an error to quote; with `stdout` (a file), the program's stdout
    goes there instead, as data for toft to read, and only its stderr is shown."""
    try:
        process = subprocess.Popen(
            list(argv),
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if stdout is None else stdout,
            stderr=subprocess.STDOUT if stdout is None else subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        hint = "Check that it is still installed, then retry."
        raise not_installed(Path(argv[0]).stem, hint) from None
    with process:
        shown = process.stdout if stdout is None else process.stderr
        assert shown is not None
        try:
            for line in shown:
                for text in hide:
                    line = line.replace(text, "***")
                sys.stderr.write(line)
                if tail is not None:
                    tail.append(line)
        except BaseException:
            process.kill()
            raise
        return process.wait()


def git_variables(tenant: TenantContext, row: ScopeRow, root: Path) -> dict[str, str]:
    """The clean variables, and a ceiling at the project's folder: git never climbs above it
    to a repository the folder happens to sit in."""
    env = clean_variables(project_temp(tenant, row))
    env["GIT_CEILING_DIRECTORIES"] = str(root.parent)
    return env


def refuse_config_commands(git: str, root: Path, env: Mapping[str, str], scope: str) -> None:
    """GIT_CONFIG_RUNS_COMMAND when the project's own git config (includes followed) sets a
    key that makes git run a command, or includes a file from outside the project. Listing
    it runs nothing. A folder with no repository has no config of its own."""
    listed = git_output(git, root, env, "config", "--local", "--list", "--null", "--includes")
    if listed is None:
        if os.path.lexists(root / ".git"):
            raise HandlerError(
                ErrorCategory.EXTERNAL,
                "GIT_FAILED",
                f"git could not read the git config of {scope}",
                f"Check .git/config in the project's folder (toft storage show {scope} gives "
                "it): git reads it before anything else.",
            )
        return
    found = []
    for item in listed.split("\0"):
        key, newline, value = item.partition("\n")
        if key and runs_command(key, value if newline else None, root):
            found.append(re.sub(r"//[^/@\s]*@", "//", key))  # a URL's login stays out
    if found:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "GIT_CONFIG_RUNS_COMMAND",
            f"the git config of {scope} sets keys that run a command: {', '.join(found)}",
            f"Check each one, then remove it in the project's folder (toft storage show "
            f"{scope} gives it): git config --local --unset KEY, or delete its line in "
            ".git/config (or in the file an include names). toft runs no command a project's "
            "own config names; your global git config stays yours.",
        )


def runs_command(key: str, value: str | None, root: Path) -> bool:
    """Whether config `key` (`section[.subsection].variable`) makes git run a command, or
    includes a file from outside `root`."""
    section, _, rest = key.partition(".")
    subsection, _, variable = rest.rpartition(".")
    section, variable = section.lower(), variable.lower()
    if section in INCLUDES and variable == "path":
        return value is None or _outside(value, root)
    if section == "core" and variable == "fsmonitor" and (value or "").lower() in BOOLEANS:
        return False  # off, or git's own daemon: no command
    for name, sub, variables in COMMAND_KEYS:
        if name != section or (sub is not None and sub != bool(subsection)):
            continue
        if variables is None or variable in variables:
            return True
    return False


def _outside(path: str, root: Path) -> bool:
    """Whether config file `path` (relative to `.git`, `~` for the user's folder) is outside
    `root`."""
    return not uv.inside(os.path.join(".git", os.path.expanduser(path)), root)


def git_output(git: str, root: Path, env: Mapping[str, str], *args: str) -> str | None:
    """`git -C root args` with hooks and fsmonitor off: its stdout, or None when it fails."""
    try:
        done = subprocess.run(
            [git, "-C", str(root), *GIT_SAFE, *args],
            env=dict(env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


# -- the template --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tools:
    """The git and uv a new project is made with."""

    git: str
    uv: str


def tools() -> Tools:
    """git and uv, or NOT_INSTALLED for the first one missing: a project needs both."""
    return Tools(git=git_command(), uv=uv_command())


def project_config(value: ProjectConfig | Mapping[str, Any] | None) -> ProjectConfig:
    """A project's config from what `storage.create` was given: a config, a mapping (JSON on
    the CLI) or nothing."""
    if isinstance(value, ProjectConfig):
        return value
    return ProjectConfig.from_dict(value or {})


def scaffold(
    row: ScopeRow, *, tenant: TenantContext, config: ProjectConfig, found: Tools
) -> scopes.Filled:
    """Write the template's files that are not there yet, then `git init` and one first
    commit of them: `scopes.create`'s setup for a project. Returns what it did and an undo
    that removes what it made; when it fails, it undoes itself before it raises. A folder
    that already holds a git repository keeps it, and gets no commit."""
    root = scopes.checked_folder(tenant, row.name)
    made = buttons_template(tenant, row, config)
    written: list[ScopedPath] = []
    folders: list[ScopedPath] = []
    repo = root / ".git"
    made_repo = False

    def undo() -> None:
        for path in reversed(written):
            path.unlink(missing_ok=True)
        for path in reversed(folders):
            with contextlib.suppress(OSError):  # one that gained a file of someone else's
                path.rmdir()
        if made_repo and not _git_removed(tenant, row):
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "PROJECT_UNDO_INCOMPLETE",
                f"making project {row.name!r} failed, and its new .git could not be removed",
                f"Close the programs using {root}, delete its .git folder, then retry.",
            )

    try:
        kept = []
        for rel, text in template.project_files(made).items():
            path = scopes.scoped(tenant, row, rel, writable=True)
            if path.exists():
                kept.append(rel)
                continue
            for folder in _missing_folders(path):
                folder.mkdir()
                folders.append(folder)
            path.write_text(text)
            written.append(path)
        report: dict[str, Any] = {
            "project_kind": config.kind.value,
            "package": template.package_name(row.name),
            "files": [p.relative for p in written],
            "kept": kept,
            "first_commit": None,
        }
        if os.path.lexists(repo):
            report["note"] = (
                "the folder already holds a git repository, so toft made no commit: add "
                f"and commit the new files with toft storage git {row.name} add ."
            )
        elif not written:
            report["note"] = "the folder already held every file of the template: no git init"
        else:
            made_repo = True
            env = git_variables(tenant, row, root)
            kept_by_git = [p for p in report["files"] if p not in template.local_files(made)]
            report["first_commit"] = first_commit(found.git, root, env, kept_by_git)
    except BaseException:
        undo()
        raise
    return scopes.Filled(report, undo)


def _missing_folders(path: ScopedPath) -> list[ScopedPath]:
    """The folders on the way to `path` that are not there yet, outermost first."""
    missing: list[ScopedPath] = []
    here = path.parent
    while here.relative and not here.exists():
        missing.insert(0, here)
        here = here.parent
    return missing


def first_commit(git: str, root: Path, env: Mapping[str, str], files: Sequence[str]) -> str:
    """`git init` in `root`, without git's template (so no hook sample, nor the owner's
    template's hooks), then one commit of `files` (added even when the owner's own
    gitignore would leave one out); its id. GIT_FAILED when a step fails."""
    steps: list[tuple[str, ...]] = [
        ("init", "-q", "--template="),
        (*FIRST_COMMIT_SETTINGS, "add", "--force", "--", *files),
        (*FIRST_COMMIT_SETTINGS, "commit", "-q", "--no-verify", "-m", FIRST_COMMIT),
    ]
    for step in steps:
        if git_output(git, root, env, *step) is None:
            raise HandlerError(
                ErrorCategory.EXTERNAL,
                "GIT_FAILED",
                "git could not make the project's first commit",
                "Check that `git init` and `git commit` work in the tenant's files folder, "
                "then retry: nothing was kept.",
            )
    return (git_output(git, root, env, "rev-parse", "HEAD") or "").strip()


def discard_temp(tenant: TenantContext, row: ScopeRow) -> Issue | None:
    """Remove project `row`'s temp folder (caches, the tools folder), as its scope goes to
    the trash: a restore makes a new one. It is deleted as the sweep deletes (`storage.tree`):
    nothing through a link that leads elsewhere, at `temp/` or `temp/projects/` too. A
    PROJECT_TEMP_LEFT warning, with the problem, when it would not go; the sweep removes it
    once it is free."""
    folder = tenant.temp / temp_folders.PROJECTS / row.id
    try:
        holder = temp_folders.folder(tenant, temp_folders.PROJECTS)
        if holder is not None:
            tree.remove_tree(holder, row.id)
    except (OSError, HandlerError) as exc:
        problem = temp_problems.problem_of(exc)
        link = temp_folders.link_on_the_way(tenant, temp_folders.PROJECTS, row.id)
        return Issue(
            "PROJECT_TEMP_LEFT",
            f"{folder} could not be removed ({problem}): {temp_problems.PROBLEMS[problem].why}",
            temp_folders.remove_link(link)
            if link is not None
            else "Nothing to do now: it holds only caches. The next toft command's sweep "
            "tries again, and toft doctor lists it, with its fix, if it stays.",
        )
    return None


def _git_removed(tenant: TenantContext, row: ScopeRow) -> bool:
    """Project `row`'s `.git` removed as the sweep removes (`storage.tree`): links as links,
    git's read-only objects too; False when something stayed (an undo reports it, never
    raises past the failure it undoes)."""
    try:
        tree.remove_tree(scopes.scoped(tenant, row, writable=True), ".git")
    except (OSError, HandlerError):
        return False
    return True


# -- a project's settings ------------------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    """What a project's `pyproject.toml` says under `[tool.toft]`: its tasks, its variables
    and the secrets it asks for."""

    tasks: dict[str, str] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)
    secrets: dict[str, str] = field(default_factory=dict)


def read_settings(pyproject: ScopedPath) -> Settings:
    """`[tool.toft]` of a project's `pyproject.toml`, checked again at each run: the file is
    the project's own code, so it may have changed since the template wrote it. A missing
    file has no tasks."""
    meta = read_toml(pyproject, f"Fix [tool.toft] in the project's {PYPROJECT}, then retry.")
    if meta is None:
        return Settings()
    tool = meta.get("tool", {})
    toft = tool.get("toft", {}) if isinstance(tool, dict) else None
    if not isinstance(toft, dict):
        raise _bad_project("[tool.toft] must be a table")
    tables: dict[str, dict[str, str]] = {}
    for key in ("tasks", "env", "secrets"):
        table = toft.get(key, {})
        if not isinstance(table, dict) or not all(isinstance(v, str) for v in table.values()):
            raise _bad_project(f"[tool.toft.{key}] must be a table of text values")
        pattern = TASK_NAME if key == "tasks" else ENV_NAME
        if not all(pattern.fullmatch(k) for k in table):
            raise _bad_project(f"a name in [tool.toft.{key}] does not match {pattern.pattern}")
        tables[key] = dict(table)
    try:
        for name, command in tables["tasks"].items():
            check_task(name, command)
        check_env_names(tables["env"], tables["secrets"])
    except HandlerError as exc:
        raise _bad_project(exc.message) from None
    return Settings(**tables)


def _bad_project(why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "BAD_PROJECT",
        f"the project's {PYPROJECT}: {why}",
        f"Fix [tool.toft] in the project's {PYPROJECT}, then retry.",
    )


def read_toml(path: ScopedPath, hint: str) -> dict[str, Any] | None:
    """A TOML file of the project (`pyproject.toml`, `uv.toml`), read again at each run, or
    None when there is none: BAD_PROJECT, with `hint`, when it is not valid TOML."""
    try:
        text = path.read_text()
    except FileNotFoundError:
        return None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "BAD_PROJECT",
            f"the project's {path.relative}: is not valid TOML",
            hint,
        ) from None


def read_python(version: ScopedPath) -> str:
    """The Python of a project, from its `.python-version`: `3.12`, or `3.12.4`. It is the
    project's own file, so it is checked again at each run."""
    try:
        text = version.read_text().strip()
    except FileNotFoundError:
        text = None
    if text is None or not PYTHON_VERSION.fullmatch(text):
        why = "is missing" if text is None else "must hold one Python version, like 3.12"
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "BAD_PROJECT",
            f"the project's {PYTHON_FILE} {why}",
            f"Write the project's Python version in its {PYTHON_FILE}, on one line: 3.12 "
            "(or 3.12.4), then retry.",
        )
    return text


# -- the operations ------------------------------------------------------------------------------

PROJECT_FIELD = {
    "help": "The project's scope, e.g. work/fx.",
    "positional": True,
    "complete": "project",
}


def rest_field(what: str) -> dict[str, Any]:
    """A field of the words passed on to a tool: every word after `--`, options too
    (`-- -k name`). Run history keeps how many there were, never the words."""
    return {"help": what, "positional": True, "rest": True, "unrecorded": True}


@dataclass(frozen=True, kw_only=True)
class RunParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    task: str | None = field(
        default=None,
        metadata={
            "help": "A task under [tool.toft.tasks] in the project's pyproject.toml (asked "
            "for in a terminal when left out).",
            "positional": True,
            "complete": "task",
            "ask": True,
        },
    )
    args: tuple[str, ...] = field(
        default=(), metadata=rest_field("Words passed on to the task, after its own.")
    )


@dataclass(frozen=True, kw_only=True)
class ArgsParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    args: tuple[str, ...] = field(
        default=(), metadata=rest_field("Words passed on to the task, e.g. -- -k name.")
    )


@dataclass(frozen=True, kw_only=True)
class FormatParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    # `check` is dispatch's own keyword: `check_` is --check on the CLI (`as_` is --as)
    check_: bool = field(
        default=False,
        metadata={"help": "Only report what would change (passes --check to the task)."},
    )


@dataclass(frozen=True, kw_only=True)
class GitParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    args: tuple[str, ...] = field(
        default=(), metadata=rest_field("A git command and its words, e.g. status, or -- log -3.")
    )


@dataclass(frozen=True, kw_only=True)
class ScopeParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)


@dataclass(frozen=True)
class InProject:
    """What a run in a project needs: the uv toft found, the project's folder, and the run's
    clean variables (with the warnings about what PATH lost)."""

    uv: str
    root: Path
    variables: Variables


class ProjectHandler(StorageHandler):
    """What every project operation shares: the project's row, the refusals, and running a
    process in it. A run in a project changes it (its venv, its caches), lint and test
    included, so each refuses changes where the tenant takes none."""

    def project(self, scope: str) -> ScopeRow:
        """Scope `scope`'s row, when it is a project: NOT_A_PROJECT otherwise (a runtime
        included)."""
        name = scopes.validate_scope_name(scope)
        with read_catalog(self.tenant) as cat:
            row = scopes.find_scope(cat, name)
        if row.kind != "project":
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "NOT_A_PROJECT",
                f"{name} is a {row.kind}, not a project",
                NEW_PROJECT,
            )
        return row

    def settings(self, row: ScopeRow) -> Settings:
        return read_settings(scopes.scoped(self.tenant, row, PYPROJECT, writable=False))

    def python(self, row: ScopeRow) -> str:
        """The project's Python, from its `.python-version` (BAD_PROJECT when it holds none)."""
        return read_python(scopes.scoped(self.tenant, row, PYTHON_FILE, writable=False))

    def prepare(self, row: ScopeRow) -> InProject:
        """Ready a run in project `row`, before anything starts: uv (NOT_INSTALLED without
        it), the project's folder, UV_CONFIG_REFUSED when what uv reads there would take it
        beyond the project, then the clean variables, with uv and git on PATH."""
        found = uv_command()
        root = scopes.checked_folder(self.tenant, row.name)
        self.refuse_reaching_settings(row, root)
        variables = run_variables(self.tenant, row, [found, *filter(None, [find_git()])])
        return InProject(found, root, variables)

    def refuse_reaching_settings(self, row: ScopeRow, root: Path) -> None:
        """UV_CONFIG_REFUSED when the project's `pyproject.toml` or `uv.toml` would take uv
        beyond the project (`uv.reaching_settings`), or a place uv writes (`.venv`,
        `uv.lock`, `dist`) is a link out of it. Each is the project's own file, so it is
        checked again at each run."""
        meta = read_toml(
            scopes.scoped(self.tenant, row, PYPROJECT, writable=False),
            f"Fix the project's {PYPROJECT}, then retry.",
        )
        own = read_toml(
            scopes.scoped(self.tenant, row, UV_TOML, writable=False),
            f"Fix the project's {UV_TOML}, or delete it: toft's uv reads no config file.",
        )
        found = uv.reaching_settings(meta or {}, own, root)
        found += [name for name in UV_WRITES if not uv.inside(name, root)]
        if found:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "UV_CONFIG_REFUSED",
                f"what uv reads in {row.name} points beyond the project: {', '.join(found)}",
                f"Check each one, then change or remove it in the project's folder (toft "
                f"storage show {row.name} gives it). toft takes the index from main's "
                "environment (UV_INDEX_URL, UV_INDEX), keeps uv's cache and Pythons where "
                "main's uv keeps them, and installs a package of the project's own from a "
                'folder inside it ([tool.uv.sources] name = { path = "libs/name" }). .venv, '
                "uv.lock and dist must be the project's own folders and files, not links.",
            )

    def spawn_in(
        self,
        root: Path,
        argv: Sequence[str],
        env: Mapping[str, str],
        *,
        tail: deque[str] | None = None,
        stdout: IO[bytes] | None = None,
    ) -> int:
        """Run `argv` in the project's folder `root` with exactly `env`: its output hides
        the values of the index and proxy variables in `env`, and so do the call's log and
        run history (each is marked secret)."""
        hide = network_secrets(env)
        for text in hide:
            self.context.mark_secret(text)
        return spawn(argv, cwd=root, env=env, hide=hide, tail=tail, stdout=stdout)

    def run_uv(
        self,
        at: InProject,
        words: Sequence[str],
        failed: Callable[[int, str], HandlerError],
        *,
        stdout: IO[bytes] | None = None,
    ) -> int:
        """uv with `words` in the project: toft's own uv call, so it alone gets main's index
        variables (`uv add` as it never writes them down). Its exit code, or
        `failed(code, reason)` raised, with uv's reason (`uv.reason`, redacted)."""
        index = index_variables()
        if words[0] == "add":
            index = unwritten_index(index)
        env = {**at.variables.env, **index}
        tail: deque[str] = deque(maxlen=TAIL_LINES)
        code = self.spawn_in(at.root, [at.uv, *words], env, tail=tail, stdout=stdout)
        if code != 0:
            raise failed(code, redact(uv.reason("".join(tail)), network_secrets(env)))
        return code

    def sync(self, row: ScopeRow, at: InProject, python: str) -> int:
        """toft's own `uv sync` on the project's Python (`.python-version`, which
        UV_NO_CONFIG=1 makes uv skip): the one call that makes and syncs a project's venv,
        `storage.sync`'s and the one before each task. SYNC_FAILED when it fails."""
        words = ["sync", "--python", python, "--project", str(at.root)]
        return self.run_uv(at, words, lambda code, why: sync_failed(row.name, code, why))

    def run_task(
        self,
        row: ScopeRow,
        task: str | None,
        args: Sequence[str],
        extra: Mapping[str, Any] | None = None,
    ) -> Outcome:
        """Run project task `task` with `args` after its own words, in the project's folder
        and venv, with the clean variables and the project's own: first toft's own sync
        (`sync`), then `uv run --no-sync`. Its report (with `extra`), or SYNC_FAILED, or
        TASK_FAILED."""
        self.refuse_changes()
        found = self.settings(row)
        command = _task_command(row.name, task, found.tasks)
        python = self.python(row)
        if found.secrets:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "SECRET_NOT_APPROVED",
                f"{row.name} asks for secrets ({', '.join(sorted(found.secrets))}), and none "
                "is approved",
                f"Approve them: toft storage approve_secrets {row.name} (coming with the "
                "project lifecycle operations). To run it without them, remove "
                f"[tool.toft.secrets] from its {PYPROJECT}.",
            )
        at = self.prepare(row)
        self.sync(row, at, python)
        env = {**at.variables.env, **found.env}
        argv = [at.uv, "run", "--no-sync", "--project", str(at.root), "--"]
        code = self.spawn_in(at.root, [*argv, *split_command(command), *args], env)
        if code != 0:
            raise HandlerError(
                ErrorCategory.EXTERNAL,
                "TASK_FAILED",
                f"task {task} of {row.name} exited with code {code}",
                f"Its output is above; fix it, then run it again: toft storage run {row.name} "
                f"{task}",
            )
        report = {"scope": row.name, "task": task, "command": command, "exit_code": code}
        return Outcome(report={**report, **(extra or {})}, warnings=at.variables.warnings)


def sync_failed(scope: str, code: int, why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "SYNC_FAILED",
        f"uv could not make or sync the venv of {scope} (exit code {code}): {why}",
        "uv's full output is above: fix what it says (the project's dependencies, its "
        f"{PYTHON_FILE}, the network), then run it again.",
    )


def _task_command(scope: str, task: str | None, tasks: Mapping[str, str]) -> str:
    """The command of project task `task`: TASK_REQUIRED without one (the hint names them),
    TASK_NOT_FOUND for a name the project lacks (with the closest one and the line to add)."""
    names = ", ".join(sorted(tasks)) or "none yet"
    if task is None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "TASK_REQUIRED",
            f"which task of {scope}?",
            f"Pass one: toft storage run {scope} TASK. Its tasks: {names}.",
        )
    if not TASK_NAME.fullmatch(task):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "the task's name is not a task name",
            f"Task names match {TASK_NAME.pattern}. Its tasks: {names}.",
        )
    if task in tasks:
        return tasks[task]
    near = difflib.get_close_matches(task, list(tasks), n=1)
    line = f"{task} = {scopes.toml_str(template.DEFAULT_TASKS.get(task, 'COMMAND'))}"
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "TASK_NOT_FOUND",
        f"{scope} has no task {task!r}",
        (f"Did you mean `{near[0]}`? " if near else "")
        + f"Its tasks: {names}. To add it, put this line under [tool.toft.tasks] in its "
        f"{PYPROJECT}: {line}",
    )


class Run(ProjectHandler):
    """Run a project task in the project's folder and venv, with a clean set of variables."""

    name = "storage.run"
    params_cls = RunParams
    history_keys = ("task", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: RunParams = request.params
        return self.run_task(self.project(p.scope), p.task, p.args)


class Lint(ProjectHandler):
    """Run the project's `lint` task (ruff check), with any words passed on."""

    name = "storage.lint"
    params_cls = ArgsParams
    safety_tier = "S0"
    history_keys = ("task", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: ArgsParams = request.params
        return self.run_task(self.project(p.scope), "lint", p.args)


class Format(ProjectHandler):
    """Run the project's `format` task (ruff format); --check only reports."""

    name = "storage.format"
    params_cls = FormatParams
    history_keys = ("task", "check", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: FormatParams = request.params
        args = ("--check",) if p.check_ else ()
        return self.run_task(self.project(p.scope), "format", args, {"check": p.check_})


class Test(ProjectHandler):
    """Run the project's `test` task (pytest), with any words passed on (-- -k name)."""

    name = "storage.test"
    params_cls = ArgsParams
    safety_tier = "S0"
    history_keys = ("task", "exit_code")
    __test__ = False  # a handler, not a pytest test class

    def on_handle(self, request: Request) -> Outcome:
        p: ArgsParams = request.params
        return self.run_task(self.project(p.scope), "test", p.args)


class Git(ProjectHandler):
    """Run the machine's git in the project's folder, with its hooks and fsmonitor off."""

    name = "storage.git"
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
        env = git_variables(self.tenant, row, root)
        refuse_config_commands(git, root, env, row.name)
        variables = run_variables(self.tenant, row, [git, *filter(None, [find_uv()])])
        env.update(variables.env)
        env.update({k: v for k, v in os.environ.items() if k.upper() in GIT_PASS})
        args = list(p.args)
        if args[0] in DIFFING:  # a diff driver or textconv the attributes name runs nothing
            args[1:1] = NO_DIFF_COMMANDS
        code = self.spawn_in(root, [git, "-C", str(root), *GIT_SAFE, *args], env)
        if code != 0:
            raise HandlerError(
                ErrorCategory.EXTERNAL,
                "GIT_FAILED",
                f"git {p.args[0]} exited with code {code} in {row.name}",
                "git's own message is above; fix what it says, then run it again.",
            )
        report = {"scope": row.name, "command": p.args[0], "exit_code": code}
        return Outcome(report=report, warnings=variables.warnings)


class Tasks(ProjectHandler):
    """List a project's tasks: what a task name completes from in the shell."""

    name = "storage.tasks"
    params_cls = ScopeParams
    safety_tier = "S0"
    hidden = True
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        p: ScopeParams = request.params
        row = self.project(p.scope)
        tasks = [
            {"name": name, "command": command, "default": name in template.DEFAULT_TASKS}
            for name, command in sorted(self.settings(row).tasks.items())
        ]
        return Outcome(report={"scope": row.name, "tasks": tasks})


HANDLERS = (Run, Lint, Format, Test, Git, Tasks)
