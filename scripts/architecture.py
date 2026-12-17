"""Find the imports that break toft's import boundary (AGENTS.md, "Import boundary").

    uv run python scripts/architecture.py          # this checkout
    uv run python scripts/architecture.py PATH     # the checkout at PATH

It parses every file under `src/toft/` and `plugins/<name>/src/toft_<name>/` with `ast`, lazy
imports inside functions and `importlib.import_module("...")` with a constant name included,
and prints one line per violation: the file, the line, what it does and how to fix it. It
exits 1 when there is one, 2 when PATH is not a checkout.

- A module or plugin imports only itself, `toft.core.*`, `toft.dispatch` and
  `toft.contracts`, and runs other operations with `context.dispatch`, never with the
  Dispatcher itself. `toft.core` imports only `toft.core.*`; `toft.dispatch` and
  `toft.contracts` import only the core packages.
- The roots (`ROOTS`, and the `toft` package itself) import a module or plugin only through
  its `cli`, its `facade` or its `MODULE`.
- Main imports no driver but keyring, in its vault's `types/<engine>/`. A plugin imports a
  driver only in its `types/<engine>/`; deltalake and duckdb only in dataset and pipeline.
- A plugin's package is `plugins/<name>/src/toft_<name>/`.

Plain Python only: it imports nothing of toft, so it runs before anything is installed. It
reads toft's core packages and roots (`CORE_PACKAGES`, `ROOTS`) from `src/toft/__init__.py`
with `ast`: toft keeps the one list of them there.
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


def _toft_names(name: str) -> frozenset[str]:
    """The tuple of names `src/toft/__init__.py` assigns to `name`. toft keeps its core
    packages and roots there, the one list of them; read with `ast`, as nothing is imported."""
    tree = ast.parse((REPO / "src" / TOP / "__init__.py").read_bytes())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return frozenset(ast.literal_eval(node.value))
    raise SystemExit(f"error: src/{TOP}/__init__.py assigns no {name}")


CORE = _toft_names("CORE_PACKAGES")
ROOTS = _toft_names("ROOTS")  # the roots: they may import any module, through its cli or facade
# what a root may import of a module or plugin
REACHABLE = frozenset({"cli", "facade", "MODULE"})
DRIVERS = frozenset(
    {"oracledb", "psycopg", "paramiko", "exchangelib", "keyring", "deltalake", "duckdb"}
)
# the one driver main imports, and the module whose engine does: no plugin may
MAIN_DRIVERS = {"keyring": "vault"}
# the only plugins that may import these drivers
PLUGIN_DRIVERS = {
    "deltalake": frozenset({"dataset", "pipeline"}),
    "duckdb": frozenset({"dataset", "pipeline"}),
}
# what a module may use of its context's Dispatcher (the design's "Registered modules" and
# "Session calls"); every call goes through context.dispatch, which records the caller
DISPATCHER_READS = frozenset({"modules", "session_id"})
IMPORTERS = frozenset({"import_module", "__import__"})
ENGINE = "types/<engine>/"


class Rule(StrEnum):
    LAYOUT = "plugin layout"
    PARSE = "parse"
    RELATIVE = "relative import"
    CROSS_MODULE = "cross-module import"
    CORE = "core import"
    ROOT = "root import"
    DRIVER = "driver"
    DISPATCH = "dispatch bypass"


@dataclass(frozen=True)
class Violation:
    file: str  # from the checkout's root
    line: int | None  # None for a folder
    rule: Rule
    what: str  # what the file does: "imports toft.b", "calls dispatcher.dispatch"
    fix: str

    def __str__(self) -> str:
        where = self.file if self.line is None else f"{self.file}:{self.line}"
        return f"{where}: {self.what} (fix: {self.fix})"


class Kind(StrEnum):
    CORE = "core"
    ROOT = "root"
    MODULE = "module"


@dataclass(frozen=True)
class Source:
    """One file to look at, and whose it is."""

    path: Path
    file: str  # from the checkout's root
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
    """What one import reaches of toft: an owner (a module, plugin, root, core package, or the
    `toft` package itself), the submodule path inside it, and the name taken from it."""

    owner: str
    plugin: bool
    sub: tuple[str, ...]
    name: str | None

    @property
    def dotted(self) -> str:
        if self.plugin:
            head = [f"{PLUGIN_PREFIX}{self.owner}"]
        else:
            head = [TOP] if self.owner == TOP else [TOP, self.owner]
        return ".".join([*head, *self.sub, *([self.name] if self.name else [])])


def plugin_folders(repo: Path) -> list[Path]:
    """Every plugin's folder: each folder under `plugins/` is a workspace member."""
    plugins = repo / "plugins"
    if not plugins.is_dir():
        return []
    return sorted(p for p in plugins.iterdir() if p.is_dir() and p.name[0] not in "._")


def plugin_package(folder: Path) -> Path:
    """Where a plugin's package must be: `plugins/<name>/src/toft_<name>/`."""
    return folder / "src" / f"{PLUGIN_PREFIX}{folder.name}"


