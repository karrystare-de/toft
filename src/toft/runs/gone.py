"""What `runs.gc` deleted, for whoever reads history of long ago: a list that ends, or that has
nothing, may have had more once. It is read from the clean-ups in the history itself. The last of
them that deleted a run stays there: a later one deletes it only with what is older than it."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, NamedTuple

from toft.core.ages import parse_age, parse_moment, stamp
from toft.runs.catalog import CANCELLED, RUNNING, RunCatalog

GC = "runs.gc"
OLDER_THAN = "90d"  # what it deletes when nobody says otherwise


class Deleted(NamedTuple):
    """The runs from before `before` went, `at` that moment, but for those that were needed."""

    before: str
    at: str


def deleted(cat: RunCatalog) -> Deleted | None:
    """Which runs were deleted; None when none ever was."""
    rows = cat.query(
        "SELECT status, started_at, coalesce(finished_at, started_at) AS at, params_json,"
        " CASE WHEN json_valid(result_json) THEN json_extract(result_json, '$.report') END"
        " AS report FROM runs"
        " WHERE operation = ? AND json_extract(params_json, '$.dry_run') IS NOT 1",
        (GC,),
    )
    found = [
        Deleted(before, row["at"]) for row in rows if (before := _deleted_before(row)) is not None
    ]
    return max(found, default=None)


def _deleted_before(row: Mapping[str, Any]) -> str | None:
    report = json.loads(row["report"] or "{}")
    if "removed" in report:
        return report["before"] if report["removed"] else None
    if row["status"] not in (RUNNING, CANCELLED):
        return None  # it was refused, or failed at the first part: nothing went
    # it was stopped, so it has no report: a part of what it was to delete may be gone
    age = parse_age(json.loads(row["params_json"]).get("older_than") or OLDER_THAN, "older_than")
    return stamp(parse_moment(row["started_at"], "started_at") - age)


def deleted_since(cat: RunCatalog | None, since: str | None) -> Deleted | None:
    """Which of the runs since that moment were deleted (None: of all there ever were)."""
    gone = None if cat is None else deleted(cat)
    return gone if gone is not None and (since is None or since < gone.before) else None
