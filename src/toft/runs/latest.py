"""`runs.latest`: for each value that the runs of some operations kept under a key, the newest of
those runs. A list of things that run (the console's saved queries) asks it when each last ran, in
one read; only the newest `LOOKED_AT` runs of each operation are looked at, so it stays one over a
long history."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from toft.core.params import Params
from toft.runs.catalog import RunCatalog, RunRow, process_runs, status_of
from toft.runs.listing import HISTORY_KEY
from toft.runs.reading import Read, Report, invalid

LOOKED_AT = 50_000


@dataclass(frozen=True, kw_only=True)
class LatestParams(Params):
    operations: list[str] = field(metadata={"help": "Runs of these operations."})
    key: str = field(metadata={"help": "The key of a run's report, as history keeps it."})


@dataclass(frozen=True, kw_only=True)
class LatestRow(RunRow):
    """The newest run of a value, with the operation of the run it is a child of."""

    value: str
    parent_operation: str | None


class LatestRuns(Read):
    """For each value the runs of some operations kept under a key, the newest run."""

    name = "runs.latest"
    params_cls = LatestParams
    hidden = True

    def run(self, cat: RunCatalog | None, p: LatestParams) -> Report:
        if not p.operations:
            raise invalid("`operations` names none", "Name one or more, e.g. query.fetch_many.")
        if not HISTORY_KEY.fullmatch(p.key):
            raise invalid(
                "`key` is no key run history keeps", "Pass a report's key, e.g. id or name."
            )
        if cat is None:
            return {"latest": []}
        newest: dict[str, str] = {}  # a run's id by its value; ids are in the order of time
        for operation in dict.fromkeys(p.operations):
            for value, run_id in _newest(cat, operation, p.key).items():
                newest[value] = max(run_id, newest.get(value, ""))
        rows = [_row(cat, value, run_id) for value, run_id in newest.items()]
        rows.sort(key=lambda row: row.id, reverse=True)
        return {
            "latest": [
                {
                    "value": row.value,
                    "run_id": row.id,
                    "operation": row.operation,
                    "status": status_of(row, process_runs),
                    "started_at": row.started_at,
                    "opened_by": row.opened_by,
                    "parent_operation": row.parent_operation,
                }
                for row in rows
            ]
        }


def _newest(cat: RunCatalog, operation: str, key: str) -> Mapping[str, str]:
    rows = cat.query(
        "SELECT value, max(id) AS id FROM (SELECT id, CAST(CASE WHEN json_valid(result_json)"
        " THEN json_extract(result_json, ?) END AS TEXT) AS value FROM runs WHERE operation = ?"
        " ORDER BY id DESC LIMIT ?) WHERE value IS NOT NULL GROUP BY value",
        (f"$.report.{key}", operation, LOOKED_AT),
    )
    return {row["value"]: row["id"] for row in rows}


def _row(cat: RunCatalog, value: str, run_id: str) -> LatestRow:
    found = cat.one(
        "SELECT *, ? AS value, (SELECT operation FROM runs u WHERE u.id = runs.parent_run_id)"
        " AS parent_operation FROM runs WHERE id = ?",
        (value, run_id),
        row=LatestRow,
    )
    assert found is not None  # its id was just read, and no run is ever removed
    return found
