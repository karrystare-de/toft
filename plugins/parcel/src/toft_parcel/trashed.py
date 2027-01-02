"""What a take doesn't bring as it lies in the trash already, of the level or of personal: where
each is, as its module says it (`ModuleSpec.whereabouts`), and what helps. Nothing of it is in any
list, so a take that said no more than that it is here would send its reader to look for it."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from itertools import batched

from toft.contracts import Issue
from toft.core.errors import ErrorCategory
from toft.core.personal import PERSONAL
from toft.dispatch import HandlerContext, Where
from toft_parcel.gathering import AT_ONCE
from toft_parcel.zipped import Line


@dataclass(frozen=True)
class Trashed:
    """One that is in the trash, of personal or of the level. `restore`: the command that brings it
    back; None: it is there for too long. `empty`: the one that deletes what is."""

    personal: bool
    restore: str | None
    empty: str


def trashed(
    context: HandlerContext, lines: Sequence[Line], *, personal: bool
) -> tuple[dict[str, Trashed], tuple[Issue, ...]]:
    """Those of `lines` that lie in the trash, by their ids; and a warning when a module can't say
    so of its own, which then count as there."""
    found: dict[str, Trashed] = {}
    unread: tuple[Issue, ...] = ()
    start = f"toft --tenant {PERSONAL} " if personal else "toft "
    for spec in context.dispatcher.modules():
        for read in sorted({*spec.whereabouts.values()}):
            ids = [line.id for line in lines if spec.whereabouts.get(line.type) == read]
            for some in batched(ids, AT_ONCE):
                said = context.read(read, check=False, ids=list(some), personal=personal)
                if not said.ok:
                    unread += said.errors
                    break
                for id_, at in said.report["ids"].items():
                    if at["state"] == Where.TRASH:
                        restore = at["restore"] and at["restore"].replace("toft ", start, 1)
                        found[id_] = Trashed(personal, restore, f"{start}{spec.name} gc")
    return found, unread


def stays_in_trash(ones: Collection[Trashed]) -> Issue:
    """PARCEL_THING_IN_TRASH, with what brings the first of them back, or makes room for it."""
    whose = {one.personal for one in ones}
    where = {(True,): "in personal's trash", (False,): "in the trash here"}.get(
        (*whose,), "in the trash here, or in personal's"
    )
    what = "one thing of the parcel is" if len(ones) == 1 else (
        f"{len(ones)} things of the parcel are"
    )  # fmt: skip
    hints = ["The report has `trash` for each."]
    if restore := next((one.restore for one in ones if one.restore), None):
        hints.append(f"Bring one back as it was there: {restore}.")
    if late := next((one for one in ones if one.restore is None), None):
        hints.append(
            "One that is there for too long doesn't come back: delete it for good, then take the "
            f"parcel in again: {late.empty}"
        )
    return Issue(
        "PARCEL_THING_IN_TRASH",
        f"{what} {where}, and stayed there",
        " ".join(hints),
        ErrorCategory.CONFLICT,
    )