def _python_files(folder: Path) -> list[Path]:
    return sorted(
        p
        for p in folder.rglob("*.py")
        if not any(part[0] in "." or part == "__pycache__" for part in p.relative_to(folder).parts)
    )


def _layout(repo: Path, folder: Path) -> list[Violation]:
    """The plugin's package where it must be, and no Python outside it but its tests."""
    package = plugin_package(folder)
    shown = package.relative_to(repo).as_posix()
    fix = "a plugin's package is plugins/<name>/src/toft_<name>/; see plugins/README.md, Layout"
    found = []
    if not package.is_dir():
        what = f"has no src/{package.name}/"
        found.append(Violation(folder.relative_to(repo).as_posix(), None, Rule.LAYOUT, what, fix))
    for path in _python_files(folder):
        if not path.is_relative_to(package) and not path.is_relative_to(folder / "tests"):
            what = f"is outside {shown}/"
            found.append(Violation(path.relative_to(repo).as_posix(), None, Rule.LAYOUT, what, fix))
    return found


def _main_sources(repo: Path) -> Iterator[Source]:
    main = repo / "src" / TOP
    for path in _python_files(main) if main.is_dir() else []:
        rel = path.relative_to(main)
        owner = TOP if rel.parts == ("__init__.py",) else rel.parts[0].removesuffix(".py")
        package = (TOP, *rel.parts[:-1])
        yield Source(path, path.relative_to(repo).as_posix(), package, owner, plugin=False)


def _plugin_sources(repo: Path, folder: Path) -> Iterator[Source]:
    package = plugin_package(folder)
    for path in _python_files(package) if package.is_dir() else []:
        inside = (package.name, *path.relative_to(package).parts[:-1])
        yield Source(path, path.relative_to(repo).as_posix(), inside, folder.name, plugin=True)


