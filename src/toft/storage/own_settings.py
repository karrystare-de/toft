"""What a project says of its own tools: how its tests run, how its code is checked and built.

Each tool reads one place. pytest takes the first of its files that it finds, `pyproject.toml`
before `tox.ini` and `setup.cfg`; a build backend named there leaves `setup.py` unread. So a table
of toft's can switch off, without a word, all that a person wrote in another file. What is found
here, toft's template leaves out (`template.Template`), and `storage.project_update` says why."""

from __future__ import annotations

import itertools
import os
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft.core.errors import HandlerError
from toft.core.scoped_paths import ScopedPath

VENV_MARK = "pyvenv.cfg"
TESTS = "tests"
_TEST = re.compile(r"test_.*\.py|.*_test\.py")  # what pytest takes for a file of tests
# where pytest doesn't look, by itself
_NOT_SEARCHED = frozenset({"build", "dist", "node_modules", "venv", "__pycache__"})
_NO_CODE = frozenset({"setup.py", "conftest.py"})
MOST = 20_000  # files and folders looked at for a test
# a file that is a tool's whatever it says, or a section that says something to it
_PYTEST = (
    ("pytest.toml", None), (".pytest.toml", None), ("pytest.ini", None), (".pytest.ini", None),
    ("tox.ini", "pytest"), ("setup.cfg", "tool:pytest"),
)  # fmt: skip
_RUFF = ((".ruff.toml", None), ("ruff.toml", None))
_COVERAGE = ((".coveragerc", None), ("setup.cfg", "coverage:"), ("tox.ini", "coverage:"))
_BUILD = (
    ("setup.py", None), ("setup.cfg", "metadata"), ("setup.cfg", "options"), ("hatch.toml", None),
)  # fmt: skip
BUILD_BACKEND = "hatchling>=1.27,<2"  # the template's
_SETUPTOOLS = ("setuptools>=61", "setuptools.build_meta")  # 61: the first that reads [project]
_HATCHLING = (BUILD_BACKEND, "hatchling.build")
# the tables where a build backend is told which packages there are, or where; each with what
# `[build-system]` says of that backend: what it requires, and its name
_BACKENDS = {
    "tool.hatch.build": _HATCHLING,
    "tool.setuptools": _SETUPTOOLS,
    "tool.uv.build-backend": ("uv_build>=0.13,<0.14", "uv_build"),
    "tool.poetry": ("poetry-core>=2,<3", "poetry.core.masonry.api"),
    "tool.flit.module": ("flit_core>=3.2,<4", "flit_core.buildapi"),
    "tool.pdm.build": ("pdm-backend>=2", "pdm.backend"),
    "tool.maturin": ("maturin>=1,<2", "maturin"),
}
BUILD_TABLES = tuple(_BACKENDS)
_FILE_BACKENDS = {"hatch.toml": _HATCHLING, "setup.py": _SETUPTOOLS, "setup.cfg": _SETUPTOOLS}


@dataclass(frozen=True)
class OwnSettings:
    """Where the project says how its tools work, as a message names it: a file, or a table of its
    `pyproject.toml`; None for a tool that it says nothing of."""

    pytest: str | None = None
    ruff: str | None = None
    coverage: str | None = None
    build: str | None = None

    @property
    def hatch(self) -> bool:
        """Whether that is the template's own backend, told already where the code is."""
        return self.build in ("hatch.toml", "[tool.hatch.build]")


def own_settings(files: ScopedPath, meta: Mapping[str, Any]) -> OwnSettings:
    """What the project in `files` says, `meta` its `pyproject.toml`. pytest's and ruff's tables
    there aren't told: who adds one looks for it first."""
    build = next((name for name in BUILD_TABLES if has_table(meta, name)), None)
    return OwnSettings(
        pytest=_said(files, _PYTEST),
        ruff=_said(files, _RUFF),
        coverage="[tool.coverage]" if has_table(meta, "tool.coverage") else _said(files, _COVERAGE),
        build=_said(files, _BUILD) or (f"[{build}]" if build else None),
    )


def build_system(said: str | None) -> str:
    """The `[build-system]` of a project whose `said` (`OwnSettings.build`) says how it is built, as
    a message shows it; the template's backend, and where the code is, for one that says nothing."""
    backend = _FILE_BACKENDS.get(said or "") or _BACKENDS.get((said or "").strip("[]"))
    requires, name = backend or _HATCHLING
    text = f'[build-system] with requires = ["{requires}"] and build-backend = "{name}"'
    if backend is None:
        text += (
            ', and [tool.hatch.build.targets.wheel] with packages = ["FOLDER"], where its code is'
        )
    return text


def has_table(meta: Mapping[str, Any], table: str) -> bool:
    found: Any = meta
    for key in table.split("."):
        found = found.get(key) if isinstance(found, Mapping) else None
    return found is not None


def _said(files: ScopedPath, places: Sequence[tuple[str, str | None]]) -> str | None:
    for name, section in places:
        try:
            if not (files / name).is_file():
                continue
            if section is None or _section(section).search((files / name).read_bytes()):
                return name
        except (OSError, HandlerError):  # one that toft can't read may say anything
            return name
    return None


def _section(name: str) -> re.Pattern[bytes]:
    """The head of section `name` of an INI file, or of one that begins with it (`coverage:`)."""
    end = "" if name.endswith(":") else r"\]"
    return re.compile(rf"^\[{re.escape(name)}{end}".encode(), re.MULTILINE)


def has_test_elsewhere(files: ScopedPath) -> bool:
    """Whether a file of tests lies outside `tests/`, where pytest finds it by itself: the
    template's `testpaths = ["tests"]` would hide it. True for a project too large to look
    through."""
    for seen, name in enumerate(_walked(files, frozenset({TESTS}))):
        if _TEST.fullmatch(name) or seen >= MOST:
            return True
    return False


def has_code(files: ScopedPath, beside: frozenset[str]) -> bool:
    """Whether Python code lies anywhere in the project, but in its folders `beside` the code, its
    tests and what builds it."""
    return any(
        name.endswith(".py") and name not in _NO_CODE and not _TEST.fullmatch(name)
        for name in itertools.islice(_walked(files, beside), MOST)
    )


def _walked(files: ScopedPath, beside: frozenset[str]) -> Iterator[str]:
    """The names of the files of a project, but none in a venv, a cache, a build or a hidden
    folder, nor in the folders `beside` at its top; through no link."""
    try:
        top = files.os_path_to_read()
    except (OSError, HandlerError):
        return
    for at, folders, names in os.walk(top):
        folders[:] = sorted(
            name
            for name in folders
            if not name.startswith(".")
            and name not in _NOT_SEARCHED
            and not (at == os.fspath(top) and name in beside)
            and not os.path.isjunction(os.path.join(at, name))
            and not os.path.lexists(os.path.join(at, name, VENV_MARK))
        )
        yield from names
