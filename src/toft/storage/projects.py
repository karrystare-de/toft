"""Projects: a scope of kind `project` holds the owner's own code and venv, worked on in VS
Code. Storage writes its template and first commit (`scaffold`) and runs what it needs (its
tasks, lint, format, test and git), each with a clean set of variables
(`clean_variables`): no `TOFT_*`, toft not on the path, none of main's variables but the
system variables uv and git need. A task gets the secrets the owner approved for it
(`approved_secrets`, `secret_variables`), and nothing else from toft. Nothing in the project
can reach toft.

The boundary prevents mistakes, not hostile code: project code runs as the same OS user,
unsandboxed. Every process toft starts in a project starts in `spawn`, from an argv list,
never through a shell."""

from __future__ import annotations

import contextlib
import difflib
import functools
import hashlib
import os
import posixpath
import random
import re
import shutil
import socket
import subprocess
import sys
import tomllib
from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import IO, Any

from toft.contracts import Issue
from toft.core import shell
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.paths import is_within, real_path, when_let_go
from toft.core.programs import Printed, find_program
from toft.core.redact import Scrubber
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import (
    HOME_VARIABLE,
    TenantContext,
    toft_home,
)
from toft.dispatch import HandlerContext, Outcome, Request
from toft.storage import (
    buttons,
    procs,
    putback,
    rebuilding,
    scopes,
    temp_folders,
    temp_problems,
    template,
    tree,
    uv,
)
from toft.storage.base import StorageHandler
from toft.storage.catalog import ScopeRow, StorageCatalog, TaskResult, now, read_catalog
from toft.storage.configs import (
    ENV_ALLOW,
    ENV_NAME,
    PYTHON_VERSION,
    TASK_NAME,
    ProjectConfig,
    ProjectKind,
    check_env_names,
    check_task,
    split_command,
)
from toft.storage.own_package import (
    OwnPackages,
    dependencies_note,
    older_file,
    own_packages,
)
from toft.storage.own_settings import OwnSettings, has_table, has_test_elsewhere, own_settings
from toft.storage.template import Template

TEMP_VARIABLES = ("TEMP", "TMP", "TMPDIR")
TOFT_COMMANDS = ("toft", "toft.exe", "toft.cmd", "toft.bat")
LAUNCHER = "launcher"  # a project temp's folder holding main's `toft` command alone
# The repository's own config could name commands git runs (fsmonitor, hooks): never them.
GIT_SAFE = ("-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}")
# for a call that only reads: git fetches nothing that a partial clone lacks, and does not write
# what it learned of each file back to its index
GIT_READS = {"GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0"}
OWN_SCOPES = frozenset({"local", "worktree"})  # of `git config --show-scope`: the project's own
# The first commit is toft's, made the same on every machine: toft's name, no signing, and
# the files stored as written (LF), whatever the owner's line-end settings. No maintenance goes on
# after it: there is nothing for it to do yet, and the project may be taken away at once.
FIRST_COMMIT_SETTINGS = (
    "-c", "user.name=toft", "-c", "user.email=toft@localhost", "-c", "commit.gpgsign=false",
    "-c", "core.autocrlf=false", "-c", "core.safecrlf=false", "-c", "maintenance.auto=false",
)  # fmt: skip
FIRST_COMMIT = "New project from toft's template"
FIRST_OF_SOURCE = "First commit"  # of a project made of given files: nothing says whose
GIT_TIMEOUT = 60
COMMAND_MAX = 20_000  # characters of names in one command line: Windows takes 32,767 in all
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
    ("gc", False, frozenset({"recentobjectshook"})),
    ("uploadpack", False, frozenset({"packobjectshook"})),
    ("hook", True, frozenset({"command"})),
    ("trailer", True, frozenset({"cmd", "command"})),
    ("tar", True, frozenset({"command"})),
    ("lfs", True, frozenset({"clean", "smudge", "path"})),  # an extension's, a transfer's
    ("diff", False, frozenset({"external"})),
    ("diff", True, frozenset({"textconv", "command"})),
    ("filter", True, frozenset({"clean", "smudge", "process"})),
    ("merge", True, frozenset({"driver"})),
    ("remote", True, frozenset({"uploadpack", "receivepack", "vcs"})),
    ("credential", None, frozenset({"helper"})),
    ("gpg", None, frozenset({"program", "defaultkeycommand"})),
    ("sequence", False, frozenset({"editor"})),
    ("alias", False, None),  # `!cmd`, or options such as `-c core.pager=...`
    ("pager", False, None),
    ("difftool", True, frozenset({"cmd", "path"})),
    ("mergetool", True, frozenset({"cmd", "path"})),
    ("man", True, frozenset({"cmd", "path"})),
    ("browser", True, frozenset({"cmd", "path"})),
    ("guitool", True, frozenset({"cmd"})),
    ("sendemail", None, frozenset({
        "smtpserver", "sendmailcmd", "tocmd", "cccmd", "headercmd",
    })),
    ("imap", False, frozenset({"tunnel"})),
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
VENV = uv.VENV
TOOLS_FOLDER = "bin"  # in a project's temp: the uv and git toft found, when PATH lost them
RESET = "reset"  # in a project's temp: its old venv, while a reset makes the new one
DRY_RUN = "dry-run"  # in a project's temp: a dry run's copies of pyproject.toml and uv.lock
SECRET_ENV = "vault.secret_env"  # the vault's child-only answer: a project's secret variables
RESOLVE = "vault.resolve"  # a profile, never its secret: whether this session may use it
SECRET_SUFFIX = "_SECRET"  # `<PREFIX>_SECRET` holds a profile's secret; its settings, the rest
KEPT_TASKS = ("lint", "test")  # whose last result `storage.project_status` shows
APPROVE = "toft storage approve_secrets {scope}"
FORMAT_GOES_ON = "the project's files are being written, and one could be left cut off."


# -- the tools -------------------------------------------------------------------------------


def find_uv() -> str | None:
    """The uv toft uses: the one on main's PATH."""
    return find_program("uv")


def find_git() -> str | None:
    """The git on main's PATH."""
    return find_program("git")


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


def buttons_template(
    tenant: TenantContext, row: ScopeRow, config: ProjectConfig, debug_port: int
) -> Template:
    """What a project's files are made from. VS Code's buttons name `TOFT_HOME` only when it is
    set."""
    return Template(
        scope=row.name,
        config=config,
        debug_port=debug_port,
        tenant=tenant.name,
        toft_home=toft_home() if os.environ.get(HOME_VARIABLE) else None,
    )


# -- a project's debug port --------------------------------------------------------------------

# where a project's debug port is chosen, at random: two tenants' projects (each tenant keeps
# its own) then seldom share one. Below the systems' ephemeral ports (49152, Linux's 32768).
DEBUG_PORTS = range(20000, 30000)


