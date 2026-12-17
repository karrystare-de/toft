"""uv on a project, and never beyond it: what `storage.uv` may run (`check_command`), what a
project's own uv settings may say (`reaching_settings`), and uv's reason for a failure
(`reason`).

Every uv call toft makes in a project runs in the project's folder, with its clean variables
and `UV_NO_CONFIG=1` (`projects`). These rules keep it there: not in another folder, not on
the package store, not on an index main's environment does not name, and never into a venv
or a Python other than the project's own. They are an allow rule: a command, or an option,
that is not here is refused, whatever a later uv adds. The option lists are uv 0.13's, for
the commands allowed."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError

# -- commands --------------------------------------------------------------------------------

# uv's commands that act on the project in the folder they run in
PROJECT_COMMANDS = ("add", "remove", "sync", "lock", "tree", "export", "version", "build")
# a group's commands, each on the project's own venv (pip), its pin (python) or its
# workspace's members
GROUPS: dict[str, tuple[str, ...]] = {
    "pip": ("list", "show", "freeze", "tree", "check", "install", "uninstall"),
    "python": ("list", "find", "pin", "dir"),
    "workspace": ("list", "dir", "metadata"),
}
ALLOWED = f"{', '.join(PROJECT_COMMANDS)}, help, " + ", ".join(
    f"{group} ({', '.join(subs)})" for group, subs in GROUPS.items()
)
# a refused command that another toft operation does instead
INSTEAD = {
    "run": "To run a command in the project, make it a project task and run it: toft "
    "storage run {scope} TASK.",
    "venv": "toft storage sync {scope} makes the project's venv.",
    "init": "toft storage create NAME --kind project makes a project.",
    "python install": "A sync installs the Python the project pins: toft storage python_pin "
    "{scope} VERSION.",
}

# -- options ---------------------------------------------------------------------------------


# options whose value is a path: it must stay in the project
PATH_OPTIONS = frozenset(
    {"--project", "--directory", "--cache-dir", "--output-file", "--out-dir", "--editable",
     "--path"}
)  # fmt: skip
# every other option taking a value that the allowed commands have
VALUE_OPTIONS = PATH_OPTIONS | frozenset(
    {
        "--annotation-style", "--bounds", "--branch", "--bump", "--color", "--config-setting",
        "--config-settings-package", "--custom-compile-command", "--depth", "--exclude",
        "--exclude-newer", "--exclude-newer-package", "--extra", "--fork-strategy", "--format",
        "--group", "--index-strategy", "--link-mode", "--marker", "--no-binary",
        "--no-binary-package", "--no-build-isolation-package", "--no-build-package",
        "--no-editable-package", "--no-emit-package", "--no-extra", "--no-group",
        "--no-install-package", "--no-sources-package", "--only-binary", "--only-group",
        "--optional", "--output-format", "--package", "--prerelease", "--prerelease-package",
        "--prune", "--python", "--python-platform", "--python-version", "--refresh-package",
        "--reinstall-package", "--resolution", "--rev", "--tag", "--upgrade-group",
        "--upgrade-package",
    }
)  # fmt: skip
FLAG_OPTIONS = frozenset(
    {
        "--all-arches", "--all-extras", "--all-groups", "--all-packages", "--all-platforms",
        "--all-versions", "--allow-empty-requirements", "--bin", "--check",
        "--check-exists", "--clear", "--compile-bytecode", "--dev", "--dry-run",
        "--emit-build-options", "--exact", "--exclude-editable", "--files", "--force-pep517",
        "--frozen", "--generate-hashes", "--help", "--inexact", "--invert", "--lfs",
        "--locked", "--managed-python", "--no-allow-empty-requirements", "--no-annotate",
        "--no-break-system-packages", "--no-build", "--no-build-isolation", "--no-build-logs",
        "--no-cache", "--no-config", "--no-create-gitignore", "--no-dedupe",
        "--no-default-groups", "--no-deps", "--no-dev", "--no-editable", "--no-emit-local",
        "--no-emit-project", "--no-emit-workspace", "--no-hashes", "--no-header", "--no-index",
        "--no-install-local", "--no-install-project", "--no-install-workspace",
        "--no-managed-python", "--no-pager", "--no-progress", "--no-project",
        "--no-python-downloads", "--no-require-build-hashes", "--no-sources",
        "--no-strip-extras", "--no-strip-markers", "--no-sync", "--no-verify-hashes",
        "--no-workspace", "--offline", "--only-dev", "--only-downloads", "--only-installed",
        "--outdated", "--paths", "--quiet", "--raw", "--refresh", "--reinstall",
        "--require-build-hashes", "--require-hashes", "--resolve-links", "--resolved", "--rm",
        "--scripts", "--sdist", "--short", "--show-sizes", "--show-urls", "--show-version",
        "--show-version-specifiers", "--strict", "--sync", "--system-certs", "--universal",
        "--upgrade", "--verbose", "--wheel", "--workspace",
    }
)  # fmt: skip
SHORT = {
    "C": "--config-setting", "P": "--upgrade-package", "U": "--upgrade",
    "b": "--build-constraints", "c": "--constraints", "d": "--depth", "e": "--editable",
    "f": "--find-links", "h": "--help", "i": "--index-url", "m": "--marker", "n": "--no-cache",
    "o": "--output-file", "p": "--python", "q": "--quiet", "r": "--requirements",
    "t": "--target", "v": "--verbose",
}  # fmt: skip
# where a command gives a letter another meaning
SHORT_FOR = {"pip show": {"f": "--files"}, "build": {"o": "--out-dir"}}

INDEX_WHY = (
    "the index comes from main's environment (UV_INDEX_URL, UV_EXTRA_INDEX_URL, UV_INDEX, "
    "UV_DEFAULT_INDEX), never from a call or the project"
)
VENV_WHY = "it would install, or pin, beyond the project's own venv and its .python-version"
# options the allowed commands have that would take uv beyond the project: why each is refused
REFUSED_OPTIONS = {
    **dict.fromkeys(
        ("--index", "--default-index", "--index-url", "--extra-index-url", "--find-links",
         "--torch-backend"),
        INDEX_WHY,
    ),
    **dict.fromkeys(
        ("--emit-index-url", "--emit-find-links", "--emit-index-annotation"),
        "it copies the index's URL, and any login in it, into uv's output",
    ),
    **dict.fromkeys(
        ("--target", "--prefix", "--system", "--user", "--break-system-packages", "--active",
         "--global"),
        VENV_WHY,
    ),
    **dict.fromkeys(
        ("--requirements", "--constraints", "--build-constraints", "--overrides", "--excludes",
         "--script"),
        "uv reads more from that file (options, an index, paths) than toft checks: name the "
        "packages instead",
    ),
    "--keyring-provider": "it makes uv run a command to find credentials",
    "--config-file": "toft's uv reads no config file (UV_NO_CONFIG=1)",
    **dict.fromkeys(
        ("--allow-insecure-host", "--cert", "--python-downloads-json-url"),
        "uv's network settings come from main's environment (HTTPS_PROXY, SSL_CERT_FILE, "
        "UV_NATIVE_TLS)",
    ),
}  # fmt: skip
# options that take a value in one command and none in another (`pip install -e PATH`,
# `pip list -e`): what follows is their value when it is no option
MAYBE_OPTIONS = frozenset({"--editable", "--no-binary"})
WILDCARDS = re.compile(r"[*?\[]")
URL = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
# a package from a URL or a path: `name[extras] @ where`
REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\s*(\[[^\]]*\])?\s*@\s*(?P<url>.+)$")
DRIVE = re.compile(r"^[A-Za-z]:")


@dataclass(frozen=True)
class UvCommand:
    """A uv command `storage.uv` may run: its command words (`lock`, `pip list`), the words
    after them as given, and the options those name (by their long name)."""

    words: tuple[str, ...]
    rest: tuple[str, ...]
    options: frozenset[str]

    @property
    def name(self) -> str:
        return " ".join(self.words)

    @property
    def takes_python(self) -> bool:
        """Whether it may make or sync the venv: toft gives it the project's Python, which
        UV_NO_CONFIG=1 makes uv skip in `.python-version`."""
        return self.words[0] in PROJECT_COMMANDS

    @property
    def takes_project(self) -> bool:
        """Whether it finds a project: toft names the project's folder."""
        return self.words[0] in PROJECT_COMMANDS or self.words[0] == "workspace"

    @property
    def on_venv(self) -> bool:
        """Whether it acts on a venv (`uv pip`): toft points it at the project's own."""
        return self.words[0] == "pip"


