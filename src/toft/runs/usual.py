"""How long a run usually takes, for one that runs now: the middle of what its operation took the
last times on the same thing. Both are told as a list tells them: the thing by what a run was about
(`about`), and a dry run apart, as it does not do the work.

It is said from the third time on, and only of runs that are much alike. When they are not (more
than a third took under half or over twice the middle), the middle says nothing of the next one, and
a wrong word would be worse than none."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from itertools import islice
from statistics import median
from typing import Any

from toft.runs.catalog import RunCatalog, RunRow
from toft.runs.listing import about

LOOKED_AT = 200  # of the operation's last runs, on whatever thing
LAST = 10  # of those on the same thing: it may have grown since the ones before
AT_LEAST = 3
NEAR = 2 / 3  # of them took between half and twice the middle


def usually(cat: RunCatalog, run: RunRow) -> float | None:
    """The seconds a run like this one usually takes; None when that can't be said."""
    before = cat.query(
        "SELECT params_json, started_at, finished_at FROM"
        " (SELECT * FROM runs WHERE operation = ? AND id < ? ORDER BY id DESC LIMIT ?)"
        " WHERE status IN ('success', 'partial') ORDER BY id DESC",
        (run.operation, run.id, LOOKED_AT),
    )
    same = _of(run.params_json)
    alike = (row for row in before if _of(row["params_json"]) == same)
    each = (_took(row["started_at"], row["finished_at"]) for row in alike)
    # less than none: the clock was put back meanwhile
    took = list(islice((one for one in each if one >= 0), LAST))
    if len(took) < AT_LEAST:
        return None
    middle = median(took)
    near = sum(middle / 2 <= one <= middle * 2 for one in took)
    return middle if near >= NEAR * len(took) else None


def _of(params_json: str) -> tuple[str | None, bool]:
    """What a run was about, and whether it was a dry run."""
    params: Mapping[str, Any] = json.loads(params_json)
    return about(params), params.get("dry_run") is True


def _took(started_at: str, finished_at: str) -> float:
    took = datetime.fromisoformat(finished_at) - datetime.fromisoformat(started_at)
    return took.total_seconds()
