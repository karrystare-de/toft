"""The runs that the page of the saved queries shows: `runs.gc` leaves them."""

from __future__ import annotations

from toft.dispatch.needed_runs import NeedsRuns
from toft_query.usage import FETCHES, LAST_RUNS


class NeedsRunsOfQueries(NeedsRuns):
    """Tell the last fetches of each saved query: when it ran last, and how that went."""

    name = "query.needs_runs"
    module = "query"

    def needed(self) -> list[str]:
        if not self._whole:  # since the first look they can only have become newer
            return self.last_runs(operations=list(FETCHES), key="id", param="name")
        ran = self.context.read("runs.ran", operations=list(FETCHES), last=LAST_RUNS).report["ran"]
        return [run["run_id"] for one in ran for run in one["runs"]]