def check_command(args: Sequence[str], root: Path, scope: str) -> UvCommand:
    """`args` (a uv command and its words) as a command `storage.uv` runs on the project in
    `root`: INVALID_PARAMS when the first word is no command, UV_COMMAND_REFUSED when a
    command, an option or a path would take uv beyond the project."""
    if not args or args[0].startswith("-"):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "the first word must be a uv command, not an option" if args else "no uv command",
            f"Name the command first, its options after it: toft storage uv {scope} -- lock "
            f"--upgrade. It may run: {ALLOWED}.",
        )
    group = args[0]
    if group in GROUPS:
        sub = args[1] if len(args) > 1 else ""
        if sub not in GROUPS[group]:
            raise _refused(f"uv {group} {sub}".rstrip(), "it does not act on the project", scope)
        words: tuple[str, ...] = (group, sub)
    elif group in PROJECT_COMMANDS or group == "help":
        words = (group,)
    else:
        raise _refused(f"uv {group}", "it does not act on the project", scope)
    rest = tuple(args[len(words) :])
    return UvCommand(words, rest, _checked_words(" ".join(words), rest, root, scope))


def _refused(what: str, why: str, scope: str) -> HandlerError:
    instead = INSTEAD.get(what.removeprefix("uv "), "").format(scope=scope)
    return HandlerError(
        ErrorCategory.PERMISSION,
        "UV_COMMAND_REFUSED",
        f"toft runs no {what} in a project: {why}",
        (instead + " " if instead else "")
        + f"storage.uv runs uv on the project alone: {ALLOWED}, each with options that stay "
        f"in the project's folder. Run anything else in VS Code's terminal.",
    )


