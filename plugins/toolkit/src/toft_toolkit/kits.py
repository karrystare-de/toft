"""The checkout's kits, as each one's `pyproject.toml` describes it: what `toft --help`, the
completion, `toolkit.list` and `toft doctor` know of a kit. No kit's script is read here (see
`script`), so a hundred kits cost the same as a hundred small files.

A kit says what toft needs before it loads the script in `[tool.kit.interface]`
(toolkit/utils/README.md); one without that table has no `process` for toft to call yet. A kit
whose file can't be used keeps its operation, which says what to fix: it breaks only itself.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

from toft.core.checkout import ProjectFile, bad_project, kit_projects
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import normal

MODULE = "toolkit"
# what main has of the packages kits need (the root's `main` extra): a kit that needs nothing
# else runs in main
MAIN_HAS = frozenset({"requests", "cryptography", "defusedxml", "duckdb", "pyarrow"})
# the operations of the toolkit itself, so no kit's
CATALOG = frozenset(
    {"list", "show", "bundle", "verify", "cache", "doctor", "connector_schema", "probe"}
)
_NAME = re.compile(r"[a-z][a-z0-9_]*")  # an operation's name: what a kit's folder may be called
_PLATFORM = re.compile(r"[a-z][a-z0-9_]*")
_REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[)?")
_MARKS = ("writes", "platform", "settings")


@dataclass(frozen=True)
class Marks:
    """A kit's `[tool.kit.interface]`: whether a run writes files (`True`, or the yes/no field
    that makes it), the platform of the profiles that fill its `Config`, and the setting of
    each `Config` field whose name differs."""

    writes: bool | str = False
    platform: str | None = None
    settings: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))


@dataclass(frozen=True)
class Kit:
    """One kit: its folder's name, where its script lies, what its `pyproject.toml` says, and
    `marks` when it has the interface toft calls (None: not yet). `problem` is why its file
    can't be used."""

    name: str
    script: Path
    kind: str = "tool"
    title: str = ""
    summary: str = ""
    engine: str = ""
    tags: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    marks: Marks | None = None
    problem: HandlerError | None = None

    @property
    def ready(self) -> bool:
        """Whether toft can run it: it has the interface, and its file can be used."""
        return self.marks is not None and self.problem is None

    @property
    def runs_in(self) -> Literal["main", "runtime"]:
        """Main when main has everything it needs, whatever the kit; else a runtime, which
        installs `feature`. A requirement with extras of its own is not what main has."""
        return "main" if all(map(_main_has, self.dependencies)) else "runtime"

    @property
    def feature(self) -> str:
        """What a runtime installs for it: the plugin's extra of its name."""
        return f"{MODULE}[{self.name}]"

    @property
    def operation(self) -> str:
        return f"{MODULE}.{self.name}"

    @property
    def standalone(self) -> str:
        """How it runs without toft."""
        return f"uv run toolkit/{self.script.parent.parent.name}/{self.name}/{self.script.name}"


def _main_has(requirement: str) -> bool:
    found = _REQUIREMENT.match(requirement)
    return found is not None and not found[2] and normal(found[1]) in MAIN_HAS


@dataclass(frozen=True)
class Kits:
    """The kits of a checkout by name, each with an operation, and the folders that can have
    none (`left_out`): why, and the fix."""

    by_name: Mapping[str, Kit] = field(default_factory=dict)
    left_out: tuple[HandlerError, ...] = ()

    def __iter__(self) -> Any:
        return iter(self.by_name.values())

    def problems(self) -> tuple[HandlerError, ...]:
        """What is wrong with any of them, broken kits and the ones left out."""
        return (*(k.problem for k in self if k.problem is not None), *self.left_out)


def kits_of(root: Path | None) -> Kits:
    """The kits in checkout `root`, by name; none when toft runs from no checkout."""
    if root is None:
        return Kits()
    found: dict[str, Kit] = {}
    left_out: list[HandlerError] = []
    for project in kit_projects(root):
        name, where = project.name, project.file.parent.as_posix()
        if name in found:
            left_out.append(_no_operation(where, f"another kit is called {name}"))
        elif name in CATALOG:
            left_out.append(_no_operation(where, f"toolkit.{name} is the toolkit's own operation"))
        elif _NAME.fullmatch(name) is None:
            left_out.append(_no_operation(where, "its folder's name can't be an operation's"))
        else:
            found[name] = _kit(root, project)
    return Kits(MappingProxyType(dict(sorted(found.items()))), tuple(left_out))


def _no_operation(where: str, why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "KIT_LEFT_OUT",
        f"{where} has no operation: {why}",
        "Rename the kit's folder, its script and its [project] name: lower-case letters and "
        "digits, starting with a letter.",
    )


def _kit(root: Path, project: ProjectFile) -> Kit:
    name, folder = project.name, root / project.file.parent
    script = folder / f"{name}.py"
    kind = "utility" if folder.parent.name == "utils" else "tool"
    if project.problem is not None:
        return Kit(name, script, kind, title=name, problem=bad_project(project))
    tool = project.tool
    try:
        return Kit(
            name,
            script,
            kind,
            title=_line(tool.get("title")) or name,
            summary=_line(tool.get("summary")),
            engine=_line(tool.get("engine")),
            tags=_texts(tool.get("tags")),
            dependencies=_requirements(project.project.get("dependencies", [])),
            marks=_marks(tool.get("interface")),
        )
    except ValueError as exc:
        file = project.file.as_posix()
        problem = HandlerError(
            ErrorCategory.INVALID_INPUT,
            "BAD_PROCESSOR",
            f"{file} {exc}",
            f"Fix the file, or restore it from git: git checkout -- {file}. What its tables may "
            "hold: toolkit/utils/README.md.",
        )
        return Kit(name, script, kind, title=name, problem=problem)


def _line(value: Any) -> str:
    """Text as one line: a kit's title or summary in a list and a help text."""
    return " ".join(value.split()) if isinstance(value, str) else ""


def _texts(value: Any) -> tuple[str, ...]:
    return tuple(t for t in value if isinstance(t, str)) if isinstance(value, list) else ()


def _requirements(value: Any) -> tuple[str, ...]:
    """ValueError when they are no list of texts: where the kit runs is worked out from them,
    so none is passed over."""
    if not isinstance(value, list) or not all(isinstance(r, str) for r in value):
        raise ValueError("has `dependencies` that are no list of texts")
    return tuple(value)


def _marks(table: Any) -> Marks | None:
    """`[tool.kit.interface]`, None without one; ValueError for what it can't hold."""
    if table is None:
        return None
    where = "[tool.kit.interface]"
    if not isinstance(table, dict):
        raise ValueError(f"has an `interface` in [tool.kit] that is no table ({where})")
    unknown: Iterable[str] = sorted(set(table) - set(_MARKS))
    for key in unknown:
        raise ValueError(f"has `{key}` in {where}, which takes {', '.join(_MARKS)}")
    writes, platform = table.get("writes", False), table.get("platform")
    settings = table.get("settings", {})
    if not isinstance(writes, bool | str) or writes == "":
        raise ValueError(f"has a `writes` in {where} that is no true, false or field's name")
    if platform is not None and not (
        isinstance(platform, str) and _PLATFORM.fullmatch(platform) is not None
    ):
        raise ValueError(f"has a `platform` in {where} that is no platform's name")
    if not isinstance(settings, dict) or not all(isinstance(v, str) for v in settings.values()):
        raise ValueError(f"has `settings` in {where} that are no field = setting pairs")
    return Marks(writes, platform, MappingProxyType(dict(settings)))
