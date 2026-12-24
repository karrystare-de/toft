"""Screen 33, Storage, Doctor and backups: a level's scopes with what each takes, one scope with
its folders and files, what the level's storage takes in all, what Doctor finds, each finding
with the commands that fix it, and the level's backups.

Everything here is read through storage, with recording off, so looking is no run; and storage
refuses every path that leaves a scope, whatever a page asks. The sizes are counted beside the
page (`console/sizes.py`), and Doctor runs beside it (`console/doctors.py`) when the owner asks:
each doctor is a recorded run, as `toft doctor` makes it.

A backup is made, restored and deleted in the operations' own forms (`screens/commands.py`).

From a tenant, personal's scopes show beside its own, to read."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from toft.cli.doctor import issues, state
from toft.console.levels import bug
from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.commands import ONCE_MAX, redacted, why_not
from toft.console.screens.fields import invalid
from toft.console.screens.fixes import Fix, fixes_in
from toft.console.sizes import Known, shown
from toft.contracts import ExecutionResult, Issue
from toft.core.errors import HandlerError
from toft.core.personal import PERSONAL
from toft.core.redact import redact
from toft.dispatch import OperationInfo
from toft.session import operations

OF_PERSONAL = f"{PERSONAL}:"  # before the name of personal's scope, from a tenant
SHOWN = 100  # findings of one doctor in an answer
FILES = 200  # entries of a folder in an answer, unless the page asks for more

# -- scopes and what they take ---------------------------------------------------------------------


def scopes(asked: Asked) -> Report:
    """Every scope of the level, and personal's beside a tenant's, each with what is known of its
    size; and the trash. A size that nobody counted yet is started on, and comes later."""
    own = _all(asked.read)
    others = [] if asked.level == PERSONAL else _of_personal(asked)
    known = asked.sizes.of(asked.level, _names(own))
    of_personal = asked.sizes.of(PERSONAL, _names(others), whole=False)
    return {
        "scopes": _sized(own, known),
        "personal": _sized(others, of_personal),
        "trash": _trash(asked),
        "left": known.left + of_personal.left,
    }


def _all(read: Any) -> list[Report]:
    """A level's scopes, its temp scopes last: `storage.list` lists those only by their kind."""
    return [*read("storage.list")["scopes"], *read("storage.list", kind="temp")["scopes"]]


def _names(rows: Sequence[Report]) -> dict[str, str]:
    return {row["id"]: row["name"] for row in rows}


def _sized(rows: Sequence[Report], known: Known) -> list[Report]:
    return [{**row, **shown(known.sizes.get(row["id"]))} for row in rows]


def _of_personal(asked: Asked) -> list[Report]:
    """Personal's scopes, from a tenant; none, with a warning, when they can't be read."""
    try:
        return asked.personal("storage.list")["scopes"]
    except HandlerError as exc:  # its catalog is older than this toft, say
        asked.warnings.append(Issue.from_error(exc))
        return []


def _trash(asked: Asked) -> Report:
    """How much the trash takes; what is in it is `storage.trash_list`'s to say."""
    items = asked.read("storage.trash_list")["trash"]  # the oldest first
    taken = sum(item["bytes"] for item in items)
    return {
        "entries": len(items),
        "bytes": taken,
        "oldest": items[0]["deleted_at"] if items else None,
    }


def count_again(asked: Action) -> Report:
    """Count the sizes that show here again: every scope's, or that of one (`scope`)."""
    name, again = asked.given.get("scope"), asked.sizes.again
    if name is not None:
        read, level, own = _reached(asked, str(name))
        row = read("storage.show", scope=own)
        return {"left": again(level, _names([row]), whole=False).left}
    left = again(asked.level, _names(_all(asked.read))).left
    if asked.level != PERSONAL:
        left += again(PERSONAL, _names(_of_personal(asked)), whole=False).left
    return {"left": left}


def used(asked: Asked) -> Report:
    """What Global shows of a level: how many scopes and how many bytes, never a name."""
    rows = _all(asked.read)
    known = asked.sizes.of(asked.level, _names(rows))
    taken = sum(size.bytes or 0 for size in known.sizes.values())
    return {"scopes": len(rows), "bytes": taken + _trash(asked)["bytes"], "left": known.left}


# -- one scope -------------------------------------------------------------------------------------


def _reached(asked: Asked, name: str) -> tuple[Any, str, str]:
    """How the scope that a page calls `name` is read, the level it is of, and its name there."""
    if asked.level != PERSONAL and name.startswith(OF_PERSONAL):
        return asked.personal, PERSONAL, name.removeprefix(OF_PERSONAL)
    return asked.read, asked.level, name


