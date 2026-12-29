"""uv on a project, and never beyond it: what `storage.uv` may run (`allowed_command`), what
a project's own uv settings may say (`refuse_reaching_settings`), the index and proxy values
a run's output hides (`network_secrets`) and a project's files must never hold
(`index_credentials`), and running uv itself (`run_uv`, `sync`), with its reason for a failure
(`reason`).

Every uv call toft makes in a project runs in the project's folder, with its clean variables
and `UV_NO_CONFIG=1`. These rules keep it there: not in another folder, not on the package
store, not on an index main's variables do not name, and never into a venv or a Python other
than the project's own. They are an allow rule: a command, or an option, that is not here is
refused, whatever a later uv adds. The option lists are uv 0.13's, for the commands allowed."""

from __future__ import annotations

import contextlib
import os
import posixpath
import re
import sys
import tomllib
from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Protocol
from urllib.parse import SplitResult, unquote, urlsplit

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import unbroken
from toft.core.redact import REDACT_MIN, Scrubber, forms, redact
from toft.core.scoped_paths import ScopedPath
from toft.storage import halfway, template
from toft.storage.catalog import ScopeRow
from toft.storage.configs import PROXY_VARIABLES, UV_INDEX_VARIABLES

# -- commands --------------------------------------------------------------------------------

# uv's commands that act on the project in the folder they run in
PROJECT_COMMANDS = ("add", "remove", "lock", "tree", "export", "version")
# what syncs the venv itself unless told not to: storage.uv tells it, and syncs as toft does
SYNCING = ("add", "remove", "version")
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
SHARED_PYTHONS = "it changes the Pythons every project shares"
# why uv's own sync, build or install of the project's code is refused
RUNS_PROJECT_CODE = (
    "uv would build the project's own code with main's index variables, which that code must "
    "never see"
)
REQUIREMENT_FILE = (
    "uv reads more from a requirement file (options, an index, paths) than toft looks into"
)
# uv's other commands, which storage.uv names when it refuses one: why each is refused
REFUSED_COMMANDS = {
    "tool": "it installs and runs tools outside the project",
    "self": "it changes uv itself",
    "cache": "it acts on uv's cache, which every project shares",
    "run": "a command runs in the project as one of its tasks",
    "sync": RUNS_PROJECT_CODE,
    "build": RUNS_PROJECT_CODE,
    "init": "toft makes a project",
    "venv": "toft makes the project's venv when it syncs it",
    "auth": "the index's login comes from main's variables",
    "publish": "it uploads beyond the project",
    "format": "the project formats with its own task",
    "generate-shell-completion": "it does not act on the project",
    "pip compile": REQUIREMENT_FILE,
    "pip sync": REQUIREMENT_FILE,
    "python install": SHARED_PYTHONS,
    "python uninstall": SHARED_PYTHONS,
    "python upgrade": SHARED_PYTHONS,
    "python update-shell": "it changes the user's shell settings",
}
# a refused command that another toft operation does instead
INSTEAD = {
    "run": "To run a command in the project, make it a project task and run it: toft "
    "storage run {scope} TASK.",
    "venv": "toft storage sync {scope} makes the project's venv.",
    "sync": "toft storage sync {scope} syncs the venv: it installs the project's own code "
    "offline, without main's index variables.",
    "init": "toft storage create NAME --kind project makes a project.",
    "build": "toft storage build {scope} builds its distributions into dist/, offline, "
    "without main's index variables.",
    "format": "toft storage format {scope} formats it.",
    "python install": "A sync installs the Python the project pins: toft storage python_pin "
    "{scope} 3.13.",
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
    "the index comes from main's variables (UV_INDEX_URL, UV_EXTRA_INDEX_URL, UV_INDEX, "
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
        f"{REQUIREMENT_FILE}: name the packages instead",
    ),
    "--keyring-provider": "it makes uv run a command to find credentials",
    "--config-file": "toft's uv reads no config file (UV_NO_CONFIG=1)",
    **dict.fromkeys(
        ("--allow-insecure-host", "--cert", "--python-downloads-json-url"),
        "uv's network settings come from main's variables (HTTPS_PROXY, SSL_CERT_FILE, "
        "UV_NATIVE_TLS)",
    ),
}  # fmt: skip
# options that take a value in one command and none in another (`pip install -e PATH`,
# `pip list -e`): what follows is their value when it is no option
MAYBE_OPTIONS = frozenset({"--editable", "--no-binary"})
KNOWN_OPTIONS = VALUE_OPTIONS | FLAG_OPTIONS | MAYBE_OPTIONS | REFUSED_OPTIONS.keys()
UNKNOWN_OPTION = "storage.uv does not pass an option it does not know to uv"
WILDCARDS = re.compile(r"[*?\[]")
DRIVE = re.compile(r"^[A-Za-z]:")
# a variable uv fills in: `${NAME}` and `$NAME` in a path or a requirement, and `%NAME%`,
# which Windows' own expansion knows; refused everywhere, so a word means the same anywhere
EXPANSION = re.compile(r"\$\{[^}]*\}|\$[A-Za-z_]|%[A-Za-z_][A-Za-z0-9_]*%")
EXPANSION_SAID = "${NAME}, $NAME or %NAME%"
# a requirement from a URL or a path (PEP 508): `name[extras] @ where[ ; marker]`
DIRECT_REFERENCE = re.compile(
    r"^\s*[A-Za-z0-9][A-Za-z0-9._-]*\s*(?:\[[^\]]*\])?\s*@\s*(?P<target>.*?)\s*(?:\s;.*)?$"
)


