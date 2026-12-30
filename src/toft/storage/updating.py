"""Bringing a project made before the template had a part up to it (`storage.project_update`),
and the parts each project lacks, which `storage.doctor` lists (`template_gaps`).

It adds only what is missing, and never changes a line the project has, but the names in VS
Code's buttons that are toft's own (`toft.storage.buttons`): a table or key is
added after the last line of its table, or as a new table at the end of `pyproject.toml`; an
entry of VS Code's `launch.json` or `tasks.json` after the last of its array; and a file only
where there is none. What it adds is the template's own text (`template.project_files`). Each
addition is read back: when a file is laid out so that a part can't be added without
changing a line (a table written inline, or with dotted keys), the part is left for the
owner to add by hand. A VS Code file toft can't read (VS Code allows comments) is refused.
Nothing is committed: the owner reviews the change with `storage.git SCOPE -- diff`."""

from __future__ import annotations

import copy
import json
import re
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import finishes
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Outcome, Request
from toft.storage import buttons, env_files, scopes, template
from toft.storage.catalog import ScopeRow
from toft.storage.configs import ProjectConfig, ProjectKind
from toft.storage.env_files import EnvFiles
from toft.storage.projects import (
    DEBUG_PORTS,
    MARK,
    PROJECT_FIELD,
    PYPROJECT,
    PYTHON_FILE,
    ProjectHandler,
    buttons_template,
    known_debug_port,
    no_pyproject,
    project_debug_port,
    project_kind,
    read_pyproject,
    read_text,
    what_is_there,
    without_mark,
)
from toft.storage.writing import is_kept_by_its_mark, read_only_error


class Part(StrEnum):
    """A part of the template a project may lack, by the name the doctor lists."""

    DEV_GROUP = "dev group"
    BUILD = "build setting"
    RUFF = "ruff settings"
    PYTEST = "pytest settings"
    TASKS = "default tasks"
    TESTS = "tests"
    VSCODE = "VS Code"
    AGENTS = "agent files"
    ENV = ".env ignore lines"


TESTS = "tests"
GITIGNORE = ".gitignore"
# what an update adds to a VS Code file there is: each array's entries by the key naming one
MERGED = {
    ".vscode/launch.json": (("configurations", "name"),),
    ".vscode/tasks.json": (("tasks", "label"), ("inputs", "id")),
}
AGENT_FILES = ("AGENTS.md", "CLAUDE.md")
COVERAGE = "pytest-cov"  # what `--cov` in pytest's settings needs in the dev group


@dataclass(frozen=True)
class Addition:
    """One part the template has and the project lacks, and the file it goes in."""

    part: Part
    file: str

    def report(self) -> dict[str, str]:
        return {"part": self.part, "file": self.file}


@dataclass(frozen=True)
class LeftOut:
    """One part the template has and the project keeps its own way in, and why toft adds none."""

    part: Part
    why: str

    def report(self) -> dict[str, str]:
        return {"part": self.part, "why": self.why}


@dataclass
class Plan:
    """What an update adds (`added`), the new text of each file it writes (`texts`), the
    parts it leaves for the owner to add by hand (`by_hand`), the VS Code files it can't
    read (`unreadable`), which refuse the update, and the parts that the project has in its own
    way, so that the template's would switch off what it says (`left_out`): no gaps of it."""

    added: list[Addition] = field(default_factory=list)
    texts: dict[str, str] = field(default_factory=dict)
    by_hand: list[Addition] = field(default_factory=list)
    unreadable: list[Addition] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)
    buttons: list[str] = field(default_factory=list)  # that it sets the names in
    elsewhere: list[str] = field(default_factory=list)  # of these, those that go to another project

    def parts(self) -> list[str]:
        every = [*self.added, *self.by_hand, *self.unreadable]
        return list(dict.fromkeys(str(a.part) for a in every))


# -- what is missing ---------------------------------------------------------------------------


