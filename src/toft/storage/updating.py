"""Bringing a project made before the template had a part up to it (`storage.project_update`),
and the parts each project lacks, which `storage.doctor` lists (`template_gaps`).

It adds only what is missing, and never changes a line the project has: a table or key is
added after the last line of its table, or as a new table at the end of `pyproject.toml`, and
a file only where there is none. Each addition to `pyproject.toml` is read back: when the
file is laid out so that a part can't be added without changing a line (a table written
inline, or with dotted keys), the part is left for the owner to add by hand. Nothing is
committed: the owner reviews the change with `storage.git SCOPE -- diff`."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Outcome, Request
from toft.storage import scopes, template
from toft.storage.catalog import ScopeRow
from toft.storage.configs import ProjectConfig, ProjectKind
from toft.storage.projects import (
    DEBUG_PORTS,
    PROJECT_FIELD,
    PYPROJECT,
    PYTHON_FILE,
    ProjectHandler,
    buttons_template,
    known_debug_port,
    project_debug_port,
)
from toft.storage.scopes import toml_str

DEV_GROUP = "dev group"
BUILD = "build setting"
RUFF = "ruff settings"
PYTEST = "pytest settings"
TASKS = "default tasks"
TESTS = "tests"
VSCODE = "VS Code"
AGENTS = "agent files"
GITIGNORE = ".gitignore"
AGENT_FILES = ("AGENTS.md", "CLAUDE.md")
COVERAGE = "pytest-cov"  # what `--cov` in pytest's settings needs in the dev group


@dataclass(frozen=True)
class Addition:
    """One part the template has and the project lacks, and the file it goes in."""

    part: str
    file: str

    def report(self) -> dict[str, str]:
        return {"part": self.part, "file": self.file}


@dataclass
class Plan:
    """What an update adds (`added`), the new text of each file it writes (`texts`), and the
    parts it leaves for the owner to add by hand (`by_hand`)."""

    added: list[Addition] = field(default_factory=list)
    texts: dict[str, str] = field(default_factory=dict)
    by_hand: list[Addition] = field(default_factory=list)

    def parts(self) -> list[str]:
        return list(dict.fromkeys(a.part for a in [*self.added, *self.by_hand]))


# -- what is missing ---------------------------------------------------------------------------


def plan_update(tenant: TenantContext, row: ScopeRow, debug_port: int | None = None) -> Plan:
    """What `storage.project_update` would add to project `row`, read from its files now.
    `debug_port` is the project's, for the texts an update writes; a plan only read (the
    doctor's, a dry run's) leaves it out and writes no text, so its launch.json names the
    port the catalog keeps, if any, or the first a project may get."""
    files = scopes.scoped(tenant, row, writable=False)
    port = debug_port or known_debug_port(tenant, row) or DEBUG_PORTS.start
    t = buttons_template(tenant, row, _config(files), port)
    made = template.project_files(t)
    package = template.package_name(row.name)
    has_package = (files / f"src/{package}/__init__.py").is_file()
    plan = Plan()
    _pyproject(plan, files / PYPROJECT, row.name, package, has_package)
    if not (files / TESTS).lexists():
        tests = ["tests/conftest.py"] + ([f"tests/test_{package}.py"] if has_package else [])
        _add_files(plan, files, TESTS, tests, made)
    vscode = sorted(rel for rel in made if rel.startswith(".vscode/"))
    _add_files(plan, files, VSCODE, vscode, made)
    _add_files(plan, files, AGENTS, list(AGENT_FILES), made)
    local = template.local_files(t)
    if any(a.file in local for a in plan.added):
        _ignore(plan, files / GITIGNORE, sorted(local))
    return plan


def template_gaps(tenant: TenantContext, row: ScopeRow) -> list[str]:
    """The parts of the template project `row` lacks, by name: what the doctor lists."""
    return plan_update(tenant, row).parts()


def _config(files: ScopedPath) -> ProjectConfig:
    """What the project's template parts are made from: its kind and Python, as its files
    say (the defaults where they say nothing a template could use)."""
    try:
        meta = tomllib.loads(_read(files / PYPROJECT) or "")
    except tomllib.TOMLDecodeError:
        meta = {}
    toft = meta.get("tool", {}).get("toft", {}) if isinstance(meta.get("tool"), dict) else {}
    kind = toft.get("kind") if isinstance(toft, dict) else None
    python = (_read(files / PYTHON_FILE) or "").strip()
    try:
        return ProjectConfig(
            kind=ProjectKind(kind) if kind in set(ProjectKind) else ProjectKind.LIBRARY,
            python=python or "3.12",
        )
    except HandlerError:  # a .python-version a config refuses: the parts don't name it
        return ProjectConfig()


def _read(path: ScopedPath) -> str | None:
    try:
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None


def _add_files(
    plan: Plan, files: ScopedPath, part: str, rels: Sequence[str], made: Mapping[str, str]
) -> None:
    for rel in rels:
        if not (files / rel).lexists():
            plan.added.append(Addition(part, rel))
            plan.texts[rel] = made[rel]


def _ignore(plan: Plan, gitignore: ScopedPath, rels: Sequence[str]) -> None:
    """The ignore lines of the files that name this machine, at the end of `.gitignore`."""
    text = _read(gitignore) or ""
    have = {line.strip() for line in text.splitlines()}
    missing = [rel for rel in rels if rel not in have]
    if not missing:
        return
    eol = "\r\n" if "\r\n" in text else "\n"
    if text and not text.endswith("\n"):
        text += eol
    text += "".join(
        f"# this machine's own: it names the tenant or TOFT_HOME{eol}{rel}{eol}" for rel in missing
    )
    plan.added.append(Addition(VSCODE, GITIGNORE))
    plan.texts[GITIGNORE] = text


# -- pyproject.toml ------------------------------------------------------------------------------


def _pyproject(plan: Plan, path: ScopedPath, scope: str, package: str, has_package: bool) -> None:
    text = _read(path)
    if text is None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "BAD_PROJECT",
            f"{scope} has no {PYPROJECT}",
            f"Put it back from git (toft storage git {scope} -- restore {PYPROJECT}), then retry.",
        )
    try:
        meta = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "BAD_PROJECT",
            f"the project's {PYPROJECT} is not valid TOML",
            f"Fix it, then retry: toft storage project_update {scope} --dry-run.",
        ) from None
    before = text
    for part, additions in _pyproject_parts(meta, package, has_package):
        changed = _added(text, additions)
        if changed is None:
            plan.by_hand.append(Addition(part, PYPROJECT))
        else:
            text = changed
            plan.added.append(Addition(part, PYPROJECT))
    if text != before:
        plan.texts[PYPROJECT] = text


Table = tuple[tuple[str, ...], list[str]]  # a table's keys, and the lines to add to it


def _pyproject_parts(
    meta: Mapping[str, Any], package: str, has_package: bool
) -> list[tuple[str, list[Table]]]:
    """The template's parts of `pyproject.toml` that `meta` lacks, each as the lines to add
    to each of its tables."""
    tool = _table(meta, "tool")
    parts: list[tuple[str, list[Table]]] = []
    groups = meta.get("dependency-groups")
    dev = groups.get("dev") if isinstance(groups, dict) else None
    if dev is None:
        lines = ["dev = [", *(f"    {toml_str(r)}," for r in template.DEV_GROUP), "]"]
        parts.append((DEV_GROUP, [(("dependency-groups",), lines)]))
    if "build-system" not in meta:
        tables: list[Table] = [
            (
                ("build-system",),
                [
                    f"requires = [{toml_str(template.BUILD_BACKEND)}]",
                    'build-backend = "hatchling.build"',
                ],
            )  # fmt: skip
        ]
        if "hatch" not in tool and has_package:
            wheel = ("tool", "hatch", "build", "targets", "wheel")
            tables.append((wheel, [f'packages = ["src/{package}"]']))
        parts.append((BUILD, tables))
    if "ruff" not in tool:
        rules = ", ".join(toml_str(r) for r in template.RUFF_RULES)
        parts.append(
            (
                RUFF,
                [
                    (("tool", "ruff"), ["line-length = 100"]),
                    (("tool", "ruff", "lint"), [f"select = [{rules}]"]),
                ],
            )  # fmt: skip
        )
    if "pytest" not in tool:
        lines = ['testpaths = ["tests"]']
        dev_group = template.DEV_GROUP if dev is None else dev
        covered = any(str(r).lower().startswith(COVERAGE) for r in dev_group or ())
        if covered and has_package:
            lines.append(f'addopts = "--cov={package} --cov-report=term-missing"')
        parts.append((PYTEST, [(("tool", "pytest", "ini_options"), lines)]))
    tasks = _table(_table(tool, "toft"), "tasks")
    missing = {name: cmd for name, cmd in template.DEFAULT_TASKS.items() if name not in tasks}
    if missing:
        lines = [f"{name} = {toml_str(cmd)}" for name, cmd in missing.items()]
        parts.append((TASKS, [(("tool", "toft", "tasks"), lines)]))
    return parts


def _table(meta: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    found = meta.get(key, {})
    return found if isinstance(found, dict) else {}


HEADER = re.compile(r"^\s*\[(?!\[)\s*([^\[\]]+?)\s*\]\s*(#.*)?$")
ANY_HEADER = re.compile(r"^\s*\[")


def _added(text: str, tables: Sequence[Table]) -> str | None:
    """`text` with each table's lines added, at the end of the table where it has one, as a
    new table at the end otherwise; None when the result does not read back as `text` with
    just those keys added (the table is inline, dotted or split)."""
    eol = "\r\n" if "\r\n" in text else "\n"
    new = text
    for keys, lines in tables:
        new = _add_to_table(new, keys, lines, eol)
    expected = tomllib.loads(text)
    for keys, lines in tables:
        _merge(expected, keys, tomllib.loads("\n".join(lines)))
    try:
        return new if tomllib.loads(new) == expected else None
    except tomllib.TOMLDecodeError:
        return None


def _add_to_table(text: str, keys: tuple[str, ...], lines: Sequence[str], eol: str) -> str:
    rows = text.splitlines(keepends=True)
    start = next((i for i, row in enumerate(rows) if _header(row) == keys), None)
    block = "".join(line + eol for line in lines)
    if start is None:
        if rows and not rows[-1].endswith(("\n", "\r")):
            rows[-1] += eol
        lead = eol if rows and rows[-1].strip() else ""
        return "".join(rows) + lead + f"[{'.'.join(keys)}]{eol}" + block
    end = next((i for i in range(start + 1, len(rows)) if ANY_HEADER.match(rows[i])), len(rows))
    last = max((i for i in range(start, end) if rows[i].strip()), default=start)
    if not rows[last].endswith(("\n", "\r")):
        rows[last] += eol
    return "".join(rows[: last + 1]) + block + "".join(rows[last + 1 :])


def _header(row: str) -> tuple[str, ...] | None:
    found = HEADER.match(row.rstrip("\r\n"))
    if found is None:
        return None
    return tuple(part.strip().strip("\"'") for part in found[1].split("."))


def _merge(into: dict[str, Any], keys: tuple[str, ...], values: Mapping[str, Any]) -> None:
    for key in keys:
        into = into.setdefault(key, {})
    into.update(values)


# -- the operation -------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class UpdateParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    dry_run: bool = field(
        default=False, metadata={"help": "List what it would add, and write nothing."}
    )


class ProjectUpdate(ProjectHandler):
    """Add the template's parts the project lacks, never changing a line it has.

    The build setting, the dev group, the ruff and pytest settings, the default tasks,
    tests/, .vscode/ and the agent files. It commits nothing; --dry-run lists what it would
    add."""

    name = "storage.project_update"
    params_cls = UpdateParams
    history_keys = ("added", "by_hand", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p: UpdateParams = request.params
        row = self.project(p.scope)
        if not p.dry_run:
            self.refuse_changes()
        plan = plan_update(
            self.tenant, row, None if p.dry_run else project_debug_port(self.tenant, row)
        )
        if not p.dry_run:
            files = scopes.scoped(self.tenant, row, writable=True)
            for rel, text in plan.texts.items():
                target = files / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(text.encode("utf-8"))
        report: dict[str, Any] = {
            "scope": row.name,
            "dry_run": p.dry_run,
            "added": [a.report() for a in plan.added],
            "by_hand": [a.report() for a in plan.by_hand],
        }
        if plan.added and not p.dry_run:
            report["review"] = f"Review it, then commit it: toft storage git {row.name} -- diff"
        return Outcome(report=report, warnings=tuple(self.by_hand(row.name, plan)))

    def by_hand(self, scope: str, plan: Plan) -> list[Issue]:
        return [
            Issue(
                "UPDATE_BY_HAND",
                f"the {a.part} of the template can't be added to {scope}'s {a.file} without "
                "changing a line of it",
                "Add it by hand, as a new project has it (toft storage create NAME --kind "
                "project makes one to copy from); its table is written inline or with "
                "dotted keys.",
                ErrorCategory.INVALID_INPUT,
            )
            for a in plan.by_hand
        ]


HANDLERS = (ProjectUpdate,)