class Folder(Protocol):
    """The project's folder, as the rules here ask about it."""

    def inside(self, path: str) -> bool:
        """Whether `path` (relative to the folder) stays in it, links followed."""
        ...

    def holds(self, name: str) -> bool:
        """Whether the folder holds an entry `name` (a link too, wherever it leads)."""
        ...

    def matches(self, pattern: str) -> list[str]:
        """The entries a glob `pattern` (relative to the folder) matches, as relative paths."""
        ...

    def at(self, place: str) -> Folder:
        """The same project's folder as a package of its own in folder `place` sees it: its
        paths are relative to `place`, and stay in the project (not `place`) when they do."""
        ...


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


def allowed_command(args: Sequence[str], folder: Folder, scope: str) -> UvCommand:
    """`args` (a uv command and its words) as a command `storage.uv` runs on the project in
    `folder`: INVALID_PARAMS when the first word is no command, UV_COMMAND_REFUSED when a
    command, an option or a path would take uv beyond the project. A refusal names only
    what uv itself has: a word it does not know may be a token pasted in the wrong place."""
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
        words: tuple[str, ...] = (group, sub)
        if sub not in GROUPS[group]:
            name = f"{group} {sub}"
            what = f"uv {name}" if name in REFUSED_COMMANDS else f"this uv {group} command"
            why = REFUSED_COMMANDS.get(name, "toft does not know it")
            raise _refused(f"run {what}", why, scope, INSTEAD.get(name))
    elif group in PROJECT_COMMANDS or group == "help":
        words = (group,)
    else:
        what = f"uv {group}" if group in REFUSED_COMMANDS else "this uv command"
        why = REFUSED_COMMANDS.get(group, "toft does not know it")
        raise _refused(f"run {what}", why, scope, INSTEAD.get(group))
    rest = tuple(args[len(words) :])
    return UvCommand(words, rest, _options_given(" ".join(words), rest, folder, scope))


def _refused(what: str, why: str, scope: str, instead: str | None = None) -> HandlerError:
    return _refusal(f"storage.uv does not {what}: {why}", scope, instead)


def _refusal(message: str, scope: str, instead: str | None = None) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "UV_COMMAND_REFUSED",
        message,
        (instead.format(scope=scope) + " " if instead else "")
        + f"storage.uv runs uv on the project alone: {ALLOWED}, each with options that stay "
        f"in the project's folder. Run anything else in VS Code's terminal.",
    )


def _options_given(
    command: str, words: Sequence[str], folder: Folder, scope: str
) -> frozenset[str]:
    """The options in the words after the command, by long name, once each word passed the
    rules: every option one uv has and toft takes, every path in the project."""
    given: set[str] = set()
    next_word = 0
    while next_word < len(words):
        word = words[next_word]
        next_word += 1
        if word == "--":  # what follows is the command's own words
            for rest in words[next_word:]:
                _refuse_reaching_value(rest, None, folder, scope, command)
            break
        if not word.startswith("-") or word == "-":
            _refuse_reaching_value(word, None, folder, scope, command)
            continue
        for option, value in _options(word, command, scope):
            _refuse_option(option, command, scope)
            given.add(option)
            # a value is never taken from a word that is an option: that word is looked at
            # as one, so nothing is let through as a value uv would read as an option
            following = words[next_word] if next_word < len(words) else "-"
            if value is None and _takes_value(option) and not following.startswith("-"):
                value, next_word = following, next_word + 1
            if value is not None:
                _refuse_reaching_value(value, option, folder, scope, command)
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
            raise _refusal(UNKNOWN_OPTION, scope)
        if not _takes_value(option):
            yield option, None
            continue
        value = letters[i + 1 :].removeprefix("=")
        yield option, value or None
        return


def _takes_value(option: str) -> bool:
    return option in VALUE_OPTIONS or option in MAYBE_OPTIONS


def _refuse_option(option: str, command: str, scope: str) -> None:
    if option not in KNOWN_OPTIONS:
        raise _refusal(UNKNOWN_OPTION, scope)
    why = REFUSED_OPTIONS.get(option)
    if why is None and option == "--python" and command.startswith("pip "):
        why = "toft points uv pip at the project's own venv"
    if why is not None:
        raise _refused(f"pass the option {option} to uv", why, scope)


def _refuse_reaching_value(
    value: str, option: str | None, folder: Folder, scope: str, command: str
) -> None:
    """A word given to uv `command`: a local file URL is refused, a network URL passes (a
    package's `name @ URL` too), and a path must stay in the project: a path option's value,
    a `--python` that names a file, and a plain word that looks like a path or names an
    entry of the project's folder. `uv pip install` takes no path but a wheel's: it would
    build the rest. Other options' values (`--config-settings-package x:y=z`) are no
    paths."""
    if EXPANSION.search(value):
        raise _refusal(
            f"a word holds a variable ({EXPANSION_SAID}) that uv would fill in from outside "
            "the project",
            scope,
        )
    if "file:" in value.lower():
        raise _refusal("a local file URL would let uv install from anywhere on this machine", scope)
    reference = DIRECT_REFERENCE.match(value)
    target = reference["target"] if reference else value
    if network_url(target):
        return  # from the network, never from a folder of this machine
    if option is None:
        path = looks_like_path(target) or folder.holds(target)
    elif option == "--python":
        path = looks_like_path(target)
    else:
        path = option in PATH_OPTIONS
    if path and not folder.inside(target):
        named = f"the path given to {option}" if option else "a path given to uv"
        raise _refusal(f"{named} leads outside the project's folder", scope)
    builds = option in (None, "--editable") and not target.lower().endswith(".whl")
    if path and command == "pip install" and builds:
        what = "install the project's own code with uv pip install"
        raise _refused(what, RUNS_PROJECT_CODE, scope, INSTEAD["sync"])


