"""Check the import boundary of toft's source and every plugin's (AGENTS.md, "Import boundary").

    uv run python scripts/architecture.py          # check this checkout
    uv run python scripts/architecture.py PATH     # check the checkout at PATH

It parses every file under `src/toft/` and `plugins/<name>/src/toft_<name>/` with `ast`, lazy
imports inside functions included, and prints one line per violation: the file, the line, the
import and how to fix it. It exits 1 when there is one, 2 when PATH is not a checkout.

- A module or plugin imports only itself, `toft.core.*`, `toft.dispatch` and
  `toft.contracts`; it reaches another module with child dispatch. `toft.core` imports only
  `toft.core.*`; `toft.dispatch` and `toft.contracts` import only the core packages.
- The roots (`toft.cli`, `toft.api`, `toft.session`, `toft.console`, `toft.modules`, and the
  `toft` package itself) import a module or plugin only through its `cli`, its `facade` or its
  `MODULE`.
- A driver is imported only in a module's or plugin's `types/<engine>/`: `keyring` only in
  main's vault, `deltalake` and `duckdb` only in dataset and pipeline.

Plain Python only: it imports nothing of toft, so it runs before anything is installed.
"""

from __future__ import annotations

import argparse
import ast
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOP = "toft"
PLUGIN_PREFIX = "toft_"
CORE = frozenset({"core", "dispatch", "contracts"})
ROOTS = frozenset({"cli", "api", "session", "console", "modules"})
# what a root may import of a module or plugin
REACHABLE = frozenset({"cli", "facade", "MODULE"})
DRIVERS = frozenset(
    {"oracledb", "psycopg", "paramiko", "exchangelib", "keyring", "deltalake", "duckdb"}
)
# the only modules or plugins that may import these drivers
DRIVER_OWNERS = {
    "keyring": frozenset({"vault"}),
    "deltalake": frozenset({"dataset", "pipeline"}),
    "duckdb": frozenset({"dataset", "pipeline"}),
}
MAIN_ONLY = frozenset({"keyring"})  # main's vault holds the secrets; no plugin imports it


class Kind(StrEnum):
    CORE = "core"
    ROOT = "root"
    MODULE = "module"


@dataclass(frozen=True)
class Source:
    """One file to check, and whose it is."""

    path: Path
    shown: str  # its path from the checkout's root, as printed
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
    """What an import reaches of toft: an owner (a module, plugin, root, core package, or the
    `toft` package itself), the submodule path inside it, and the names taken from it."""

    owner: str
    plugin: bool
    sub: tuple[str, ...]
    names: tuple[str, ...]

    def shown(self) -> str:
        if self.plugin:
            return ".".join([f"{PLUGIN_PREFIX}{self.owner}", *self.sub])
        if self.owner == TOP:
            return ".".join([TOP, *self.sub])
        return ".".join([TOP, self.owner, *self.sub])


def sources(repo: Path) -> Iterator[Source]:
    """Main's files, then each plugin's, in path order."""
    main = repo / "src" / TOP
    for path in sorted(main.rglob("*.py")):
        rel = path.relative_to(main)
        owner = TOP if rel.parts == ("__init__.py",) else rel.parts[0].removesuffix(".py")
        package = (TOP, *rel.parts[:-1])
        yield Source(path, path.relative_to(repo).as_posix(), package, owner, plugin=False)
    for src in sorted((repo / "plugins").glob(f"*/src/{PLUGIN_PREFIX}*")):
        if not src.is_dir():
            continue
        name = src.name.removeprefix(PLUGIN_PREFIX)
        for path in sorted(src.rglob("*.py")):
            package = (src.name, *path.relative_to(src).parts[:-1])
            yield Source(path, path.relative_to(repo).as_posix(), package, name, plugin=True)


def imports(tree: ast.AST, package: tuple[str, ...]) -> Iterator[Import]:
    """Every import in the tree, relative ones made absolute from `package`."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield Import(node.lineno, alias.name, ())
        elif isinstance(node, ast.ImportFrom):
            names = tuple(alias.name for alias in node.names)
            if node.level == 0:
                yield Import(node.lineno, node.module or "", names)
            elif node.level > len(package):
                written = "." * node.level + (node.module or "")
                yield Import(node.lineno, "", names, relative=written)
            else:
                base = package[: len(package) + 1 - node.level]
                target = ".".join([*base, *([node.module] if node.module else [])])
                yield Import(node.lineno, target, names)


def reaches(found: Import, top_level: frozenset[str]) -> list[Reach]:
    """What of toft an import reaches; nothing for an outside package. `from toft import x`
    reaches module x when x is one (`top_level`), else the `toft` package's own name x."""
    parts = found.target.split(".")
    if parts[0] == TOP and len(parts) > 1:
        return [Reach(parts[1], False, tuple(parts[2:]), found.names)]
    if parts[0] == TOP:
        return [
            Reach(name, False, (), ()) if name in top_level else Reach(TOP, False, (name,), ())
            for name in found.names
        ]
    if parts[0].startswith(PLUGIN_PREFIX):
        return [Reach(parts[0].removeprefix(PLUGIN_PREFIX), True, tuple(parts[1:]), found.names)]
    return []


