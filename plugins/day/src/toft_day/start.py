"""The part `start` of a tenant's day, the card "Start here": the four things that make a new tenant
ready for work, and which of them are there.

**A line is there by what the level has, and never by what was pressed.** Each asks the module whose
it is, by a read that leaves no run and makes no catalog:

- `profile`: an active profile (`vault.overview`). One without its secret, or whose last test
  failed, is there and says so: it was added, and what it lacks is one press away.
- `lake`: a scope of that kind that is not archived (`storage.list`).
- `personal`: an active copy that Use here made of something of personal's (`artifacts.copies`).
  What was only started from personal's, or links to it, is none.
- `backup`: a whole backup of this level (`backup.list`). Not one that lacks a file, not what a
  restore set aside, not one of another level or of a level of that name elsewhere: with none of
  those is the level safe.

**What can't be read is neither there nor missing** (`not_known`, with why), and the part is not
whole then. So the card stays: it goes only when all are known to be there.

It is in no day unless it is asked for by its name: the level is ready after its first hours."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import from_tenant
from toft.core.shell import word
from toft.dispatch.handler import without_child_run
from toft_day.asked import Asked, Report, local_time

NAMED = 2  # names that a line says; `total` counts the rest
# what the list of backups warns of beside what it could not read
NOT_OF_THE_LIST = ("RESTORE_UNFINISHED",)


class State(StrEnum):
    THERE = "there"
    MISSING = "missing"
    NOT_KNOWN = "not_known"


@dataclass(frozen=True, kw_only=True)
class Found:
    """What there is of a line: the first `NAMED` names, or a backup's moment and size; none when
    `total` is 0. `type`: the first one's, where they are of several. `note`: what to say of it."""

    total: int
    names: tuple[str, ...] = ()
    type: str | None = None
    note: str | None = None
    at: str | None = None
    size: str | None = None

    @property
    def said(self) -> str:
        """It as a terminal says it."""
        parts = list(self.names)
        if self.total > len(parts) > 0:
            parts.append(f"and {self.total - len(parts)} more")
        if self.at is not None:
            parts += [local_time(self.at)[:-3], str(self.size)]
        return ", ".join([*parts, *([self.note] if self.note else [])])


type Read = Callable[..., Mapping[str, Any]]  # the report of another module's read


def _profile(read: Read) -> Found:
    every = read("vault.overview")["profiles"]
    active = [one for one in every if one["archived_at"] is None]
    return Found(total=len(active), names=tuple(_profile_name(one) for one in active[:NAMED]))


def _profile_name(one: Mapping[str, Any]) -> str:
    test = one["last_test"]
    lacks = {"not_set": "no secret yet", "gone": "its secret is gone"}.get(one["secret"])
    if lacks is None and test is not None and test["status"] == "failed" and not one["changed"]:
        lacks = "its last test failed"
    said = (one["platform"], one["environment"], lacks)
    return f"{one['name']} ({', '.join(filter(None, said))})"


def _lake(read: Read) -> Found:
    every = read("storage.list", kind="lake")["scopes"]
    lakes = [one for one in every if one["status"] != "archived"]
    names = tuple(str(one["alias"] or one["name"]) for one in lakes[:NAMED])
    note = "no tables yet" if lakes and _has_no_table(read) else None
    return Found(total=len(lakes), names=names, note=note)


def _has_no_table(read: Read) -> bool:
    """Whether no lake is known to have a table; False when that can't be told. The folders are
    looked into only when no table is registered: one may lie there that was made by hand."""
    try:
        counts = read("artifacts.counts", type="lake_table")["counts"]
        if any(one["filter"] == "total" and one["artifacts"] for one in counts):
            return False
        return not read("dataset.tables")["tables"]
    except HandlerError:
        return False  # the lake is there all the same


def _personal(read: Read) -> Found:
    copies = read("artifacts.copies", limit=NAMED)
    names = tuple(str(one["name"]) for one in copies["copies"])
    type_ = next((str(one["type"]) for one in copies["copies"]), None)
    return Found(total=int(copies["total"]), names=names, type=type_)