def network_url(text: str) -> bool:
    """Whether `text` is a URL of a host on the network (`https://`, `git+ssh://`), never a
    file of this machine (`file:`, `C:/x`)."""
    parts = urlsplit(text)
    return bool(parts.scheme and parts.netloc) and not parts.scheme.lower().endswith("file")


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


# -- a project's own uv settings -------------------------------------------------------------

# Settings (in [tool.uv], or a uv.toml) that point uv at another place: an index, a folder of
# wheels, a cache, a Python mirror or install folder, a command for credentials, or a looser
# TLS. UV_NO_CONFIG=1 makes toft's uv skip them (uv 0.13.1), and VS Code's terminal still
# reads them: toft refuses them rather than ignore them unseen.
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
# what uv writes in a project: each must be the project's own, never a link out of it
VENV = ".venv"
DIST = "dist"  # where `uv build` writes a project's distributions
UV_WRITES = (VENV, "uv.lock", DIST)
# what a [[tool.uv.index]] table that names main's index may say: uv add writes these
INDEX_KEYS = frozenset({"name", "url", "default", "explicit"})


def refuse_reaching_settings(
    scope: str,
    pyproject: Mapping[str, Any],
    uv_toml: Mapping[str, Any] | None,
    folder: Folder,
    index: Mapping[str, str],
) -> None:
    """UV_CONFIG_REFUSED when what uv reads in the project (its `pyproject.toml`, and its
    `uv.toml`) would take uv beyond it (`reaching_settings`, against main's index variables
    `index`), or a place uv writes (`.venv`, `uv.lock`, `dist`) is a link out of it. The
    error names the keys, never their values, which may hold a login."""
    keys = reaching_settings(pyproject, uv_toml, folder, main_indexes(index))
    keys += [name for name in UV_WRITES if not folder.inside(name)]
    if keys:
        raise config_refused(scope, keys)


def config_refused(scope: str, keys: Sequence[str]) -> HandlerError:
    """UV_CONFIG_REFUSED, naming the `keys` of what uv reads in the project, never their
    values."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "UV_CONFIG_REFUSED",
        f"what uv reads in {scope} points beyond the project: {', '.join(keys)}",
        f"Change or remove each in the project's folder (toft storage show {scope} gives "
        "it). toft takes the index from main's variables (UV_INDEX_URL, UV_INDEX): a "
        "[[tool.uv.index]] table stays only when it names an index main's variables give, "
        "by its URL without a login, as uv add writes it. toft keeps "
        "uv's cache and Pythons where main's uv keeps them, and installs a package of the "
        "project's own from a folder inside it ([tool.uv.sources] name = { path = "
        '"libs/name" }). .venv, uv.lock and dist must be the project\'s own folders and '
        "files, not links.",
    )


def reaching_settings(
    pyproject: Mapping[str, Any],
    uv_toml: Mapping[str, Any] | None,
    folder: Folder,
    indexes: Mapping[str, frozenset[str | None]],
) -> list[str]:
    """The keys of a project's `pyproject.toml` (and its `uv.toml`) that would take uv beyond
    the project in `folder`, by name: the settings above; any value holding a variable uv
    fills in (`${NAME}`); a source (`[tool.uv.sources]`) that is a path outside it or a
    local git or file URL; a workspace member that climbs out (`..`) or matches an entry
    outside it; and a requirement from a folder or file of this machine (PEP 508
    `name @ where`, where is no network URL). These last ones apply whatever UV_NO_CONFIG
    says."""
    tool_uv = _table(_table(pyproject.get("tool")).get("uv"))
    keys = [f"tool.uv.{key}" for key in _reaching(tool_uv, indexes)]
    pip = _table(tool_uv.get("pip"))
    keys += [f"tool.uv.pip.{key}" for key in sorted(PIP_SETTINGS & pip.keys())]
    keys += [f"tool.uv.{key}" for key, value in tool_uv.items() if key != "sources"
             and _expands(value)]  # fmt: skip
    if uv_toml is not None:
        keys += [f"uv.toml {key}" for key in _reaching(uv_toml, indexes)]
        toml_pip = _table(uv_toml.get("pip")).keys()
        keys += [f"uv.toml pip.{key}" for key in sorted(PIP_SETTINGS & toml_pip)]
        keys += [f"uv.toml {key}" for key, value in uv_toml.items() if _expands(value)]
    for name, source in _table(tool_uv.get("sources")).items():
        if _expands(source) or any(_source_reaches(each, folder) for each in _listed(source)):
            keys.append(f"tool.uv.sources.{name}")
    members = _listed(_table(tool_uv.get("workspace")).get("members"))
    if any(_member_reaches(member, folder) for member in members):
        keys.append("tool.uv.workspace.members")
    for key, requirements in requirement_lists(pyproject).items():
        if any(_requirement_reaches(r) for r in _listed(requirements)):
            keys.append(key)
    return list(dict.fromkeys(keys))


def _reaching(
    settings: Mapping[str, Any], indexes: Mapping[str, frozenset[str | None]]
) -> list[str]:
    """The keys of `settings` (`[tool.uv]`, a `uv.toml`) that set where uv goes: an `index`
    table only when it names an index main's variables do not give (`indexes`)."""
    keys = sorted(REACHING_SETTINGS & settings.keys())
    return [k for k in keys if k != "index" or _names_other_index(settings[k], indexes)]