def plan_update(
    tenant: TenantContext,
    row: ScopeRow,
    debug_port: int | None = None,
    *,
    env_found: EnvFiles | None = None,
) -> Plan:
    """What `storage.project_update` would add to project `row`, read from its files now.
    `env_found`: what git said of its `.env` files; without it no git is asked what it ignores.
    `debug_port` is the project's, for the texts an update writes; a plan only read (the
    doctor's, a dry run's) leaves it out and writes no text, so its launch.json names the
    port the catalog keeps, if any, or the first a project may get."""
    files = scopes.scoped(tenant, row, writable=False)
    port = debug_port or known_debug_port(tenant, row) or DEBUG_PORTS.start
    t = buttons_template(tenant, row, _config(files, row.name), port)
    package = template.package_name(row.name)
    has_package = (files / f"src/{package}/__init__.py").is_file()
    there = what_is_there(tenant, row)
    if there is None:
        raise scopes.folder_missing(row.name)
    if there.meta is None:
        raise no_pyproject(row.name)
    t = there.fitted(t)
    made = template.project_files(t)
    plan = Plan()
    _pyproject(plan, files / PYPROJECT, row.name, made[PYPROJECT], t)
    if not (files / TESTS).lexists():
        tests = ["tests/conftest.py"] + ([f"tests/test_{package}.py"] if has_package else [])
        _add_files(plan, files, Part.TESTS, tests, made)
    for rel in sorted(rel for rel in made if rel.startswith(".vscode/")):
        if rel in MERGED and (files / rel).lexists():
            names = buttons.names_of(tenant, row.name) if rel == template.TASKS_FILE else None
            _merge_json(plan, files / rel, made[rel], MERGED[rel], names)
        else:
            _add_files(plan, files, Part.VSCODE, [rel], made)
    _add_files(plan, files, Part.AGENTS, list(AGENT_FILES), made)
    try:
        ignore = read_text(files / GITIGNORE) or ""
    except HandlerError:  # not UTF-8, nor for git
        plan.by_hand.append(Addition(Part.ENV, GITIGNORE))
        return plan
    if plan.texts.keys() & template.LOCAL_FILES:
        lines = [(template.LOCAL, rel) for rel in sorted(template.LOCAL_FILES)]
        _ignore(plan, Part.VSCODE, ignore, lines, first=False)
    env_lines = env_files.lacking(tenant, row, ignore, env_found)
    if env_lines:
        why = "# settings and secrets: git never has them"
        given = [(why if n == 0 else None, line) for n, line in enumerate(env_lines)]
        _ignore(plan, Part.ENV, plan.texts.get(GITIGNORE, ignore), given, first=True)
    return plan


def template_gaps(tenant: TenantContext, row: ScopeRow, debug_port: int | None = None) -> list[str]:
    """The parts of the template project `row` lacks, by name: what the doctor lists.
    `debug_port`: its own, for one who has it already."""
    return plan_update(tenant, row, debug_port).parts()


def _config(files: ScopedPath, scope: str) -> ProjectConfig:
    """What the project's template parts are made from: its kind and Python, as its files
    say (`ProjectConfig`'s defaults where they say nothing a template could use)."""
    meta = read_pyproject(files / PYPROJECT, _then(scope)) or {}
    kind = project_kind(meta)
    python = (read_text(files / PYTHON_FILE) or "").strip()
    try:
        return ProjectConfig(
            kind=ProjectKind(kind) if kind else ProjectKind.LIBRARY,
            **({"python": python} if python else {}),
        )
    except HandlerError:  # a .python-version a config refuses: the parts don't name it
        return ProjectConfig()


def _then(scope: str) -> str:
    return f"Then retry: toft storage project_update {scope} --dry-run."


def _add_files(
    plan: Plan, files: ScopedPath, part: Part, rels: Sequence[str], made: Mapping[str, str]
) -> None:
    for rel in rels:
        if not (files / rel).lexists():
            plan.added.append(Addition(part, rel))
            plan.texts[rel] = made[rel]


def _ignore(
    plan: Plan, part: Part, text: str, lines: Sequence[tuple[str | None, str]], *, first: bool
) -> None:
    """The ignore `lines` of `part`, each with the comment that goes above it, in `text`, the
    project's `.gitignore`; one that is there already isn't added again. `first`: before the owner's
    rules, so that each of theirs stands; otherwise at the end, where no other undoes them."""
    have = {line.strip() for line in text.splitlines()}
    missing = [(why, line) for why, line in lines if line not in have]
    if not missing:
        return
    eol = "\r\n" if "\r\n" in text else "\n"
    block = "".join((f"{why}{eol}" if why else "") + line + eol for why, line in missing)
    if first:
        head, rest = _headed(text)
        block += eol if rest.partition("\n")[0].strip() else ""
        text = head + block + rest
    else:
        text += eol if text and not text.endswith("\n") else ""
        text += block
    plan.added.append(Addition(part, GITIGNORE))
    plan.texts[GITIGNORE] = text


