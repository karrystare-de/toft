"""What a finish of a week left that was killed before the week had its row: the document of a
review that was never finished.

**Run history says which those are, not how a document looks.** Every run that changed it is a part
of a `day.week_finish`, and that one ended without success. So one that the owner wrote in, brought
back from the trash or promoted is theirs, though it has the same title and text: a run of their own
changed it, or its finish went well. The same holds when nobody can say, as history was cleaned up
or can't be read: then it is a document like any other."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from toft.dispatch import HandlerContext
from toft_day.asked import Asked, Report
from toft_day.deciding import EVERY
from toft_day.finished import DOCUMENT, reviews
from toft_day.review_text import ABOUT, TITLE

FINISH = "day.week_finish"
WENT_WELL, GOES_ON = "success", "running"
RUNS = 100  # of one document; one that so many changed is somebody's


@dataclass(frozen=True, kw_only=True)
class Rest:
    """A document that a finish left. `about`: its description, which says of which week. `is_over`:
    that finish is not under way in another window."""

    id: str
    title: str
    about: str
    is_over: bool


def rests(asked: Asked) -> list[Rest]:
    """The level's documents that a finish left, and one under way that has no row yet."""
    known = set(reviews(asked))
    found = [
        one
        for one in _read(
            asked.context, "artifacts.find",
            type=DOCUMENT, name=TITLE, level=asked.own_level, limit=EVERY,
        ).get("artifacts", [])
        if one["id"] not in known and str(one["description"]).startswith(ABOUT)
    ]  # fmt: skip
    if not found:
        return []
    changed = _read(
        asked.context, "runs.touching", artifacts={one["id"]: [one["id"]] for one in found},
        limit=RUNS,
    )  # fmt: skip
    runs = {one["key"]: [run["run_id"] for run in one["runs"]] for one in changed.get("groups", [])}
    kept = []
    for one in found:
        ended = _ends_of(asked.context, runs.get(one["id"], []))
        if ended and WENT_WELL not in ended:
            kept.append(Rest(
                id=one["id"], title=one["name"], about=one["description"],
                is_over=GOES_ON not in ended,
            ))  # fmt: skip
    return kept


def _ends_of(context: HandlerContext, runs: Iterable[str]) -> set[str]:
    """How the finishes ended that these runs are parts of; nothing when one of them is a part of
    none, or is not known."""
    ends = set()
    for run_id in runs:
        finish = _finish_of(context, run_id)
        if finish is None:
            return set()
        ends.add(str(finish["status"]))
    return ends


def _finish_of(context: HandlerContext, run_id: str | None) -> Report | None:
    while run_id:
        run = _read(context, "runs.show", run_id=run_id)
        if run.get("operation") == FINISH:
            return run
        run_id = run.get("parent_run_id")
    return None


def _read(context: HandlerContext, operation: str, **params: Any) -> Report:
    """Nothing, when it can't be read: nobody can say then, and in doubt a document is no rest."""
    result = context.read(operation, check=False, **params)
    return dict(result.report) if result.ok else {}
