"""The source checkout main runs from (the design, "Where toft comes from"), its uv lock, the
plugins and kits it holds (`described`), and how a runtime's features are named. The notebook
module's doctor holds main's packages to that lock; storage builds runtimes from the checkout,
and the runtimes module reads its plugin catalog from it. A module may read none of these files
itself, nor import another module: all use these."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
import warnings
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError

PYPROJECT = "pyproject.toml"
LOCK = "uv.lock"
NAME = "toft"  # the root package of the workspace
DISTRIBUTION = f"{NAME}-"  # a plugin's distribution: toft-<name>
# a plugin's name, with its extras in brackets: echo, db[oracle], db[oracle,postgres]
_EXTRA = r"[a-z0-9][a-z0-9_-]*"
FEATURE = re.compile(rf"^([a-z][a-z0-9_-]*)(?:\[({_EXTRA}(?:,{_EXTRA})*)\])?$")
RUN = "run"  # the extra a plugin's base feature installs, always, when the plugin has one


def checkout(start: Path | None = None) -> Path | None:
    """The source checkout main runs from (`src/toft/core/checkout.py` lies in it), or None
    when main is not installed from one."""
    here = (start or Path(__file__)).resolve()
    root = here.parents[3] if len(here.parents) > 3 else here.parent
    try:
        name = tomllib.loads((root / PYPROJECT).read_text(encoding="utf-8"))["project"]["name"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return root if name == NAME and (root / LOCK).is_file() else None


def lock(root: Path | None = None) -> dict[str, Any] | None:
    """The checkout's `uv.lock`, as TOML; None when main runs from no checkout."""
    found = root or checkout()
    if found is None:
        return None
    return tomllib.loads((found / LOCK).read_text(encoding="utf-8"))


def split_feature(text: str) -> tuple[str, frozenset[str]]:
    """`db[oracle,mssql]` -> ("db", {"oracle", "mssql"}), in lower case; `run` is implied, so
    it is left out. INVALID_PARAMS for what is no feature, never repeating it."""
    found = FEATURE.fullmatch(text.strip().lower())
    if found is None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "a feature is not a plugin's name with its extras",
            "A feature is a plugin's name, with its extras in brackets: echo, db[oracle].",
        )
    return found[1], frozenset(x for x in (found[2] or "").split(",") if x and x != RUN)


def feature_text(plugin: str, extras: Iterable[str]) -> str:
    """A feature as runtime.toml keeps it: `db[mssql,oracle]`, its extras sorted."""
    ordered = sorted(extras)
    return plugin + (f"[{','.join(ordered)}]" if ordered else "")


def normal(name: str) -> str:
    """A project's or an extra's name in its one comparable form (PEP 503), as uv reads it."""
    return re.sub(r"[-_.]+", "-", name).lower()


# a plugin and one extra of it, "" for the plugin itself, by their `normal` names
type Clash = list[tuple[str, str]]


def declared_conflicts(root: Path) -> list[Clash]:
    """What can't be installed in one runtime, two or more of each set, as checkout `root` declares
    it in its `[tool.uv] conflicts`. What is no plugin there (the root's own extras, a dependency
    group) is left out."""
    try:
        tool = tomllib.loads((root / PYPROJECT).read_text(encoding="utf-8")).get("tool")
    except (OSError, ValueError):  # `checkout` finds no checkout then
        return []
    uv = tool.get("uv") if isinstance(tool, dict) else None
    sets = uv.get("conflicts") if isinstance(uv, dict) else None
    if not isinstance(sets, list):
        return []
    clashes = [[part for one in s if (part := _part(one))] for s in sets if isinstance(s, list)]
    return [clash for clash in clashes if len(clash) > 1]


def _part(one: object) -> tuple[str, str] | None:
    package = one.get("package") if isinstance(one, dict) else None
    if not isinstance(one, dict) or not isinstance(package, str) or "group" in one:
        return None
    if not (name := normal(package)).startswith(DISTRIBUTION):
        return None
    extra = normal(str(one.get("extra", "")))
    return name.removeprefix(DISTRIBUTION), "" if extra == RUN else extra  # it comes with it


