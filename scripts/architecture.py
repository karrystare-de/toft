"""Find the imports and the paths that break toft's rules (AGENTS.md, "Import boundary";
the core README, "Paths").

    uv run python scripts/architecture.py          # this checkout
    uv run python scripts/architecture.py PATH     # the checkout at PATH

It parses every file under `src/toft/` and `plugins/<name>/src/toft_<name>/` with `ast`, lazy
imports inside functions and `importlib.import_module("...")` with a constant name included,
and prints one line per violation: the file, the line, what it does and how to fix it, then
how many it found under each rule. It exits 1 when there is one, 2 when PATH is not a
checkout.

- A module or plugin imports only itself, `toft.core.*`, `toft.dispatch` and
  `toft.contracts`, and runs other operations with `context.dispatch`, never with the
  Dispatcher itself, and never runs a ticket itself (`TicketRun`, `InlineExecutor`, kept in
  `toft.dispatch`'s private parts for the worker and `toft.testing`; no module reaches a
  core package's `_name` parts). `toft.core` imports only `toft.core.*`; `toft.dispatch` and
  `toft.contracts` import only the core packages.
- The roots (`ROOTS`, and the `toft` package itself) import a module or plugin only through
  its `cli`, its `facade` or its `MODULE`.
- Main imports no driver but keyring, in its vault's `types/<engine>/`. A plugin imports a
  driver only in its `types/<engine>/`; deltalake and duckdb only in dataset and pipeline.
  What a plugin's extras beyond `run` install (its features: files' openpyxl), read from
  its `pyproject.toml`, only that plugin's `types/<engine>/` imports, as a driver, and that of
  one whose `run` installs it too (pipeline has the defusedxml of files' `xml`). What the
  toolkit plugin's extra for a kit installs, only the kit's own script does.
- A plugin's package is `plugins/<name>/src/toft_<name>/`.
- A module or plugin opens, lists, makes or removes a file or folder only through a
  `ScopedPath` storage gave it (`storage.path`), or an `OutsidePath` it took as one of the
  params fields `OUTSIDE_FIELDS` lists. A library gets one of the path's OS forms: in a call
  that may write, only the write form (`os_path_to_write()`). It builds no path itself
  (`Path(...)`, `os.path.join`, text such as `f"{root}/x"`), reads none of the tenant's own
  folders and makes neither kind. Storage and the tenant module place folders themselves.
  What this can't see is in the core README, "What the architecture checker finds".
- No module or plugin, storage included, changes a path's access once storage made it
  (`.writable`, `.read_only`, by assignment, `setattr` or `object.__setattr__`): a
  ScopedPath refuses it at run time too (PATH_FIXED).
- Only storage makes a `ScopedPath`, in a core package, a root or the tenant module too. The
  one exception (`SCOPED_PATH_MAKERS`) is a runtime's, which has no storage to ask:
  `toft.dispatch.values.temp_scope`, its side of the temp scope storage made for a call
  (`ticket_temp`, and `files.staged_file` for a file main staged there) and of the path a
  `storage.path` answer carries as data (`answered_path`).

Plain Python only: it imports nothing of toft, so it runs before anything is installed. It
reads toft's core packages and roots (`CORE_PACKAGES`, `ROOTS`) from `src/toft/__init__.py`
with `ast`: toft keeps the one list of them there.
"""

from __future__ import annotations

import argparse
import ast
import functools
import re
import sys
import tomllib
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
TOP = "toft"
PLUGIN_PREFIX = "toft_"


def _toft_names(name: str) -> frozenset[str]:
    """The tuple of names `src/toft/__init__.py` assigns to `name`. toft keeps its core
    packages and roots there, the one list of them; read with `ast`, as nothing is imported."""
    tree = ast.parse((REPO / "src" / TOP / "__init__.py").read_bytes())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return frozenset(ast.literal_eval(node.value))
    raise SystemExit(f"error: src/{TOP}/__init__.py assigns no {name}")


CORE = _toft_names("CORE_PACKAGES")
ROOTS = _toft_names("ROOTS")  # the roots: they may import any module, through its cli or facade
# what a root may import of a module or plugin
REACHABLE = frozenset({"cli", "facade", "MODULE"})
DRIVERS = frozenset(
    {"oracledb", "psycopg", "paramiko", "exchangelib", "keyring", "deltalake", "duckdb"}
)
# the one driver main imports, and the module whose engine does: no plugin may
MAIN_DRIVERS = {"keyring": "vault"}
# the only plugins that may import these drivers
PLUGIN_DRIVERS = {
    "deltalake": frozenset({"dataset", "pipeline"}),
    "duckdb": frozenset({"dataset", "pipeline"}),
}
# the name a requirement starts with (`psycopg[binary]>=3.2`: psycopg), PEP 508's
REQUIREMENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# the extra every call of a plugin needs: what it installs is no feature's
BASE_EXTRA = "run"
# the plugin with an extra for each kit, and where the kits are (scripts/gen_kit_extras.py)
KIT_PLUGIN = "toolkit"
KITS = ("toolkit/tools", "toolkit/utils")
KIT_PACKAGE = "kit"  # toft_kit, the package behind the `kit` command: no plugin, and that one's
# what a module may use of its context's Dispatcher (the design's "Registered modules" and
# "Session calls"); every call goes through context.dispatch, which records the caller
DISPATCHER_READS = frozenset({"modules", "session_id"})
# what one file may read besides, by its path from the checkout's root: the runtimes module's
# executor keeps `release_cursor` (Task 15c, "How the executor reaches the release queue"),
# which only queues an idle cursor's id for main's next safe point, and looks at `interrupted`,
# which `Dispatcher.interrupt` sets, while it waits for a worker; no other file, no plugin
FILE_READS: dict[str, frozenset[str]] = {
    f"src/{TOP}/runtimes/executor.py": frozenset({"release_cursor", "interrupted"}),
}
# what runs a ticket in this process, its handlers unrecorded: the worker's and toft.testing's
# only (toft.dispatch keeps them in private parts, `_ticketrun` and `_inline`)
TICKET_RUNNERS = frozenset({"TicketRun", "InlineExecutor"})
RUNNER_FIX = (
    "a core package's private parts (`_name`) are its own, and only toft's worker and "
    "toft.testing run a ticket (TicketRun, InlineExecutor): run another operation with "
    "context.dispatch(...)"
)
IMPORTERS = frozenset({"import_module", "__import__"})
ENGINE = "types/<engine>/"


# the modules that place folders themselves: storage makes every scoped path, and the tenant
# module a tenant's own folders
PATH_OWNERS = frozenset({"storage", "tenants"})
# the params fields that take an OutsidePath, by module, then by params class:
# storage.copy_in's source, files.fetch_*'s outside, vault.export's and vault.import's path,
# backup's dir, db.sqlite's database (an sqlite profile's file), and the file query.save,
# docs.add and docs.save read. The ticket that builds each one corrects its class's name;
# schedule adds its own. The toolkit plugin makes a kit's params from the kit's own fields
# (toft_toolkit/params.py), so no class of it is written down: each `file: input` field is one
# there, and `Given` holds what the call named.
OUTSIDE_FIELDS: dict[str, dict[str, frozenset[str]]] = {
    "storage": {"CopyInParams": frozenset({"source"})},
    "files": {"FileSource": frozenset({"outside"})},
    "vault": {"ExportParams": frozenset({"path"}), "ImportParams": frozenset({"path"})},
    "backup": {"BackupConfig": frozenset({"dir"})},
    "db": {"FileParams": frozenset({"database"})},
    "query": {"SaveParams": frozenset({"file"})},
    "docs": {
        "AddParams": frozenset({"file"}),
        "SaveParams": frozenset({"file"}),
        "LibraryAddParams": frozenset({"file"}),
        "LibraryLookParams": frozenset({"path"}),
        "LibraryPutBackParams": frozenset({"path"}),
    },
    "inbox": {"CaptureParams": frozenset({"file"})},
    "parcel": {
        "ExportParams": frozenset({"to"}),
        "FileParams": frozenset({"file"}),
        "HalfParams": frozenset({"folder"}),
    },
    "schedule": {"ImportParams": frozenset({"file"})},
    "toolkit": {"Given": frozenset({"outside"}), "VerifyParams": frozenset({"zip"})},
}
PATH_TYPES = ("ScopedPath", "OutsidePath")
# the one place outside storage that makes a ScopedPath, by file and function: a runtime's,
# which has no storage to ask: its side of the temp scope storage made for a ticket, and of
# the path a storage.path answer carries as data (`answered_path` calls it)
SCOPED_PATH_MAKERS = frozenset({("src/toft/dispatch/values.py", "temp_scope")})
SCOPED_PATH_FIX = (
    "only storage makes a ScopedPath (and, in a runtime, toft.dispatch.values.temp_scope "
    "for the call's temp scope; a staged file is files.staged_file): ask storage for one with "
    "context.dispatch('storage.path', scope=..., relative=...).value"
)
# calls that give a file a ScopedPath opened, by dotted name: a plugin's helper around the
# path's own open() (files' reader opens each file through it, naming what it refuses), and
# a file in memory, which no path leads to
HANDLE_MAKERS = frozenset({"toft_files.reading.opened", "io.BytesIO"})
HANDLE_TYPES = ("IO", "BinaryIO")  # what is annotated so is an open file, never a path
# calls that build a path from a value: a concrete pathlib path, or os.path's joins
BUILDERS = frozenset(
    {
        "Path", "PosixPath", "WindowsPath", "pathlib.Path", "pathlib.PosixPath",
        "pathlib.WindowsPath", "Path.home", "Path.cwd", "os.path.join", "os.path.abspath",
        "os.path.realpath", "os.path.expanduser", "os.path.expandvars", "os.path.normpath",
        "os.getcwd", "tempfile.gettempdir", "tempfile.mkdtemp", "tempfile.mkstemp",
        "tempfile.NamedTemporaryFile", "tempfile.TemporaryDirectory", "tempfile.TemporaryFile",
        f"{TOP}.core.paths.real_path", f"{TOP}.core.paths.resolved",
    }
)  # fmt: skip