def _module_rule(source: Source, reach: Reach) -> str | None:
    if reach.plugin == source.plugin and reach.owner == source.owner:
        return None
    if not reach.plugin and reach.owner in CORE:
        return None
    if reach.plugin or (reach.owner not in ROOTS and reach.owner != TOP):
        return (
            f"module {source.owner} reaches {reach.owner} with context.dispatch(...), "
            "never by import"
        )
    return "a module imports only itself, toft.core, toft.dispatch and toft.contracts"


def _core_rule(source: Source, reach: Reach) -> str | None:
    if source.owner == "core":
        ok = not reach.plugin and reach.owner == "core"
        return None if ok else "toft.core imports only toft.core.*"
    if not reach.plugin and reach.owner in CORE:
        return None
    return "a core package imports only toft.core, toft.dispatch and toft.contracts"


def _root_rule(source: Source, reach: Reach) -> list[tuple[str, str]]:
    """(what is imported, the fix) for each name a root may not import."""
    if not reach.plugin and (reach.owner in CORE | ROOTS or reach.owner == TOP):
        return []
    fix = f"{source.owner} imports a module or plugin only through its cli, its facade or MODULE"
    if reach.sub:
        return [] if reach.sub[0] in {"cli", "facade"} else [(reach.shown(), fix)]
    if not reach.names:
        return [(reach.shown(), fix)]
    return [(f"{reach.shown()}.{name}", fix) for name in reach.names if name not in REACHABLE]


def _toft_violations(source: Source, found: Import, top_level: frozenset[str]) -> Iterator[str]:
    for reach in reaches(found, top_level):
        if source.kind is Kind.ROOT:
            for what, fix in _root_rule(source, reach):
                yield f"imports {what} (fix: {fix})"
            continue
        rule = _core_rule if source.kind is Kind.CORE else _module_rule
        fix = rule(source, reach)
        if fix:
            yield f"imports {reach.shown()} (fix: {fix})"


def _driver_rule(source: Source, driver: str) -> str | None:
    owners = DRIVER_OWNERS.get(driver)
    if source.kind is not Kind.MODULE:
        return "drivers belong to a module's engine, in <module>/types/<engine>/"
    if driver in MAIN_ONLY and source.plugin:
        return f"only main's vault imports {driver}; a plugin gets secrets from the vault"
    if owners is not None and source.owner not in owners and driver in MAIN_ONLY:
        return f"only main's vault imports {driver}, under src/{TOP}/vault/types/<engine>/"
    if owners is not None and source.owner not in owners:
        return f"only {' and '.join(sorted(owners))} import {driver}"
    if not source.in_engine:
        return f"import it lazily under {source.home}/types/<engine>/"
    return None


def violations(source: Source, tree: ast.AST, top_level: frozenset[str]) -> list[str]:
    """`<line>: <what> (fix: <how>)` for each import of `source` that breaks a rule."""
    found: list[tuple[int, str]] = []
    for imp in imports(tree, source.package):
        if imp.relative:
            fix = f"a relative import climbs out of {source.package[0]}; import it absolutely"
            found.append((imp.line, f"imports {imp.relative} (fix: {fix})"))
        elif imp.target.split(".")[0] in DRIVERS:
            fix = _driver_rule(source, imp.target.split(".")[0])
            found += [(imp.line, f"imports {imp.target} (fix: {fix})")] if fix else []
        else:
            found += [(imp.line, v) for v in _toft_violations(source, imp, top_level)]
    return [f"{line}: {text}" for line, text in sorted(found, key=lambda item: item[0])]


def check(repo: Path) -> list[str]:
    """Every violation in the checkout at `repo`, one line each: `<file>:<line>: <what>`."""
    main = repo / "src" / TOP
    top_level = CORE | ROOTS
    if main.is_dir():
        top_level |= {p.stem for p in main.iterdir() if p.is_dir() or p.suffix == ".py"}
    out: list[str] = []
    for source in sources(repo):
        try:
            # bytes: Python reads the file's encoding (a BOM, a coding line) as when it runs it
            tree = ast.parse(source.path.read_bytes(), filename=source.shown)
        except SyntaxError as exc:
            out.append(f"{source.shown}:{exc.lineno}: does not parse (fix: {exc.msg})")
            continue
        out += [f"{source.shown}:{v}" for v in violations(source, tree, top_level)]
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "repo", nargs="?", type=Path, default=REPO, help="the checkout to check (default: this one)"
    )
    args = parser.parse_args(argv)
    if not (args.repo / "src" / TOP).is_dir():
        print(f"error: {args.repo} has no src/{TOP}/", file=sys.stderr)
        print("fix: pass the root of a toft checkout, or nothing for this one", file=sys.stderr)
        return 2
    problems = check(args.repo)
    for problem in problems:
        print(problem)
    if not problems:
        print("no import-boundary violations", file=sys.stderr)
        return 0
    count = f"{len(problems)} import-boundary violation{'s' if len(problems) > 1 else ''}"
    print(f"{count}; the rules: AGENTS.md, Import boundary", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
