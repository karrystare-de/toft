"""Find kits and read their metadata.

A kit is a folder with exactly three files: ``.env``, one script and ``pyproject.toml``, plus
an optional ``README.md``, the data files ``[tool.kit] data`` declares (shipped with it), and
an optional ``tests/`` folder, which is never bundled.
Its metadata lives in the ``[tool.kit]`` table of that ``pyproject.toml``. Tools (connection
checks) live in ``tools/``; utilities (``kind = "utility"``) live in the sibling ``utils/``
folder and are bundled the same way.
"""

from __future__ import annotations

import importlib.resources
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from toft_kit.errors import InvalidInput, did_you_mean
from toft_kit.kinds import Kind

# Folders that never count as files and are never bundled: what running a kit in place
# creates, and the kit's own tests (tests/), which stay in the source tree.
IGNORED_DIRS = frozenset({"__pycache__", ".venv", ".python", ".uv-cache", "tests"})
# Files that running a kit in place creates; never bundled either.
IGNORED_FILES = frozenset({"uv.lock"})
# Files a kit may have besides its three; bundled when present.
OPTIONAL_FILES = ("README.md",)
LAYOUT = "toolkit/template/README.md shows a kit's files"

Origin = Literal["override", "checkout", "installed"]
SHAPES = ("check", "oneshot", "server")


@dataclass(frozen=True)
class Kit:
    name: str
    path: Path
    title: str
    summary: str
    engine: str
    script: str
    tags: tuple[str, ...]
    client: str | None
    dependencies: tuple[str, ...]
    # Optional files the kit has (README.md, declared data), bundled with it.
    other_files: tuple[str, ...] = ()
    # Oldest glibc the Linux package supports, as "2.28"; None means manylinux2014 (2.17).
    glibc: str | None = None
    # Utilities also have a shape.
    kind: Kind = Kind.TOOL
    shape: str | None = None


@dataclass(frozen=True)
class KitSource:
    path: Path
    origin: Origin
    # The utilities folder next to ``path``; None when only one folder is read (--kits-dir).
    utils: Path | None = None

    def folders(self) -> list[tuple[Path, Kind | None]]:
        """(folder, the kind it must hold); None means any kind (an override folder)."""
        if self.origin == "override":
            return [(self.path, None)]
        found: list[tuple[Path, Kind | None]] = [(self.path, Kind.TOOL)]
        if self.utils is not None:
            found.append((self.utils, Kind.UTILITY))
        return found


def _is_kit_project(folder: Path) -> bool:
    pyproject = folder / "pyproject.toml"
    if not pyproject.is_file() or not (folder / "tools").is_dir():
        return False
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return False
    return data.get("project", {}).get("name") == "toft-kit"


def _installed_tools_dir() -> Path:
    bundled = importlib.resources.files("toft_kit") / "tools"
    if bundled.is_dir():
        return Path(str(bundled))
    import toft_kit

    # Editable or source install: src/toft_kit/__init__.py -> toolkit/tools
    return Path(toft_kit.__file__).resolve().parents[2] / "tools"


def find_source(*, override: Path | None = None, cwd: Path | None = None) -> KitSource:
    """Where kits come from: an override, the toolkit checkout around cwd, or the install."""
    if override is not None:
        return KitSource(Path(override), "override")
    start = Path(cwd if cwd is not None else Path.cwd()).resolve()
    for folder in (start, *start.parents):
        for candidate in (folder, folder / "toolkit"):
            if _is_kit_project(candidate):
                return KitSource(candidate / "tools", "checkout", candidate / "utils")
    tools_dir = _installed_tools_dir()
    return KitSource(tools_dir, "installed", tools_dir.parent / "utils")