def port_taken(port: int) -> bool:
    """Whether something on this machine holds 127.0.0.1:`port`: it can't be bound there."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((template.DEBUG_HOST, port))
        except OSError:
            return True
    return False


def new_debug_port(cat: StorageCatalog) -> int:
    """A debug port no project of the tenant has and nothing holds now, from DEBUG_PORTS."""
    used = cat.debug_ports()
    for port in random.sample(DEBUG_PORTS, len(DEBUG_PORTS)):
        if port not in used and not port_taken(port):
            return port
    raise HandlerError(
        ErrorCategory.RESOURCE,
        "DEBUG_PORT_BUSY",
        f"every debug port from {DEBUG_PORTS.start} to {DEBUG_PORTS.stop - 1} is taken",
        "End the programs holding ports there, then retry.",
    )


def project_debug_port(tenant: TenantContext, row: ScopeRow) -> int:
    """Project `row`'s debug port: the one the catalog keeps, or (a project made before toft
    kept one) one chosen now and kept."""
    with StorageCatalog.for_tenant(tenant) as cat, cat.transaction():
        port = cat.debug_port(row.id)
        if port is None:
            port = new_debug_port(cat)
            cat.keep_debug_port(row.id, port)
    return port


def known_debug_port(tenant: TenantContext, row: ScopeRow) -> int | None:
    """Project `row`'s debug port, if the catalog keeps one: a read that makes nothing."""
    with read_catalog(tenant) as cat:
        return None if cat is None else cat.debug_port(row.id)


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
    kept: list[str] = []
    dropped: list[str] = []
    for entry in filter(None, path.split(os.pathsep)):
        if in_own_venv(entry):
            continue
        if any(os.path.isfile(os.path.join(entry, name)) for name in TOFT_COMMANDS):
            dropped.append(entry)
            continue
        kept.append(entry)
    return kept, dropped


def _normal(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def in_own_venv(entry: str) -> bool:
    """Whether folder `entry` lies in main's own venv. A toft run from a Python that is no
    venv has none: its prefix may be `/usr`, which every program needs."""
    if sys.prefix == sys.base_prefix:
        return False
    own, full = _normal(sys.prefix), _normal(entry)
    return full == own or full.startswith(own.rstrip(os.sep) + os.sep)


def without_own_venv(path: str) -> str:
    """`path` (a PATH value) without main's own venv's folders, the owner's other folders
    kept: what VS Code gets (`storage.open`)."""
    return os.pathsep.join(e for e in path.split(os.pathsep) if e and not in_own_venv(e))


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
        when_let_go(stage.unlink)
    for make in (os.symlink, os.link):
        try:
            make(tool, stage)
            break
        except OSError:  # no right to make a link here, or another drive
            continue
    else:
        shutil.copy2(tool, stage)
    when_let_go(lambda: os.replace(stage, target))


def _same_tool(target: Path, tool: Path) -> bool:
    if os.path.samefile(target, tool):
        return True
    a, b = target.stat(), tool.stat()
    return (a.st_size, a.st_mtime_ns) == (b.st_size, b.st_mtime_ns)


def launcher_folder(tenant: TenantContext, row: ScopeRow) -> Path:
    """Where VS Code finds main's `toft` command, alone, when main's venv held the only one
    on PATH: `temp/projects/<scope id>/launcher`, made on first use."""
    return _temp_folder(tenant, row.id, LAUNCHER)


def project_temp(tenant: TenantContext, row: ScopeRow) -> Path:
    """Where a project's runs keep their temporary files: `temp/projects/<scope id>` in the
    tenant's folder, made on first use."""
    return _temp_folder(tenant, row.id)


def dry_run_folder(tenant: TenantContext, row: ScopeRow) -> ScopedPath:
    """Where a dry run keeps copies of project `row`'s `pyproject.toml` and `uv.lock` while
    uv changes them (`uv.dry_run`): `temp/projects/<scope id>/dry-run`, made on first use."""
    return _temp_scoped(tenant, row.id, DRY_RUN)


def reset_folder(tenant: TenantContext, row: ScopeRow) -> ScopedPath:
    """Where a reset keeps the old venv until the new one is whole (`rebuilding.venv_anew`)."""
    return _temp_scoped(tenant, row.id, RESET)


def _temp_folder(tenant: TenantContext, *names: str) -> Path:
    """`temp/projects/<names>` (`_temp_scoped`) as its real path, for the processes a run
    starts."""
    return _temp_scoped(tenant, *names).os_path_to_write()


def _temp_scoped(tenant: TenantContext, *names: str) -> ScopedPath:
    """`temp/projects/<names>`, made (0700) each folder through the checked one above it
    (`temp_folders.made`). A link on the way that leads elsewhere (at `temp/` too) is
    PATH_OUTSIDE_SCOPE, whose fix names it: nothing is made through it."""
    try:
        return temp_folders.made(tenant, temp_folders.PROJECTS, *names)
    except HandlerError as exc:
        link = temp_folders.link_on_the_way(tenant, temp_folders.PROJECTS, *names)
        if link is None:
            raise
        hint = temp_folders.remove_link(link)
        raise HandlerError(exc.category, exc.code, exc.message, hint) from None


# -- processes ---------------------------------------------------------------------------------


def spawn(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    hide: Sequence[str] = (),
    tail: deque[str] | None = None,
    stdout: IO[bytes] | None = None,
    waits_for: Callable[
        [Callable[[], None]], contextlib.AbstractContextManager[None]
    ] = contextlib.nullcontext,
    show: uv.Show | None = None,
) -> int:
    """Run `argv` (a list, never a shell string) in `cwd` with exactly `env`, and give its
    exit code. Its output, stdout and stderr together, is copied to toft's stderr line by
    line, each text in `hide` shown as `<redacted>`, so it reaches the terminal and the run's
    log, and `--json` keeps stdout for the result. Nothing is read from stdin. Each line goes
    through core's `Printed` and `Scrubber` first: every text in `hide` (in its encoded forms, by
    its lines too, and in whatever page the program wrote it) and whatever looks like a secret is
    replaced. `tail` keeps the last lines shown,
    for an error to quote; with `stdout` (a file), the program's stdout goes there instead, as
    data for toft to read, and only its stderr is shown. `show` has each line in the terminal's
    place, to show it or not. `waits_for`: told how to end the program while it runs
    (`HandlerContext.waits_for`). Ctrl-C ends it too, with what it started.

    A Python in there writes UTF-8 (the one variable added to `env`), as it does in a terminal:
    into a pipe it would write Windows' own encoding, and end with an error at a letter that this
    lacks. What another program writes in that encoding is read as that."""
    scrubber, program, say = Scrubber(hide), procs.Together(), show or sys.stderr.write
    printed = Printed(lambda: hide)
    with waits_for(program.end):
        try:
            try:
                process = program.start(
                    argv,
                    cwd=cwd,
                    env={**env, "PYTHONIOENCODING": "utf-8"},
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE if stdout is None else stdout,
                    stderr=subprocess.STDOUT if stdout is None else subprocess.PIPE,
                )
            except FileNotFoundError:
                hint = "Check that it is still installed, then retry."
                raise not_installed(Path(argv[0]).stem, hint) from None
            shown = process.stdout if stdout is None else process.stderr
            assert shown is not None
            for raw in printed.lines(shown):
                line = scrubber.scrub(raw)
                say(line)
                if tail is not None:
                    tail.append(line)
            return process.wait()
        except BaseException:  # Ctrl-C too, from the moment there is a program
            program.end()
            raise
        finally:
            program.close()


def spawn_hiding(
    context: HandlerContext,
    cwd: Path,
    argv: Sequence[str],
    env: Mapping[str, str],
    *,
    tail: deque[str] | None = None,
    stdout: IO[bytes] | None = None,
    secrets: Sequence[str] = (),
    keeps: str | None = None,
    show: uv.Show | None = None,
) -> int:
    """`spawn` for a handler's call: its output hides the values of the index and proxy
    variables in `env` and the `secrets` it was given, and so do the call's log and run
    history (each is marked secret). `keeps`: why it can't be cancelled, when it can't
    (`HandlerContext.waits_for`)."""
    hide = (*uv.network_secrets(env), *secrets)
    for text in hide:
        context.mark_secret(text)
    waits_for = functools.partial(context.waits_for, keeps=keeps)
    given: dict[str, Any] = {"tail": tail, "stdout": stdout, "waits_for": waits_for}
    return spawn(argv, cwd=cwd, env=env, hide=hide, **given, **({"show": show} if show else {}))


def git_variables(tenant: TenantContext, row: ScopeRow, root: Path) -> dict[str, str]:
    """The clean variables, and a ceiling at the project's folder: git never climbs above it
    to a repository the folder happens to sit in."""
    env = clean_variables(project_temp(tenant, row))
    env["GIT_CEILING_DIRECTORIES"] = str(root.parent)
    return env


def refuse_config_commands(
    git: str, root: Path, env: Mapping[str, str], scope: str, *, submodules: bool = True
) -> None:
    """GIT_CONFIG_RUNS_COMMAND when the project's own git config (includes followed, and
    `config.worktree` too) sets a key that makes git run a command, or includes a file from
    outside the project; the same of each of its `submodules`, which most git commands enter.
    Listing one runs nothing. A folder with no repository has no config of its own."""
    top = git_folder(root)
    if top is None:
        return
    _refuse_commands(git, root, env, scope, None, top)
    for name, folder in _submodules(git, env, root, top) if submodules else ():
        _refuse_commands(git, root, env, scope, name, folder)


def _refuse_commands(
    git: str, root: Path, env: Mapping[str, str], scope: str, submodule: str | None, folder: Path
) -> None:
    """The same for one repository: the project's, or that of a submodule with its git folder."""
    whose = scope if submodule is None else f"{scope}, in its submodule {submodule},"
    where = ".git" if submodule is None else Path(os.path.relpath(folder, root)).as_posix()
    given = () if submodule is None else (f"--git-dir={folder}",)
    listed = git_output(
        git, root, env, *given, "config", "--list", "--null", "--includes", "--show-scope"
    )
    if listed is None or git_output(git, root, env, *given, "rev-parse", "--git-dir") is None:
        if submodule is None and folder.parent.name == "worktrees" and not folder.is_dir():
            raise HandlerError(
                ErrorCategory.EXTERNAL,
                "GIT_FAILED",
                f"{scope} is a git worktree, and its repository is not where it was",
                "In the repository's folder, wherever it is now, run: git worktree repair (with "
                "this project's folder after it, if that was moved too: "
                f"toft storage show {scope} gives it).",
            )
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "GIT_FAILED",
            f"git could not read the git config of {whose.rstrip(',')}",
            f"Check {where}/config in the project's folder (toft storage show {scope} gives "
            "it): git reads it before anything else.",
        )
    found = []
    said = listed.split("\0")
    for whom, item in zip(said[::2], said[1::2], strict=False):
        key, newline, value = item.partition("\n")
        if whom in OWN_SCOPES and runs_command(key, value if newline else None, root, folder):
            found.append(re.sub(r"//[^/@\s]*@", "//", key))  # a URL's login stays out
    if found:
        unset = "--local" if submodule is None else f"--file {where}/config"
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "GIT_CONFIG_RUNS_COMMAND",
            f"the git config of {whose} sets keys that run a command: {', '.join(found)}",
            f"Check each one, then remove it in the project's folder (toft storage show "
            f"{scope} gives it): git config {unset} --unset KEY, or delete its line in "
            f"{where}/config (in {where}/config.worktree, or in the file an include names). toft "
            "itself runs no command a project's own config names; your global git config stays "
            "yours.",
        )