def _backup(read: Read) -> Found:
    own = [
        one for one in read("backup.list")["backups"] if not (one["replaced"] or one["elsewhere"])
    ]
    whole = [one for one in own if one["whole"]]
    if whole:
        return Found(total=len(whole), at=str(whole[0]["made_at"]), size=str(whole[0]["size"]))
    if not own:
        return Found(total=0)
    left = own[0]["left_out"]
    what = "1 file or folder is" if left == 1 else f"{left} files or folders are"
    return Found(total=0, note=f"the last one is not whole: {what} not in it")


@dataclass(frozen=True, kw_only=True)
class Line:
    """One of the four. `types`: what to type for it, after the tenant."""

    says: str
    find: Callable[[Read], Found]
    types: str


# in the order in which they are of use: a lake and a pipeline of personal's want a profile
LINES = {
    "profile": Line(
        says="A profile", find=_profile, types="vault add NAME --platform oracle --tag dev"
    ),
    "lake": Line(says="A lake", find=_lake, types="storage create sales --kind lake"),
    "personal": Line(
        says="What you bring from Personal", find=_personal, types="use personal:NAME"
    ),
    "backup": Line(says="The first backup", find=_backup, types="backup create"),
}


def start(asked: Asked) -> Report:
    tenant = asked.context.tenant
    assert tenant is not None  # the operation needs one
    if not from_tenant(tenant):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "START_IN_TENANT",
            "only a tenant has a start: personal is your own level, and nothing is brought to it",
            "Ask for a tenant's: toft --tenant NAME today start",
        )
    lines = []
    for name, line in LINES.items():
        try:
            lines.append(_told(asked, name, line, tenant.name))
        except HandlerError as exc:
            if exc.code != "UNKNOWN_OPERATION":  # else this toft has nothing that makes one
                raise
    there = sum(one["state"] == State.THERE for one in lines)
    report: Report = {
        "shows": there < len(lines) and not tenant.archived,
        "there": there,
        "total": len(lines),
    }
    if asked.wide:
        return report | {"lines": lines}
    brief = [
        {"line": LINES[one["line"]].says, "state": one["state"], "what": one["what"]}
        for one in lines
    ]
    # whole, each on a line of its own: a table would cut them
    types = "\n".join(one["command"] for one in lines if one["state"] != State.THERE)
    return report | {"lines": brief, "hint": types or "All of it is there."}


def _told(asked: Asked, name: str, line: Line, tenant: str) -> Report:
    """What there is of a line, or why nobody can tell: then the part is not whole."""
    warned: list[Issue] = []

    def read(operation: str, **params: Any) -> Mapping[str, Any]:
        result = asked.context.read(operation, **params)
        warned.extend(one for one in result.warnings if one.code not in NOT_OF_THE_LIST)
        return result.report

    found, why = Found(total=0), None
    try:
        found = line.find(read)
    except HandlerError as exc:
        if exc.code == "UNKNOWN_OPERATION":
            raise
        why = Issue.from_error(exc)
    if found.total == 0 and why is None and warned:
        why = warned[0]
    if why is not None:
        asked.lacks(why)
    state = State.NOT_KNOWN if why else State.THERE if found.total else State.MISSING
    command = f"toft --tenant {word(tenant)} {line.types}"  # whole, to be pasted as it is
    said: Report = {"line": name, "state": state, "command": command}
    if not asked.wide:
        return said | {"what": _sentence(why) if why else found.said or None}
    return said | {
        "names": list(found.names),
        "type": found.type,
        "total": found.total,
        "note": found.note,
        "at": found.at,
        "size": found.size,
        "why": None if why is None else _sentence(why),
    }


def _sentence(why: Issue) -> str:
    said = f"{why.message[:1].upper()}{why.message[1:]}."
    return f"{said} {without_child_run(why.hint)}" if why.hint else said
