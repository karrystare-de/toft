"""Storage's module config, and what a project is created with (`ProjectConfig`)."""

from __future__ import annotations

import os
import re
import shlex
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from toft.core.classification import Classification
from toft.core.config import Config, ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.storage.scopes import lone_surrogate

ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")
TASK_NAME = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
PYTHON = re.compile(r"^3\.\d{1,2}$")
# The system variables a run toft starts in a project keeps from main's (in any case:
# http_proxy too); every other one is dropped, and TEMP, TMP and TMPDIR are then set to the
# project's own temp folder. A project can't set any of them.
ENV_ALLOW = frozenset(
    {
        "PATH", "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "SYSTEMROOT", "SYSTEMDRIVE",
        "WINDIR", "COMSPEC", "PATHEXT", "APPDATA", "LOCALAPPDATA", "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE", "USERNAME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE",
        "TZ", "TERM", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
        "TEMP", "TMP", "TMPDIR",
        # the network settings uv needs behind a proxy, and where uv keeps its cache and its
        # Pythons, so a project's uv finds what main's already has
        "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR",
        "REQUESTS_CA_BUNDLE", "UV_NATIVE_TLS", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR",
    }
)  # fmt: skip
# Where uv finds packages: a URL may hold a login, so only toft's own uv calls get these
# (the sync that makes a project's venv), and their output never shows one. A task never does.
UV_INDEX_VARIABLES = frozenset(
    {"UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_DEFAULT_INDEX", "UV_INDEX"}
)
# The proxies a run keeps from main's (ENV_ALLOW): a URL here may hold a login too, so the
# output of every run toft starts in a project hides them, as it hides the index's. NO_PROXY
# names hosts, and stays.
PROXY_VARIABLES = frozenset({"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"})
# What `.python-version` may say for toft to pass it on: `3.12`, or `3.12.4`.
PYTHON_VERSION = re.compile(r"^3\.\d{1,2}(\.\d{1,3})?$")
# Prefixes a project may not set: toft's own, uv's, and what changes how Python or the
# dynamic loader starts (PYTHONPATH, LD_PRELOAD, DYLD_INSERT_LIBRARIES...).
RESERVED_PREFIXES = ("TOFT_", "UV_", "PYTHON", "LD_", "DYLD_")
# A name a project may not set either: which venv is active is uv's to say.
RESERVED_NAMES = frozenset({"VIRTUAL_ENV"})


GIB = 1024**3


