"""The part `start` of a tenant's day, the card "Start here": the four things that make a new tenant
ready for work, and which of them are there.

**A line is there by what the level has, and never by what was pressed.** Each asks the module whose
it is, by a read that leaves no run and makes no catalog:

- `profile`: an active profile (`vault.overview`). One that lacks a setting or its secret, or that
  no test went through with, is there and says so (`lacks`): it was added, and it is not ready.
- `lake`: a scope of that kind that is not archived (`storage.list`) and whose folder is there
  (`storage.browse`). With no other the line is missing, whatever table is registered in it.
- `personal`: an active copy that Use here made of something of personal's (`artifacts.copies`).
  What was only started from personal's, or links to it, is none.
- `backup`: a whole backup of this level (`backup.list`), made since the tenant was. Not one that
  lacks a file or lost one, not one dated later than now, not what a restore set aside, not one of
  another level or of a level of that name elsewhere: with none of those is the level safe.

What else a read warned of stands in the `note` of a line that is there.

**What can't be read is neither there nor missing** (`not_known`, with why), and the part is not
whole then. The card shows while something is *missing*: that it can't be told is said by the rest
of the day, and by doctor.

It is in no day unless it is asked for by its name: the level is ready after its first hours."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import from_tenant
from toft.core.shell import word
from toft.core.tenant import TenantContext, read_tenants, toft_home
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
    `total` is 0. `type`: the first one's, where they are of several. `note`: what to say of it.
    `lacks`: what one of them still needs before it is of use, with its name. `scope`: the lake
    whose folder is gone, when no other is there."""

    total: int
    names: tuple[str, ...] = ()
    type: str | None = None
    note: str | None = None
    lacks: str | None = None
    scope: str | None = None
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


def _profile(read: Read, tenant: TenantContext) -> Found:
    seen = read("vault.overview")
    active = [
        (_lacks(one, bool(seen["tests_known"])), one)
        for one in seen["profiles"]
        if one["archived_at"] is None
    ]
    active.sort(key=lambda each: each[0] is None)  # what is not ready is named first
    names = tuple(_profile_name(one, lacks) for lacks, one in active[:NAMED])
    lacking = [f"{one['name']} ({lacks})" for lacks, one in active if lacks]
    more = f", and {len(lacking) - 1} more" if len(lacking) > 1 else ""
    return Found(total=len(active), names=names, lacks=f"{lacking[0]}{more}" if lacking else None)


def _lacks(one: Mapping[str, Any], tests_known: bool) -> str | None:
    """What a profile still needs before anyone knows that it is of use; None for one that its
    last test went through with, as it is now."""
    unset = [*one["lacks"], *(["secret"] if one["secret"] == "not_set" else [])]
    if unset:
        return f"no {' or '.join(filter(None, [', '.join(unset[:-1]), unset[-1]]))} yet"
    if one["secret"] == "gone":
        return "its secret is gone"
    if not tests_known:
        return "whether a test went through can't be read"
    if (test := one["last_test"]) is None:
        return "never tested"
    if one["changed"]:
        return "changed since its last test"
    if test["status"] == "running":
        return "its test still runs"
    return None if test["status"] == "success" else "its last test failed"


def _profile_name(one: Mapping[str, Any], lacks: str | None) -> str:
    said = (one["platform"], one["environment"], lacks)
    return f"{one['name']} ({', '.join(filter(None, said))})"


def _lake(read: Read, tenant: TenantContext) -> Found:
    every = read("storage.list", kind="lake")["scopes"]
    there: list[str] = []
    gone: list[str] = []
    unread = None
    for one in every:
        if one["status"] == "archived":
            continue
        try:
            read("storage.browse", scope=one["name"], limit=1)
        except HandlerError as exc:
            if exc.code == "SCOPE_FOLDER_MISSING":
                gone.append(str(one["name"]))
            else:
                unread = exc
            continue
        there.append(str(one["alias"] or one["name"]))
    if there:
        notes = ["no tables yet"] if _has_no_table(read) else []
        notes += [_gone(gone)] if gone else []
        notes += [unread.message] if unread is not None else []
        return Found(total=len(there), names=tuple(there[:NAMED]), note=", ".join(notes) or None)
    if unread is not None:
        raise unread  # its folder is there, and nobody may look into it
    return Found(total=0, note=_gone(gone), scope=gone[0]) if gone else Found(total=0)


def _gone(scopes: list[str]) -> str:
    more = f" and {len(scopes) - 1} more" if len(scopes) > 1 else ""
    return f"the folder of the lake {scopes[0]}{more} is gone"