def git_folder(folder: Path) -> Path | None:
    """The git folder of the repository in `folder`: its `.git`, or what a file there names."""
    at = folder / ".git"
    if not at.is_file():
        return at if os.path.lexists(at) else None
    with at.open(encoding="utf-8", errors="replace") as file:
        named = file.read(4096).partition("gitdir:")[2].strip()
    return folder / named if named else at


def _submodules(
    git: str, env: Mapping[str, str], root: Path, top: Path
) -> Iterator[tuple[str, Path]]:
    """Each repository inside the project's that git may enter, those inside one too: its name,
    and its git folder. Most are kept in `.git/modules`, checked out or not; an old one is in the
    folder it is shown in, which the index lists."""
    seen: set[str] = set()

    def first(path: Path) -> bool:
        key = os.path.normcase(real_path(path))
        return key not in seen and not seen.add(key)

    def kept(folder: Path, name: str) -> Iterator[tuple[str, Path]]:
        if not folder.is_dir() or not first(folder):
            return
        for one in sorted(folder.iterdir()):
            if (one / "HEAD").exists():
                yield f"{name}{one.name}", one
                yield from kept(one / "modules", f"{name}{one.name}/")
            else:
                yield from kept(one, f"{name}{one.name}/")

    def shown(folder: Path, name: str) -> Iterator[tuple[str, Path]]:
        if not first(folder):
            return
        listed = git_output(git, folder, env, "ls-files", "--stage", "-z") or ""
        for line in listed.split("\0"):
            mode, _, path = line.partition("\t")
            if mode.startswith("160000 ") and (at := git_folder(folder / path)) is not None:
                yield f"{name}{path}", at
                yield from kept(at / "modules", f"{name}{path}/")
                yield from shown(folder / path, f"{name}{path}/")

    given: set[str] = set()
    for name, at in (*kept(top / "modules", ""), *shown(root, "")):
        key = os.path.normcase(real_path(at))
        if key not in given:
            given.add(key)
            yield "".join(char if char.isprintable() else "?" for char in name), at


GITLINK = (0o160000).to_bytes(4)  # the mode of a submodule in git's index