def conflicting(declared: Iterable[Clash], features: Iterable[str]) -> tuple[str, ...]:
    """Those of `features` that can't be installed together: the ones that the first set of
    `declared` has two or more of, each a plugin or a plugin with one extra, spelled as in
    `features`; () for none."""
    held: dict[tuple[str, str], str] = {}  # by the names uv compares
    for text in features:
        plugin, extras = split_feature(text)
        held[normal(plugin), ""] = plugin
        held |= {(normal(plugin), normal(x)): feature_text(plugin, [x]) for x in extras}
    for declares in declared:
        clash = [held[part] for part in declares if part in held]
        if len(clash) > 1:
            return tuple(clash)
    return ()


PLUGINS = Path("plugins")  # the checkout's plugins: uv's workspace members (plugins/*)
KITS = (Path("toolkit", "tools"), Path("toolkit", "utils"))  # its kits: tools, then utilities
KIT_INDEX = Path("toolkit", "kits.json")  # what toft needs of each kit when it starts
KIT_INDEX_VERSION = 1
# The one command that installs toft, run in its checkout. uv removes what a command leaves out, so
# a hint that names a part of it (`--extra main`) would take the rest away.
SYNC = "uv sync --all-packages --extra all"
INSTALL = f"In toft's checkout, run: {SYNC}"
_PLUGIN_TABLE, _KIT_TABLE = "toft", "kit"


def not_a_checkout() -> HandlerError:
    """NOT_A_CHECKOUT: main runs from no source checkout, which runtimes install toft and its
    plugins from."""
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "NOT_A_CHECKOUT",
        "toft does not run from a source checkout, which runtimes install toft and its "
        "plugins from",
        f"Clone the repository, run {SYNC} in it, and start toft from that checkout: uv run toft.",
    )


@dataclass(frozen=True)
class ProjectFile:
    """A plugin's or a kit's folder and its `pyproject.toml`: the folder's name, where the file
    lies in the checkout (`plugins/db/pyproject.toml`), its `[project]` and `[tool.<table>]`
    tables, and why it can't be used (`problem`, None when it can). `stops_uv` is true for a
    plugin uv can't read: uv reads every plugin's file (each is a member of the checkout's
    workspace), so one it can't read stops every runtime's lock and sync. `sha256` is the
    file's when the tables came from the index (`indexed_kits`), else None."""

    name: str
    file: Path
    project: Mapping[str, Any] = field(default_factory=dict)
    tool: Mapping[str, Any] = field(default_factory=dict)
    problem: str | None = None
    stops_uv: bool = False
    sha256: str | None = None


def plugin_projects(root: Path) -> list[ProjectFile]:
    """Each plugin folder of checkout `root`, by name, with its `[tool.toft]` table."""
    return _projects(root, PLUGINS, _PLUGIN_TABLE, members=True)


def kit_projects(root: Path) -> list[ProjectFile]:
    """Each kit folder of checkout `root`, the tools' then the utilities', by name, with its
    `[tool.kit]` table."""
    return [k for where in KITS for k in _projects(root, where, _KIT_TABLE, members=False)]


def indexed_kits(root: Path) -> list[ProjectFile]:
    """`kit_projects` as every command can afford it: from the index
    `scripts/gen_kit_extras.py` writes (`toolkit/kits.json`), with the tables' keys it keeps,
    not one file a kit. The folders are still listed: a kit the index does not have is read from
    its file, and one whose folder is gone is none. An index that is missing or can't be read
    costs the time it saves. Each from the index has the `sha256` of the file it was made from:
    ask `as_it_is` before relying on one."""
    held = _kit_entries(root)
    found: list[ProjectFile] = []
    for where in KITS:
        for name in _folders(root / where):
            file, entry = Path(where, name, PYPROJECT), held.get(name)  # one join, not two
            if entry is not None and entry["where"] == where.name:
                project = {"dependencies": entry["dependencies"]}
                found.append(ProjectFile(name, file, project, entry["tool"], None, False,
                                         entry["sha256"]))  # fmt: skip
            else:
                found.append(_project(root / where / name, file, _KIT_TABLE, members=False))
    return found


def indexed_plugin_extras(root: Path, but: str) -> frozenset[str]:
    """The extras of every plugin but `but`, from the index; from their files without one."""
    named = _index(root).get("plugin_extras")
    if isinstance(named, list):
        return frozenset(map(str, named))
    held: set[str] = set()
    for plugin in plugin_projects(root):
        extras = plugin.project.get("optional-dependencies")
        if plugin.name != but and isinstance(extras, dict):
            held |= extras.keys()
    return frozenset(held)