# a byte order mark, and the comment that a blank line parts from the first rule: of the whole file
_HEAD = re.compile(rf"\A{MARK}?(?:(?:#[^\n]*\n)+[ \t\r]*\n)?")


def _headed(text: str) -> tuple[str, str]:
    """`text`, a `.gitignore`, as what heads it and the rest, where its rules begin."""
    end = _HEAD.match(text).end()  # type: ignore[union-attr]  # it fits the empty text too
    return text[:end], text[end:]


# -- pyproject.toml ------------------------------------------------------------------------------


def _pyproject(plan: Plan, path: ScopedPath, scope: str, made: str, t: template.Template) -> None:
    """The parts of the template's `pyproject.toml` (`made`, of `t`) the project's lacks."""
    meta = read_pyproject(path, _then(scope))
    text = read_text(path)
    if meta is None or text is None:
        raise no_pyproject(scope)
    text = before = without_mark(text)
    plan.left_out += _left_out(meta, t)
    left = {one.part for one in plan.left_out}
    for part, additions in _pyproject_parts(meta, template_tables(made), t):
        if part in left:
            continue
        changed = _added(text, additions)
        if changed is None:
            plan.by_hand.append(Addition(part, PYPROJECT))
        else:
            text = changed
            plan.added.append(Addition(part, PYPROJECT))
    if text != before:  # without a byte order mark, which the build that it now has can't read
        plan.texts[PYPROJECT] = text


Table = tuple[tuple[str, ...], list[str]]  # a table's keys, and the lines to add to it
WHEEL = ("tool", "hatch", "build", "targets", "wheel")
PYTEST_OPTIONS = ("tool", "pytest", "ini_options")
TOFT_TASKS = ("tool", "toft", "tasks")


def template_tables(text: str) -> dict[tuple[str, ...], list[str]]:
    """The lines of each table of the template's `pyproject.toml`, by its keys."""
    tables: dict[tuple[str, ...], list[str]] = {}
    current: list[str] | None = None
    for row in text.splitlines():
        keys = _header(row)
        if keys is not None:
            current = tables.setdefault(keys, [])
        elif current is not None and row.strip():
            current.append(row)
    return tables


def _left_out(meta: Mapping[str, Any], t: template.Template) -> list[LeftOut]:
    """The parts that `meta` lacks and the project has in its own way: a table of the template's
    would switch off, without a word, what another file says (`own_settings`)."""
    tool = _table(meta, "tool")
    left = []
    if "build-system" not in meta and t.settings.build is not None and not t.settings.hatch:
        left.append(LeftOut(Part.BUILD, _says(t.settings.build, "it is built")))
    if "ruff" not in tool and t.settings.ruff is not None:
        left.append(LeftOut(Part.RUFF, _says(t.settings.ruff, "ruff checks it")))
    if "pytest" not in tool and t.settings.pytest is not None:
        left.append(LeftOut(Part.PYTEST, _says(t.settings.pytest, "it is tested")))
    elif "pytest" not in tool and t.taken_over:
        left.append(LeftOut(Part.PYTEST, "its tests run as they did before toft came"))
    return left


def _says(where: str, what: str) -> str:
    return f"{where} says how {what}"


def _pyproject_parts(
    meta: Mapping[str, Any], tables: Mapping[tuple[str, ...], list[str]], t: template.Template
) -> list[tuple[Part, list[Table]]]:
    """The template's parts of `pyproject.toml` (its `tables`, made of `t`) that `meta` lacks, each
    as the lines to add to each of its tables."""

    def lines(keys: tuple[str, ...], keep: Callable[[str], bool] = lambda key: True) -> Table:
        return keys, [line for line in tables.get(keys, ()) if keep(line.split("=", 1)[0].strip())]

    tool = _table(meta, "tool")
    parts: list[tuple[Part, list[Table]]] = []
    groups = _table(meta, "dependency-groups")
    dev = groups.get("dev")
    if dev is None:
        parts.append((Part.DEV_GROUP, [lines(("dependency-groups",))]))
    if "build-system" not in meta and (t.code or t.settings.hatch):  # as the template has it
        parts.append((Part.BUILD, [lines(keys) for keys in (("build-system",), WHEEL)
                                   if keys in tables]))  # fmt: skip
    if "ruff" not in tool:
        parts.append((Part.RUFF, [lines(("tool", "ruff")), lines(("tool", "ruff", "lint"))]))
    if "pytest" not in tool:
        dev_group = template.DEV_GROUP if dev is None else dev if isinstance(dev, list) else ()
        covered = any(str(r).lower().startswith(COVERAGE) for r in dev_group)
        options = lines(PYTEST_OPTIONS, lambda key: covered or key != "addopts")
        if options[1]:
            parts.append((Part.PYTEST, [options]))
    tasks = _table(_table(tool, "toft"), "tasks")
    missing = lines(TOFT_TASKS, lambda key: key not in tasks)
    if missing[1]:
        parts.append((Part.TASKS, [missing]))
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


