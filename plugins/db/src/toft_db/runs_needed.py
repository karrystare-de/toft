"""The runs with the texts that the Scratch page shows: `runs.gc` leaves them."""

from __future__ import annotations

from toft.dispatch.needed_runs import NeedsRuns


class NeedsRunsOfTexts(NeedsRuns):
    """Tell the runs of the last texts that ran on a profile: only history has these texts."""

    name = "db.needs_runs"
    module = "db"

    def needed(self) -> list[str]:
        return self.last_texts("db.fetch_many")


HANDLERS = (NeedsRunsOfTexts,)
