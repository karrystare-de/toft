"""What a folder brings along when toft makes a project of it. A Python project already has its
package, where its owner put it: the template's own (`src/<scope>/`) beside it is a second, which
some build backends (setuptools) then take for the only one. And it is tested, checked and built
in its own way (`own_settings`), which toft leaves as it is."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.scoped_paths import ScopedPath
from toft.storage.own_settings import BUILD_TABLES, VENV_MARK, has_code, has_table

INIT = "__init__.py"
SRC = "src"
OLDER = ("setup.py", "setup.cfg")  # what says that a folder without a pyproject.toml is one
REQUIREMENTS = "requirements.txt"  # and this, beside a package
# the folders beside a package that hold none of it, though an `__init__.py` may be in them
BESIDE = frozenset({
    "bench", "benchmark", "benchmarks", "build", "ci", "dist", "doc", "docs", "example", "examples",
    "inputs", "notebooks", "outputs", "scripts", "test", "testing", "tests", "tools",
})  # fmt: skip
NO_CODE = BESIDE - {"scripts", "tools", "notebooks"}  # code that is no package may be in these


@dataclass(frozen=True)
class OwnPackages:
    """What a Python project has of packages before toft adds a file: the folder of each
    (`fxtools`, `src/fxtools`), none when toft sees none; the table of its `pyproject.toml` that
    says where they are, if one does; whether it has code all the same; and the older file that
    alone says it is a project."""

    places: tuple[str, ...]
    table: str | None = None
    code: bool = False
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
        elif self.code:  # a module, a namespace package, a workspace: it stays where it is
            said = f"{already}, with its code in a place of its own: {added}"
        else:
            said = f"{already}, and toft sees no code in it: {added}. To give it a "
            said += "package, put it in src/NAME/ with an __init__.py, then: "
            said += f"toft storage project_update {scope}"
        if self.older in OLDER:
            said += "; its settings are in the new pyproject.toml from now on: move over what "
            said += f"{self.older} says"
        return said


def own_packages(
    files: ScopedPath, package: str, meta: Mapping[str, Any] | None
) -> OwnPackages | None:
    """The packages of its own that the project in `files` has, `meta` its `pyproject.toml`; None
    when it has the template's (`src/<package>/`), or is no Python project yet."""
    if (files / SRC / package / INIT).is_file():
        return None
    older = older_file(files) if meta is None else None
    found = tuple(sorted((*_packages(files, ""), *_packages(files / SRC, f"{SRC}/"))))
    if meta is None and older is None:
        if not found or not (files / REQUIREMENTS).is_file():
            return None
        older = REQUIREMENTS
    table = next((name for name in BUILD_TABLES if has_table(meta or {}, name)), None)
    code = (
        bool(found)
        or has_table(meta or {}, "tool.uv.workspace.members")
        or has_code(files, NO_CODE)
    )
    return OwnPackages(found, table, code, older)


def older_file(files: ScopedPath) -> str | None:
    """The file that alone said, before there was a `pyproject.toml`, how the project is built."""
    return next((name for name in OLDER if (files / name).is_file()), None)


def dependencies_note(files: ScopedPath, scope: str, meta: Mapping[str, Any] | None) -> str | None:
    """What `storage.create` says of dependencies that uv, which reads `[project]` alone, would not
    install; None when it reads all that toft sees. `meta`: the `pyproject.toml` that was there."""
    meta = meta or {}
    if has_table(meta, "tool.poetry") and "project" not in meta:
        return (
            "uv installs what [project] in pyproject.toml says, and there is none: it reads "
            "nothing of [tool.poetry]. Write the same there: uvx migrate-to-uv does it, in the "
            f"project's folder; then: toft storage sync {scope}"
        )
    if (files / REQUIREMENTS).is_file() and not _names_dependencies(meta):
        return (
            f"uv installs what [project] in pyproject.toml says, and nothing of {REQUIREMENTS}. "
            f"Take it over: uv add -r {REQUIREMENTS}, in the project's folder; then: toft storage "
            f"sync {scope}"
        )
    return None


def _names_dependencies(meta: Mapping[str, Any]) -> bool:
    """Whether `[project]` says what the project needs, there or, by `dynamic`, elsewhere."""
    project = meta.get("project")
    if not isinstance(project, Mapping):
        return False
    dynamic = project.get("dynamic")
    return bool(project.get("dependencies")) or (
        isinstance(dynamic, list) and "dependencies" in dynamic
    )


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