def _names_other_index(tables: Any, indexes: Mapping[str, frozenset[str | None]]) -> bool:
    """Whether `[[tool.uv.index]]` reaches beyond main's indexes (`indexes`: URL without a
    login or a trailing `/`, to its names): each table must hold `name`, `url`, `default` and
    `explicit` alone, its URL one of main's with no login, and its name, if any, main's."""
    if not isinstance(tables, list):
        return True
    for table in tables:
        if not isinstance(table, Mapping) or not INDEX_KEYS.issuperset(table.keys()):
            return True
        url = table.get("url")
        if not isinstance(url, str) or "@" in _split(url).netloc:
            return True
        name = table.get("name")
        given = url.rstrip("/")
        if given not in indexes or (name is not None and name not in indexes[given]):
            return True
    return False


def main_indexes(index: Mapping[str, str]) -> dict[str, frozenset[str | None]]:
    """The indexes main's index variables `index` give, by URL without its login or a
    trailing `/`, each with the names it is given (`name=URL` in UV_INDEX; None for none)."""
    found: dict[str, frozenset[str | None]] = {}
    for name, value in index.items():
        if name.upper() not in UV_INDEX_VARIABLES:
            continue
        for entry in INDEX_SEPARATOR.split(value):
            label = INDEX_NAME.match(entry)
            url = INDEX_NAME.sub("", entry).rstrip("/")
            if url:
                parts = _split(url)
                bare = parts._replace(netloc=parts.netloc.rpartition("@")[2]).geturl()
                found[bare] = found.get(bare, frozenset()) | {label[0][:-1] if label else None}
    return found


EDITABLES = "editables"  # what hatchling's editable builds ask for


@dataclass(frozen=True)
class Package:
    """A package of the project's own: its folder in the project (`.` for the project
    itself) and its `pyproject.toml`."""

    place: str
    pyproject: Mapping[str, Any]


Read = Callable[[str], Mapping[str, Any] | None]  # a TOML file of the project, by its path


def reached_packages(
    scope: str, pyproject: Mapping[str, Any], folder: Folder, read: Read, index: Mapping[str, str]
) -> list[Package]:
    """The project and every package of its own uv reaches from it, however deep: its
    workspace members and its path sources, then theirs. Each package's `pyproject.toml` and
    the `uv.toml` beside it (each read with `read`) is held to the project as the project's
    are, against main's index variables `index` (`reaching_settings`), before what it
    reaches is followed: UV_CONFIG_REFUSED names its file and keys. The project's own files
    are `refuse_reaching_settings`'; a path with no `pyproject.toml` (a wheel) is no package
    of its own."""
    indexes = main_indexes(index)
    found = {".": pyproject}
    waiting = ["."]
    while waiting:
        place = waiting.pop(0)
        for reached in _reached(found[place], folder.at(place)):
            there = posixpath.normpath(posixpath.join(place, reached))
            meta = None if there in found else read(f"{there}/pyproject.toml")
            if meta is None:
                continue
            uv_toml = read(f"{there}/uv.toml")
            keys = reaching_settings(meta, uv_toml, folder.at(there), indexes)
            if keys:
                raise config_refused(scope, [_in_file(there, key) for key in keys])
            found[there] = meta
            waiting.append(there)
    return [Package(place, meta) for place, meta in found.items()]


def _reached(pyproject: Mapping[str, Any], folder: Folder) -> list[str]:
    """The folders a package's `pyproject.toml` takes uv to (its workspace members, its path
    sources), relative to the package, once its settings are known to stay in the project."""
    tool_uv = _table(_table(pyproject.get("tool")).get("uv"))
    places = [found for member in _listed(_table(tool_uv.get("workspace")).get("members"))
              if isinstance(member, str) for found in folder.matches(member)]  # fmt: skip
    for source in _table(tool_uv.get("sources")).values():
        places += [s["path"] for s in _listed(source)
                   if isinstance(s, Mapping) and isinstance(s.get("path"), str)]  # fmt: skip
    return [place.replace("\\", "/") for place in places]


def _in_file(place: str, key: str) -> str:
    """A refused key of package `place`, named with its file: `libs/a/uv.toml index-url`,
    `libs/a/pyproject.toml tool.uv.sources.x`."""
    if key.startswith("uv.toml "):
        return f"{place}/{key}"
    return f"{place}/pyproject.toml {key}"


def build_requirements(packages: Sequence[Package]) -> tuple[str, ...]:
    """What builds the project's own packages (`reached_packages`), which a sync puts in the
    venv before it builds them offline: the `[build-system] requires` of each, then
    `editables`; none when nothing names one. Each list is already held to the project."""
    requires = [r for package in packages for r in _build_requires(package.pyproject)]
    return tuple(dict.fromkeys([*requires, EDITABLES])) if requires else ()


def _build_requires(meta: Mapping[str, Any]) -> list[str]:
    listed = _listed(_table(meta.get("build-system")).get("requires"))
    return [r for r in listed if isinstance(r, str)]