def _has_no_table(read: Read) -> bool:
    """Whether no lake is known to have a table; False when that can't be told. The folders are
    looked through only when no table is registered: one may lie there that was made by hand."""
    try:
        counts = read("artifacts.counts", type="lake_table")["counts"]
        if any(one["filter"] == "total" and one["artifacts"] for one in counts):
            return False
        return not read("dataset.tables")["tables"]
    except HandlerError:
        return False  # the lake is there all the same


def _personal(read: Read, tenant: TenantContext) -> Found:
    copies = read("artifacts.copies", limit=NAMED)
    names = tuple(str(one["name"]) for one in copies["copies"])
    type_ = next((str(one["type"]) for one in copies["copies"]), None)
    return Found(total=int(copies["total"]), names=names, type=type_)


def _backup(read: Read, tenant: TenantContext) -> Found:
    """Those that would bring the level back, by the rule of `backup.doctor` and one more: a backup
    from before the tenant was made is of the one that had its name and place before it. After a
    restore into a new tenant that is so too, until the next backup."""
    made = next(
        (one.created_at for one in read_tenants(toft_home()) if one.name == tenant.name), ""
    )
    own = [
        one for one in read("backup.list")["backups"] if not (one["replaced"] or one["elsewhere"])
    ]
    good = [one for one in own if _not_counted(one, made) is None]
    if good:
        return Found(total=len(good), at=str(good[0]["made_at"]), size=str(good[0]["size"]))
    if not own:
        return Found(total=0)
    return Found(total=0, note=f"the last one {_not_counted(own[0], made)}")


def _not_counted(one: Mapping[str, Any], made: str) -> str | None:
    """Why a backup is not one that the level is safe with; None for one that is."""
    if one["ahead"]:
        return "is dated later than now, as a clock was wrong"
    if one["made_at"] < made:
        return "is from before this tenant was made"
    if one["gone"]:
        return f"is not whole: {one['gone']} is gone from its folder"
    if one["whole"]:
        return None
    left = one["left_out"]
    what = "1 file or folder is" if left == 1 else f"{left} files or folders are"
    return f"is not whole: {what} not in it"


@dataclass(frozen=True, kw_only=True)
class Line:
    """One of the four. `types`: what to type for it, after the tenant. It can be pasted as it is:
    what it still needs, a name first, is asked for, so it makes nothing that nobody named."""

    says: str
    find: Callable[[Read, TenantContext], Found]
    types: str


# in the order in which they are of use: a lake and a pipeline of personal's want a profile
LINES = {
    "profile": Line(says="A profile", find=_profile, types="vault add"),
    "lake": Line(says="A lake", find=_lake, types="storage create --kind lake"),
    "personal": Line(says="What you bring from Personal", find=_personal, types="use"),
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
            lines.append(_told(asked, name, line, tenant))
        except HandlerError as exc:
            if exc.code != "UNKNOWN_OPERATION":  # else this toft has nothing that makes one
                raise
    states = [one["state"] for one in lines]
    report: Report = {
        "shows": State.MISSING in states and not tenant.archived,
        "there": states.count(State.THERE),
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
    lacks = next((f" Still to do: {one['lacks']}" for one in lines if one["lacks"]), "")
    return report | {"lines": brief, "hint": types or f"All of it is there.{lacks}"}


def _told(asked: Asked, name: str, line: Line, tenant: TenantContext) -> Report:
    """What there is of a line, or why nobody can tell: then the part is not whole."""
    warned: list[Issue] = []

    def read(operation: str, **params: Any) -> Mapping[str, Any]:
        result = asked.context.read(operation, **params)
        warned.extend(one for one in result.warnings if one.code not in NOT_OF_THE_LIST)
        return result.report

    found, why = Found(total=0), None
    try:
        found = line.find(read, tenant)
    except HandlerError as exc:
        if exc.code == "UNKNOWN_OPERATION":
            raise
        why = Issue.from_error(exc)
    if found.total == 0 and why is None and warned:
        why = warned[0]
    if why is not None:
        asked.lacks(why)
    elif warned:  # it doesn't change that something is there, and is said beside it
        found = replace(found, note=", ".join(filter(None, [found.note, warned[0].message])))
    state = State.NOT_KNOWN if why else State.THERE if found.total else State.MISSING
    command = f"toft --tenant {word(tenant.name)} {line.types}"  # whole, to be pasted as it is
    said: Report = {"line": name, "state": state, "command": command, "lacks": found.lacks}
    if not asked.wide:
        return said | {"what": _sentence(why) if why else found.said or None}
    return said | {
        "names": list(found.names),
        "type": found.type,
        "total": found.total,
        "note": found.note,
        "scope": found.scope,
        "at": found.at,
        "size": found.size,
        "why": None if why is None else _sentence(why),
    }


def _sentence(why: Issue) -> str:
    """Why, and what mends it. It begins as its maker wrote it: that may be with a name."""
    return f"{why.message}. {without_child_run(why.hint)}" if why.hint else f"{why.message}."
