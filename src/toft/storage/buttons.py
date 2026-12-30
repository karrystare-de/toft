"""The names in VS Code's buttons of a project (`.vscode/tasks.json`): each button that is toft's
calls a project by its scope, in its level, and where toft's home is not the default one, there.

A rename or a move of the project makes them wrong: `toft storage add shop` would say that there is
no such project, or put the package into another one that has the name by now. So `storage.rename`,
`storage.move`, `storage.restore` under another name and `storage.project_update` set the names,
and `storage.doctor` lists the buttons that go elsewhere.

A button is toft's when it says so (`toft: lint`), calls `toft` and its words are toft's own as far
as the project's name (`_own`): one with an option before the name is the owner's. All else in the
file is the owner's too, also in a button of toft's: its other words, a `presentation`, the layout.
Only the names change (`with_names`)."""

from __future__ import annotations

import copy
import json
import os
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import is_scope_name
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext, employers, read_tenants, toft_home
from toft.storage import scopes, template
from toft.storage.catalog import ScopeRow, StorageCatalog
from toft.storage.writing import is_kept_by_its_mark

LEFT = "BUTTONS_LEFT"
ELSEWHERE = "PROJECT_BUTTONS_ELSEWHERE"
LEVEL = "--tenant"
HOME = ("options", "env", "TOFT_HOME")
SAY_ITS_NAME = ("README.md", "AGENTS.md")  # toft's commands stand in them, with the name

At = tuple[str | int, ...]  # where a value of a JSON text is: its keys and indexes


@dataclass(frozen=True)
class Names:
    """What each button of a project is to name."""

    scope: str
    level: str
    home: Path


@dataclass(frozen=True)
class Named:
    """The text of a `tasks.json` with the names set, and the buttons that it set them in."""

    text: str
    labels: tuple[str, ...]


def names_of(tenant: TenantContext, scope: str) -> Names:
    return Names(scope, tenant.name, toft_home())


def with_names(text: str, names: Names) -> Named | None:
    """`text`, a `tasks.json`, with `names` in each button that is toft's own. None when toft can't
    read it: VS Code allows comments in it."""
    try:
        have = json.loads(text)
    except ValueError:
        return None
    tasks = have.get("tasks", []) if isinstance(have, dict) else None
    if not isinstance(tasks, list):
        return None
    places = spans(text)
    want = copy.deepcopy(have)
    changes: list[tuple[int, int, str]] = []
    labels = []
    for n, task in enumerate(tasks):
        own = _own(task)
        if own is None or not own.other_than(names):
            continue
        labels.append(task["label"])
        args: At = ("tasks", n, "args")
        for at, value in own.set(names):
            changes.append((*places["tasks", n, *at], json.dumps(value, ensure_ascii=False)))
            _put(want["tasks"][n], at, value)
        if own.level is None:
            (first, end), (second, _) = places[(*args, 0)], places[(*args, 1)]
            level = (json.dumps(word, ensure_ascii=False) for word in (LEVEL, names.level))
            changes.append((first, first, "".join(word + text[end:second] for word in level)))
            want["tasks"][n]["args"][:0] = [LEVEL, names.level]
    new = text
    for start, end, value in sorted(changes, reverse=True):
        new = new[:start] + value + new[end:]
    return Named(new, tuple(labels)) if json.loads(new) == want else None


def elsewhere(text: str, names: Names) -> tuple[str, ...]:
    """The buttons of the `tasks.json` `text` that are toft's own and go to another project than
    `names` says. One that names no level goes to the only tenant that there is."""
    try:
        have = json.loads(text)
    except ValueError:
        return ()
    tasks = have.get("tasks") if isinstance(have, dict) else None
    active = [r.name for r in employers(read_tenants(names.home)) if not r.archived]
    only = active[0] if len(active) == 1 else None
    found = []
    for task in tasks if isinstance(tasks, list) else ():
        own = _own(task)
        if own is not None and own.other_than(names, no_level=only):
            found.append(task["label"])
    return tuple(found)


@dataclass(frozen=True)
class _Own:
    """The names in a button of toft's own."""

    scope: str
    level: str | None  # None: it names none
    home: str | None

    def other_than(self, names: Names, no_level: str | None = None) -> bool:
        level = no_level if self.level is None else self.level
        return (self.scope, level) != (names.scope, names.level) or self._home(names) is not None

    def set(self, names: Names) -> Iterator[tuple[At, str]]:
        """Each place in the button that names something, with what it is to name."""
        first = 0 if self.level is None else 2
        yield ("args", first + 2), names.scope
        if self.level is not None:
            yield ("args", 1), names.level
        home = self._home(names)
        if home is not None:
            yield HOME, home

    def _home(self, names: Names) -> str | None:
        """The home that it is to name, when it names another one."""
        if self.home is None or _same(self.home, names.home):
            return None
        return str(names.home)


