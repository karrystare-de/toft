"""The copies, made in personal by personal's own operations, one after the other, in one session of
personal's. Whether personal would take them is asked first, of the same operations (`ask`): a
name or a text that one of them refuses is then a problem of that copy, before any is made.

`made` and `refusal` are what a copy in a tenant (`toft.tenants.using`) shares: there the tenant's
own operations make it."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Protocol

from toft.contracts import ExecutionResult, Issue
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.core.names import same_name_key
from toft.core.personal import PERSONAL
from toft.dispatch import HandlerContext
from toft.dispatch.handler import AtLevel
from toft.tenants.copies import Copy
from toft.tenants.written import Call, Names, counted

_SENTENCE = re.compile(r"(?<=\.)\s+")
_COMMAND = re.compile(r"\btoft |--\w|\(child run ")


class Level(Protocol):
    """The level a copy is made at: a handler's own, or another (`HandlerContext.at_level`)."""

    def dispatch(
        self, operation: str, /, value: Any = None, check: bool = True, **params: Any
    ) -> ExecutionResult: ...


def ask(context: HandlerContext, live: list[Copy]) -> None:
    """Have personal say what it would refuse of each copy. One in which a credential is still
    covered isn't asked about: that text is not the one that would go."""
    asked = [one for one in live if one.problem is None and not one.holds_credential]
    if not asked:
        return
    come = {(one.kind.type, same_name_key(one.name)) for one in live}
    with context.at_level(PERSONAL, dry_run=True) as personal:
        for one in asked:
            named = _refusal(personal, one, one.name, come) if one.name_problem is None else None
            if one.name_problem is None and named is None:
                continue
            # what it says under a name that nothing has is about the rest of the copy
            free = f"copy-{new_id().lower()}"
            if (rest := _refusal(personal, one, free, come)) is not None:
                one.problem = f"Personal won't take it: {rest}"
            elif named is not None:
                one.name_problem = f"Personal won't take this name: {named}"


def _refusal(personal: AtLevel, one: Copy, name: str, come: Names) -> str | None:
    first = one.asked(name, come)
    done = personal.dispatch(first.operation, first.value, check=False, **first.params)
    return None if done.ok else refusal(done.errors[0])


def refusal(why: Issue) -> str:
    """What an operation says that won't make a copy, without what its hint says to do with a
    command: the copy is changed instead."""
    said = [one for one in _SENTENCE.split(why.hint or "") if one and not _COMMAND.search(one)]
    return " ".join([f"{why.message.rstrip('.')}.", *said])


def make(context: HandlerContext, live: list[Copy], warnings: list[Issue]) -> tuple[Issue, ...]:
    """Make the copies, those that others look for first. The first that fails stops the rest: why,
    and how many are made."""
    with context.at_level(PERSONAL) as personal:
        for one in sorted(live, key=lambda one: one.kind.last):
            try:
                one.made, told = made(personal, one.calls(one.name), PERSONAL)
                warnings += told
            except HandlerError as exc:
                return (_stopped(live, one, exc),)
    return ()


def made(at: Level, calls: Sequence[Call], where: str) -> tuple[str, list[Issue]]:
    """Make one copy in `where`, the level's name: its id, and the warnings. Once it is there, what
    is still to be said of it (its tags) may fail: that is a warning, and the copy stays."""
    first, *rest = calls
    done = at.dispatch(first.operation, first.value, **first.params)
    id_ = str(done.report["id"])
    told = _warned(id_, where, done)
    for call in rest:
        about = {call.about: id_}
        done = at.dispatch(call.operation, call.value, check=False, **about, **call.params)
        told += _warned(id_, where, done)
        if not done.ok:
            why = done.errors[0]
            told.append(
                Issue(
                    "COPY_NOT_WHOLE",
                    f"the copy {id_} is made, but {call.operation} failed for it ({why.code}): "
                    f"{why.message}",
                    f"Do it by hand in {where}: toft --tenant {where} "
                    f"{call.by_hand.format(id=id_)}",
                )
            )
    return id_, told


def _warned(id_: str, where: str, done: ExecutionResult) -> list[Issue]:
    """What an operation of the level warned of, said of the copy."""
    return [
        Issue(why.code, f"the copy {id_} in {where}: {why.message}", why.hint)
        for why in done.warnings
    ]


def _stopped(live: list[Copy], failed: Copy, exc: HandlerError) -> Issue:
    made = [one for one in live if one.made is not None]
    left = len(live) - len(made)
    rest = (
        f"The {counted(len(made), 'copy', 'copies')} made before it stay in personal: promote the "
        f"{counted(left, 'other one', 'other ones')} again."
        if made
        else "Promote again once that is done."
    )
    n = live.index(failed) + 1
    return Issue(
        exc.code,
        f"{len(made)} of {counted(len(live), 'copy', 'copies')} made: number {n} failed: "
        f"{exc.message}",
        f"{exc.hint or ''} {rest}".strip(),
        exc.category,
    )