def _checked_words(command: str, words: Sequence[str], root: Path, scope: str) -> frozenset:
    """Check each word after the command: every option must be one uv has and toft takes,
    and every path stay in the project. The options given, by long name."""
    given: set[str] = set()
    at = 0
    while at < len(words):
        word = words[at]
        at += 1
        if word == "--":  # what follows is the command's own words
            for rest in words[at:]:
                _check_value(rest, None, root, scope)
            break
        if not word.startswith("-") or word == "-":
            _check_value(word, None, root, scope)
            continue
        for option, value in _options(word, command, scope):
            _check_option(option, command, scope)
            given.add(option)
            # a value is never taken from a word that is an option: that word is checked
            # as one, so nothing is let through as a value uv would read as an option
            following = words[at] if at < len(words) else "-"
            if value is None and _takes_value(option) and not following.startswith("-"):
                value, at = following, at + 1
            if value is not None:
                _check_value(value, option, root, scope)
    return frozenset(given)


def _options(word: str, command: str, scope: str) -> Iterator[tuple[str, str | None]]:
    """The options in `word` (`--name`, `--name=value`, `-q`, `-qv`, `-p3.12`), each by its
    long name, with the value written in the word (or None)."""
    if word.startswith("--"):
        name, eq, value = word.partition("=")
        yield name, value if eq else None
        return
    letters = word[1:]
    for i, letter in enumerate(letters):
        option = SHORT_FOR.get(command, {}).get(letter) or SHORT.get(letter)
        if option is None:
            raise _refused(f"option -{letter}", "toft does not know it", scope)
        if not _takes_value(option):
            yield option, None
            continue
        value = letters[i + 1 :].removeprefix("=")
        yield option, value or None
        return