def _expands(value: Any) -> bool:
    """Whether a setting, or any text inside it, holds a variable uv fills in."""
    if isinstance(value, str):
        return EXPANSION.search(value) is not None
    if isinstance(value, Mapping):
        return any(_expands(v) for v in value.values())
    if isinstance(value, list):
        return any(_expands(v) for v in value)
    return False


def _requirement_reaches(requirement: Any) -> bool:
    """Whether a requirement comes from a folder or file of this machine, or a variable."""
    if not isinstance(requirement, str):
        return False  # uv refuses such a project itself
    if "file:" in requirement.lower() or EXPANSION.search(requirement):
        return True
    reference = DIRECT_REFERENCE.match(requirement)
    return reference is not None and not network_url(reference["target"])


def _member_reaches(member: Any, folder: Folder) -> bool:
    """Whether a workspace member's glob leaves the project: it holds a variable or `..`,
    starts outside, or matches an entry that leads out (a link)."""
    if not isinstance(member, str) or EXPANSION.search(member):
        return True
    if ".." in re.split(r"[\\/]", member) or not folder.inside(_fixed_part(member)):
        return True
    try:
        matched = folder.matches(member)
    except (ValueError, NotImplementedError, OSError):  # a pattern the system can't follow
        return True
    return any(not folder.inside(entry) for entry in matched)


def requirement_lists(pyproject: Mapping[str, Any]) -> dict[str, Any]:
    """Every requirement list of a project's `pyproject.toml`, by its key."""
    project = _table(pyproject.get("project"))
    optional = _table(project.get("optional-dependencies"))
    groups = _table(pyproject.get("dependency-groups"))
    tool_uv = _table(_table(pyproject.get("tool")).get("uv"))
    return {
        "project.dependencies": project.get("dependencies"),
        **{f"project.optional-dependencies.{k}": v for k, v in optional.items()},
        **{f"dependency-groups.{k}": v for k, v in groups.items()},
        **{f"tool.uv.{k}": tool_uv.get(k) for k in REQUIREMENT_LISTS},
        "build-system.requires": _table(pyproject.get("build-system")).get("requires"),
    }


def _table(value: Any) -> Mapping[str, Any]:
    """A TOML table, or an empty one for anything else: uv itself refuses a pyproject.toml
    whose table is no table, so such a project reaches nothing."""
    return value if isinstance(value, Mapping) else {}


def _listed(value: Any) -> list[Any]:
    if value is None:
        return []
    return list(value) if isinstance(value, list) else [value]


def _source_reaches(source: Any, folder: Folder) -> bool:
    """Whether one `[tool.uv.sources]` entry leaves the project: a path outside it, or a git
    or URL source on this machine (`file:`, or no network URL at all)."""
    if not isinstance(source, Mapping):
        return False
    path = source.get("path")
    if path is not None and (not isinstance(path, str) or not folder.inside(path)):
        return True
    for key in ("git", "url"):
        url = source.get(key)
        if url is not None and (not isinstance(url, str) or not network_url(url)):
            return True
    return False


def refuse_outer_workspace(scope: str, pyproject: Mapping[str, Any], root: Path) -> None:
    """UV_WORKSPACE_OUTSIDE when uv would take a `pyproject.toml` above the project as its
    workspace's root, and write its venv and uv.lock there: the project has no
    `[tool.uv.workspace]` of its own, and a folder above it holds a `pyproject.toml` that
    has one. Read, never run: uv itself is not asked."""
    if "workspace" in _table(_table(pyproject.get("tool")).get("uv")):
        return  # its own workspace's root: uv looks no further up (uv 0.13.1)
    for above in root.parents:
        candidate = above / "pyproject.toml"
        if _declares_workspace(candidate):
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "UV_WORKSPACE_OUTSIDE",
                f"uv would take a pyproject.toml above {scope} as its workspace, and write the "
                "venv and uv.lock there",
                "Make the project its own workspace: add [tool.uv.workspace] with members = [] "
                "to its pyproject.toml (toft's template has it). Or remove "
                f"[tool.uv.workspace] from {candidate}.",
            )


def _declares_workspace(path: Path) -> bool:
    """Whether `path` is a `pyproject.toml` with a `[tool.uv.workspace]`. One toft can't read
    is none: uv can't take it as a workspace either."""
    try:
        meta = tomllib.loads(path.read_text(encoding="utf-8-sig"))  # uv reads past the mark
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    return "workspace" in _table(_table(meta.get("tool")).get("uv"))


def _fixed_part(glob: str) -> str:
    """A workspace member's glob up to its first wildcard: the folder it can't leave."""
    match = WILDCARDS.search(glob)
    return glob[: match.start()] if match else glob or "."


# -- the index and the proxies ---------------------------------------------------------------

# the variables whose values a run's output hides
NETWORK_VARIABLES = UV_INDEX_VARIABLES | PROXY_VARIABLES
INDEX_SEPARATOR = re.compile(r"[\s,]+")  # between the entries of UV_INDEX, UV_EXTRA_INDEX_URL
INDEX_NAME = re.compile(r"^[A-Za-z0-9_.-]+=")  # `name=` before a UV_INDEX entry's URL
# the login of a named index (`UV_INDEX=corp=URL`): uv reads it, and writes it nowhere
INDEX_LOGIN = re.compile(r"^UV_INDEX_[A-Z0-9_]+_(USERNAME|PASSWORD)$")
# a piece of a path segment (between `-`, `_`, `.`, `~`) that no word or id of a path is:
# long, letters and digits mixed (a hex or base62 token; a UUID's pieces are shorter)
RANDOM_PIECE = re.compile(r"^(?=[A-Za-z0-9]*[A-Za-z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{16,}$")
NO_SECRETS = Scrubber()  # still takes out what looks like a token by its shape alone


