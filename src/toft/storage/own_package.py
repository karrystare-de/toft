"""The package that a folder brings along when toft makes a project of it. A Python project already
has one, where its owner put it: the template's own (`src/<scope>/`) beside it is a second, which
some build backends (setuptools) then take for the only one."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.scoped_paths import ScopedPath

INIT = "__init__.py"
SRC = "src"
OLDER = ("setup.py", "setup.cfg")  # what says that a folder without a pyproject.toml is one
# the folders beside a package that hold none of it, though an `__init__.py` may be in them
BESIDE = frozenset({
    "bench", "benchmark", "benchmarks", "build", "ci", "dist", "doc", "docs", "example", "examples",
    "inputs", "notebooks", "outputs", "scripts", "test", "testing", "tests", "tools",
})  # fmt: skip
VENV_MARK = "pyvenv.cfg"
# the tables where a build backend is told which packages there are, or where
BUILD_TABLES = (
    "tool.hatch.build",
    "tool.setuptools",
    "tool.uv.build-backend",
    "tool.poetry",
    "tool.flit.module",
    "tool.pdm.build",
    "tool.maturin",
)


@dataclass(frozen=True)
class OwnPackages:
    """What a Python project has of packages before toft adds a file: the folder of each
    (`fxtools`, `src/fxtools`), none when toft sees none; the table of its `pyproject.toml` that
    says where they are, if one does; and the older file that alone says it is a project."""

    places: tuple[str, ...]
    table: str | None = None
    older: str | None = None

    def note(self, scope: str, package: str) -> str:
        """What toft found and left, for `storage.create` of project `scope`."""
        already = "the folder is a Python project already"
        added = f"toft added no src/{package}/, no test of one and no folders for data"
        if self.places:
            found = ", ".join(f"{place}/" for place in self.places)
            said = f"{already}, with its code in {found}: {added}"
        elif self.table:
            said = f"{already}, and [{self.table}] in its pyproject.toml says where its code is: "
            said += added
        else:
            said = f"{already}, and toft can't tell where its code is: {added}. To give it a "
            said += "package, put it in src/NAME/ with an __init__.py, then: "
            said += f"toft storage project_update {scope}"
        if self.older:
            said += "; its settings are in the new pyproject.toml from now on: move over what "
            said += f"{self.older} says"
        return said


def own_packages(
    files: ScopedPath, package: str, meta: Mapping[str, Any] | None
) -> OwnPackages | None:
    """The packages of its own that the project in `files` has, `meta` its `pyproject.toml`; None
    when it has the template's (`src/<package>/`), or is no Python project yet."""
    older = next((name for name in OLDER if (files / name).is_file()), None)
    if meta is None and older is None:
        return None
    if (files / SRC / package / INIT).is_file():
        return None
    table = next((name for name in BUILD_TABLES if _has(meta or {}, name)), None)
    found = tuple(sorted((*_packages(files, ""), *_packages(files / SRC, f"{SRC}/"))))
    return OwnPackages(found, table, older if meta is None else None)


def _packages(folder: ScopedPath, at: str) -> Iterator[str]:
    if not folder.is_dir() or (folder.relative and folder.is_link()):
        return
    for one in folder.iterdir():
        if one.name.lower() in BESIDE or not one.name.isidentifier() or one.note is not None:
            continue
        if one.is_link() or (one / VENV_MARK).is_file():
            continue
        if (one / INIT).is_file():
            yield at + one.name


def _has(meta: Mapping[str, Any], table: str) -> bool:
    found: Any = meta
    for key in table.split("."):
        found = found.get(key) if isinstance(found, Mapping) else None
    return found is not None