# -- VS Code's launch.json and tasks.json -------------------------------------------------------


def _merge_json(
    plan: Plan,
    path: ScopedPath,
    made: str,
    arrays: Sequence[tuple[str, str]],
    names: buttons.Names | None,
) -> None:
    """The entries of the template's file (`made`) that the project's lacks, by the key that
    names one in each of its `arrays`, added after the last entry of each: every entry it has
    stays as it is, but for the `names` in toft's own buttons. A file toft can't read as plain
    JSON is `unreadable`; one whose layout hides where an entry goes is left by hand."""
    try:
        text = read_text(path) or ""
        have = json.loads(text)
    except (ValueError, HandlerError):
        have = None
    if not isinstance(have, dict):
        plan.unreadable.append(Addition(Part.VSCODE, path.relative))
        return
    set_ = None if names is None else buttons.with_names(text, names)
    if names is not None and set_ is not None and set_.labels:
        plan.buttons = list(set_.labels)
        plan.elsewhere = list(buttons.elsewhere(text, names))
        plan.texts[path.relative] = text = set_.text
        have = json.loads(text)
    want = json.loads(made)
    expected, new = copy.deepcopy(have), text
    for array, key in arrays:
        there = have.get(array, [])
        if not isinstance(there, list):
            plan.by_hand.append(Addition(Part.VSCODE, path.relative))
            return
        names = {e.get(key) for e in there if isinstance(e, dict)}
        missing = [e for e in want.get(array, []) if e.get(key) not in names]
        if not missing:
            continue
        expected[array] = [*there, *missing]
        new = _appended(new, array, missing) if array in have else _member(new, array, missing)
    if new == text:
        return
    try:
        same = json.loads(new) == expected
    except ValueError:
        same = False
    if not same:
        plan.by_hand.append(Addition(Part.VSCODE, path.relative))
        return
    plan.added.append(Addition(Part.VSCODE, path.relative))
    plan.texts[path.relative] = new


def _indent_of(text: str, i: int) -> str:
    """The whitespace that starts the line holding `text[i]`."""
    line = text.rfind("\n", 0, i) + 1
    return text[line : _skip_spaces(text, line)]


def _skip_spaces(text: str, i: int) -> int:
    while i < len(text) and text[i] in " \t":
        i += 1
    return i


def _dumped(value: Any, indent: str, unit: str, eol: str) -> str:
    return json.dumps(value, indent=unit, ensure_ascii=False).replace("\n", eol + indent)


def _eol(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _appended(text: str, array: str, entries: Sequence[Any]) -> str:
    """`text` with `entries` after the last entry of its top-level array `array`, each on
    lines of its own, indented as the entries there are."""
    start, end = buttons.spans(text)[(array,)]
    eol, outer = _eol(text), _indent_of(text, start)
    inner = text[start + 1 : end - 1]
    body = inner.rstrip()
    if body.strip():
        indent = _indent_of(text, start + 1 + len(inner) - len(inner.lstrip()))
        tail, comma = inner[len(body) :], ","
    else:
        indent, tail, comma, body = outer + "  ", eol + outer, "", ""
    unit = indent[len(outer) :] if indent.startswith(outer) and indent != outer else "  "
    added = ",".join(eol + indent + _dumped(e, indent, unit, eol) for e in entries)
    return text[: start + 1] + body + comma + added + tail + text[end - 1 :]


def _member(text: str, array: str, entries: Sequence[Any]) -> str:
    """`text` with a new top-level member `array` holding `entries`, after its last one."""
    close = text.rstrip().rfind("}")
    body = text[:close].rstrip()
    eol = _eol(text)
    indent = _indent_of(text, buttons.skip(text, buttons.skip(text, 0) + 1)) or "  "
    value = _dumped(list(entries), indent, indent, eol)
    comma = "" if body.endswith("{") else ","  # an object with no member yet takes none
    return f"{body}{comma}{eol}{indent}{json.dumps(array)}: {value}{eol}{text[close:]}"


# -- the operation -------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class UpdateParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    dry_run: bool = field(
        default=False, metadata={"help": "List what it would add, and write nothing."}
    )