def _takes_value(option: str) -> bool:
    return option in VALUE_OPTIONS or option in MAYBE_OPTIONS


def _check_option(option: str, command: str, scope: str) -> None:
    why = REFUSED_OPTIONS.get(option)
    if why is None and option == "--python" and command.startswith("pip "):
        why = "toft points uv pip at the project's own venv"
    if why is None and option not in VALUE_OPTIONS | FLAG_OPTIONS | MAYBE_OPTIONS:
        why = "toft does not know it"
    if why is not None:
        raise _refused(f"option {option}", why, scope)


def _check_value(value: str, option: str | None, root: Path, scope: str) -> None:
    """A word given to uv: a local file URL is refused, a network URL passes (a package's
    `name @ URL` too), and a path (always, for a path option; a word that names a file in
    the project too) must stay in the project. `--python`'s is a version request (`3.12`)
    or a path in the project."""
    if "file:" in value.lower():
        raise _refused("local file URL", "it could install from anywhere on disk", scope)
    reference = REFERENCE.match(value)
    target = reference["url"].strip() if reference else value
    if URL.match(target):
        return  # from the network, never from a folder of this machine
    path = (
        option in PATH_OPTIONS
        or looks_like_path(target)
        or (option != "--python" and _exists(root, target))
    )
    if path and not inside(target, root):
        named = f"a path given to {option}" if option else "a path"
        raise _refused(named + " outside the project", "it leads out of its folder", scope)


def looks_like_path(text: str) -> bool:
    """Whether a word names a file or folder rather than a package or a version: it holds a
    separator, starts at a root, a drive, `.` or `~`."""
    return (
        "/" in text
        or "\\" in text
        or text.startswith((".", "~"))
        or os.path.isabs(text)
        or DRIVE.match(text) is not None
    )


def _exists(root: Path, word: str) -> bool:
    try:
        return os.path.lexists(os.path.join(root, word))
    except (ValueError, OSError):  # a NUL, a name the system refuses
        return False


def inside(path: str, root: Path) -> bool:
    """Whether `path` (relative to `root`, absolute, or from `~`) is `root` or lies under it,
    links resolved. A path the system can't resolve is not."""
    try:
        full = os.path.join(root, os.path.expanduser(path))
        real, top = (os.path.normcase(os.path.realpath(p)) for p in (full, root))
        return os.path.commonpath([real, top]) == top
    except (ValueError, OSError):  # another drive, a NUL
        return False


# -- a project's own uv settings -------------------------------------------------------------

# Settings (in [tool.uv], or a uv.toml) that point uv at another place: an index, a folder of
# wheels, a cache, a Python mirror or install folder, a command for credentials, or a looser
# TLS. UV_NO_CONFIG=1 makes toft's uv skip them (checked with uv 0.13.1), and VS Code's
# terminal still reads them: toft refuses them rather than ignore them unseen.
REACHING_SETTINGS = frozenset(
    {
        "index", "index-url", "extra-index-url", "find-links", "cache-dir",
        "python-install-dir", "python-install-mirror", "pypy-install-mirror",
        "python-downloads-json-url", "keyring-provider", "allow-insecure-host",
    }
)  # fmt: skip
# and in [tool.uv.pip], what installs beyond the project's venv
PIP_SETTINGS = REACHING_SETTINGS | {"target", "prefix", "python", "system", "break-system-packages"}
# requirement lists a project's metadata holds: uv reads them whatever UV_NO_CONFIG says
REQUIREMENT_LISTS = ("dev-dependencies", "constraint-dependencies", "override-dependencies",
                     "build-constraint-dependencies")  # fmt: skip