def scope(asked: Asked) -> Report:
    """One scope, with what is known of its size. Where its folder is stays out."""
    read, level, name = _reached(asked, asked.path["scope"])
    row = read("storage.show", scope=name)
    known = asked.sizes.of(level, {row["id"]: row["name"]}, whole=False)
    kept = {key: value for key, value in row.items() if key not in ("path", "snapshot")}
    return {"scope": {**kept, **shown(known.sizes.get(row["id"]))}, "level": level,
            "left": known.left}  # fmt: skip


def files(asked: Asked) -> Report:
    """What is in a folder of the scope, its first `limit` entries."""
    read, _, name = _reached(asked, asked.path["scope"])
    return read("storage.browse", scope=name, **{"limit": FILES, **asked.given})


# -- Doctor ----------------------------------------------------------------------------------------


def doctor(asked: Asked) -> Report:
    """What the last look found, and how it goes while it runs: a doctor that has not ended has
    what it found the time before. `look` is None until the owner asks for one."""
    look = asked.looked()
    if look is None:
        return {"look": None}
    doctors = []
    for name in look.names:
        said = look.said.get(name)
        if said is None:
            taking = look.taking(name)
            doing = "waiting" if taking is None else "running"
            old = {"issues": [], "more": 0, **look.before.get(name, {})}
            said = {**old, "state": doing, "seconds": round(taking or 0)}
        doctors.append({"operation": name, "seconds": None, **said})
    return {"look": {"at": look.at, "going": look.going, "doctors": doctors}}


def examine(asked: Action) -> Report:
    """Run every doctor, once: the same `once` again, or while one runs, starts nothing more."""
    once = asked.given.get("once")
    if not (isinstance(once, str) and 0 < len(once) <= ONCE_MAX):
        raise invalid("a look of Doctor needs `once`", "Reload the page.")
    ops, level, environment = operations(), asked.level, asked.environment

    def tell(result: ExecutionResult) -> Report:
        return _told(result, ops, level, environment)

    asked.look(ops, once, tell)
    return doctor(asked)


def _told(
    result: ExecutionResult, ops: Sequence[OperationInfo], level: str, environment: str | None
) -> Report:
    """What a doctor said, as `toft doctor` says it, each issue with its commands. An issue
    whose commands can't be read stays, without them: its hint says them too, and a note tells
    of the bug."""
    every = issues(result)
    said: list[Report] = []
    wrong: Exception | None = None
    for kind, issue in every[:SHOWN]:
        fixes: list[Fix] = []
        try:
            fixes = fixes_in(issue.hint or "", ops, level, environment)
        except Exception as exc:  # a boundary: no finding is lost to its fix
            wrong = exc
        said.append(
            {
                "kind": kind,
                "code": issue.code,
                "message": redact(issue.message),
                "hint": redact(issue.hint or ""),
                "fixes": [_fix(fix, ops) for fix in fixes if redact(fix.command) == fix.command],
            }
        )
    if wrong is not None:
        broken = bug(wrong)
        said.append({"kind": "note", "code": broken.code, "message": broken.message,
                     "hint": broken.hint, "fixes": []})  # fmt: skip
    return {"state": state(result), "issues": said, "more": max(0, len(every) - SHOWN)}


def _fix(fix: Fix, ops: Sequence[OperationInfo]) -> Mapping[str, Any]:
    """A command to copy; with `values`, one that the console can run, in its form."""
    info = next((op for op in ops if op.name == fix.operation), None)
    runs = info is not None and info.needs_tenant and why_not(info) is None and not fix.only_answers
    return {
        "command": fix.command,
        "operation": fix.operation if runs else None,
        "level": fix.level,
        "values": redacted(fix.values) if runs else None,
        "fill": list(fix.fill),
        "only_answers": fix.only_answers,
        "changes": fix.changes,
        "folder": fix.in_folder,
        "checkout": fix.in_checkout,
    }


# -- backups ---------------------------------------------------------------------------------------


def backups(asked: Asked) -> Report:
    """The level's backups, the newest first, where they go, and how many prune keeps."""
    return asked.read("backup.list")


ROUTES = (
    Route("GET", "storage/scopes", scopes),
    Route("GET", "storage/scopes/{scope}", scope),
    Route("GET", "storage/scopes/{scope}/files", files, takes=("dir", "name", "limit")),
    Route("GET", "storage/used", used, opens=False),
    Route("POST", "storage/sizes", count_again, takes=("scope",)),
    Route("GET", "storage/doctor", doctor),
    Route("POST", "storage/doctor", examine, takes=("once",)),
    Route("GET", "storage/backups", backups),
)