def may_hold_submodules(root: Path) -> bool:
    """Whether the repository in `root` may hold a submodule, by the bytes of its index: no git is
    started to know that most hold none. One whose index is split says yes, as the other part
    has the most of it."""
    top = git_folder(root)
    try:
        index = b"" if top is None else (top / "index").read_bytes()
    except OSError:
        return False  # it has none before the first `git add`
    return GITLINK in index or b"link" in index


def runs_command(key: str, value: str | None, root: Path, git_folder: Path) -> bool:
    """Whether config `key` (`section[.subsection].variable`) of the repository with this git
    folder makes git run a command, or includes a file from outside `root`."""
    section, _, rest = key.partition(".")
    subsection, _, variable = rest.rpartition(".")
    section, variable = section.lower(), variable.lower()
    if section in INCLUDES and variable == "path":
        return value is None or _outside(value, root, git_folder)
    if section == "core" and variable == "fsmonitor" and (value or "").lower() in BOOLEANS:
        return False  # off, or git's own daemon: no command
    if section == "submodule" and variable == "update":
        return (value or "").startswith("!")
    for name, sub, variables in COMMAND_KEYS:
        if name != section or (sub is not None and sub != bool(subsection)):
            continue
        if variables is None or variable in variables:
            return True
    return False


def _outside(path: str, root: Path, git_folder: Path) -> bool:
    """Whether config file `path` (relative to the git folder, `~` for the user's) is outside
    `root`."""
    full = os.path.join(git_folder, os.path.expanduser(path))
    return not is_within(real_path(full), real_path(root))


def git_output(git: str, root: Path, env: Mapping[str, str], *args: str) -> str | None:
    """`git -C root args` with hooks and fsmonitor off: its stdout, or None when it fails. A file
    that a partial clone lacks is not fetched for it."""
    try:
        done = subprocess.run(
            [git, "-C", str(root), *GIT_SAFE, *args],
            env={**env, **GIT_READS},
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


def refuse_filled(row: ScopeRow, root: Path) -> None:
    """PROJECT_FOLDER_NOT_EMPTY for a project made of given files whose folder holds some."""
    if scopes.holds_anything(root):
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "PROJECT_FOLDER_NOT_EMPTY",
            f"{row.name}'s folder already holds files, and this project is made of given ones",
            "Give the project another name, or move what the folder holds.",
        )


@dataclass(frozen=True)
class ToWrite:
    """What a project is made of: its debug port, each file's path with its text, and those of them
    that git is not to keep. `own`: the packages that its folder had, when toft adds none.
    `dependencies`: what is said of those that uv would not install."""

    port: int
    files: dict[str, str]
    local: frozenset[str]
    own: OwnPackages | None = None
    dependencies: str | None = None


def to_write(
    tenant: TenantContext,
    row: ScopeRow,
    config: ProjectConfig,
    port: int,
    source: dict[str, str] | None,
) -> ToWrite:
    made = buttons_template(tenant, row, config, port)
    if source is not None:
        files = template.files_of(made, source)
        if template.TASKS_FILE in source:  # its git keeps them, and they call the source
            ours = buttons.with_names(
                source[template.TASKS_FILE], buttons.names_of(tenant, row.name)
            )
            files |= {template.TASKS_FILE: ours.text} if ours is not None else {}
        return ToWrite(port, files, template.ignored_files() - set(source))
    there = what_is_there(tenant, row)
    if there is None:
        return ToWrite(port, template.project_files(made), template.ignored_files())
    made = there.fitted(made)
    files = template.project_files(made)
    return ToWrite(port, files, template.ignored_files(), there.own, there.dependencies(row.name))


@dataclass(frozen=True)
class There:
    """What project `row`'s folder holds, as far as the template goes by it: its `pyproject.toml`
    (`meta`; None when there is none, `{}` when it can't be read, which the project's next look or
    run says), and the packages of its own (`own_packages`)."""

    files: ScopedPath
    meta: Mapping[str, Any] | None
    own: OwnPackages | None

    @property
    def taken_over(self) -> bool:
        """Whether it was a Python project before toft came: its code isn't the template's, or its
        `pyproject.toml` isn't (each that toft writes says a kind), or it has a `setup.py` too."""
        if self.own is not None or older_file(self.files) is not None:
            return True
        return self.meta is not None and project_kind(self.meta) is None

    def fitted(self, made: Template) -> Template:
        """The template for this folder: it switches off nothing that is there."""
        return replace(
            made,
            places=None if self.own is None else self.own.places,
            settings=self.settings,
            taken_over=self.taken_over,
            tests_elsewhere=self._tests_elsewhere(),
        )

    def _tests_elsewhere(self) -> bool:
        """Looked for only where toft would say where the tests are."""
        said = has_table(self.meta or {}, "tool.pytest")
        return not self.taken_over and not said and has_test_elsewhere(self.files)

    @property
    def update_adds_build(self) -> bool:
        """Whether `storage.project_update` adds the build setting that it lacks: toft sees its
        packages, or its backend was told, and nothing says that another one builds it."""
        said = self.settings
        return said.hatch or (said.build is None and (self.own is None or bool(self.own.places)))

    @property
    def settings(self) -> OwnSettings:
        return own_settings(self.files, self.meta or {})

    def dependencies(self, scope: str) -> str | None:
        return dependencies_note(self.files, scope, self.meta)


def what_is_there(tenant: TenantContext, row: ScopeRow) -> There | None:
    """What project `row`'s folder holds; None when there is no folder."""
    files = scopes.scoped(tenant, row, writable=False)
    if not files.is_dir():
        return None
    try:
        meta = read_pyproject(files / PYPROJECT)
    except HandlerError:  # its next look or run says so; it is a Python project all the same
        meta = {}
    return There(files, meta, own_packages(files, template.package_name(row.name), meta))


def scaffold(
    row: ScopeRow,
    *,
    tenant: TenantContext,
    config: ProjectConfig,
    found: Tools,
    cat: StorageCatalog,
    source: dict[str, str] | None = None,
    what: ToWrite | None = None,
) -> scopes.Filled:
    """Choose the project's debug port, then write the template's files that are not there
    yet, then `git init` and one first commit of them: `scopes.create`'s setup for a project,
    in its transaction on `cat` (so a create that fails keeps no port). Returns what it did
    and an undo that removes what it made; when it fails, it undoes itself before it raises.
    A folder that already holds a git repository keeps it, and gets no commit. With `source`
    the project is made of those files instead of the template's, in a folder that holds
    nothing yet. `what`: what to write, when it was chosen and kept before this
    (`toft.storage.begun`)."""
    root = scopes.checked_folder(tenant, row.name)
    if source is not None:
        refuse_filled(row, root)
    if what is None:
        what = to_write(tenant, row, config, new_debug_port(cat), source)
    cat.keep_debug_port(row.id, what.port)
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
        for rel, text in what.files.items():
            path = scopes.scoped(tenant, row, rel, writable=True)
            if path.exists():
                kept.append(rel)
                continue
            for folder in _missing_folders(path):
                folder.mkdir()
                folders.append(folder)
            path.write_text(text)
            written.append(path)
        notes = [what.own.note(row.name, template.package_name(row.name))] if what.own else []
        notes += [what.dependencies] if what.dependencies else []
        report: dict[str, Any] = {
            "project_kind": config.kind.value if source is None else None,
            "package": _package_of(row, what) if source is None else None,
            "files": [p.relative for p in written],
            "kept": kept,
            "first_commit": None,
        }
        if os.path.lexists(repo):
            env = git_variables(tenant, row, root)
            new = _to_add(found.git, root, env, [f for f in report["files"] if f not in what.local])
            notes.append("the folder already holds a git repository, so toft made no commit")
            if new:
                files = " ".join(map(shell.word, new))
                notes[-1] += (
                    f". Add the files toft wrote: toft storage git {row.name} add {files} , then "
                    f'commit them: toft storage git {row.name} -- commit -m "..."'
                )
        elif not written:
            notes.append("the folder already held every file of the template: no git init")
        else:
            made_repo = True
            env = git_variables(tenant, row, root)
            kept_by_git = [p for p in report["files"] if p not in what.local]
            message = FIRST_COMMIT if source is None else FIRST_OF_SOURCE
            report["first_commit"] = first_commit(found.git, root, env, kept_by_git, message)
        if notes:
            report["note"] = "; ".join(notes)
    except BaseException:
        undo()
        raise
    return scopes.Filled(report, undo)