def index_variables() -> dict[str, str]:
    """Main's index variables, a named index's login included: they reach only toft's own
    uv calls."""
    return {k: v for k, v in os.environ.items() if _is_index_variable(k)}


def _is_index_variable(name: str) -> bool:
    upper = name.upper()
    return upper in UV_INDEX_VARIABLES or INDEX_LOGIN.match(upper) is not None


def looks_like_credential(segment: str) -> bool:
    """Whether a URL's path segment looks like a credential: a token core knows by its shape
    (GitHub's, Slack's, an AWS key id, a JWT, `sk-...`), or a long random piece."""
    text = unquote(segment)
    if NO_SECRETS.scrub(text) != text:
        return True
    return any(RANDOM_PIECE.match(piece) for piece in re.split(r"[-_.~]", text))


def _index_urls(env: Mapping[str, str], names: frozenset[str]) -> Iterator[tuple[str, str]]:
    """Each URL the variables `names` give in `env`, with the variable's name (upper case);
    a `name=URL` entry's URL alone, without a trailing `/`."""
    for name, value in env.items():
        if name.upper() in names:
            for entry in INDEX_SEPARATOR.split(value):
                url = INDEX_NAME.sub("", entry).rstrip("/")
                if url:
                    yield name.upper(), url


def network_secrets(env: Mapping[str, str]) -> tuple[str, ...]:
    """What a run's output hides of the index and proxy variables in `env` (others are left
    alone): a named index's login; and of each URL, the URL whole, its path under its host
    (all but the last segment: a file uv fetches lies below it, `.../T0KEN/files/x.whl`),
    with and without its login, the login with its password alone, and each path segment
    that looks like a credential."""
    hidden = {value for name, value in env.items() if INDEX_LOGIN.match(name.upper())}
    for _, url in _index_urls(env, NETWORK_VARIABLES):
        hidden.add(url)
        parts = _split(url)
        login, has_login, host = parts.netloc.rpartition("@")
        segments = [s for s in parts.path.split("/") if s]
        under = "".join("/" + s for s in segments[:-1])
        for netloc in (parts.netloc, host):
            hidden.add(parts._replace(netloc=netloc, path=under).geturl().lstrip("/"))
        if has_login:
            hidden.update({login + "@", parts._replace(netloc=host).geturl().lstrip("/")})
            if parts.password:
                hidden.add(parts.password)
        hidden.update(s for s in segments if looks_like_credential(s))
    return tuple(sorted((h for h in hidden if h), key=len, reverse=True))


def index_credentials(env: Mapping[str, str]) -> tuple[str, ...]:
    """What of the index and proxy variables in `env` a project's files must never hold, in
    each form a file could: a named index's password; of each URL, its login and its
    password, and each path segment that looks like a credential. Not the URL itself:
    uv.lock names the index, as it should. Values too short to tell from text are left out."""
    credentials = {v for k, v in env.items() if INDEX_LOGIN.match(k.upper())
                   and k.upper().endswith("_PASSWORD")}  # fmt: skip
    for _, url in _index_urls(env, NETWORK_VARIABLES):
        parts = _split(url)
        login, has_login, _ = parts.netloc.rpartition("@")
        if has_login:
            credentials.update({login + "@", parts.password or parts.username or ""})
        credentials.update(s for s in parts.path.split("/") if s and looks_like_credential(s))
    return tuple(sorted({f for v in credentials if v for f in forms(v) if len(f) >= REDACT_MIN}))


def refuse_index_tokens(index: Mapping[str, str]) -> None:
    """INDEX_TOKEN_IN_PATH when an index URL main's variables give holds what looks like a
    credential in its path: uv writes the URL, path and all, into uv.lock, which git keeps
    (only a login is dropped). Names the variable, never its value."""
    for name, url in sorted(_index_urls(index, UV_INDEX_VARIABLES)):
        if any(looks_like_credential(s) for s in _split(url).path.split("/") if s):
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "INDEX_TOKEN_IN_PATH",
                f"main's variable {name} gives an index whose URL holds what looks like a "
                "credential in its path, and uv would write it into uv.lock, which git keeps",
                "Give the index's login in its URL's user part "
                "(https://<user>:<token>@host/simple) or, for a named index "
                "(UV_INDEX=corp=URL), as UV_INDEX_<NAME>_USERNAME and UV_INDEX_<NAME>_PASSWORD, "
                "since uv writes neither down. Then start toft again.",
            )


def _split(url: str) -> SplitResult:
    """A URL's parts; a proxy given without its scheme (`user:pw@host:3128`) too."""
    return urlsplit(url if "://" in url else "//" + url)


# -- running uv ------------------------------------------------------------------------------

TAIL_LINES = 40  # lines of uv's output kept for its reason, which is at the end


@dataclass(frozen=True)
class Project:
    """A project ready for a run: its row, its folder (`root`, and `files`, the same to write
    through), its Python (`.python-version`), the uv toft found, the run's clean variables,
    what builds its own packages (`build_requirements`), and the warnings about what PATH
    lost."""

    row: ScopeRow
    root: Path
    files: ScopedPath
    python: str
    uv: str
    env: Mapping[str, str]
    build_requires: tuple[str, ...] = ()
    warnings: tuple[Issue, ...] = ()

    @property
    def scope(self) -> str:
        return self.row.name