class Role(StrEnum):
    """What a call does with a path it is given."""

    READ = "read"  # a read form (os_path_to_read()) or a write form
    WRITE = "write"  # only a write form (os_path_to_write())
    MODE = "mode"  # as its mode says: `open(p)` reads, `open(p, "w")` writes


@dataclass(frozen=True)
class Arg:
    """One path a call takes: its position, its keyword, what the call does with it, and
    whether leaving it out means the working folder (`needed`), or nothing at all."""

    index: int
    keyword: str
    role: Role
    needed: bool = True


def _args(role: Role, *names: str) -> tuple[Arg, ...]:
    """The call's first paths, one per keyword in `names`, each with `role`."""
    return tuple(Arg(i, name, role) for i, name in enumerate(names))


_READ, _WRITE, _MODE = Role.READ, Role.WRITE, Role.MODE
# calls that open, list, make or remove what they are given, and what each does with it
FILE_CALLS: dict[str, tuple[Arg, ...]] = {
    **{name: _args(_MODE, "file") for name in ("open", "io.open", "builtins.open", "io.FileIO",
                                                "zipfile.ZipFile")},
    **{name: _args(_MODE, "filename") for name in ("codecs.open", "gzip.open",
                                                    "bz2.open", "bz2.BZ2File", "lzma.open",
                                                    "lzma.LZMAFile")},
    "gzip.GzipFile": (Arg(0, "filename", _MODE, needed=False),),  # or fileobj=, an open file
    **{name: (Arg(0, "name", _MODE, needed=False),)  # the same
       for name in ("tarfile.open", "tarfile.TarFile")},
    "sqlite3.connect": _args(_WRITE, "database"),  # it makes the file, and its journal
    "os.open": _args(_MODE, "path"),
    **{name: _args(_READ, "path") for name in ("os.listdir", "os.scandir")},
    "os.walk": _args(_READ, "top"),
    **{name: _args(_READ, "pathname") for name in ("glob.glob", "glob.iglob")},
    **{name: _args(_WRITE, "path") for name in ("os.mkdir", "os.remove", "os.unlink",
                                                 "os.rmdir", "os.truncate", "os.chmod",
                                                 "os.lchmod", "os.chown", "os.lchown",
                                                 "os.chflags", "os.lchflags", "os.utime",
                                                 "os.mkfifo", "os.mknod", "os.setxattr",
                                                 "os.removexattr", "shutil.rmtree",
                                                 "shutil.chown")},
    **{name: _args(_WRITE, "name") for name in ("os.makedirs", "os.removedirs")},
    **{name: _args(_WRITE, "src", "dst") for name in ("os.rename", "os.replace", "os.link",
                                                       "os.symlink", "shutil.move")},
    "os.renames": _args(_WRITE, "old", "new"),
    f"{TOP}.core.scoped_paths.move_new_file": _args(_WRITE, "source", "to"),
    **{name: (Arg(0, "src", _READ), Arg(1, "dst", _WRITE))
       for name in ("shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.copytree",
                    "shutil.copymode", "shutil.copystat")},
    "shutil.make_archive": (Arg(0, "base_name", _WRITE), Arg(2, "root_dir", _READ),
                            Arg(3, "base_dir", _READ, needed=False)),
    "shutil.unpack_archive": (Arg(0, "filename", _READ), Arg(1, "extract_dir", _WRITE)),
}  # fmt: skip
# calls that run another program, which may do anything with what it is given: each value it
# gets that is not a constant is a write form
PROCESS_CALLS = frozenset(
    {
        "subprocess.run",
        "subprocess.call",
        "subprocess.check_call",
        "subprocess.check_output",
        "subprocess.Popen",
        "subprocess.getoutput",
        "subprocess.getstatusoutput",
        "os.system",
        "os.popen",
        "os.startfile",
        "os.execl",
        "os.execle",
        "os.execlp",
        "os.execlpe",
        "os.execv",
        "os.execve",
        "os.execvp",
        "os.execvpe",
        "os.spawnl",
        "os.spawnle",
        "os.spawnlp",
        "os.spawnlpe",
        "os.spawnv",
        "os.spawnve",
        "os.spawnvp",
        "os.spawnvpe",
        "os.posix_spawn",
        "os.posix_spawnp",
        "asyncio.create_subprocess_exec",
        "asyncio.create_subprocess_shell",
        "pty.spawn",
    }
)
PROCESS_KEYWORDS = frozenset({"args", "executable", "cwd", "path", "file", "cmd", "command"})
# calls that run code from text, which the checker can't read
CODE_CALLS = frozenset({"exec", "eval", "builtins.exec", "builtins.eval"})
# modules whose functions take text that is no file's path (a pattern, a message, a URL)
TEXT_MODULES = frozenset(
    {"re", "fnmatch", "logging", "warnings", "string", "textwrap", "json", "requests", "httpx",
     "urllib", "http", "datetime", "typing", "dataclasses", "toft"}
)  # fmt: skip
# what a mode with one of these letters does: writes (`w`, `a`, `x`, `r+`)
WRITING_LETTERS = frozenset("wax+")
# os.open's flags that only read; any other flag may write
READING_FLAGS = frozenset(
    {"O_RDONLY", "O_BINARY", "O_TEXT", "O_NOFOLLOW", "O_CLOEXEC", "O_DIRECTORY", "O_NOINHERIT",
     "O_SEQUENTIAL", "O_RANDOM", "O_NONBLOCK"}
)  # fmt: skip
# a ScopedPath's two OS forms, for a library that opens a path itself
FORMS = {"os_path_to_read": Role.READ, "os_path_to_write": Role.WRITE}
# what makes the URI that sqlite3.connect(..., uri=True) opens read-only (mode=ro): given one
# of a path's forms, the call reads through it, and a read form may be given
READ_ONLY_URIS = frozenset({"toft.core.catalog.read_only_uri"})
# what a path does to the file system by its own name, whatever the path came from
PATH_METHODS = frozenset(
    {"read_text", "read_bytes", "write_text", "write_bytes", "mkdir", "rmdir", "unlink",
     "touch", "iterdir", "rglob", "symlink_to", "hardlink_to"}
)  # fmt: skip
# what a path does too, but other things have methods so named (str.replace): a call on a
# path built in the file
RAW_ONLY_METHODS = frozenset({"open", "glob", "rename", "replace", "chmod", "walk"})
# a tenant's own folders, which only storage and the tenant module use
TENANT_FOLDERS = frozenset({"root", "files_root", "temp", "folders", "catalog_path"})
TENANT_TYPES = frozenset({"TenantContext"})
# what an annotation may wrap a path type in and still hold only paths of it
WRAPPERS = frozenset({"Optional", "Union", "Annotated", "ClassVar", "Final"})
CONTAINERS = frozenset(
    {"list", "tuple", "set", "frozenset", "Sequence", "Iterable", "Iterator", "Collection",
     "Generator", "AbstractSet", "MutableSequence", "List", "Tuple", "Set", "FrozenSet"}
)  # fmt: skip
# how a path stays in its kind: `/`, `joinpath` and `parent`
DERIVED_ATTRS = frozenset({"parent"})
RAW_PATH_FIX = (
    "ask storage for the path: context.dispatch('storage.path', scope=..., relative=...).value "
    "is a ScopedPath, which reads, writes and lists itself"
)