def _package_of(row: ScopeRow, what: ToWrite) -> str | None:
    """The package of the new project: the template's, or the one that it had; None when it had
    several, or none that toft sees."""
    if what.own is None:
        return template.package_name(row.name)
    places = what.own.places
    return places[0].rsplit("/", 1)[-1] if len(places) == 1 else None


def _to_add(git: str, root: Path, env: Mapping[str, str], files: Sequence[str]) -> list[str]:
    """Those of `files` that `git add` takes: it stops at one that the repository ignores."""
    asks = ("-c", "core.quotePath=false", "check-ignore", "--", *files)
    ignored = set((git_output(git, root, env, *asks) or "").splitlines()) if files else set()
    return [name for name in files if name not in ignored]


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _missing_folders(path: ScopedPath) -> list[ScopedPath]:
    """The folders on the way to `path` that are not there yet, outermost first."""
    missing: list[ScopedPath] = []
    here = path.parent
    while here.relative and not here.exists():
        missing.insert(0, here)
        here = here.parent
    return missing


def first_commit(
    git: str, root: Path, env: Mapping[str, str], files: Sequence[str], message: str
) -> str:
    """`git init` in `root`, without git's template (so no hook sample, nor the owner's
    template's hooks), then one commit of `files` (added even when the owner's own
    gitignore would leave one out); its id. GIT_FAILED when a step fails."""
    add = ("--literal-pathspecs", *FIRST_COMMIT_SETTINGS, "add", "--force", "--")
    steps: list[tuple[str, ...]] = [
        ("init", "-q", "--template="),
        *((*add, *some) for some in that_fit(files)),
        (*FIRST_COMMIT_SETTINGS, "commit", "-q", "--no-verify", "-m", message),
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


def that_fit(names: Sequence[str]) -> Iterator[list[str]]:
    """`names` in groups that each fit in one command line."""
    group: list[str] = []
    length = 0
    for name in names:
        if group and length + len(name) > COMMAND_MAX:
            yield group
            group, length = [], 0
        group.append(name)
        length += len(name) + 3  # its quotes, and the space before it
    yield group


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


def read_settings(meta: Mapping[str, Any]) -> Settings:
    """`[tool.toft]` of a project's `pyproject.toml` (`read_pyproject`), checked again at each run:
    the file is the project's own code, so it may have changed since the template wrote it."""
    toft = meta.get("tool", {}).get("toft", {})
    tables: dict[str, dict[str, str]] = {}
    for key in ("tasks", "env", "secrets"):
        table = toft.get(key, {})
        if not all(isinstance(v, str) for v in table.values()):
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


def _bad_project(why: str, fix: str = "") -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "BAD_PROJECT",
        f"the project's {PYPROJECT}: {why}",
        fix or f"Fix [tool.toft] in the project's {PYPROJECT}, then retry.",
    )


# what toft reads of a `pyproject.toml`, and uv takes for a table only; each after the one it is in
TABLES = (
    "project",
    "build-system",
    "dependency-groups",
    "tool",
    "tool.uv",
    "tool.toft",
    "tool.toft.tasks",
    "tool.toft.env",
    "tool.toft.secrets",
)


MARK = "\ufeff"  # a byte order mark


def read_pyproject(path: ScopedPath, then: str = "Then retry.") -> dict[str, Any] | None:
    """The project's `pyproject.toml` at `path`, each table that toft reads in it a table, or None
    when there is none. BAD_PROJECT otherwise, which names the place in it; its hint ends in
    `then`."""
    meta = read_toml(path, f"Fix it in the project's {PYPROJECT}. {then}")
    for name in TABLES if meta is not None else ():
        *above, last = name.split(".")
        table: Any = functools.reduce(lambda at, key: at.get(key, {}), above, meta)
        if not isinstance(table.get(last, {}), dict):
            raise _bad_project(
                f"[{name}] must be a table",
                f"Write [{name}] in the project's {PYPROJECT} with one pair of brackets, and "
                f"what it holds on the lines below it. {then}",
            )
    if meta is not None and _built_by_python(meta) and (read_text(path) or "").startswith(MARK):
        raise _bad_project(
            "begins with a byte order mark, which uv reads past, and the project's build not",
            f"Save the {PYPROJECT} again as UTF-8 without one (in VS Code: Save with Encoding, "
            f"then UTF-8). Windows PowerShell 5 writes one with `-Encoding utf8`. {then}",
        )
    return meta


def _built_by_python(meta: Mapping[str, Any]) -> bool:
    """Whether a build backend in Python reads the project's `pyproject.toml` as uv installs it:
    each but uv's own, setuptools when none is named."""
    if "build-system" not in meta or meta.get("tool", {}).get("uv", {}).get("package") is False:
        return False
    return meta["build-system"].get("build-backend") != "uv_build"


def read_text(path: ScopedPath) -> str | None:
    """A text file of the project, or None when there is none: BAD_PROJECT, which names it, when
    it is not UTF-8, or no file toft may read."""
    try:
        return path.read_text()
    except FileNotFoundError:
        return None
    except NotADirectoryError:  # `a/b` where `a` is a file: its caller knows what that means
        raise
    except UnicodeDecodeError:
        why = "is not UTF-8 text"
        fix = (
            "Save it again as UTF-8 (in VS Code: Save with Encoding), then retry. Windows "
            "PowerShell 5 writes UTF-16 with `>`."
        )
    except OSError:
        why = "can't be read"
        fix = "Make sure it is a file, that you may read it, and that no program holds it."
    raise HandlerError(
        ErrorCategory.INVALID_INPUT, "BAD_PROJECT", f"the project's {path.relative} {why}", fix
    )


