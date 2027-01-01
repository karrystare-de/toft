"""Whether a week was finished, and what became of the document that its review is kept as.

The row in `weeks` says the first (`toft_day.catalog`), and nothing else does: a week whose document
was moved to the trash, or deleted for good, is finished all the same, and one whose document came
back is not finished twice. Where the document is now is asked of the module that has it."""

from __future__ import annotations

from typing import cast

from toft.core.ages import stamp
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext
from toft.dispatch import Where
from toft_day.asked import Asked, Report, local_time
from toft_day.catalog import DayCatalog, WeekRow
from toft_day.weeks import Week

DOCUMENT = "document"  # the artifact type of the docs module


def rows_of(asked: Asked, *weeks: Week) -> list[WeekRow | None]:
    """The row of each week; None of one that was not finished."""
    catalog = DayCatalog.existing(cast(TenantContext, asked.context.tenant))
    if catalog is None:
        return [None for _ in weeks]
    with catalog:
        return [catalog.week(week.monday) for week in weeks]


def reviews(asked: Asked) -> list[str]:
    """The documents of the reviews that were made here."""
    catalog = DayCatalog.existing(cast(TenantContext, asked.context.tenant))
    if catalog is None:
        return []
    with catalog:
        return catalog.reviews()


def told(asked: Asked, week: Week) -> Report:
    """`finished`: when that was and its document, or None; and the week before (`before`), which
    may still wait for it, or None in a level that held nothing then. When toft can't say, neither
    is in it, and a warning has why."""
    earlier = week.before
    try:
        row, was = rows_of(asked, week, earlier)
    except HandlerError as exc:
        asked.warn("whether the week is finished", exc)
        return {}
    before: Report | None = None
    if was is not None or held_anything(asked, week):
        finish = f"Finish it: toft day week-finish {earlier.name}"
        before = {
            "week": earlier.name,
            "finished": was is not None,
            "hint": finish if was is None else f"Look at it: toft day week {earlier.name}",
        }
    return {"finished": row and _finished(asked, row), "before": before}


def held_anything(asked: Asked, week: Week) -> bool:
    """Whether the level had anything before that week. When that can't be asked, it had."""
    found = asked.read_beside(
        "what there was before the week", "artifacts.find",
        status="all", level=asked.own_level, sort="created_at", limit=1, wide=True,
    )  # fmt: skip
    if found is None:
        return True
    return any(one["created_at"] < stamp(week.begins) for one in found["artifacts"])


def _finished(asked: Asked, row: WeekRow) -> Report:
    about = asked.read_beside(
        "what its document is called", "artifacts.find",
        type=DOCUMENT, ids=[row.document_id], status="all", level=asked.own_level,
    )  # fmt: skip
    found = [] if about is None else about["artifacts"]
    said = asked.read_beside("where its document is", "docs.whereabouts", ids=[row.document_id])
    where = {} if said is None else said["ids"][row.document_id]
    state, restore = where.get("state"), where.get("restore")
    report: Report = {
        "at": row.finished_at if asked.wide else local_time(row.finished_at),
        "document": found[0]["name"] if found else None,
        "state": state,  # there, trash or gone; None when it is not known
        "id": row.document_id,
    }
    if state == Where.TRASH:  # until when it is restored, and by which command
        until = str(where["until"])
        report |= {"until": until if asked.wide else local_time(until), "restore": restore}
    return report | {"hint": _what_then(state, restore, row.document_id)}


def _what_then(state: str | None, restore: str | None, id_: str) -> str:
    if state == Where.GONE:
        return "Its document was deleted for good. The week stays finished."
    if state == Where.TRASH:
        return "Its document is in the trash" + (f": {restore}" if restore else ", too long ago")
    return f"Read it: toft docs show {id_}"
