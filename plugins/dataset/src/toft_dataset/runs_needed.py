"""The runs that a lake table's page shows, and those with the texts that the Scratch page shows:
`runs.gc` leaves them."""

from __future__ import annotations

from collections.abc import Iterator
from operator import itemgetter

from toft.dispatch.needed_runs import NeedsRuns


class NeedsRunsOfTables(NeedsRuns):
    """Tell the last write and check of each table, and the last texts that ran over the lakes.

    Only history has these texts."""

    name = "dataset.needs_runs"
    module = "dataset"

    def needed(self) -> Iterator[str]:
        yield from self.last_texts("dataset.fetch_many")
        yield from self.last_runs(
            operations=["dataset.write"], key="table_id", param="table", dry_runs=False
        )
        checks = self.latest(
            operations=["dataset.check"], key="checked_as", tell=["table", "version"]
        )["latest"]
        by_table: dict[str, list[tuple[int, int, str]]] = {}
        for run in checks:  # one for each version that was checked
            of = by_table.setdefault(run["report"]["table"], [])
            of.append((run["report"]["version"], run["came"], run["run_id"]))
        for of in by_table.values():
            # the page shows that of the version the table has now. The last one too: a table
            # that was dropped and made again counts its versions from the start
            yield from {max(of)[-1], max(of, key=itemgetter(1))[-1]}
