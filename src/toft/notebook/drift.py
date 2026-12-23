"""Main's packages against the repository's lock (the design, "Notebooks": drift). A cell's
`!pip install` or `!pip uninstall` can still change main; the doctor lists each package whose
installed version the lock does not hold, each the lock does not hold at all, and each the
lock says main needs that is missing, with the `uv sync` command that puts main back as it
was installed: the workspace's other packages when they are there (`--all-packages`), the
extras that are (`--extra all` for all of them), and the dev group unless none of it is.
`uv sync` also removes what the lock does not hold.

What main needs follows the lock's dependencies from toft, its installed extras and dev
group, on every platform: a dependency with a marker (one platform's, one Python's) is not
counted, nor are the dependencies of a package the lock holds in several versions (each
fork has its own), so a finding is never a guess."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.core.packages import normal

ROOT = "toft"  # the workspace's root package
# the root's extra that names its others and every plugin's features (its pyproject.toml); a
# kit's packages are in none of them, so main is never synced with --all-extras
EVERY = "all"

type Edge = tuple[str, frozenset[str]]  # a dependency: a package, with the extras asked of it


@dataclass(frozen=True)
class Lock:
    """What the lock holds: each package's versions (several when the resolution forks), its
    dependencies on every platform, its optional ones by extra, the workspace's packages, the
    root's extras and its dev group."""

    versions: dict[str, frozenset[str]]
    needs: dict[str, frozenset[Edge]]
    optional: dict[str, dict[str, frozenset[Edge]]]
    members: frozenset[str]
    extras: tuple[str, ...]
    dev: frozenset[Edge] = field(default_factory=frozenset)

    @classmethod
    def read(cls, data: Mapping[str, Any]) -> Lock:
        """The lock from uv's `uv.lock`, read as TOML."""
        versions: dict[str, set[str]] = {}
        packages: dict[str, list[Mapping[str, Any]]] = {}
        for package in data.get("package", []):
            name = normal(package["name"])
            versions.setdefault(name, set()).add(str(package.get("version", "")))
            packages.setdefault(name, []).append(package)
        single = {name: found[0] for name, found in packages.items() if len(found) == 1}
        root = single.get(ROOT, {})
        provided = root.get("metadata", {}).get("provides-extras")
        return cls(
            versions={name: frozenset(v) for name, v in versions.items()},
            needs={name: _edges(p.get("dependencies")) for name, p in single.items()},
            optional={
                name: {e: _edges(d) for e, d in p.get("optional-dependencies", {}).items()}
                for name, p in single.items()
            },
            members=frozenset(normal(m) for m in data.get("manifest", {}).get("members", [])),
            extras=tuple(provided or root.get("optional-dependencies", {})),
            dev=frozenset().union(*map(_edges, root.get("dev-dependencies", {}).values())),
        )


def _edges(deps: object) -> frozenset[Edge]:
    """The dependencies in a lock's list that every platform needs, with their extras."""
    if not isinstance(deps, list):
        return frozenset()
    return frozenset(
        (normal(d["name"]), frozenset(d.get("extra", ())))
        for d in deps
        if isinstance(d, dict) and "marker" not in d
    )


@dataclass(frozen=True)
class Drift:
    """A package out of step with the lock: `installed` is None when main lacks it, and
    `locked` holds the lock's versions of it, none when the lock does not hold it."""

    name: str
    installed: str | None
    locked: tuple[str, ...]

    def text(self) -> str:
        """What a finding says of it."""
        locked = ", ".join(self.locked)
        if self.installed is None:
            return (
                f"{self.name} is not installed in main, and the lock holds {locked} "
                "(a !pip uninstall from a cell?)"
            )
        have = f"{self.name} {self.installed} is installed in main"
        if not self.locked:
            return f"{have}, and the lock does not hold it (a !pip install from a cell?)"
        return f"{have}, and the lock holds {locked}"


@dataclass(frozen=True)
class Installed:
    """What a set of packages shows was installed of the lock."""

    members: bool
    extras: tuple[str, ...]
    dev: bool


def installed_parts(packages: Mapping[str, str], lock: Lock) -> Installed:
    """The workspace's other packages, the root's extras and its dev group, each counted as
    installed when any of its own packages is (one package uninstalled leaves it there).
    `EVERY` was when a package only it brings is there: main's extras are in it too."""
    have = set(packages)
    root = lock.optional.get(ROOT, {})
    named = [e for e in lock.extras if e != EVERY]
    extras = [e for e in named if not root.get(e) or any(n in have for n, _ in root[e])]
    if EVERY in lock.extras:
        rest = [(ROOT, frozenset(named)), *((m, frozenset[str]()) for m in lock.members)]
        only = _closure([(ROOT, frozenset({EVERY}))], lock) - _closure(rest, lock)
        extras += [EVERY] if only & have else []
    return Installed(
        members=any(m in have for m in lock.members - {ROOT}),
        extras=tuple(extras),
        dev=any(n in have for n, _ in lock.dev),
    )


def needed(packages: Mapping[str, str], lock: Lock) -> set[str]:
    """What the lock says main needs, as it was installed (see the module's docstring)."""
    parts = installed_parts(packages, lock)
    todo: list[Edge] = [(ROOT, frozenset(parts.extras))]
    todo += [(m, frozenset()) for m in sorted(lock.members) if parts.members]
    todo += sorted(lock.dev) if parts.dev else []
    return _closure(todo, lock)


def _closure(edges: Iterable[Edge], lock: Lock) -> set[str]:
    """The packages of the lock `edges` need, their own included, and those those need."""
    todo, seen = list(edges), set[Edge]()
    while todo:
        edge = todo.pop()
        if edge in seen:
            continue
        seen.add(edge)
        name, extras = edge
        todo += lock.needs.get(name, ())
        todo += [e for extra in extras for e in lock.optional.get(name, {}).get(extra, ())]
    return {name for name, _ in seen if name in lock.versions}


def drifted(packages: Mapping[str, str], lock: Lock) -> list[Drift]:
    """The packages out of step with the lock, by name."""
    found = {
        name: Drift(name, version, tuple(sorted(lock.versions.get(name, ()))))
        for name, version in packages.items()
        if version not in lock.versions.get(name, ())
    }
    for name in needed(packages, lock) - set(packages):
        found[name] = Drift(name, None, tuple(sorted(lock.versions[name])))
    return [found[name] for name in sorted(found)]


def sync_command(packages: Mapping[str, str], lock: Lock) -> str:
    """The `uv sync` command that installs what `packages` shows was installed."""
    parts = installed_parts(packages, lock)
    words = ["uv", "sync"]
    if parts.members:
        words.append("--all-packages")
    extras = (EVERY,) if EVERY in parts.extras else parts.extras
    words += [word for extra in extras for word in ("--extra", extra)]
    if lock.dev and not parts.dev:
        words.append("--no-dev")
    return " ".join(words)


def named(packages: Mapping[str, str]) -> dict[str, str]:
    """`packages` (a distribution's name to its version) by canonical name."""
    return {normal(name): version for name, version in packages.items()}