IMPORT_RULES = "AGENTS.md, Import boundary"


class Rule(StrEnum):
    LAYOUT = "plugin layout"
    PARSE = "parse"
    RELATIVE = "relative import"
    CROSS_MODULE = "cross-module import"
    CORE = "core import"
    ROOT = "root import"
    DRIVER = "driver"
    FEATURE = "feature package"
    DISPATCH = "dispatch bypass"
    RAW_PATH = "raw path"
    SCOPED_PATH = "scoped path made"
    OUTSIDE_PATH = "outside path"
    PATH_ACCESS = "path access"


# where each rule is written, for main()'s summary: the import rules are AGENTS.md's
RULES_TEXT = {
    Rule.LAYOUT: "plugins/README.md, Layout",
    Rule.FEATURE: "plugins/README.md, The light part",
    Rule.RAW_PATH: "src/toft/core/README.md, Paths",
    Rule.SCOPED_PATH: "AGENTS.md, Paths are scoped",
    Rule.OUTSIDE_PATH: "src/toft/core/README.md, Paths",
    Rule.PATH_ACCESS: "src/toft/core/README.md, Paths",
}


@dataclass(frozen=True)
class Violation:
    file: str  # from the checkout's root
    line: int | None  # None for a folder
    rule: Rule
    what: str  # what the file does: "imports toft.b", "calls dispatcher.dispatch"
    fix: str

    def __str__(self) -> str:
        where = self.file if self.line is None else f"{self.file}:{self.line}"
        return f"{where}: {self.what} (fix: {self.fix})"


class Kind(StrEnum):
    CORE = "core"
    ROOT = "root"
    MODULE = "module"


@dataclass(frozen=True)
class Source:
    """One file to look at, and whose it is."""

    path: Path
    file: str  # from the checkout's root
    package: tuple[str, ...]  # the package it is in: ("toft", "a") or ("toft_a", "types", "x")
    owner: str  # the module, plugin, root or core package it belongs to
    plugin: bool

    @property
    def kind(self) -> Kind:
        if self.plugin:
            return Kind.MODULE
        if self.owner in CORE:
            return Kind.CORE
        if self.owner in ROOTS or self.owner == TOP:
            return Kind.ROOT
        return Kind.MODULE

    @property
    def home(self) -> str:
        """The owner's folder, from the checkout's root."""
        if self.plugin:
            return f"plugins/{self.owner}/src/{PLUGIN_PREFIX}{self.owner}"
        return f"src/{TOP}/{self.owner}"

    @property
    def in_engine(self) -> bool:
        """Under the owner's `types/<engine>/`."""
        inner = self.package[1:] if self.plugin else self.package[2:]
        return len(inner) >= 2 and inner[0] == "types"


@dataclass(frozen=True)
class Import:
    line: int
    target: str  # the absolute module; "" for a relative import that climbs out of the package
    names: tuple[str, ...]  # what a `from` import takes from it
    relative: str = ""  # the relative form, as written, for one that climbs out


@dataclass(frozen=True)
class Reach:
    """What one import reaches of toft: an owner (a module, plugin, root, core package, or the
    `toft` package itself), the submodule path inside it, and the name taken from it."""

    owner: str
    plugin: bool
    sub: tuple[str, ...]
    name: str | None

    @property
    def dotted(self) -> str:
        if self.plugin:
            head = [f"{PLUGIN_PREFIX}{self.owner}"]
        else:
            head = [TOP] if self.owner == TOP else [TOP, self.owner]
        return ".".join([*head, *self.sub, *([self.name] if self.name else [])])


def plugin_folders(repo: Path) -> list[Path]:
    """Every plugin's folder: each folder under `plugins/` is a workspace member."""
    plugins = repo / "plugins"
    if not plugins.is_dir():
        return []
    return sorted(p for p in plugins.iterdir() if p.is_dir() and p.name[0] not in "._")


def _import_name(requirement: str) -> str:
    """The import name of a requirement's package, as its name normalised gives it
    (`psycopg[binary]>=3.2`: psycopg)."""
    found = REQUIREMENT_NAME.match(requirement)
    if found is None:
        raise ValueError(f"not a requirement: {requirement!r}")
    return found.group().lower().replace("-", "_").replace(".", "_")


def feature_packages(repo: Path) -> dict[str, tuple[tuple[str, str], ...]]:
    """The import name of each package a plugin's extras beyond `run` install (its
    features), and which plugins' which extras install it: files' openpyxl is
    `{"openpyxl": (("files", "excel"),)}`. A runtime gets a feature only when a call needs
    it, and main none, so only those plugins' engines import one. `run` is what every call
    needs: a plugin whose `run` installs what is another's feature is there beside it. The
    plugin's own name (`toft-files[xml]`) installs nothing new; a driver keeps the driver
    rule. A folder with no pyproject.toml installs nothing. The toolkit plugin's extra for a
    kit is no feature of the plugin's (`kit_packages`)."""
    found: dict[str, list[tuple[str, str]]] = {}
    always: list[tuple[str, str]] = []  # a package, and a plugin whose `run` installs it
    kits = {(KIT_PLUGIN, path.name) for where in KITS for path in (repo / where).glob("*/")}
    for folder in plugin_folders(repo):
        project = _project(folder)
        own = _import_name(project.get("name", folder.name))
        for extra, requirements in project.get("optional-dependencies", {}).items():
            if (folder.name, extra) in kits:
                continue
            for name in {_import_name(r) for r in requirements} - {own} - DRIVERS:
                if extra == BASE_EXTRA:
                    always.append((name, folder.name))
                else:
                    found.setdefault(name, []).append((folder.name, extra))
    for name, plugin in always:
        if name in found:
            found[name].append((plugin, BASE_EXTRA))
    return {name: tuple(sorted(owners)) for name, owners in found.items()}


def kit_packages(repo: Path) -> frozenset[str]:
    """The import name of each package only a kit's extra of the toolkit plugin installs: what
    every install of toft and every call of the plugin have is not there, and a driver keeps the
    driver rule."""
    extras = dict(_project(repo / "plugins" / KIT_PLUGIN).get("optional-dependencies", {}))
    always = [*_project(repo).get("dependencies", ()), *extras.pop(BASE_EXTRA, ())]
    kits = {path.name for where in KITS for path in (repo / where).glob("*/")}
    found = {_import_name(r) for extra, rs in extras.items() if extra in kits for r in rs}
    return frozenset(found - {_import_name(r) for r in always} - DRIVERS)


def _project(folder: Path) -> dict[str, Any]:
    """The [project] table of the pyproject.toml in `folder`; empty when it has none."""
    pyproject = folder / "pyproject.toml"
    if not pyproject.is_file():
        return {}
    return tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})


def plugin_package(folder: Path) -> Path:
    """Where a plugin's package must be: `plugins/<name>/src/toft_<name>/`."""
    return folder / "src" / f"{PLUGIN_PREFIX}{folder.name}"


def _python_files(folder: Path) -> list[Path]:
    return sorted(
        p
        for p in folder.rglob("*.py")
        if not any(part[0] in "." or part == "__pycache__" for part in p.relative_to(folder).parts)
    )


def _layout(repo: Path, folder: Path) -> list[Violation]:
    """The plugin's package where it must be, and no Python outside it but its tests."""
    package = plugin_package(folder)
    shown = package.relative_to(repo).as_posix()
    fix = "a plugin's package is plugins/<name>/src/toft_<name>/; see plugins/README.md, Layout"
    found = []
    if not package.is_dir():
        what = f"has no src/{package.name}/"
        found.append(Violation(folder.relative_to(repo).as_posix(), None, Rule.LAYOUT, what, fix))
    for path in _python_files(folder):
        if not path.is_relative_to(package) and not path.is_relative_to(folder / "tests"):
            what = f"is outside {shown}/"
            found.append(Violation(path.relative_to(repo).as_posix(), None, Rule.LAYOUT, what, fix))
    return found


def _main_sources(repo: Path) -> Iterator[Source]:
    main = repo / "src" / TOP
    for path in _python_files(main) if main.is_dir() else []:
        rel = path.relative_to(main)
        owner = TOP if rel.parts == ("__init__.py",) else rel.parts[0].removesuffix(".py")
        package = (TOP, *rel.parts[:-1])
        yield Source(path, path.relative_to(repo).as_posix(), package, owner, plugin=False)


