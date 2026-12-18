"""The source checkout main runs from (the design, "Where toft comes from"), its uv lock, the
plugins and kits it holds (`described`), and how a runtime's features are named. The notebook
module's doctor holds main's packages to that lock; storage builds runtimes from the checkout,
and the runtimes module reads its plugin catalog from it. A module may read none of these files
itself, nor import another module: all use these."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError

PYPROJECT = "pyproject.toml"
LOCK = "uv.lock"
NAME = "toft"  # the root package of the workspace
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


PLUGINS = Path("plugins")  # the checkout's plugins: uv's workspace members (plugins/*)
KITS = (Path("toolkit", "tools"), Path("toolkit", "utils"))  # its kits: tools, then utilities
_PLUGIN_TABLE, _KIT_TABLE = "toft", "kit"


def not_a_checkout() -> HandlerError:
    """NOT_A_CHECKOUT: main runs from no source checkout, which runtimes install toft and its
    plugins from."""
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "NOT_A_CHECKOUT",
        "toft does not run from a source checkout, which runtimes install toft and its "
        "plugins from",
        "Clone the repository, run uv sync --all-packages --all-extras in it, and start "
        "toft from that checkout: uv run toft.",
    )


@dataclass(frozen=True)
class ProjectFile:
    """A plugin's or a kit's folder and its `pyproject.toml`: the folder's name, where the file
    lies in the checkout (`plugins/db/pyproject.toml`), its `[project]` and `[tool.<table>]`
    tables, and why it can't be used (`problem`, None when it can). `stops_uv` is true for a
    plugin uv can't read: uv reads every plugin's file (each is a member of the checkout's
    workspace), so one it can't read stops every runtime's lock and sync."""

    name: str
    file: Path
    project: Mapping[str, Any] = field(default_factory=dict)
    tool: Mapping[str, Any] = field(default_factory=dict)
    problem: str | None = None
    stops_uv: bool = False


def plugin_projects(root: Path) -> list[ProjectFile]:
    """Each plugin folder of checkout `root`, by name, with its `[tool.toft]` table."""
    return _projects(root, PLUGINS, _PLUGIN_TABLE, members=True)


def kit_projects(root: Path) -> list[ProjectFile]:
    """Each kit folder of checkout `root`, the tools' then the utilities', by name, with its
    `[tool.kit]` table."""
    return [k for where in KITS for k in _projects(root, where, _KIT_TABLE, members=False)]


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
    """Each folder in `where` of checkout `root` whose name does not start with `.` or `_`."""
    folder = root / where
    if not folder.is_dir():
        return []
    held = sorted(
        p.name for p in folder.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))
    )
    return [_project(folder / n, where / n / PYPROJECT, table, members=members) for n in held]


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
        found = ProjectFile(folder.name, file, project, problem=f"has no [tool.{table}] table")
        return found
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