def no_pyproject(scope: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "BAD_PROJECT",
        f"{scope} has no {PYPROJECT}",
        f"Put it back from git (toft storage git {scope} -- restore {PYPROJECT}), then retry.",
    )


def pyproject_of(tenant: TenantContext, row: ScopeRow) -> dict[str, Any]:
    """The `pyproject.toml` of project `row` (`read_pyproject`), without which nothing of it runs:
    SCOPE_FOLDER_MISSING or BAD_PROJECT when its folder or the file is gone."""
    meta = read_pyproject(scopes.scoped(tenant, row, PYPROJECT, writable=False))
    if meta is not None:
        return meta
    if not scopes.checked_folder(tenant, row.name).is_dir():
        raise scopes.folder_missing(row.name)
    raise no_pyproject(row.name)


def project_kind(meta: Mapping[str, Any]) -> str | None:
    """The kind of project its `pyproject.toml` (`read_pyproject`) says it is; None when it says
    none that toft knows."""
    kind = meta.get("tool", {}).get("toft", {}).get("kind")
    return kind if isinstance(kind, str) and kind in set(ProjectKind) else None


DEEPEST = (
    100  # tables in each other in a project's TOML: uv reads some 80, and no person writes ten
)
# of a table, or of one in a list; also one whose bracket is never closed
TABLE_HEAD = re.compile(r"""^\s*\[\[?\s*([A-Za-z_][\w."' -]*?)\s*(?:\]|$)""")


def read_toml(path: ScopedPath, hint: str, *, by_hand: bool = True) -> dict[str, Any] | None:
    """A TOML file of the project (`uv.toml`, `uv.lock`; `read_pyproject` for its own), read again
    at each run, or None when there is none: BAD_PROJECT, with `hint`, when it is not valid TOML
    (`read_text` when it is no text). `by_hand`: a person writes it, so the hint begins with where
    the mistake is."""
    text = read_text(path)
    if text is None:
        return None
    text = without_mark(text)
    try:
        meta = tomllib.loads(text)
        if _deeper_than(DEEPEST, meta):  # what Python reads differs from one 3.12 to the next
            raise RecursionError
        return meta
    except tomllib.TOMLDecodeError as exc:
        line, table = _mistake(text, exc)
        where = f"line {line}" if line else "its end: a bracket or a quote is never closed"
        under = f", in [{table}]" if table else ""
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "BAD_PROJECT",
            f"the project's {path.relative}: is not valid TOML at {where}",
            f"Look at {f'line {line}' if line else 'its end'}{under}. {hint}" if by_hand else hint,
        ) from None
    except RecursionError:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "BAD_PROJECT",
            f"the project's {path.relative}: is nested too deeply to be read",
            hint,
        ) from None


def _deeper_than(levels: int, table: dict[str, Any]) -> bool:
    """Whether more than `levels` tables and lists lie in each other in `table`."""
    inside: list[Any] = [table]
    for _ in range(levels):
        within = (one.values() if isinstance(one, dict) else one for one in inside)
        inside = [i for one in within for i in one if isinstance(i, dict | list)]
        if not inside:
            return False
    return True


def without_mark(text: str) -> str:
    """`text` of a TOML file without the byte order mark that some programs begin one with (Windows
    PowerShell 5: `Set-Content -Encoding utf8`): uv reads past it too."""
    return text.removeprefix(MARK)


def _mistake(text: str, exc: tomllib.TOMLDecodeError) -> tuple[int | None, str]:
    """The line of the first mistake in a TOML `text`, None at its end, and the table that the
    line is in ("": none). What `exc` says beside it may hold a value of the file."""
    found = re.search(r"\(at line (\d+), column \d+\)$", str(exc))
    line = int(found[1]) if found else None
    above = text.splitlines()[:line]
    tables = [head[1] for row in above if (head := TABLE_HEAD.match(row))]
    return line, tables[-1].strip() if tables else ""


def read_python(version: ScopedPath) -> str:
    """The Python of a project, from its `.python-version`: `3.12`, or `3.12.4`. It is the
    project's own file, so it is checked again at each run."""
    text = read_text(version)
    text = None if text is None else text.strip()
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
class ScopeParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)


@dataclass(frozen=True)
class ProjectFolder:
    """A project's folder as uv's rules ask about it (`uv.Folder`): through scoped paths, so
    a path stays in it only by name (no root, drive or `..`) and by where its links lead.
    From a package of the project's own (`place`, `at`), a path may climb out of the
    package (`../b`), but never out of the project, by its name or where its links lead."""

    top: ScopedPath
    root: Path
    place: str = "."

    def at(self, place: str) -> ProjectFolder:
        return ProjectFolder(self.top, self.root, place)

    def inside(self, path: str) -> bool:
        if path.startswith("~"):  # the user's folder, wherever it is
            return False
        if self.place != ".":
            if path.startswith(("/", "\\")) or uv.DRIVE.match(path):
                return False
            joined = posixpath.join(self.place, path.replace("\\", "/"))
            if not self._really_inside(joined):
                return False
            path = posixpath.normpath(joined)
        try:
            self.top.joinpath(path).exists()
        except HandlerError:
            return False
        return True

    def _really_inside(self, path: str) -> bool:
        """Whether `path` stays in the project as the system follows it: a link the
        package's folder is reached through, then `..`, can lead elsewhere than the name."""
        try:
            return is_within(real_path(self.root / path), real_path(self.root))
        except (ValueError, OSError):  # a NUL, a name the system refuses
            return False

    def holds(self, name: str) -> bool:
        try:
            return os.path.lexists(os.path.join(self.root, self.place, name))
        except (ValueError, OSError):  # a NUL, a name the system refuses
            return False

    def matches(self, pattern: str) -> list[str]:
        here = self.root / self.place
        return [found.relative_to(here).as_posix() for found in here.glob(pattern)]


