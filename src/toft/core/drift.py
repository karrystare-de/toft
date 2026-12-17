"""Main's packages against the repository's lock (the design, "Notebooks": drift). A
`!pip install` in a notebook cell can still change main; the notebook module's doctor lists
each package whose installed version is not the lock's, or that the lock does not hold, with
the `uv sync` command that puts main back as it was installed: the workspace's other
packages when they are there (`--all-packages`), the extras that are, and the dev group
unless it is not. `uv sync` removes what the lock does not hold.

It reads main's own installed metadata and the checkout's `uv.lock`, offline. A package the
lock holds but main lacks is not told apart from one main never needed (that takes the
lock's markers); `uv sync` puts those back too."""

from __future__ import annotations

import importlib.metadata
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

LOCK = "uv.lock"
PYPROJECT = "pyproject.toml"
ROOT = "toft"  # the root package of the workspace


def canonical(name: str) -> str:
    """A package's name as indexes compare it (PEP 503): `Typing_Extensions` is
    `typing-extensions`."""
    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass(frozen=True)
class Lock:
    """What the lock holds: each package's versions (several when the resolution forks), the
    workspace's packages, the root's extras with the packages each needs on every platform,
    and its dev group's packages."""

    versions: dict[str, frozenset[str]]
    members: frozenset[str]
    extras: dict[str, frozenset[str]]
    dev: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Drift:
    """A package whose installed version is not the lock's: `locked` holds the lock's
    versions of it, none when the lock does not hold it."""

    name: str
    installed: str
    locked: tuple[str, ...]


def checkout(start: Path | None = None) -> Path | None:
    """The source checkout main runs from (`src/toft/core/drift.py` lies in it), or None
    when main is not installed from one."""
    here = (start or Path(__file__)).resolve()
    root = here.parents[3] if len(here.parents) > 3 else here.parent
    try:
        name = tomllib.loads((root / PYPROJECT).read_text(encoding="utf-8"))["project"]["name"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return root if name == ROOT and (root / LOCK).is_file() else None


def _names(deps: object) -> frozenset[str]:
    """The packages a list of the lock's dependencies needs on every platform."""
    if not isinstance(deps, list):
        return frozenset()
    return frozenset(
        canonical(d["name"]) for d in deps if isinstance(d, dict) and "marker" not in d
    )


def read_lock(path: Path) -> Lock:
    """The lock at `path` (uv's `uv.lock`)."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    versions: dict[str, set[str]] = {}
    root: dict = {}
    for package in data.get("package", []):
        name = canonical(package["name"])
        versions.setdefault(name, set()).add(str(package.get("version", "")))
        if name == ROOT:
            root = package
    optional = root.get("optional-dependencies", {})
    provided = root.get("metadata", {}).get("provides-extras", list(optional))
    return Lock(
        versions={name: frozenset(v) for name, v in versions.items()},
        members=frozenset(canonical(m) for m in data.get("manifest", {}).get("members", [])),
        extras={extra: _names(optional.get(extra, [])) for extra in provided},
        dev=frozenset().union(*map(_names, root.get("dev-dependencies", {}).values())),
    )


def installed() -> dict[str, str]:
    """Main's installed packages: canonical name to version."""
    found = {}
    for dist in importlib.metadata.distributions():
        name = dist.metadata["Name"]
        if name:
            found[canonical(name)] = dist.version
    return found


def drifted(packages: dict[str, str], lock: Lock) -> list[Drift]:
    """The packages in `packages` whose version the lock does not hold, by name."""
    return [
        Drift(name, version, tuple(sorted(lock.versions.get(name, ()))))
        for name, version in sorted(packages.items())
        if version not in lock.versions.get(name, ())
    ]


def sync_command(packages: dict[str, str], lock: Lock) -> str:
    """The `uv sync` command that installs what `packages` shows was installed: the other
    workspace packages, each extra whose packages are all there, and the dev group."""
    have = set(packages)
    words = ["uv", "sync"]
    if any(m in have for m in lock.members - {ROOT}):
        words.append("--all-packages")
    extras = [extra for extra, needs in lock.extras.items() if needs <= have]
    if extras and len(extras) == len(lock.extras):
        words.append("--all-extras")
    else:
        words += [word for extra in extras for word in ("--extra", extra)]
    if lock.dev and not lock.dev <= have:
        words.append("--no-dev")
    return " ".join(words)