def _load_kit(path: Path) -> Kit:
    pyproject = path / "pyproject.toml"
    if not pyproject.is_file():
        raise InvalidInput(
            "BAD_KIT",
            f"{path.name}: pyproject.toml is missing",
            hint=f"Add one with a [tool.kit] table; {LAYOUT}.",
        )
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise InvalidInput(
            "BAD_KIT",
            f"{path.name}: pyproject.toml is not valid TOML",
            hint=f"Fix the TOML: {exc}.",
        ) from None
    table = data.get("tool", {}).get("kit")
    if not isinstance(table, dict) or not table.get("script"):
        raise InvalidInput(
            "BAD_KIT",
            f"{path.name}: pyproject.toml has no [tool.kit] script",
            hint=f'Add a [tool.kit] table with script = "{path.name}.py"; {LAYOUT}.',
        )
    script = str(table["script"])
    data_files = _data_files(path, table, script)
    expected = {".env", script, "pyproject.toml", *data_files}
    present = {
        p.name
        for p in path.iterdir()
        if not (p.is_dir() and p.name in IGNORED_DIRS) and p.name not in IGNORED_FILES
    }
    other_files = tuple(f for f in OPTIONAL_FILES if f in present)
    present -= set(other_files)
    if present != expected:
        extra = sorted(present - expected)
        missing = sorted(expected - present)
        detail = "; ".join(
            part
            for part in (
                f"unexpected: {', '.join(extra)}" if extra else "",
                f"missing: {', '.join(missing)}" if missing else "",
            )
            if part
        )
        raise InvalidInput(
            "BAD_KIT",
            f"{path.name}: a kit has exactly .env, {script} and pyproject.toml ({detail})",
            hint="Keep tests in the kit's tests/ folder, declare shipped data files in "
            "[tool.kit] data, and add any file that is missing.",
        )
    glibc = str(table["glibc"]) if table.get("glibc") else None
    if glibc is not None and not re.fullmatch(r"2\.\d{2}", glibc):
        raise InvalidInput(
            "BAD_KIT",
            f'{path.name}: [tool.kit] glibc must look like "2.28"',
            hint='Write the oldest glibc the Linux package needs as a string: glibc = "2.28".',
        )
    try:
        kind = Kind(str(table.get("kind", Kind.TOOL)))
    except ValueError:
        raise InvalidInput(
            "BAD_KIT",
            f"{path.name}: [tool.kit] kind must be one of {', '.join(Kind)}",
            hint='Set kind = "utility", or leave kind out for a tool.',
        ) from None
    shape = str(table["shape"]) if table.get("shape") else None
    if kind is Kind.UTILITY and shape not in SHAPES:
        raise InvalidInput(
            "BAD_KIT",
            f"{path.name}: a utility needs [tool.kit] shape = check, oneshot or server",
            hint='Add shape = "check", "oneshot" or "server" to [tool.kit].',
        )
    if kind is Kind.TOOL and shape is not None:
        raise InvalidInput(
            "BAD_KIT",
            f"{path.name}: only utilities have a shape",
            hint='Remove shape from [tool.kit], or set kind = "utility".',
        )
    return Kit(
        name=path.name,
        path=path,
        title=str(table.get("title", path.name)),
        summary=str(table.get("summary", "")),
        engine=str(table.get("engine", "")),
        script=script,
        tags=tuple(str(tag) for tag in table.get("tags", [])),
        client=str(table["client"]) if table.get("client") else None,
        dependencies=tuple(str(dep) for dep in data.get("project", {}).get("dependencies", [])),
        glibc=glibc,
        other_files=other_files + data_files,
        kind=kind,
        shape=shape,
    )


def _data_files(path: Path, table: dict, script: str) -> tuple[str, ...]:
    """Files declared in ``[tool.kit] data``: plain names in the folder, shipped with it."""
    declared = table.get("data", [])
    if not isinstance(declared, list) or not all(isinstance(d, str) for d in declared):
        raise InvalidInput(
            "BAD_KIT",
            f"{path.name}: [tool.kit] data must be a list of names",
            hint='Write it as a list of file names: data = ["rules.toml"].',
        )
    reserved = {".env", script, "pyproject.toml", *OPTIONAL_FILES}
    for name in declared:
        if name in reserved or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*", name):
            raise InvalidInput(
                "BAD_KIT",
                f"{path.name}: [tool.kit] data cannot name {name!r}",
                hint="Name a plain file in the kit's folder: not .env, the script, "
                "pyproject.toml or README.md, which always ship.",
            )
        if not (path / name).is_file():
            raise InvalidInput(
                "BAD_KIT",
                f"{path.name}: data file {name} is missing",
                hint=f"Add {name} to the kit's folder, or remove it from [tool.kit] data.",
            )
    return tuple(dict.fromkeys(declared))


def _load_in(path: Path, expected: Kind | None) -> Kit:
    kit = _load_kit(path)
    if expected is not None and kit.kind is not expected:
        raise InvalidInput(
            "BAD_KIT",
            f"{path.name}: a {kit.kind} cannot live in {expected.folder}/",
            hint=f"Move it to {kit.kind.folder}/, or change its [tool.kit] kind.",
        )
    return kit


def list_kits(source: KitSource, *, problems: list[InvalidInput] | None = None) -> list[Kit]:
    """Every valid kit. With ``problems``, broken kits are collected there instead of raising."""
    kits: dict[str, Kit] = {}

    def problem(exc: InvalidInput) -> None:
        if problems is None:
            raise exc
        problems.append(exc)

    for folder, expected in source.folders():
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if not path.is_dir() or path.name.startswith((".", "_")):
                continue
            try:
                kit = _load_in(path, expected)
            except InvalidInput as exc:
                problem(exc)
                continue
            if kit.name in kits:
                problem(_used_twice(kit.name))
                continue
            kits[kit.name] = kit
    return sorted(kits.values(), key=lambda kit: kit.name)


def _used_twice(name: str) -> InvalidInput:
    return InvalidInput(
        "BAD_KIT",
        f"{name}: the name is used in both tools/ and utils/",
        hint="Rename one of the two folders.",
    )


def _kit_names(source: KitSource) -> list[str]:
    """The names of the folders that may hold kits, valid or not."""
    return [
        path.name
        for folder, _kind in source.folders()
        if folder.is_dir()
        for path in folder.iterdir()
        if path.is_dir() and not path.name.startswith((".", "_"))
    ]


def get_kit(source: KitSource, name: str) -> Kit:
    # A path, or a hidden folder, is never a kit's name.
    plain = bool(name) and "/" not in name and "\\" not in name and not name.startswith(".")
    found = [(folder / name, kind) for folder, kind in source.folders() if (folder / name).is_dir()]
    if not plain or not found:
        otherwise = "Run `kit list` to see the kits."
        hint = did_you_mean(name, _kit_names(source), otherwise) if plain else otherwise
        raise InvalidInput("UNKNOWN_KIT", f"no kit named {name!r}", hint=hint)
    if len(found) > 1:
        raise _used_twice(name)
    return _load_in(*found[0])