def reaching_settings(
    pyproject: Mapping[str, Any], uv_toml: Mapping[str, Any] | None, root: Path
) -> list[str]:
    """The keys of a project's `pyproject.toml` (and its `uv.toml`) that would take uv beyond
    the project in `root`, by name (never their values, which may hold a login): the
    settings above; a source (`[tool.uv.sources]`) that is a path outside it or a local git
    or file URL; a workspace member outside it; and a requirement that is a local file URL.
    These last ones apply whatever UV_NO_CONFIG says."""
    tool = _table(pyproject.get("tool"))
    uv = _table(tool.get("uv"))
    found = [f"tool.uv.{key}" for key in sorted(REACHING_SETTINGS & uv.keys())]
    pip = _table(uv.get("pip"))
    found += [f"tool.uv.pip.{key}" for key in sorted(PIP_SETTINGS & pip.keys())]
    if uv_toml is not None:
        found += [f"uv.toml {key}" for key in sorted(REACHING_SETTINGS & uv_toml.keys())]
        found += [
            f"uv.toml pip.{key}" for key in sorted(PIP_SETTINGS & _table(uv_toml.get("pip")).keys())
        ]
    for name, source in _table(uv.get("sources")).items():
        if any(_source_reaches(each, root) for each in _listed(source)):
            found.append(f"tool.uv.sources.{name}")
    members = _listed(_table(uv.get("workspace")).get("members"))
    if any(not isinstance(m, str) or not inside(_fixed_part(m), root) for m in members):
        found.append("tool.uv.workspace.members")
    project = _table(pyproject.get("project"))
    optional = _table(project.get("optional-dependencies"))
    groups = _table(pyproject.get("dependency-groups"))
    lists = {
        "project.dependencies": project.get("dependencies"),
        **{f"project.optional-dependencies.{k}": v for k, v in optional.items()},
        **{f"dependency-groups.{k}": v for k, v in groups.items()},
        **{f"tool.uv.{k}": uv.get(k) for k in REQUIREMENT_LISTS},
        "build-system.requires": _table(pyproject.get("build-system")).get("requires"),
    }
    for key, requirements in lists.items():
        if any(isinstance(r, str) and "file:" in r.lower() for r in _listed(requirements)):
            found.append(key)
    return found


def _table(value: Any) -> Mapping[str, Any]:
    """A TOML table, or an empty one for anything else: uv itself refuses a pyproject.toml
    whose table is no table, so such a project reaches nothing."""
    return value if isinstance(value, Mapping) else {}


def _listed(value: Any) -> list[Any]:
    if value is None:
        return []
    return list(value) if isinstance(value, list) else [value]


def _source_reaches(source: Any, root: Path) -> bool:
    """Whether one `[tool.uv.sources]` entry leaves the project: a path outside it, or a git
    or URL source on this machine (`file:`, or no network URL at all)."""
    if not isinstance(source, Mapping):
        return False
    path = source.get("path")
    if path is not None and (not isinstance(path, str) or not inside(path, root)):
        return True
    for key in ("git", "url"):
        url = source.get(key)
        if url is not None and (
            not isinstance(url, str) or "file:" in url.lower() or not URL.match(url)
        ):
            return True
    return False


def _fixed_part(glob: str) -> str:
    """A workspace member's glob up to its first wildcard: the folder it can't leave."""
    match = WILDCARDS.search(glob)
    return glob[: match.start()] if match else glob or "."


# -- uv's reason -----------------------------------------------------------------------------

REASON = 400  # characters of uv's reason quoted in a message
TOLD = re.compile(r"(?i)(error|caused by|cause):")


def reason(text: str) -> str:
    """uv's reason in a line: its `error:` line and its last cause, shortened; or its last
    line when it gave neither."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    told = [ln for ln in lines if TOLD.match(ln)]
    picked = [told[0], told[-1]] if len(told) > 1 else told or lines[-1:]
    said = " / ".join(dict.fromkeys(picked))
    return said if len(said) <= REASON else said[: REASON - 3] + "..."
