"""The runs that a lake table's page shows: `runs.gc` leaves them."""

from __future__ import annotations

from collections.abc import Iterator

from toft.dispatch.needed_runs import NeedsRuns


class NeedsRunsOfTables(NeedsRuns):
    """Tell how the last write of each table went, and its last check by its contract."""

    name = "dataset.needs_runs"
    module = "dataset"

    def needed(self) -> Iterator[str]:
        yield from self.last_runs(
            operations=["dataset.write"], key="table_id", param="table", dry_runs=False
        )
        checks = self.context.read(
            "runs.latest", operations=["dataset.check"], key="checked_as", tell=["table", "version"]
        ).report["latest"]
        by_table: dict[str, list[tuple[int, str]]] = {}
        for run in checks:  # one for each version that was checked
            of = by_table.setdefault(run["report"]["table"], [])
            of.append((run["report"]["version"], run["run_id"]))
        for of in by_table.values():
            # the page shows that of the version the table has now. The newest one too: a table
            # that was dropped and made again counts its versions from the start
            yield from {max(of)[1], max(run_id for _, run_id in of)}