def unreadable(scope: str, rel: str) -> HandlerError:
    """BAD_PROJECT: toft reads VS Code's `rel` as plain JSON, and it is not."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "BAD_PROJECT",
        f"the project's {rel} is not plain JSON, so toft can't add to it",
        "VS Code allows comments and trailing commas there; toft does not. Remove them, or "
        f'add by hand what the template has: the "{template.ATTACH}" configuration in '
        'launch.json, the "toft: debug" button and its "task" input in tasks.json (toft '
        "storage create NAME --kind project makes a project to copy them from). Then retry: "
        f"toft storage project_update {scope}.",
    )


def _held(exc: OSError, rel: str, written: Sequence[str]) -> HandlerError | None:
    """RESOURCE_BUSY for the file `rel` that another program has open, with the ones that are
    `written` by then: they stay, and the next update goes on from there."""
    busy = scopes.busy_error(exc, rel)
    if busy is not None and written:
        there = ", ".join(written)
        busy.hint = (
            f"{scopes.CLOSE_HINT}, then run it again: it has changed {there} already, and does the "
            "rest then."
        )
    return busy


@finishes
def _write(files: ScopedPath, texts: Mapping[str, str]) -> None:
    """Each text into its file of the project. A Ctrl-C waits for the last: of the files of tests/
    the next update adds none, once there is one."""
    written: list[str] = []
    for rel, text in texts.items():
        target = files / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.write_bytes(text.encode("utf-8"))
        except OSError as exc:
            if (busy := _held(exc, rel, written)) is None:
                raise
            raise busy from exc
        written.append(rel)


class ProjectUpdate(ProjectHandler):
    """Add the template's parts the project lacks, and set the project's name in its buttons.

    The build setting, the dev group, the ruff and pytest settings, the default tasks,
    tests/, .vscode/, the agent files and the lines that keep .env files out of git. It changes
    no line the project has, but for the names in the buttons of VS Code that are toft's own
    (`toft: lint`): those call this project from then on, in its level. It commits nothing;
    --dry-run lists what it would do."""

    name = "storage.project_update"
    full_help = True
    params_cls = UpdateParams
    history_keys = ("added", "by_hand", "buttons", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p: UpdateParams = request.params
        row = self.project(p.scope)
        if not p.dry_run:
            self.refuse_changes()
        env_found, unsaid = env_files.asked(self.tenant, row)
        port = None if p.dry_run else project_debug_port(self.tenant, row)
        plan = plan_update(self.tenant, row, port, env_found=env_found)
        if plan.unreadable:
            raise unreadable(row.name, plan.unreadable[0].file)
        files = scopes.scoped(self.tenant, row, writable=not p.dry_run)
        for rel in plan.texts:  # all of them before the first is written
            if is_kept_by_its_mark(files / rel):
                raise read_only_error([files / rel], one_of_many=True)
        if not p.dry_run:
            _write(files, plan.texts)
        report: dict[str, Any] = {
            "scope": row.name,
            "dry_run": p.dry_run,
            "added": [a.report() for a in plan.added],
            "by_hand": [a.report() for a in plan.by_hand],
            "left_out": [one.report() for one in plan.left_out],
            "buttons": plan.buttons,
        }
        if plan.texts and not p.dry_run:
            report["review"] = f"Review it, then commit it: toft storage git {row.name} -- diff"
        warnings = (
            *self.by_hand(row.name, plan),
            *self.env_files(row, env_found, plan, p),
            *unsaid,
        )
        return Outcome(report=report, warnings=warnings)

    def env_files(
        self, row: ScopeRow, found: EnvFiles, plan: Plan, p: UpdateParams
    ) -> tuple[Issue, ...]:
        """The `.env` files that git has, or would still take after this update."""
        if any(a.part is Part.ENV for a in plan.added):  # its lines are there, or would be
            found = replace(found, open=()) if p.dry_run else env_files.asked(self.tenant, row)[0]
        return env_files.issues(row, found)

    def by_hand(self, scope: str, plan: Plan) -> list[Issue]:
        return [
            env_files.unreadable_ignore(scope)
            if a.part is Part.ENV
            else Issue(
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
