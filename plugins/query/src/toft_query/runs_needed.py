"""The runs that the page of the saved queries shows: `runs.gc` leaves them."""

from __future__ import annotations

from toft.dispatch.needed_runs import NeedsRuns

FETCHES = ["query.fetch_many", "query.fetch_one", "query.fetch_all"]


class NeedsRunsOfQueries(NeedsRuns):
    """Tell the last fetch of each saved query: when it ran last, and how that went."""

    name = "query.needs_runs"
    module = "query"

    def needed(self) -> list[str]:
        return self.last_runs(operations=FETCHES, key="id", param="name")