def _plugin_sources(repo: Path, folder: Path) -> Iterator[Source]:
    package = plugin_package(folder)
    for path in _python_files(package) if package.is_dir() else []:
        inside = (package.name, *path.relative_to(package).parts[:-1])
        yield Source(path, path.relative_to(repo).as_posix(), inside, folder.name, plugin=True)


def _constant(node: ast.expr | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _absolute(name: str, package: Sequence[str]) -> Import | None:
    """`name` (".x" or "..x.y") made absolute from inside `package`; None when it climbs out."""
    level = len(name) - len(name.lstrip("."))
    if level > len(package):
        return None
    base = list(package[: len(package) + 1 - level])
    return Import(0, ".".join([*base, *([name[level:]] if name[level:] else [])]), ())


def _by_name(call: ast.Call, package: tuple[str, ...]) -> Import | None:
    """`importlib.import_module("x")` or `__import__("x")` with a constant name."""
    func = call.func
    called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    name = _constant(call.args[0]) if called in IMPORTERS and call.args else None
    if name is None:
        return None
    if not name.startswith("."):
        return Import(call.lineno, name, ())
    anchor = next((k.value for k in call.keywords if k.arg == "package"), None)
    anchor = _constant(call.args[1] if len(call.args) > 1 else anchor)
    resolved = _absolute(name, anchor.split(".")) if anchor else None
    return Import(call.lineno, resolved.target, ()) if resolved else None


@functools.cache
def _nodes(node: ast.AST) -> tuple[ast.AST, ...]:
    """`ast.walk(node)`, kept: each rule reads the same functions again, and walking them was
    most of the check's time. `_owner_violations` drops them, and the trees they hold."""
    return tuple(ast.walk(node))


def imports(tree: ast.AST, package: tuple[str, ...]) -> Iterator[Import]:
    """Every import in the tree, relative ones made absolute from `package`."""
    for node in _nodes(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield Import(node.lineno, alias.name, ())
        elif isinstance(node, ast.ImportFrom):
            names = tuple(alias.name for alias in node.names)
            written = "." * node.level + (node.module or "")
            resolved = _absolute(written, package) if node.level else None
            if node.level == 0:
                yield Import(node.lineno, node.module or "", names)
            elif resolved is None:
                yield Import(node.lineno, "", names, relative=written)
            else:
                yield Import(node.lineno, resolved.target, names)
        elif isinstance(node, ast.Call) and (found := _by_name(node, package)):
            yield found


def reaches(imp: Import, top_level: frozenset[str]) -> list[Reach]:
    """What of toft an import reaches, one Reach per name; nothing for an outside package.
    `from toft import x` reaches module x when x is one (`top_level`), else the `toft`
    package's own name x."""
    parts = imp.target.split(".")
    if parts[0] == TOP and len(parts) == 1:
        if not imp.names:
            return [Reach(TOP, False, (), None)]
        return [
            Reach(name, False, (), None) if name in top_level else Reach(TOP, False, (), name)
            for name in imp.names
        ]
    if parts[0] == TOP:
        owner, plugin, sub = parts[1], False, tuple(parts[2:])
    elif parts[0].startswith(PLUGIN_PREFIX):
        owner, plugin, sub = parts[0].removeprefix(PLUGIN_PREFIX), True, tuple(parts[1:])
    else:
        return []
    return [Reach(owner, plugin, sub, name) for name in imp.names] or [
        Reach(owner, plugin, sub, None)
    ]


def _module_rule(source: Source, reach: Reach) -> str | None:
    if reach.plugin == source.plugin and reach.owner == source.owner:
        return None
    if reach.plugin and reach.owner == KIT_PACKAGE and source.plugin and source.owner == KIT_PLUGIN:
        return None
    if not reach.plugin and reach.owner in CORE and _private(reach):
        return RUNNER_FIX
    if not reach.plugin and reach.owner in CORE:
        return None
    if reach.plugin or (reach.owner not in ROOTS and reach.owner != TOP):
        return (
            f"module {source.owner} reaches {reach.owner} with context.dispatch(...), "
            "never by import"
        )
    return "a module imports only itself, toft.core, toft.dispatch and toft.contracts"


def _private(reach: Reach) -> bool:
    """A private part (`_name`) of a core package, or what runs a ticket."""
    parts = [*reach.sub, *([reach.name] if reach.name else [])]
    return any(p.startswith("_") for p in parts) or reach.name in TICKET_RUNNERS


def _core_rule(source: Source, reach: Reach) -> str | None:
    if source.owner == "core":
        ok = not reach.plugin and reach.owner == "core"
        return None if ok else "toft.core imports only toft.core.*"
    if not reach.plugin and reach.owner in CORE:
        return None
    return "a core package imports only toft.core, toft.dispatch and toft.contracts"


def _root_rule(source: Source, reach: Reach) -> str | None:
    if not reach.plugin and (reach.owner in CORE | ROOTS or reach.owner == TOP):
        return None
    if reach.sub[:1] in {("cli",), ("facade",)} or (not reach.sub and reach.name in REACHABLE):
        return None
    return f"{source.owner} imports a module or plugin only through its cli, its facade or MODULE"


# the rule each kind of file follows, and what fixes an import that breaks it
RULES = {
    Kind.MODULE: (Rule.CROSS_MODULE, _module_rule),
    Kind.CORE: (Rule.CORE, _core_rule),
    Kind.ROOT: (Rule.ROOT, _root_rule),
}


def _driver_rule(source: Source, driver: str) -> str | None:
    engine = f"{source.home}/{ENGINE}"
    main_owner = MAIN_DRIVERS.get(driver)
    if not source.plugin and main_owner is not None and source.owner == main_owner:
        return None if source.in_engine else f"import it lazily under {engine}"
    if not source.plugin and main_owner is not None:
        where = f"src/{TOP}/{main_owner}/{ENGINE}"
        return f"only main's {main_owner} imports {driver}, under {where}"
    if not source.plugin:
        main_has = " and ".join(MAIN_DRIVERS)
        return f"main imports no driver but {main_has}; {driver} belongs in a plugin's {ENGINE}"
    if main_owner is not None:
        return f"only main's {main_owner} imports {driver}; a plugin gets secrets from the vault"
    owners = PLUGIN_DRIVERS.get(driver)
    if owners is not None and source.owner not in owners:
        return f"only the {' and '.join(sorted(owners))} plugins import {driver}"
    return None if source.in_engine else f"import it lazily under {engine}"


def _feature_rule(source: Source, package: str, owners: Sequence[tuple[str, str]]) -> str | None:
    """None when `source` is in an engine of a plugin whose feature installs `package`."""
    if source.plugin and source.in_engine and source.owner in {p for p, _ in owners}:
        return None
    features = " or ".join(f"{plugin}'s {extra} feature" for plugin, extra in owners)
    homes = " or ".join(f"plugins/{p}/src/{PLUGIN_PREFIX}{p}/{ENGINE}" for p, _ in owners)
    return f"only {features} installs {package}; import it lazily under {homes}"


KIT_PACKAGE_FIX = (
    "only the kit's own script imports what its extra installs: a runtime has it for that kit, "
    "and no other call of the plugin does; do it in the script (toolkit/utils/<kit>/)"
)


def _dispatch_bypasses(tree: ast.AST, reads: frozenset[str]) -> Iterator[tuple[int, str]]:
    """(line, what) for each use of the Dispatcher a module must leave to context.dispatch
    (all but what it `reads`), and each use of what runs a ticket (however it was reached:
    `sys.modules` too)."""
    for node in _nodes(tree):
        named_here = getattr(node, "id", None) or getattr(node, "attr", None)
        if isinstance(node, ast.Name | ast.Attribute) and named_here in TICKET_RUNNERS:
            yield node.lineno, f"runs a ticket itself ({named_here})"
        if isinstance(node, ast.Attribute) and node.attr not in reads:
            owner = node.value  # `context.dispatcher.<attr>`, or a `dispatcher` taken from it
            named = owner.attr if isinstance(owner, ast.Attribute) else getattr(owner, "id", None)
            if named == "dispatcher":
                yield node.lineno, f"calls dispatcher.{node.attr}"
        if isinstance(node, ast.Call):
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if called == "Dispatcher":
                yield node.lineno, "builds a Dispatcher"


# what storage fixes when it makes a ScopedPath: what it may do
ACCESS = frozenset({"writable", "read_only"})
ACCESS_FIX = (
    "a path's access is fixed when storage makes it: ask storage for the one you need, "
    "storage.path(scope, relative, write=True), which gives a path to write to the scope's "
    "owner only; anyone else writes with storage.write_file"
)
# the calls that set or delete any attribute, whatever guards it
RAW_SETTERS = frozenset({"object.__setattr__", "object.__delattr__"})


def _own(node: ast.expr) -> bool:
    """Whether `node` is `self` or `cls`: an object of the class's own, not a path."""
    return isinstance(node, ast.Name) and node.id in ("self", "cls")


def _targets(node: ast.AST) -> list[ast.expr]:
    """What an assignment or a `del` sets, tuples unpacked."""
    if isinstance(node, ast.Assign | ast.Delete):
        found = list(node.targets)
    elif isinstance(node, ast.AugAssign | ast.AnnAssign):
        found = [node.target]
    else:
        return []
    flat: list[ast.expr] = []
    while found:
        target = found.pop(0)
        found[:0] = target.elts if isinstance(target, ast.Tuple | ast.List) else []
        flat += [] if isinstance(target, ast.Tuple | ast.List) else [target]
    return flat


def _access_changes(tree: ast.AST) -> Iterator[tuple[int, str]]:
    """(line, what) for each change of a path's access (`ACCESS`) after storage made it: an
    assignment or a `del` of the attribute, `setattr` with its name, or `object.__setattr__`
    and `object.__delattr__` on anything but the class's own object."""
    for node in _nodes(tree):
        for target in _targets(node):
            if (
                isinstance(target, ast.Attribute)
                and target.attr in ACCESS
                and not _own(target.value)
            ):
                deleted = isinstance(node, ast.Delete)
                shown = f"del .{target.attr}" if deleted else f".{target.attr} = ..."
                yield node.lineno, f"changes a path's access ({shown})"
        if not isinstance(node, ast.Call) or not node.args or _own(node.args[0]):
            continue
        name = ast.unparse(node.func)
        given = _constant(node.args[1]) if len(node.args) > 1 else None
        if name == "setattr" and given in ACCESS:
            yield node.lineno, f"changes a path's access (setattr(..., {given!r}))"
        elif name in RAW_SETTERS:
            yield node.lineno, f"changes a path's access ({name})"


def _names_type(annotation: ast.expr | None, types: Sequence[str] | frozenset[str]) -> bool:
    """Whether an annotation says the value is only of `types`, or None: `ScopedPath`,
    `ScopedPath | None`, `Optional[...]`, `Annotated[...]`, a container of them
    (`list[ScopedPath]`, `tuple[ScopedPath, ...]`), and each of these as text. `str |
    ScopedPath` is not: the value may be text."""
    if annotation is None:
        return False
    alternatives = _alternatives(annotation)
    if alternatives is None:
        return False
    kept = [a for a in alternatives if not (isinstance(a, ast.Constant) and a.value is None)]
    return bool(kept) and all(_only(a, types) for a in kept)


def _alternatives(annotation: ast.expr) -> list[ast.expr] | None:
    """The alternatives of a union (`a | b`, `Union[a, b]`, `Optional[a]`), or the annotation
    alone; None for text that does not parse."""
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            annotation = ast.parse(annotation.value, mode="eval").body
        except SyntaxError:
            return None
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        left, right = _alternatives(annotation.left), _alternatives(annotation.right)
        return None if left is None or right is None else [*left, *right]
    if isinstance(annotation, ast.Subscript) and _last(annotation.value) in {"Union", "Optional"}:
        found: list[ast.expr] = []
        for item in _items(annotation.slice):
            more = _alternatives(item)
            if more is None:
                return None
            found += more
        return found
    return [annotation]


def _only(annotation: ast.expr, types: Sequence[str] | frozenset[str]) -> bool:
    if isinstance(annotation, ast.Name | ast.Attribute):
        return _last(annotation) in types
    if isinstance(annotation, ast.Subscript):
        head, items = _last(annotation.value), _items(annotation.slice)
        if head in WRAPPERS:  # Annotated[T, ...], Final[T]: what counts is T
            return bool(items) and _names_type(items[0], types)
        if head in HANDLE_TYPES:  # IO[bytes]: an open file, whatever it holds
            return head in types
        if head in CONTAINERS:
            kept = [i for i in items if not (isinstance(i, ast.Constant) and i.value is ...)]
            return bool(kept) and all(_names_type(i, types) for i in kept)
    return _names_type(annotation, types) if isinstance(annotation, ast.Constant) else False


def _items(node: ast.expr) -> list[ast.expr]:
    return list(node.elts) if isinstance(node, ast.Tuple) else [node]


def _last(node: ast.expr) -> str:
    """The last name of `node`: `ScopedPath` for `scoped_paths.ScopedPath`."""
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _annotated(annotation: ast.expr | None) -> bool:
    """Whether an annotation says the value is a ScopedPath or an OutsidePath (alone,
    optional or in a container), and nothing else."""
    return _names_type(annotation, PATH_TYPES)


def path_fields(trees: Sequence[ast.AST]) -> frozenset[str]:
    """The names of the class fields annotated ScopedPath or OutsidePath in an owner's files
    (`p.source` of a params class is one wherever it is read)."""
    return frozenset(
        node.target.id
        for tree in trees
        for cls in _nodes(tree)
        if isinstance(cls, ast.ClassDef)
        for node in cls.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and _annotated(node.annotation)
    )


class _Paths:
    """What one file does with paths: which names hold a scoped (or outside) path, which a
    path the file built itself, and where it opens, lists, makes or removes a file or folder
    from anything else. Each function is read on its own (a name means one thing in it); an
    attribute (`self.folder`, a params field `p.source`) is read across the file."""

    def __init__(self, tree: ast.Module, fields: frozenset[str]) -> None:
        self.aliases = self._aliases(tree)
        # each name an import binds: what a library's function is reached through
        self.imported = set(self.aliases) | {
            alias.name.partition(".")[0]
            for node in _nodes(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
            if not alias.asname
        }
        self.attrs: set[str] = set(fields)  # `x.<attr>` holds a scoped path
        self.units = [_Unit(self, node) for node in _units(tree)]
        changed = True
        while changed:  # to a fixed point: self.<attr> set in one function, read in another
            changed = any([unit.collect() for unit in self.units]) | self._infer()

    def _infer(self) -> bool:
        """Count a function's unannotated parameter as a scoped path when the function is
        called in this file, and every call gives it one. True when that adds something."""
        functions: dict[str, list[_Unit]] = {}
        for unit in self.units:
            if isinstance(unit.node, ast.FunctionDef | ast.AsyncFunctionDef):
                functions.setdefault(unit.node.name, []).append(unit)
        calls: dict[str, list[tuple[_Unit, ast.Call]]] = {}
        for unit in self.units:
            for node in _nodes(unit.node):
                if isinstance(node, ast.Call) and (callee := _callee(node)) in functions:
                    calls.setdefault(callee, []).append((unit, node))
        changed = False
        for name, (unit, *others) in functions.items():
            if others or name not in calls:
                continue  # two functions of that name, or none called here: nothing to go by
            for index, arg in enumerate(unit.parameters()):
                if arg.annotation is not None or arg.arg in unit.scoped:
                    continue
                given = [_argument(call, index, arg.arg) for _, call in calls[name]]
                pairs = zip(calls[name], given, strict=True)
                if all(v is not None and caller.is_scoped(v) for (caller, _), v in pairs):
                    unit.scoped.add(arg.arg)
                    changed = True
        return changed

    @staticmethod
    def _aliases(tree: ast.AST) -> dict[str, str]:
        """Each imported name, as the dotted name it stands for (`ls` for `os.listdir`)."""
        found: dict[str, str] = {}
        for node in _nodes(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                for alias in node.names:
                    found[alias.asname or alias.name] = f"{node.module}.{alias.name}"
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        found[alias.asname] = alias.name
        return found

    def dotted(self, node: ast.expr) -> str:
        """`node` as a dotted name, imported names spelled out (`os.listdir` for `ls`); a name
        taken from pathlib is its own name there (`Path` for `P`), as BUILDERS names both."""
        text = ast.unparse(node)
        head, _, rest = text.partition(".")
        full = self.aliases.get(head)
        if full is None:
            return text
        full = full.removeprefix("pathlib.") if full != "pathlib" else full
        return f"{full}.{rest}" if rest else full

    def uses(self) -> list[tuple[int, str]]:
        """(line, what) for each path built, and each file or folder opened, listed, made or
        removed from a value that is not a scoped path, by line and then what."""
        return sorted(use for unit in self.units for use in unit.uses())


def _callee(node: ast.Call) -> str | None:
    """The function of this file a call runs: `tidy(...)`, or `self.tidy(...)`."""
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    owner = func.value if isinstance(func, ast.Attribute) else None
    return func.attr if isinstance(owner, ast.Name) and owner.id in ("self", "cls") else None


def _units(tree: ast.Module) -> list[ast.AST]:
    """The parts of a file read on their own: each function not inside another, and the rest
    of the file (class bodies included) as one."""
    functions: list[ast.AST] = []
    rest: list[ast.stmt] = []

    def split(body: list[ast.stmt]) -> None:
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                functions.append(node)
            elif isinstance(node, ast.ClassDef):
                split(node.body)
            else:
                rest.append(node)

    split(tree.body)
    return [*functions, ast.Module(body=rest, type_ignores=[])]


class _Unit:
    """One function's names: those holding a scoped path, a raw one, or a storage.path
    call's result."""

    def __init__(self, paths: _Paths, node: ast.AST) -> None:
        self.paths, self.node = paths, node
        self.scoped: set[str] = set()
        self.raw: set[str] = set()
        self.results: set[str] = set()
        self.forms: dict[str, Role] = {}  # names holding one of a ScopedPath's OS forms
        self.handles: set[str] = set()  # names holding a file a scoped path or a form opened
        self.tenants: set[str] = set()  # names holding a tenant's context
        for found in _nodes(node):
            if isinstance(found, ast.arg) and _annotated(found.annotation):
                self.scoped.add(found.arg)
            elif isinstance(found, ast.arg) and _names_type(found.annotation, TENANT_TYPES):
                self.tenants.add(found.arg)
            elif isinstance(found, ast.arg) and _names_type(found.annotation, HANDLE_TYPES):
                self.handles.add(found.arg)
            elif isinstance(found, ast.AnnAssign) and isinstance(found.target, ast.Name):
                if _annotated(found.annotation):
                    self.scoped.add(found.target.id)
                elif _names_type(found.annotation, HANDLE_TYPES):
                    self.handles.add(found.target.id)

    def _storage_path(self, node: ast.expr) -> bool:
        """A `<x>.dispatch("storage.path", ...)` call, or a name holding its result."""
        if isinstance(node, ast.Name):
            return node.id in self.results
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "dispatch"
            and bool(node.args)
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == "storage.path"
        )

    def is_scoped(self, node: ast.expr) -> bool:
        if isinstance(node, ast.Name):
            return node.id in self.scoped
        if isinstance(node, ast.Attribute):
            if node.attr == "value" and self._storage_path(node.value):
                return True
            if node.attr in DERIVED_ATTRS:
                return self.is_scoped(node.value)
            return node.attr in self.paths.attrs
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return self.is_scoped(node.left)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            return node.func.attr == "joinpath" and self.is_scoped(node.func.value)
        if isinstance(node, ast.Subscript):
            return self.is_scoped(node.value)
        if isinstance(node, ast.ListComp | ast.SetComp | ast.GeneratorExp):
            return self.is_scoped(node.elt)
        if isinstance(node, ast.List | ast.Tuple | ast.Set):
            return bool(node.elts) and all(map(self.is_scoped, node.elts))
        return False

    def form(self, node: ast.expr) -> Role | None:
        """Which of a ScopedPath's OS forms `node` is (`p.os_path_to_read()`, or a name
        holding one), or None."""
        if isinstance(node, ast.Name):
            return self.forms.get(node.id)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in FORMS
            and self.is_scoped(node.func.value)
        ):
            return FORMS[node.func.attr]
        return None

    def parameters(self) -> list[ast.arg]:
        """The function's parameters as a caller fills them: a method's self or cls left out."""
        if not isinstance(self.node, ast.FunctionDef | ast.AsyncFunctionDef):
            return []
        args = [*self.node.args.posonlyargs, *self.node.args.args]
        return args[1:] if args and args[0].arg in ("self", "cls") else args

    def _unannotated(self, node: ast.expr) -> str:
        """For a finding on an unannotated parameter, how to say it is a scoped path."""
        if isinstance(node, ast.Name) and isinstance(
            self.node, ast.FunctionDef | ast.AsyncFunctionDef
        ):
            args = self.node.args
            every = [*args.posonlyargs, *args.args, *args.kwonlyargs]
            if any(a.arg == node.id and a.annotation is None for a in every):
                return f"; annotate `{node.id}` as a ScopedPath if it is one"
        return ""

    def is_tenant(self, node: ast.expr) -> bool:
        """A tenant's context: `<x>.tenant`, a name holding one or ending in `tenant`, or a
        TenantContext made here."""
        if isinstance(node, ast.Name):
            return node.id in self.tenants or node.id.endswith("tenant")
        if isinstance(node, ast.Attribute):
            return node.attr.endswith("tenant")
        if isinstance(node, ast.Call):
            func = node.func
            made = func.value if isinstance(func, ast.Attribute) and func.attr == "at" else func
            return _last(made) in TENANT_TYPES
        return False

    def is_handle(self, node: ast.expr) -> bool:
        """An open file, not a path: what a ScopedPath's own `open()` gives (or a
        HANDLE_MAKERS call), or a FILE_CALLS opener's result (that call is checked where it
        is made), or a name holding one, or annotated as one (`sink: IO[bytes]`)."""
        if isinstance(node, ast.Name):
            return node.id in self.handles
        if not isinstance(node, ast.Call):
            return False
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "open":
            return self.is_scoped(func.value)
        if self.paths.dotted(func) in HANDLE_MAKERS:
            return True
        if isinstance(func, ast.Attribute) and func.attr == "enter_context" and node.args:
            return self.is_handle(node.args[0])  # an ExitStack gives what the context gives
        roles = FILE_CALLS.get(self.paths.dotted(func), ())
        return any(arg.role is Role.MODE for arg in roles)

    def _from_raw(self, node: ast.expr) -> bool:
        """A path a new one is derived from that makes it raw: a raw one, or an OS form (a form
        is given as it is; one below or above it was never checked)."""
        return self.is_raw(node) or self.form(node) is not None

    def builds(self, node: ast.Call) -> bool:
        return self.paths.dotted(node.func) in BUILDERS

    def is_raw(self, node: ast.expr) -> bool:
        """A path this file built itself, or one of the tenant's own folders."""
        if isinstance(node, ast.Name):
            return node.id in self.raw
        if isinstance(node, ast.Call):
            func = node.func
            if self.builds(node) or (
                isinstance(func, ast.Attribute) and func.attr == "catalog_path"
            ):
                return True
            derived = {"joinpath", "resolve", "absolute", "with_name", "with_suffix"}
            return (
                isinstance(func, ast.Attribute)
                and func.attr in derived
                and self._from_raw(func.value)
            )
        if isinstance(node, ast.Attribute):
            if node.attr in TENANT_FOLDERS and self.is_tenant(node.value):
                return True
            return node.attr == "parent" and self._from_raw(node.value)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return self._from_raw(node.left)
        return False

    def _listed(self, value: ast.expr) -> bool:
        """An entry of what `value` lists is a scoped path: a scoped folder's iterdir, or a
        list of scoped paths."""
        func = value.func if isinstance(value, ast.Call) else None
        if isinstance(func, ast.Attribute) and func.attr in {"iterdir", "glob", "rglob"}:
            return self.is_scoped(func.value)
        return self.is_scoped(value)

    def _listed_raw(self, value: ast.expr) -> bool:
        """An entry of what `value` lists is raw: what a raw folder (or a form) lists."""
        func = value.func if isinstance(value, ast.Call) else None
        if isinstance(func, ast.Attribute) and func.attr in {"iterdir", "glob", "rglob"}:
            return self._from_raw(func.value)
        return False

    def _bind(self, target: ast.expr, value: ast.expr, iterated: bool = False) -> bool:
        """Record what `target` holds when given `value`; True when that adds something."""
        scoped = self._listed(value) if iterated else self.is_scoped(value)
        raw = self._listed_raw(value) if iterated else self.is_raw(value)
        result = not iterated and self._storage_path(value)
        form = None if iterated else self.form(value)
        if isinstance(target, ast.Name) and form is not None and target.id not in self.forms:
            self.forms[target.id] = form
            return True
        handle = not iterated and self.is_handle(value)
        if isinstance(target, ast.Name) and handle and target.id not in self.handles:
            self.handles.add(target.id)
            return True
        tenant = not iterated and self.is_tenant(value)
        if isinstance(target, ast.Name) and tenant and target.id not in self.tenants:
            self.tenants.add(target.id)
            return True
        if isinstance(target, ast.Name):
            before = (len(self.scoped), len(self.raw), len(self.results))
            for kept, holds in ((self.scoped, scoped), (self.raw, raw), (self.results, result)):
                if holds:
                    kept.add(target.id)
            return before != (len(self.scoped), len(self.raw), len(self.results))
        if isinstance(target, ast.Attribute) and scoped and target.attr not in self.paths.attrs:
            self.paths.attrs.add(target.attr)  # self.folder = ...: `x.folder` holds one
            return True
        return False

    def collect(self) -> bool:
        """One pass over the unit's assignments; True when it learnt something."""
        changed = False
        for node in _nodes(self.node):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    changed |= self._bind(target, node.value)
            elif isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value:
                changed |= self._bind(node.target, node.value)
            elif isinstance(node, ast.For | ast.comprehension):
                changed |= self._bind(node.target, node.iter, iterated=True)
            elif isinstance(node, ast.With | ast.AsyncWith):
                for item in node.items:
                    if item.optional_vars is not None:
                        changed |= self._bind(item.optional_vars, item.context_expr)
        return changed

    def _given(self, call: str, node: ast.Call) -> Iterator[str | None]:
        """For each path `call` takes, what is wrong with what `node` gives it, or None."""
        for arg in FILE_CALLS[call]:
            value = _argument(node, arg.index, arg.keyword)
            if value is None:
                # by default the working folder: a path it did not get
                yield _opens(call) if arg.needed else None
                continue
            role = arg.role
            if role is Role.MODE:
                role = Role.WRITE if _writes(call, node) else Role.READ
            if (opened := self._read_only_uri(call, node, value)) is not None:
                value, role = opened, Role.READ if _uri(node) else role
            form = self.form(value)
            if self.is_handle(value) or form is Role.WRITE or (form is role is Role.READ):
                yield None
            elif form is Role.READ:
                yield f"writes with {call} through a read form (os_path_to_read)"
            elif self.is_scoped(value):
                yield f"gives {call} a ScopedPath, not one of its OS forms"
            else:
                yield _opens(call) + self._unannotated(value)

    def _read_only_uri(self, call: str, node: ast.Call, value: ast.expr) -> ast.expr | None:
        """The path inside `read_only_uri(<path>)` when sqlite3.connect is given that URI, or
        None. Taken as a URI (`uri=True`), it opens the file read-only."""
        if call != "sqlite3.connect" or not isinstance(value, ast.Call):
            return None
        if self.paths.dotted(value.func) not in READ_ONLY_URIS or len(value.args) != 1:
            return None
        return value.args[0]

    def _reached(self, node: ast.Call) -> str | None:
        """The file, process or path call `getattr(module, "name")` reaches, or None."""
        if len(node.args) < 2 or not isinstance(node.args[1], ast.Constant):
            return None
        name = f"{self.paths.dotted(node.args[0])}.{node.args[1].value}"
        return name if name in FILE_CALLS.keys() | PROCESS_CALLS | BUILDERS else None

    @staticmethod
    def _run_with(node: ast.Call) -> Iterator[ast.expr]:
        """What a PROCESS_CALLS call gives the program: its arguments, a list's items one by
        one, and the keywords that name a program, its arguments or its folder."""
        given = [*node.args, *(k.value for k in node.keywords if k.arg in PROCESS_KEYWORDS)]
        for value in given:
            if isinstance(value, ast.List | ast.Tuple):
                yield from value.elts
            else:
                yield value

    def _passed_on(self, value: ast.expr) -> bool:
        """Whether a program may be given `value`: a constant, or a write form."""
        return isinstance(value, ast.Constant) or self.form(value) is Role.WRITE

    def _annotations(self) -> Iterator[ast.expr]:
        """Every annotation in the unit: of params, of what a function returns, of names."""
        for node in _nodes(self.node):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                found = node.returns
            elif isinstance(node, ast.arg | ast.AnnAssign):
                found = node.annotation
            else:
                continue
            if found is not None:
                yield found

    def _passed_as_values(self) -> Iterator[tuple[int, str]]:
        """A file or process call named without being called (`partial(open, ...)`,
        `map(os.remove, ...)`): the checker can't see what it is later given. A type in an
        annotation (`z: zipfile.ZipFile`) is given nothing."""
        called = {id(n.func) for n in _nodes(self.node) if isinstance(n, ast.Call)}
        called |= {id(n) for a in self._annotations() for n in _nodes(a)}
        for node in _nodes(self.node):
            if (
                isinstance(node, ast.Name | ast.Attribute)
                and isinstance(node.ctx, ast.Load)
                and id(node) not in called
                and (name := self.paths.dotted(node)) in FILE_CALLS.keys() | PROCESS_CALLS
            ):
                what = f"passes {name} on as a value, which opens what it is later given"
                yield node.lineno, what

    def _library(self, name: str, node: ast.Call) -> Iterator[tuple[int, str]]:
        """A library function, reached through an import, given a path written as text."""
        head = ast.unparse(node.func).partition(".")[0]
        if head not in self.paths.imported or name.partition(".")[0] in TEXT_MODULES:
            return
        given = [*node.args, *(k.value for k in node.keywords)]
        if any(map(_text_path, given)):
            yield node.lineno, f"gives {name} a path written as text"

    def _catalog(self, node: ast.Call) -> str | None:
        """A catalog opened at a path (`Catalog(path)`), not through `for_tenant`."""
        kind = _last(node.func)
        if not kind.endswith("Catalog"):
            return None
        path = _argument(node, 0, "path")
        if path is None or self.form(path) is not None:
            return None  # a form: a read form opens it read-only
        return f"opens a catalog at a path it did not get as a ScopedPath ({kind})"

    def uses(self) -> Iterator[tuple[int, str]]:
        yield from self._passed_as_values()
        for node in _nodes(self.node):
            if (
                isinstance(node, ast.Attribute)
                and node.attr in TENANT_FOLDERS
                and self.is_tenant(node.value)
            ):
                yield node.lineno, f"reads the tenant's own folders ({node.attr})"
            if not isinstance(node, ast.Call):
                continue
            name = self.paths.dotted(node.func)
            if self.builds(node):
                yield node.lineno, f"builds a path with {name}(...)"
            func = node.func
            if name in FILE_CALLS:
                found = dict.fromkeys(self._given(name, node))  # one line for each finding
                yield from ((node.lineno, what) for what in found if what)
            elif name in PROCESS_CALLS and not all(map(self._passed_on, self._run_with(node))):
                yield node.lineno, f"runs a process with a value that is not a write form ({name})"
            elif name in CODE_CALLS:
                yield node.lineno, f"runs code from text ({name}), which the checker can't read"
            elif name == "getattr" and (reached := self._reached(node)):
                yield node.lineno, f"reaches {reached} through getattr"
            elif what := self._catalog(node):
                yield node.lineno, what
            elif (
                isinstance(func, ast.Attribute)
                and not self.is_scoped(func.value)
                and self.form(func.value) is None  # a read form refuses its own writes
            ):
                raw = func.attr in RAW_ONLY_METHODS and self.is_raw(func.value)
                if func.attr in PATH_METHODS or raw:
                    yield node.lineno, _opens(f".{func.attr}") + self._unannotated(func.value)
            if name not in FILE_CALLS.keys() | PROCESS_CALLS and not self.builds(node):
                yield from self._library(name, node)
            kind = name.rpartition(".")[2]
            if kind in PATH_TYPES:
                yield node.lineno, f"makes {'an' if kind[0] == 'O' else 'a'} {kind}"


def _argument(node: ast.Call, index: int, keyword: str) -> ast.expr | None:
    """What `node` gives the parameter at `index`, named `keyword`: by position or by name."""
    if index < len(node.args) and not any(isinstance(a, ast.Starred) for a in node.args[:index]):
        return node.args[index]
    return next((k.value for k in node.keywords if k.arg == keyword), None)


def _uri(node: ast.Call) -> bool:
    """Whether a sqlite3.connect call takes its database as a URI: `uri=True`, a constant."""
    given = _argument(node, 7, "uri")  # its eighth parameter
    return isinstance(given, ast.Constant) and given.value is True


def _writes(call: str, node: ast.Call) -> bool:
    """Whether `call`, a FILE_CALLS one whose path's role is MODE, may write: a mode with a
    writing letter, one that isn't a constant, or os.open's flags other than reading ones."""
    mode = _argument(node, 1, "flags" if call == "os.open" else "mode")
    if mode is None:
        return False  # each one's default mode reads
    if call == "os.open":
        flags = {
            n.attr if isinstance(n, ast.Attribute) else n.id
            for n in _nodes(mode)
            if isinstance(n, ast.Attribute | ast.Name)
        }
        return not flags or not flags <= READING_FLAGS | {"os"}
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return bool(WRITING_LETTERS.intersection(mode.value))
    return True


def _text_path(node: ast.expr) -> bool:
    """Whether `node` writes a path as text: an absolute one (`/etc/x`, `C:/x`, `~/x`), or
    a value joined to a separator (`f"{root}/x"`, `root + "/x"`). A URL is not one."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) and _absolute_text(node.value)
    if isinstance(node, ast.JoinedStr):
        parts = node.values
        if any(isinstance(p, ast.Constant) and "://" in str(p.value) for p in parts):
            return False
        if parts and isinstance(parts[0], ast.Constant):
            return _absolute_text(str(parts[0].value))
        return len(parts) > 1 and _separated(parts[1])
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        joined = not isinstance(node.left, ast.Constant) and _separated(node.right)
        return joined or _text_path(node.left)
    return False


def _separated(node: ast.expr) -> bool:
    """Text that starts with a separator, and is no URL: what joins a value to a path."""
    text = node.value if isinstance(node, ast.Constant) else None
    return isinstance(text, str) and text[:1] in ("/", "\\") and "://" not in text


def _absolute_text(text: str) -> bool:
    if "://" in text or len(text) < 2 or any(c.isspace() for c in text):
        return False
    drive = len(text) > 2 and text[0].isalpha() and text[1] == ":" and text[2] in "/\\"
    return text[0] in "/\\~" or drive


def _opens(call: str) -> str:
    return f"opens a file or folder from a value it did not get as a ScopedPath ({call})"


def _outside_fields(source: Source, tree: ast.AST) -> Iterator[tuple[int, str]]:
    """(line, `Class.field`) for each class field typed OutsidePath that OUTSIDE_FIELDS does
    not list for the source's module and that class."""
    classes = OUTSIDE_FIELDS.get(source.owner, {})
    for cls in _nodes(tree):
        if not isinstance(cls, ast.ClassDef):
            continue
        allowed = classes.get(cls.name, frozenset())
        for node in cls.body:
            if (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and "OutsidePath" in ast.unparse(node.annotation)
                and node.target.id not in allowed
            ):
                yield node.lineno, f"{cls.name}.{node.target.id}"


def violations(
    source: Source,
    tree: ast.Module,
    top_level: frozenset[str],
    fields: frozenset[str] = frozenset(),
    features: Mapping[str, Sequence[tuple[str, str]]] | None = None,
    kits: frozenset[str] = frozenset(),
) -> list[Violation]:
    """Each place in `source` that breaks a rule, in line order. `fields` are the names of its
    owner's fields typed ScopedPath or OutsidePath (`path_fields`); `features`, the plugins'
    feature packages (`feature_packages`), and `kits` the kits' (`kit_packages`)."""
    features = features or {}
    found: list[Violation] = []

    def add(line: int, rule: Rule, what: str, fix: str) -> None:
        found.append(Violation(source.file, line, rule, what, fix))

    for imp in imports(tree, source.package):
        if imp.relative:
            fix = f"a relative import climbs out of {source.package[0]}; import it absolutely"
            add(imp.line, Rule.RELATIVE, f"imports {imp.relative}", fix)
        elif (driver := imp.target.split(".")[0]) in DRIVERS:
            if fix := _driver_rule(source, driver):
                add(imp.line, Rule.DRIVER, f"imports {imp.target}", fix)
        elif (owners := features.get(imp.target.split(".")[0])) is not None:
            if fix := _feature_rule(source, imp.target.split(".")[0], owners):
                add(imp.line, Rule.FEATURE, f"imports {imp.target}", fix)
        elif source.plugin and source.owner == KIT_PLUGIN and imp.target.split(".")[0] in kits:
            add(imp.line, Rule.FEATURE, f"imports {imp.target}", KIT_PACKAGE_FIX)
        else:
            rule, fix_for = RULES[source.kind]
            for reach in reaches(imp, top_level):
                if fix := fix_for(source, reach):
                    add(imp.line, rule, f"imports {reach.dotted}", fix)
    owner_places = not source.plugin and source.owner in PATH_OWNERS
    if source.kind is not Kind.MODULE or (owner_places and source.owner != "storage"):
        for line in _scoped_paths_made(source, tree):  # a module's are raw paths, below
            add(line, Rule.SCOPED_PATH, "makes a ScopedPath", SCOPED_PATH_FIX)
    if source.kind is Kind.MODULE:
        fix = "run another operation with context.dispatch(...), which records the caller"
        reads = DISPATCHER_READS | FILE_READS.get(source.file, frozenset())
        for line, what in _dispatch_bypasses(tree, reads):
            add(line, Rule.DISPATCH, what, fix)
        for line, what in _access_changes(tree):  # storage too: it never changes one either
            add(line, Rule.PATH_ACCESS, what, ACCESS_FIX)
        for line, what in [] if owner_places else _Paths(tree, fields).uses():
            add(line, Rule.RAW_PATH, what, RAW_PATH_FIX)
        fix = (
            "only the params classes OUTSIDE_FIELDS lists take an OutsidePath (storage.copy_in's "
            "source, files.fetch_*'s outside, vault.export's and vault.import's path, backup's "
            "dir, db.sqlite's database, query.save's file); take a scope and a path in it instead"
        )
        for line, field in _outside_fields(source, tree):
            add(line, Rule.OUTSIDE_PATH, f"takes `{field}` as an OutsidePath", fix)
    return sorted(found, key=lambda v: v.line or 0)


def _scoped_paths_made(source: Source, tree: ast.AST) -> Iterator[int]:
    """The lines that make a ScopedPath (`ScopedPath(...)`, `scoped_paths.ScopedPath(...)`),
    but in a function `SCOPED_PATH_MAKERS` allows."""
    allowed = {name for file, name in SCOPED_PATH_MAKERS if file == source.file}
    spans = [
        (node.lineno, node.end_lineno or node.lineno)
        for node in _nodes(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name in allowed
    ]
    for node in _nodes(tree):
        made = isinstance(node, ast.Call) and _last(node.func) == "ScopedPath"
        if made and not any(start <= node.lineno <= end for start, end in spans):
            yield node.lineno


def _parsed(source: Source) -> ast.AST | Violation:
    try:
        # bytes: Python reads the file's encoding (a BOM, a coding line) as when it runs it
        return ast.parse(source.path.read_bytes(), filename=source.file)
    except SyntaxError as exc:
        return Violation(source.file, exc.lineno, Rule.PARSE, "does not parse", str(exc.msg))


def _owner_violations(
    sources: Sequence[Source],
    top_level: frozenset[str],
    features: Mapping[str, Sequence[tuple[str, str]]],
    kits: frozenset[str],
) -> list[Violation]:
    """The violations in one owner's files: they share its fields typed as a path."""
    parsed = [(source, _parsed(source)) for source in sources]
    fields = path_fields([tree for _, tree in parsed if isinstance(tree, ast.AST)])
    found: list[Violation] = []
    for source, tree in parsed:
        if isinstance(tree, Violation):
            found.append(tree)
        else:
            found += violations(source, tree, top_level, fields, features, kits)
    _nodes.cache_clear()
    return found


def _by_owner(sources: Iterator[Source]) -> list[list[Source]]:
    owners: dict[str, list[Source]] = {}
    for source in sources:
        owners.setdefault(source.owner, []).append(source)
    return list(owners.values())


def find_violations(repo: Path) -> list[Violation]:
    """Every violation in the checkout at `repo`: main's files, then each plugin's."""
    main = repo / "src" / TOP
    top_level = CORE | ROOTS
    if main.is_dir():
        top_level |= {p.stem for p in main.iterdir() if p.is_dir() or p.suffix == ".py"}
    features, kits = feature_packages(repo), kit_packages(repo)
    found = []
    for sources in _by_owner(_main_sources(repo)):
        found += _owner_violations(sources, top_level, features, kits)
    for folder in plugin_folders(repo):
        found += _layout(repo, folder)
        found += _owner_violations(list(_plugin_sources(repo, folder)), top_level, features, kits)
    return found


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "repo", nargs="?", type=Path, default=REPO, help="the checkout to read (default: this one)"
    )
    args = parser.parse_args(argv)
    if not (args.repo / "src" / TOP).is_dir():
        print(f"error: {args.repo} has no src/{TOP}/", file=sys.stderr)
        print("fix: pass the root of a toft checkout, or nothing for this one", file=sys.stderr)
        return 2
    found = find_violations(args.repo)
    for violation in found:
        print(violation)
    if not found:
        print("no violations", file=sys.stderr)
        return 0
    counts = Counter(v.rule for v in found)
    each = ", ".join(f"{n} {rule}" for rule, n in counts.items())
    rules = "; ".join(sorted({RULES_TEXT.get(rule, IMPORT_RULES) for rule in counts}))
    many = "s" if len(found) > 1 else ""
    print(f"{len(found)} violation{many}: {each}; the rules: {rules}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