class ProjectHandler(StorageHandler):
    """What every project operation shares: the project's row, the refusals, and running a
    process in it. A run in a project changes it (its venv, its caches), lint and test
    included, so each refuses changes where the tenant takes none."""

    def project(self, scope: str) -> ScopeRow:
        """Scope `scope`'s row, when it is a project: NOT_A_PROJECT otherwise (a runtime
        included)."""
        row = self.project_row(scope)
        self.put_back_left(row)
        return row

    def project_row(self, scope: str) -> ScopeRow:
        """The same, for one that writes nothing: what a call that died left stays."""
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

    def put_back_left(self, row: ScopeRow) -> None:
        """What a call on project `row` kept and died before it put it back, put back before
        anything reads it: its `pyproject.toml` and `uv.lock` (`putback.put_back_left`), and its
        venv (`rebuilding.put_back_left`)."""
        for name, puts_back in (
            (DRY_RUN, putback.put_back_left),
            (RESET, rebuilding.put_back_left),
        ):
            kept = temp_folders.folder(self.tenant, temp_folders.PROJECTS, row.id, name)
            if kept is not None:
                puts_back(row.name, scopes.scoped(self.tenant, row, writable=True), kept)

    def settings(self, row: ScopeRow) -> Settings:
        return read_settings(pyproject_of(self.tenant, row))

    def python(self, row: ScopeRow) -> str:
        """The project's Python, from its `.python-version` (BAD_PROJECT when it holds none)."""
        return read_python(scopes.scoped(self.tenant, row, PYTHON_FILE, writable=False))

    def folder(self, row: ScopeRow, root: Path) -> ProjectFolder:
        return ProjectFolder(scopes.scoped(self.tenant, row, writable=False), root)

    def prepare(self, row: ScopeRow, root: Path) -> uv.Project:
        """Ready a run in project `row` (its folder `root`, checked), before anything
        starts: its Python, uv (NOT_INSTALLED without it), UV_CONFIG_REFUSED when what uv
        reads there would take it beyond the project, then the clean variables, with uv and
        git on PATH."""
        pyproject = pyproject_of(self.tenant, row)
        python = self.python(row)
        uv_found = uv_command()
        uv_toml = read_toml(
            scopes.scoped(self.tenant, row, UV_TOML, writable=False),
            f"Fix the project's {UV_TOML}, or delete it: toft's uv reads no config file.",
        )
        folder = self.folder(row, root)
        index = uv.index_variables()
        uv.refuse_reaching_settings(row.name, pyproject, uv_toml, folder, index)
        uv.refuse_outer_workspace(row.name, pyproject, root)
        read = functools.partial(self.project_toml, row)
        packages = uv.reached_packages(row.name, pyproject, folder, read, index)
        backends = uv.build_requirements(packages)
        variables = run_variables(self.tenant, row, [uv_found, *filter(None, [find_git()])])
        files = scopes.scoped(self.tenant, row, writable=True)
        return uv.Project(
            row, root, files, python, uv_found, variables.env, backends, variables.warnings
        )

    def sync(
        self,
        project: uv.Project,
        *,
        with_backends: Callable[[], object] | None = None,
        quiet: bool = False,
    ) -> int:
        """toft's own sync of the project's venv (`uv.sync`), which makes one again that was made
        for another folder (`rebuilding.made_elsewhere`). Where that can't be done (no network, a
        program that holds the old one), the old one is synced as ever, with a line that says what
        won't start."""
        if rebuilding.made_elsewhere(project.files):
            said = rebuilding.MAKING_IT_AGAIN.format(scope=project.scope)
            print(said, file=sys.stderr)
            kept, left = reset_folder(self.tenant, project.row), list[Issue]()
            try:
                with rebuilding.venv_anew(project.scope, project.files, kept, left):
                    code = uv.sync(self, project, quiet=quiet)
            except HandlerError as e:
                if e.code == rebuilding.RUNNING:
                    raise
                print(rebuilding.old_one_stays(project.scope, e), file=sys.stderr)
            else:
                for issue in left:
                    print(f"toft: {issue.message}. {issue.hint}", file=sys.stderr)
                if with_backends is None:
                    return code
        return uv.sync(self, project, with_backends=with_backends, quiet=quiet)

    def project_toml(self, row: ScopeRow, path: str) -> dict[str, Any] | None:
        """A TOML file of a package of the project's own (a workspace member's, a path
        source's `pyproject.toml` or `uv.toml`) by its `path` in the project, or None when
        there is none (a path source that is a wheel)."""
        try:
            return read_toml(
                scopes.scoped(self.tenant, row, path, writable=False), f"Fix {path}, then retry."
            )
        except NotADirectoryError:
            return None

    def spawn_in(
        self,
        root: Path,
        argv: Sequence[str],
        env: Mapping[str, str],
        *,
        tail: deque[str] | None = None,
        stdout: IO[bytes] | None = None,
        secrets: Sequence[str] = (),
        keeps: str | None = None,
        show: uv.Show | None = None,
    ) -> int:
        """Run `argv` in the project's folder `root` with exactly `env` (`spawn_hiding`),
        hiding the `secrets` it was given too. `keeps`: why it can't be cancelled."""
        given: dict[str, Any] = {"tail": tail, "stdout": stdout, "secrets": secrets}
        return spawn_hiding(self.context, root, argv, env, **given, keeps=keeps, show=show)

    def approved_secrets(self, row: ScopeRow, settings: Settings) -> dict[str, str]:
        """What project `row` asks for under `[tool.toft.secrets]` (variable prefix -> vault
        profile), when the owner approved it as it is now: SECRET_NOT_APPROVED, naming each
        prefix that changed, otherwise. Its own `pyproject.toml` says what it asks for, so a
        change there needs approving again. NOT_AVAILABLE in a session without the vault,
        before anything starts."""
        wanted = settings.secrets
        if not wanted:
            return {}
        with read_catalog(self.tenant) as cat:
            approved = {} if cat is None else cat.approvals(row.id)
        changed = sorted(name for name, profile in wanted.items() if approved.get(name) != profile)
        if changed:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "SECRET_NOT_APPROVED",
                f"{row.name} asks for secrets not approved as they are now: {', '.join(changed)}",
                f"Check its [tool.toft.secrets], then approve them: "
                f"{APPROVE.format(scope=row.name)}. To run it without them, remove "
                f"[tool.toft.secrets] from its {PYPROJECT}.",
            )
        if not self.has_vault():
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "NOT_AVAILABLE",
                "the project's secrets need the vault, which this session has not registered",
                "Run it from the toft command or a toft session, which have the vault; or "
                f"remove [tool.toft.secrets] from the project's {PYPROJECT} to run it without "
                "them.",
            )
        return dict(wanted)

    def has_vault(self) -> bool:
        specs = self.context.dispatcher.modules()
        return SECRET_ENV in {h.name for spec in specs for h in spec.handlers}

    def profile_issues(self, wanted: Mapping[str, str]) -> list[Issue]:
        """What is wrong with the vault profiles `wanted` (prefix -> profile) for this
        session: one that does not exist, is archived, or is for another environment."""
        if not wanted:
            return []
        if not self.has_vault():
            return [
                Issue(
                    "PROFILES_NOT_CHECKED",
                    "this session has no vault, so the profiles were not checked",
                    "Check them where the vault is: toft vault show PROFILE.",
                )
            ]
        issues = []
        for prefix, profile in sorted(wanted.items()):
            for e in self.context.dispatch(RESOLVE, check=False, name=profile).errors:
                issues.append(Issue(e.code, f"{prefix}'s profile: {e.message}", e.hint, e.category))
        return issues

    def secret_variables(self, wanted: Mapping[str, str]) -> dict[str, str]:
        """The variables of the approved secrets `wanted` (prefix -> profile), from the vault
        (`vault.secret_env`, which only a module may ask): `<PREFIX>_<SETTING>` and
        `<PREFIX>_SECRET`."""
        if not wanted:
            return {}
        got = self.context.dispatch(SECRET_ENV, names=dict(wanted)).value
        return checked_secret_variables(got or {}, wanted)

    def keep_result(self, row: ScopeRow, task: str, request: Request, code: int) -> None:
        """Keep how task `task` ended, when status shows it (`KEPT_TASKS`)."""
        if task not in KEPT_TASKS:
            return
        result = TaskResult(task, request.run_id, request.operation, code, now())
        with StorageCatalog.for_tenant(self.tenant) as cat, cat.transaction():
            cat.task_ran(row.id, result)

    def ready_task(self, row: ScopeRow, task: str | None) -> ReadyTask:
        """What a run of project task `task` needs, once its venv is synced (`sync`).
        Refused before anything starts: TASK_REQUIRED, TASK_NOT_FOUND, SECRET_NOT_APPROVED,
        and the vault's refusal of a profile (PROFILE_NOT_FOUND, PROFILE_WRONG_ENVIRONMENT)."""
        self.refuse_changes()
        settings = self.settings(row)
        command = _task_command(row.name, task, settings.tasks)
        wanted = self.approved_secrets(row, settings)
        # the profiles first: one that is gone, or for another environment, refuses the run
        # before a sync
        secrets = self.secret_variables(wanted)
        project = self.prepare(row, scopes.checked_folder(self.tenant, row.name))
        self.sync(project, quiet=True)
        env = {**project.env, **settings.env, **secrets}
        return ReadyTask(command, project, env, hidden_secrets(secrets, wanted))

    def run_task(
        self,
        row: ScopeRow,
        task: str | None,
        args: Sequence[str],
        request: Request,
        extra: Mapping[str, Any] | None = None,
        keeps: str | None = None,
    ) -> Outcome:
        """Run project task `task` with `args` after its own words, in the project's folder
        and venv, with the clean variables, the project's own and its approved secrets: first
        toft's own sync (`sync`), then `uv run --no-sync`. Its report (with `extra`), or
        SYNC_FAILED, or TASK_FAILED. How lint and test ended is kept for status. `keeps`: why
        the task can't be cancelled, once the sync is done."""
        ready = self.ready_task(row, task)
        assert task is not None  # ready_task refused a missing one
        project, command = ready.project, ready.command
        argv = [project.uv, "run", "--no-sync", "--project", str(project.root), "--"]
        words = [*argv, *split_command(command), *args]
        code = self.spawn_in(project.root, words, ready.env, secrets=ready.secrets, keeps=keeps)
        self.keep_result(row, task, request, code)
        if code != 0:
            raise HandlerError(
                ErrorCategory.EXTERNAL,
                "TASK_FAILED",
                f"task {task} of {row.name} exited with code {code}",
                f"Its output is above; fix it, then run it again: toft storage run {row.name} "
                f"{task}",
            )
        report = {"scope": row.name, "task": task, "command": command, "exit_code": code}
        return Outcome(report={**report, **(extra or {})}, warnings=project.warnings)