type Show = Callable[[str], object]  # what is done with each line that a program says


class Runner(Protocol):
    """What starts a process in a project, hiding the network secrets of its variables."""

    def spawn_in(
        self,
        root: Path,
        argv: Sequence[str],
        env: Mapping[str, str],
        *,
        tail: deque[str] | None = None,
        stdout: IO[bytes] | None = None,
        keeps: str | None = None,
        show: Show | None = None,
    ) -> int: ...


class UvFailed(HandlerError):
    """A uv command that exited with an error: its exit code goes in the run's report too."""

    def __init__(self, code: str, message: str, hint: str, exit_code: int) -> None:
        super().__init__(ErrorCategory.EXTERNAL, code, message, hint)
        self.exit_code = exit_code

    def __reduce__(self) -> tuple[Any, ...]:  # type: ignore[override]
        return (type(self), (self.code, self.message, self.hint, self.exit_code))

    def issue(self) -> Issue:
        return Issue(self.code, self.message, self.hint, self.category)


def uv_failed(scope: str, command: str, exit_code: int, why: str) -> UvFailed:
    return UvFailed(
        "UV_FAILED",
        f"uv {command} failed in {scope} (exit code {exit_code}): {why}",
        "uv's full output is above (and in the run's log: toft runs log @last-run): fix what "
        "it says (a package's name or version, the project's pyproject.toml, the network), "
        "then run it again.",
        exit_code,
    )


def sync_failed(scope: str, exit_code: int, why: str) -> UvFailed:
    return UvFailed(
        "SYNC_FAILED",
        f"uv could not make or sync the venv of {scope} (exit code {exit_code}): {why}",
        "uv's full output is above: fix what it says (the project's dependencies, its "
        ".python-version, the network), then run it again.",
        exit_code,
    )


Failed = Callable[[int, str], Exception]  # what run_uv raises when uv fails


def run_uv(
    runner: Runner,
    project: Project,
    words: Sequence[str],
    failed: Failed,
    *,
    stdout: IO[bytes] | None = None,
    index: bool = True,
    cwd: Path | None = None,
    keeps: str | None = None,
    held: Unchanged | None = None,
) -> int:
    """uv with `words` in the project (or in folder `cwd`, a runtime's call that reads the
    checkout or works in the package store): toft's own uv call, so it alone gets main's
    index variables (none with `index=False`). Its exit code, or `failed(code, reason)`
    raised, with uv's reason (`reason`, redacted). With `cwd` too, the credential take-back
    still watches the project's own files (`project.files`): what uv writes in `cwd` is
    not watched. `keeps`: why it can't be cancelled. One that was ended part way leaves no
    package half installed. `held` has what uv says, until it does something that matters: a line
    says so, or uv.lock is another one after it, or uv failed."""
    given = index_variables() if index else {}
    refuse_index_tokens(given)
    env = {**project.env, **given}
    tail: deque[str] = deque(maxlen=TAIL_LINES)
    kept = {name: _read(project.files / name) for name in WATCHED}
    where = project.root if cwd is None else cwd
    try:
        code = runner.spawn_in(
            where,
            [project.uv, *words],
            env,
            tail=tail,
            stdout=stdout,
            keeps=keeps,
            show=held,
        )
    except Exception:
        raise
    except BaseException:
        if cwd is None:
            unbroken(halfway.drop_half_installed)(project.files / VENV)
        raise
    if held is not None and (code != 0 or any(_read(project.files / f) != kept[f] for f in kept)):
        held.let_out()
    _take_back_credentials(project, kept, index_credentials(env), code)
    if code != 0:
        raise failed(code, redact(reason("".join(tail)), network_secrets(env)))
    return code


WATCHED = ("pyproject.toml", "uv.lock")  # what uv writes that git keeps


def _read(path: ScopedPath) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def _put_back(project: Project, kept: Mapping[str, bytes | None]) -> None:
    """The project's files as `kept` holds them; one it held as None is removed."""
    for name, data in kept.items():
        if data is None:
            (project.files / name).unlink(missing_ok=True)
        else:
            (project.files / name).write_bytes(data)


def lock_changes(before: bytes | None, after: bytes | None) -> list[dict[str, str | None]]:
    """The packages whose version differs between two uv.lock files (None where one has no
    such package), by name."""
    old, new = _locked(before), _locked(after)
    names = sorted({*old, *new} - {n for n in old.keys() & new.keys() if old[n] == new[n]})
    return [{"name": n, "before": old.get(n), "after": new.get(n)} for n in names]


def _locked(lock: bytes | None) -> dict[str, str | None]:
    if lock is None:
        return {}
    try:
        meta = tomllib.loads(lock.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "UV_OUTPUT_UNREADABLE",
            "the uv.lock uv wrote could not be read",
            "Look at uv --version: toft reads uv.lock as uv 0.13 writes it, then retry.",
        ) from None
    return {p["name"]: p.get("version") for p in lock_packages(meta)}