def _own(task: Any) -> _Own | None:
    """What `task`, a button, names, when it is toft's own; None for any other."""
    if not isinstance(task, dict) or task.get("command") != "toft":
        return None
    args = task.get("args")
    if not isinstance(args, list) or not all(isinstance(word, str) for word in args):
        return None
    level = args[1] if args[:1] == [LEVEL] and len(args) > 1 else None
    call = args if level is None else args[2:]
    if len(call) < 3 or call[0] != "storage" or call[1] not in template.BUTTONS:
        return None
    if not is_scope_name(call[2]):  # an option stands there, and only the CLI knows what follows it
        return None
    if task.get("label") != template.label_of(call[1]):
        return None
    home: Any = task
    for key in HOME:
        home = home.get(key) if isinstance(home, dict) else None
    return _Own(call[2], level, home if isinstance(home, str) else None)


def _same(one: str, other: Path) -> bool:
    return os.path.normcase(os.path.normpath(one)) == os.path.normcase(os.path.normpath(other))


def _put(into: Any, at: At, value: str) -> None:
    for key in at[:-1]:
        into = into[key]
    into[at[-1]] = value


# -- a change of a project's name ----------------------------------------------------------------


def renamed(
    tenant: TenantContext, row: ScopeRow, old: str, new: str, *, dry_run: bool = False
) -> tuple[dict[str, Any], tuple[Issue, ...]]:
    """What a change of the name of scope `row` from `old` to `new` adds to its answer: for a
    project, the `buttons` that it sets the names in, here, and a `note` when its README.md or
    AGENTS.md calls it by the old name in a command of toft's; those are the owner's text."""
    if row.kind != "project":
        return {}, ()
    labels, left = _set(tenant, row, names_of(tenant, new), dry_run)
    files = scopes.scoped(tenant, row, writable=False)
    report: dict[str, Any] = {"buttons": list(labels)}
    still = [name for name in SAY_ITS_NAME if _calls(files / name, old)]
    if still:
        many = len(still) > 1
        report["note"] = (
            f"{' and '.join(still)} still call{'' if many else 's'} it {old} in toft's commands: "
            f"change that to {new} there, as toft writes over none of your text"
        )
    return report, left


def _set(
    tenant: TenantContext, row: ScopeRow, names: Names, dry_run: bool
) -> tuple[tuple[str, ...], tuple[Issue, ...]]:
    path = scopes.scoped(tenant, row, writable=not dry_run) / template.TASKS_FILE
    mend = "Mend the file"
    try:
        if not path.lexists():
            return (), ()
        before = path.read_bytes()
        found = with_names(before.decode("utf-8"), names)
        if found is None:
            why = "it is not plain JSON"
            mend = f"toft reads no comments in it, though VS Code does. {mend}"
        elif found.labels and is_kept_by_its_mark(path):
            why = "it is read-only"
            mend = f'Take that mark away: attrib -r "{path.os_path_itself()}"'
        else:
            if found.labels and not dry_run:
                now = found.text.encode("utf-8")
                path.write_bytes(now)
                with StorageCatalog.for_tenant(tenant) as cat, cat.transaction():
                    cat.keep_as_made(row.id, template.TASKS_FILE, before, now)
            return found.labels, ()
    except UnicodeDecodeError:
        why = "it is not UTF-8 text"
    except HandlerError as exc:
        why = exc.message
    except OSError as exc:
        why = exc.strerror or type(exc).__name__
    return (), (
        Issue(
            LEFT,
            f"VS Code's buttons of {names.scope} still have its old name, as its "
            f"{template.TASKS_FILE} could not be changed: {why}",
            f"{mend}, then: toft storage project_update {names.scope}. Until then a button may "
            "call another project.",
            ErrorCategory.CONFLICT,
        ),
    )


def _calls(path: ScopedPath, name: str) -> bool:
    """Whether the text at `path` has a command of toft's with the scope `name`."""
    try:
        text = path.read_text()
    except (OSError, ValueError, HandlerError):  # none, or no text of a kind toft reads
        return False
    whole = rf"{re.escape(name)}(?![\w/-])"
    return re.search(rf"\btoft storage \w+ (?:[^\n`]* )?{whole}", text) is not None


# -- places in a JSON text -----------------------------------------------------------------------

WHITESPACE = " \t\r\n"


def skip(text: str, i: int) -> int:
    """The first place from `i` on that is no whitespace."""
    while i < len(text) and text[i] in WHITESPACE:
        i += 1
    return i


def spans(text: str) -> Mapping[At, tuple[int, int]]:
    """Where each value lies in the JSON `text`, which `json.loads` could read; of two with one key
    the last, as it takes that."""
    found: dict[At, tuple[int, int]] = {}
    scalar = json.JSONDecoder().raw_decode

    def value(i: int, at: At) -> int:
        start = skip(text, i)
        if text[start] not in "{[":
            end = scalar(text, start)[1]
        else:
            end = members(start, at, keyed=text[start] == "{")
        found[at] = (start, end)
        return end

    def members(i: int, at: At, *, keyed: bool) -> int:
        i, n = skip(text, i + 1), 0
        while text[i] not in "}]":
            key: str | int = n
            if keyed:
                key, i = scalar(text, i)
                i = skip(text, i) + 1  # past the colon
            i, n = skip(text, value(i, (*at, key))), n + 1
            if text[i] == ",":
                i = skip(text, i + 1)
        return i + 1

    value(0, ())
    return found