def _constant(node: ast.expr | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _absolute(name: str, package: Sequence[str]) -> Import | None:
    """`name` (".x" or "..x.y") made absolute from inside `package`; None when it climbs out."""
    level = len(name) - len(name.lstrip("."))
    if level > len(package):
        return None
    base = list(package[: len(package) + 1 - level])
    return Import(0, ".".join([*base, *([name[level:]] if name[level:] else [])]), ())


def _by_name(call: ast.Call, package: tuple[str, ...]) -> Import | None:
    """`importlib.import_module("x")` or `__import__("x")` with a constant name."""
    func = call.func
    called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    name = _constant(call.args[0]) if called in IMPORTERS and call.args else None
    if name is None:
        return None
    if not name.startswith("."):
        return Import(call.lineno, name, ())
    anchor = next((k.value for k in call.keywords if k.arg == "package"), None)
    anchor = _constant(call.args[1] if len(call.args) > 1 else anchor)
    resolved = _absolute(name, anchor.split(".")) if anchor else None
    return Import(call.lineno, resolved.target, ()) if resolved else None


def imports(tree: ast.AST, package: tuple[str, ...]) -> Iterator[Import]:
    """Every import in the tree, relative ones made absolute from `package`."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield Import(node.lineno, alias.name, ())
        elif isinstance(node, ast.ImportFrom):
            names = tuple(alias.name for alias in node.names)
            written = "." * node.level + (node.module or "")
            resolved = _absolute(written, package) if node.level else None
            if node.level == 0:
                yield Import(node.lineno, node.module or "", names)
            elif resolved is None:
                yield Import(node.lineno, "", names, relative=written)
            else:
                yield Import(node.lineno, resolved.target, names)
        elif isinstance(node, ast.Call) and (found := _by_name(node, package)):
            yield found


def reaches(imp: Import, top_level: frozenset[str]) -> list[Reach]:
    """What of toft an import reaches, one Reach per name; nothing for an outside package.
    `from toft import x` reaches module x when x is one (`top_level`), else the `toft`
    package's own name x."""
    parts = imp.target.split(".")
    if parts[0] == TOP and len(parts) == 1:
        if not imp.names:
            return [Reach(TOP, False, (), None)]
        return [
            Reach(name, False, (), None) if name in top_level else Reach(TOP, False, (), name)
            for name in imp.names
        ]
    if parts[0] == TOP:
        owner, plugin, sub = parts[1], False, tuple(parts[2:])
    elif parts[0].startswith(PLUGIN_PREFIX):
        owner, plugin, sub = parts[0].removeprefix(PLUGIN_PREFIX), True, tuple(parts[1:])
    else:
        return []
    return [Reach(owner, plugin, sub, name) for name in imp.names] or [
        Reach(owner, plugin, sub, None)
    ]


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


def _root_rule(source: Source, reach: Reach) -> str | None:
    if not reach.plugin and (reach.owner in CORE | ROOTS or reach.owner == TOP):
        return None
    if reach.sub[:1] in {("cli",), ("facade",)} or (not reach.sub and reach.name in REACHABLE):
        return None
    return f"{source.owner} imports a module or plugin only through its cli, its facade or MODULE"


# the rule each kind of file follows, and what fixes an import that breaks it
RULES = {
    Kind.MODULE: (Rule.CROSS_MODULE, _module_rule),
    Kind.CORE: (Rule.CORE, _core_rule),
    Kind.ROOT: (Rule.ROOT, _root_rule),
}


def _driver_rule(source: Source, driver: str) -> str | None:
    engine = f"{source.home}/{ENGINE}"
    main_owner = MAIN_DRIVERS.get(driver)
    if not source.plugin and main_owner is not None and source.owner == main_owner:
        return None if source.in_engine else f"import it lazily under {engine}"
    if not source.plugin and main_owner is not None:
        where = f"src/{TOP}/{main_owner}/{ENGINE}"
        return f"only main's {main_owner} imports {driver}, under {where}"
    if not source.plugin:
        main_has = " and ".join(MAIN_DRIVERS)
        return f"main imports no driver but {main_has}; {driver} belongs in a plugin's {ENGINE}"
    if main_owner is not None:
        return f"only main's {main_owner} imports {driver}; a plugin gets secrets from the vault"
    owners = PLUGIN_DRIVERS.get(driver)
    if owners is not None and source.owner not in owners:
        return f"only the {' and '.join(sorted(owners))} plugins import {driver}"
    return None if source.in_engine else f"import it lazily under {engine}"


def _dispatch_bypasses(tree: ast.AST) -> Iterator[tuple[int, str]]:
    """(line, what) for each use of the Dispatcher a module must leave to context.dispatch."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr not in DISPATCHER_READS:
            owner = node.value  # `context.dispatcher.<attr>`, or a `dispatcher` taken from it
            named = owner.attr if isinstance(owner, ast.Attribute) else getattr(owner, "id", None)
            if named == "dispatcher":
                yield node.lineno, f"calls dispatcher.{node.attr}"
        if isinstance(node, ast.Call):
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if called == "Dispatcher":
                yield node.lineno, "builds a Dispatcher"


def violations(source: Source, tree: ast.AST, top_level: frozenset[str]) -> list[Violation]:
    """Each place in `source` that breaks a rule, in line order."""
    found: list[Violation] = []

    def add(line: int, rule: Rule, what: str, fix: str) -> None:
        found.append(Violation(source.file, line, rule, what, fix))

    for imp in imports(tree, source.package):
        if imp.relative:
            fix = f"a relative import climbs out of {source.package[0]}; import it absolutely"
            add(imp.line, Rule.RELATIVE, f"imports {imp.relative}", fix)
        elif (driver := imp.target.split(".")[0]) in DRIVERS:
            if fix := _driver_rule(source, driver):
                add(imp.line, Rule.DRIVER, f"imports {imp.target}", fix)
        else:
            rule, fix_for = RULES[source.kind]
            for reach in reaches(imp, top_level):
                if fix := fix_for(source, reach):
                    add(imp.line, rule, f"imports {reach.dotted}", fix)
    if source.kind is Kind.MODULE:
        fix = "run another operation with context.dispatch(...), which records the caller"
        for line, what in _dispatch_bypasses(tree):
            add(line, Rule.DISPATCH, what, fix)
    return sorted(found, key=lambda v: v.line or 0)


def _file_violations(source: Source, top_level: frozenset[str]) -> list[Violation]:
    try:
        # bytes: Python reads the file's encoding (a BOM, a coding line) as when it runs it
        tree = ast.parse(source.path.read_bytes(), filename=source.file)
    except SyntaxError as exc:
        return [Violation(source.file, exc.lineno, Rule.PARSE, "does not parse", str(exc.msg))]
    return violations(source, tree, top_level)


def find_violations(repo: Path) -> list[Violation]:
    """Every violation in the checkout at `repo`: main's files, then each plugin's."""
    main = repo / "src" / TOP
    top_level = CORE | ROOTS
    if main.is_dir():
        top_level |= {p.stem for p in main.iterdir() if p.is_dir() or p.suffix == ".py"}
    found = [v for s in _main_sources(repo) for v in _file_violations(s, top_level)]
    for folder in plugin_folders(repo):
        found += _layout(repo, folder)
        found += [v for s in _plugin_sources(repo, folder) for v in _file_violations(s, top_level)]
    return found


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "repo", nargs="?", type=Path, default=REPO, help="the checkout to read (default: this one)"
    )
    args = parser.parse_args(argv)
    if not (args.repo / "src" / TOP).is_dir():
        print(f"error: {args.repo} has no src/{TOP}/", file=sys.stderr)
        print("fix: pass the root of a toft checkout, or nothing for this one", file=sys.stderr)
        return 2
    found = find_violations(args.repo)
    for violation in found:
        print(violation)
    if not found:
        print("no import-boundary violations", file=sys.stderr)
        return 0
    count = f"{len(found)} import-boundary violation{'s' if len(found) > 1 else ''}"
    print(f"{count}; the rules: AGENTS.md, Import boundary", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