@dataclass(frozen=True)
class ReadyTask:
    """A project task ready to run: its command, the project, the run's variables (the clean
    ones, the project's own, then its approved secrets) and the secrets its output hides."""

    command: str
    project: uv.Project
    env: dict[str, str]
    secrets: tuple[str, ...]


# operations of storage on a project that a person takes for a task: `storage run fx add six`
ITS_COMMANDS = frozenset(
    ("add", "build", "command", "git", "lock", "open", "outdated", "remove", "sync", "upgrade")
    + ("uv",)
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
    own = f"`{task}` is a command of its own: toft storage {task} {scope}. "
    line = f"{task} = {scopes.toml_str(template.DEFAULT_TASKS.get(task, 'COMMAND'))}"
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "TASK_NOT_FOUND",
        f"{scope} has no task {task!r}",
        (own if task in ITS_COMMANDS else f"Did you mean `{near[0]}`? " if near else "")
        + f"Its tasks: {names}. To add it, put this line under [tool.toft.tasks] in its "
        f"{PYPROJECT}: {line}. A project made before the template had it gets the default "
        f"tasks with toft storage project_update {scope}.",
    )


def checked_secret_variables(got: Mapping[str, Any], wanted: Mapping[str, str]) -> dict[str, str]:
    """The vault's answer (`got`) as a run's variables: only text under the prefixes the
    project asks for (`<PREFIX>_...`) reaches it. Anything else is SECRET_ENV_INVALID, which
    names no value."""
    starts = tuple(f"{prefix.upper()}_" for prefix in wanted)
    kept = {k: v for k, v in got.items() if isinstance(v, str) and k.upper().startswith(starts)}
    if len(kept) != len(got):
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "SECRET_ENV_INVALID",
            "the vault gave variables outside the prefixes the project asks for",
            "This is a bug in the vault module: report it, with toft runs log @last-run.",
        )
    return kept


def hidden_secrets(variables: Mapping[str, str], wanted: Mapping[str, str]) -> tuple[str, ...]:
    """The secrets among a run's secret variables (`<PREFIX>_SECRET`), which its output hides:
    a profile's settings (a host, a port) are no secret, and hiding them would hide each
    `1521` a test prints."""
    names = {f"{prefix.upper()}{SECRET_SUFFIX}" for prefix in wanted}
    return tuple(value for name, value in variables.items() if name.upper() in names and value)


class Run(ProjectHandler):
    """Run a project task in the project's folder and venv, with a clean set of variables."""

    name = "storage.run"
    params_cls = RunParams
    history_keys = ("task", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: RunParams = request.params
        return self.run_task(self.project(p.scope), p.task, p.args, request)


class Lint(ProjectHandler):
    """Run the project's `lint` task (ruff check), with any words passed on."""

    name = "storage.lint"
    params_cls = ArgsParams
    safety_tier = "S0"
    changes_with = ("ARGS with --fix",)
    history_keys = ("task", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: ArgsParams = request.params
        keeps = FORMAT_GOES_ON if "--fix" in p.args else None
        return self.run_task(self.project(p.scope), "lint", p.args, request, keeps=keeps)


class Format(ProjectHandler):
    """Run the project's `format` task (ruff format); --check only reports."""

    name = "storage.format"
    params_cls = FormatParams
    history_keys = ("task", "check", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: FormatParams = request.params
        args = ("--check",) if p.check_ else ()
        keeps = None if p.check_ else FORMAT_GOES_ON
        row = self.project(p.scope)
        extra = {"check": p.check_}
        return self.run_task(row, "format", args, request, extra=extra, keeps=keeps)


class Test(ProjectHandler):
    """Run the project's `test` task (pytest), with any words passed on (-- -k name)."""

    name = "storage.test"
    params_cls = ArgsParams
    safety_tier = "S0"
    history_keys = ("task", "exit_code")
    __test__ = False  # a handler, not a pytest test class

    def on_handle(self, request: Request) -> Outcome:
        p: ArgsParams = request.params
        return self.run_task(self.project(p.scope), "test", p.args, request)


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


HANDLERS = (Run, Lint, Format, Test, Tasks)