def as_it_is(root: Path, kit: ProjectFile) -> ProjectFile:
    """`kit` when its file is the one the index was made from; else as its file says now."""
    if kit.sha256 is None or file_sha256(root / kit.file) == kit.sha256:
        return kit
    return _project(root / kit.file.parent, kit.file, _KIT_TABLE, members=False)


def file_sha256(file: Path) -> str | None:
    """The hash of a text file, whichever line ends git wrote it with; None without one."""
    try:
        return hashlib.sha256(file.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    except OSError:
        return None


def _index(root: Path) -> dict[str, Any]:
    """The index of checkout `root`; empty when there is none that can be used."""
    try:
        data = json.loads((root / KIT_INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    ours = isinstance(data, dict) and data.get("schema_version") == KIT_INDEX_VERSION
    return data if ours else {}


def _kit_entries(root: Path) -> dict[str, Any]:
    kits = _index(root).get("kits")
    return {n: e for n, e in kits.items() if _entry(e)} if isinstance(kits, dict) else {}


def _entry(entry: object) -> bool:
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("where"), str)
        and isinstance(entry.get("sha256"), str)
        and isinstance(entry.get("dependencies"), list)
        and isinstance(entry.get("tool"), dict)
    )


def plugin_project(root: Path, name: str) -> ProjectFile | None:
    """Plugin `name`'s folder of checkout `root`, or None when it has none."""
    if not FEATURE.fullmatch(name):  # a plugin's name, never a path
        return None
    folder = root / PLUGINS / name
    if not folder.is_dir():
        return None
    return _project(folder, PLUGINS / name / PYPROJECT, _PLUGIN_TABLE, members=True)


def bad_project(found: ProjectFile) -> HandlerError:
    """BAD_PROCESSOR: `found` can't be used, said by where its file lies in the checkout."""
    file = found.file.as_posix()
    why = (
        ", and uv reads every plugin's pyproject.toml, so no runtime can be built or changed "
        "until it is fixed"
        if found.stops_uv
        else ""
    )
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "BAD_PROCESSOR",
        f"{file} {found.problem}{why}",
        f"Fix the file, or restore it from git: git checkout -- {file}. A plugin describes "
        "itself in [tool.toft] (plugins/README.md), a kit in [tool.kit] "
        "(toolkit/tools/README.md); a folder a removed plugin left behind can go.",
    )


def _projects(root: Path, where: Path, table: str, *, members: bool) -> list[ProjectFile]:
    """Each folder in `where` of checkout `root`."""
    return [
        _project(root / where / n, where / n / PYPROJECT, table, members=members)
        for n in _folders(root / where)
    ]


def _folders(folder: Path) -> list[str]:
    """The folders in `folder` whose name does not start with `.` or `_`, by name."""
    try:
        with os.scandir(folder) as entries:
            return sorted(e.name for e in entries if e.name[0] not in "._" and e.is_dir())
    except (FileNotFoundError, NotADirectoryError):
        return []


def _project(folder: Path, file: Path, table: str, *, members: bool) -> ProjectFile:
    def bad(problem: str, *, uv: bool) -> ProjectFile:
        return ProjectFile(folder.name, file, problem=problem, stops_uv=members and uv)

    try:
        data = tomllib.loads((folder / PYPROJECT).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return bad("is missing: the folder has no pyproject.toml", uv=True)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return bad(f"can't be read ({type(exc).__name__})", uv=True)
    project = data.get("project")
    if not _usable_project(project):
        return bad("has no [project] table with a name and a version", uv=True)
    tools = data.get("tool")
    tool = tools.get(table) if isinstance(tools, dict) else None
    if not isinstance(tool, dict):
        return ProjectFile(folder.name, file, project, problem=f"has no [tool.{table}] table")
    return ProjectFile(folder.name, file, project, tool)


def _usable_project(project: object) -> bool:
    """Whether `project` is a `[project]` table uv takes: a name, and a version or one that
    is `dynamic`."""
    if not isinstance(project, dict) or not isinstance(project.get("name"), str):
        return False
    dynamic = project.get("dynamic")
    return isinstance(project.get("version"), str) or (
        isinstance(dynamic, list) and "version" in dynamic
    )


def refuse_unreadable(script: Path) -> None:
    """Raise what Python raises for a `script` of the checkout that it can't read or compile (a
    SyntaxError, say). Nothing of the script runs, and nothing is written beside it."""
    with warnings.catch_warnings():  # what Python advises about a script is no fault of it
        warnings.simplefilter("ignore")
        compile(script.read_bytes(), str(script), "exec", dont_inherit=True)
