"""The runs that Today shows, or counts: `runs.gc` leaves them."""

from __future__ import annotations

from collections.abc import Iterator
from typing import cast

from toft.core.tenant import TenantContext
from toft.dispatch.needed_runs import NeedsRuns
from toft_day import clock
from toft_day.catalog import DayCatalog, window

ALL = 1_000_000  # failures: more than a history has


class NeedsRunsOfToday(NeedsRuns):
    """Tell the failures that Today still shows, and the later runs that went well.

    One that ran well since is needed with the run that did: without that it would show again."""

    name = "day.needs_runs"
    module = "day"

    def needed(self) -> Iterator[str]:
        catalog = DayCatalog.existing(cast(TenantContext, self.context.tenant))
        if catalog is None:
            shows = window(None, (), clock.now())
        else:
            with catalog:
                shows = catalog.window(clock.now())
        asks = {**shows.asks(), "mended": True, "limit": ALL}
        for run in self.context.read("runs.failures", **asks).report["failures"]:
            yield run["run_id"]
            if run["ran_well"] is not None:
                yield run["ran_well"]["run_id"]


HANDLERS = (NeedsRunsOfToday,)