@dataclass(frozen=True, kw_only=True)
class StorageConfig(ModuleConfig):
    """Storage's config: how long the trash keeps things (`gc`), and the limits of a copy
    from outside (`copy_in`)."""

    trash_days: int = field(
        default=7,
        metadata={"help": "Days the trash keeps a thing before gc empties it (default 7)."},
    )
    max_copy_bytes: int = field(
        default=10 * GIB,
        metadata={
            "help": "The most copy_in copies in one call, in bytes (default 10 GiB, "
            "10737418240); a rename on one disk copies nothing."
        },
    )
    copy_warn_bytes: int = field(
        default=GIB,
        metadata={
            "help": "Above this many bytes copy_in asks first in a terminal (default 1 GiB, "
            "1073741824); --confirm skips the question."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        for name, lowest, rule in (
            ("trash_days", 0, "0 or more (0 lets gc empty everything), e.g. 7"),
            ("max_copy_bytes", 1, "1 or more, e.g. 10737418240"),
            ("copy_warn_bytes", 0, "0 or more (0 asks before every copy), e.g. 1073741824"),
        ):
            if getattr(self, name) < lowest:
                raise _invalid(f"`{name}` is out of range", f"Set `{name}` to {rule}.")


class ProjectKind(StrEnum):
    """What a project is for: each kind adds its own parts to the template."""

    LIBRARY = "library"
    COMPONENT = "component"
    PROTOTYPE = "prototype"
    EXPERIMENT = "experiment"
    BENCHMARK = "benchmark"
    SCRIPT = "script"


@dataclass(frozen=True, kw_only=True)
class ProjectConfig(Config):
    """What `storage.create --kind project` makes a project with."""

    python: str = field(
        default="3.12", metadata={"help": "The project's Python, e.g. 3.12 (.python-version)."}
    )
    dependencies: tuple[str, ...] = field(
        default=(), metadata={"help": 'What the package needs, e.g. ["polars>=1"].'}
    )
    tasks: Mapping[str, str] = field(
        default_factory=dict,
        metadata={
            "help": "Project tasks beside lint, format and test, e.g. "
            '{"load": "python -m fx_rates"}; a name of those three replaces it.'
        },
    )
    env: Mapping[str, str] = field(
        default_factory=dict,
        metadata={
            "help": "Variables the project's tasks get: run, lint, format, test and debug; "
            "not command, git or uv. No secrets."
        },
    )
    secrets: Mapping[str, str] = field(
        default_factory=dict,
        metadata={
            "help": "Secrets the project asks for: a variable prefix -> a vault profile. A run "
            "gets them only once you approve them."
        },
    )
    purpose: str | None = field(default=None, metadata={"help": "What the project is for."})
    classification: Classification | None = field(
        default=None, metadata={"help": "How sensitive its data is."}
    )
    kind: ProjectKind = field(
        default=ProjectKind.LIBRARY,
        metadata={"help": "library (the default), component, prototype, experiment, "
                  "benchmark or script."},
    )  # fmt: skip

    def __post_init__(self) -> None:
        super().__post_init__()
        if not PYTHON.fullmatch(self.python):
            raise _invalid("`python` must look like 3.12", "Set `python` to e.g. 3.12.")
        if not all(d.strip() for d in self.dependencies):
            raise _invalid(
                "`dependencies` must be non-empty requirement strings", 'e.g. ["polars>=1"]'
            )
        object.__setattr__(self, "dependencies", tuple(d.strip() for d in self.dependencies))
        for label, table, pattern in (
            ("tasks", self.tasks, TASK_NAME),
            ("env", self.env, ENV_NAME),
            ("secrets", self.secrets, ENV_NAME),
        ):
            if not all(pattern.fullmatch(key) for key in table):
                raise _invalid(
                    f"a name in `{label}` is not valid", f"`{label}` names match {pattern.pattern}."
                )
        texts = (self.purpose or "", *self.dependencies, *self.tasks.values())
        texts += (*self.env.values(), *self.secrets.values())
        if any(lone_surrogate(t) for t in texts):
            raise _invalid("text must be valid Unicode (no lone surrogate)", "Fix the text.")
        for name, command in self.tasks.items():
            check_task(name, command)
        check_env_names(self.env, self.secrets)


def split_command(command: str) -> list[str]:
    """A task's command as the words of an argv, split as a POSIX shell splits words; no
    shell ever runs it. On Windows a backslash is a path separator, so the words are split
    without POSIX escapes, and each loses its matching outer quotes."""
    if os.name != "nt":
        return shlex.split(command)
    words = shlex.split(command, posix=False)
    return [w[1:-1] if len(w) >= 2 and w[0] == w[-1] and w[0] in "\"'" else w for w in words]


def check_task(name: str, command: str) -> None:
    """INVALID_CONFIG for a task whose command has no words, or can't be split (an unclosed
    quote)."""
    try:
        words = split_command(command)
    except ValueError:
        words = []
    if not words:
        raise _invalid(
            f"task {name!r} has no command, or an unclosed quote",
            'A task is one command line, e.g. lint = "ruff check .".',
        )


def check_env_names(env: Mapping[str, str], secrets: Mapping[str, str]) -> None:
    """INVALID_CONFIG for a name a project may not set: one toft reserves (`TOFT_*`, `UV_*`,
    `PYTHON*`, `LD_*`, `DYLD_*`, `VIRTUAL_ENV`) or a system variable a run keeps from main's;
    and for a secret prefix that could make one, or overwrite another name."""
    kept = ENV_ALLOW | RESERVED_NAMES
    for name in [*env, *secrets]:
        if name.upper().startswith(RESERVED_PREFIXES) or name.upper() in kept:
            raise _invalid(f"{name} is a name toft reserves", "Choose another variable name.")
    for prefix in secrets:  # a prefix makes <PREFIX>_<KEY> names: check what they can become
        start = prefix.upper() + "_"
        if any(r.startswith(start) or start.startswith(r) for r in RESERVED_PREFIXES) or any(
            name.startswith(start) for name in kept
        ):
            raise _invalid(
                f"secret prefix {prefix} could set names toft reserves", "Rename the prefix."
            )
        clash = [n for n in [*env, *secrets] if n != prefix and n.upper().startswith(start)]
        if clash:
            raise _invalid(
                f"secret prefix {prefix} would overwrite {', '.join(clash)}",
                "Rename the prefix or the variables.",
            )


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_CONFIG", message, hint)