def lock_packages(meta: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The packages of a `uv.lock` read as TOML: each `[[package]]` table with a name."""
    found = _listed(meta.get("package"))
    return [p for p in found if isinstance(p, Mapping) and isinstance(p.get("name"), str)]


def _take_back_credentials(
    project: Project, kept: Mapping[str, bytes | None], credentials: Sequence[str], code: int
) -> None:
    """A backstop for what toft can't see coming: UV_WROTE_SECRET, with the files put back
    as they were before the call (`kept`; one that was not there is removed), when uv wrote
    one of the index's `credentials` into one."""
    if not credentials:
        return
    written = []
    for name in WATCHED:
        now = _read(project.files / name)
        text = (now or b"").decode("utf-8", errors="replace")
        if any(credential in text for credential in credentials):
            written.append(name)
    if not written:
        return
    _put_back(project, kept)
    raise UvFailed(
        "UV_WROTE_SECRET",
        f"uv wrote a login of main's index variables into {' and '.join(written)} of "
        f"{project.scope}; toft put {' and '.join(WATCHED)} back as they were before the call",
        "Give the index's login in its URL's user part, or as UV_INDEX_<NAME>_USERNAME and "
        "UV_INDEX_<NAME>_PASSWORD, never in its path or a project setting; then run it again.",
        code,
    )


class Unchanged:
    """What uv says of a sync that changes nothing: some sixteen lines before each run of a task,
    since the project itself is taken out of its venv and put in again, and so are the packages
    that build it. They are held back, and the first line that says anything else lets out all
    that was held, and what comes after it as it comes."""

    # `Resolved 40 packages in 1ms`, `   Building fx @ file:///...`
    _COUNTS = re.compile(
        r"(Resolved|Audited|Checked|Prepared|Installed|Uninstalled) \d+ packages?"
        r"( without build isolation)? in "
    )
    _BUILDS = re.compile(r"\s+(Building|Built) \S+ @ file:///")
    _MOVES = re.compile(r" (?P<how>[-+~]) (?P<package>\S+==\S+(?P<local> \(from file:///.*\))?)$")

    def __init__(self) -> None:
        self._held: list[str] | None = []  # None: something changed, and all is shown
        self._out: set[str] = set()  # a package that is gone for now, or here for now
        self._here: set[str] = set()
        self._building = False

    def __call__(self, line: str) -> None:
        if self._held is None:
            sys.stderr.write(line)
            return
        self._held.append(line)
        if not self._says_nothing(line.rstrip()):
            self.let_out()

    def let_out(self) -> None:
        """Show what was held, and all that comes."""
        held, self._held = self._held, None
        sys.stderr.write("".join(held or ()))

    @contextlib.contextmanager
    def for_a_while(self) -> Iterator[None]:
        """What goes in or out now is what builds the project, which is taken back again."""
        self._building = True
        yield
        self._building = False

    def ended(self) -> None:
        """The sync is over: what went and did not come back was a change."""
        if self._out or self._here:
            self.let_out()

    def _says_nothing(self, line: str) -> bool:
        if not line or self._COUNTS.match(line) or self._BUILDS.match(line):
            return True
        if (moved := self._MOVES.match(line)) is None:
            return False
        package, passing = moved["package"], self._building or moved["local"] is not None
        if moved["how"] == "~":  # out and in at once
            return passing
        back, away = (self._here, self._out) if moved["how"] == "-" else (self._out, self._here)
        if package in back:
            back.remove(package)
            return True
        if passing and (self._building or moved["how"] == "-"):
            away.add(package)
            return True
        return False


def sync(
    runner: Runner,
    project: Project,
    *,
    with_backends: Callable[[], object] | None = None,
    quiet: bool = False,
) -> int:
    """toft's own `uv sync` on the project's Python (`.python-version`, which UV_NO_CONFIG=1
    makes uv skip): what makes and syncs a project's venv, `storage.sync`'s and the one
    before each task. In steps, so the project's own code (a build hook) never runs with
    main's index variables: with them, uv locks and installs every package but the
    project's own ones (`--no-install-local`), then puts their build backends in the venv;
    without them and offline, from the lock as it is, it builds and installs the project's
    own packages with those backends, which it then drops (an exact sync). SYNC_FAILED when
    a step fails. Two things still run with the variables (see the design's "Network
    settings"): a dependency's build from an sdist, and a project's own build to lock it
    when its metadata is dynamic. `with_backends` runs while the backends are in the venv,
    before the last step drops them (`storage.build`). `quiet`: uv's words are shown only when
    something changed (`Unchanged`), or failed."""
    base = ["sync", "--python", project.python, "--project", str(project.root)]

    def failed(code: int, why: str) -> UvFailed:
        return sync_failed(project.scope, code, why)

    held = Unchanged() if quiet else None
    run_uv(runner, project, [*base, "--no-install-local"], failed, held=held)
    if project.build_requires:
        python = str(project.root / VENV / template.venv_python())
        backend = ["pip", "install", "--python", python, *project.build_requires]
        if held is None:
            run_uv(runner, project, backend, failed)
        else:
            with held.for_a_while():
                run_uv(runner, project, backend, failed, held=held)
    if with_backends is not None:
        with_backends()
    offline = [*base, "--frozen", "--offline", "--no-build-isolation"]
    code = run_uv(runner, project, offline, failed, index=False, held=held)
    if held is not None:
        held.ended()
    return code


# -- uv's reason -----------------------------------------------------------------------------

REASON_CHARS = 400  # characters of uv's reason quoted in a message
TOLD = re.compile(r"(?i)(error|caused by|cause):")


def reason(text: str) -> str:
    """uv's reason in a line: its `error:` line and its last cause, shortened; or its last
    line when it gave neither."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    told = [ln for ln in lines if TOLD.match(ln)]
    picked = [told[0], told[-1]] if len(told) > 1 else told or lines[-1:]
    said = " / ".join(dict.fromkeys(picked))
    return said if len(said) <= REASON_CHARS else said[: REASON_CHARS - 3] + "..."
