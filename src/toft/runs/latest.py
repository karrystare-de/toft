"""`runs.latest`: for each value that the runs of some operations kept under a key, the newest of
those runs. A list of things that run (the console's saved queries) asks it when each last ran, in
one read. A run may have kept nothing there: it was cancelled as it began, it failed, or an older
toft made it. Such a one is found by a param instead, and told apart, as a name may have been
another thing's then.

Only the newest `LOOKED_AT` runs of each operation are looked at, which takes well under a tenth of
a second however long the history is; `since` says from when on that was."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.core.params import Params
from toft.runs.catalog import RunCatalog, RunRow, process_runs, status_of
from toft.runs.listing import HISTORY_KEY
from toft.runs.reading import Read, Report, invalid

LOOKED_AT = 3000


@dataclass(frozen=True, kw_only=True)
class LatestParams(Params):
    operations: list[str] = field(metadata={"help": "Runs of these operations."})
    key: str = field(metadata={"help": "The key of a run's report, as history keeps it."})
    param: str | None = field(
        default=None,
        metadata={"help": "The param that tells a run that kept nothing under the key."},
    )
    dry_runs: bool = field(
        default=True,
        metadata={"help": "False leaves out the runs that were called with `dry_run`."},
    )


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
        if not all(HISTORY_KEY.fullmatch(key) for key in (p.key, p.param or p.key)):
            raise invalid(
                "`key` or `param` is no key run history keeps",
                "Pass a report's key and a param's name, e.g. id and name.",
            )
        if cat is None:
            return {"latest": [], "by_param": [], "since": None}
        latest: dict[str, str] = {}  # a run's id by its value; ids are in the order of time
        by_param: dict[str, str] = {}
        since: list[str] = []
        for operation in dict.fromkeys(p.operations):
            for kept, given, run_id in _newest(cat, operation, p):
                found, value = (by_param, given) if kept is None else (latest, kept)
                if value is not None:
                    found[value] = max(run_id, found.get(value, ""))
            since += _oldest_looked_at(cat, operation)
        return {
            "latest": _told(cat, latest),
            "by_param": _told(cat, by_param),
            "since": max(since, default=None),
        }


def _newest(cat: RunCatalog, operation: str, p: LatestParams) -> Iterator[tuple[Any, Any, str]]:
    """The newest run of each value under the key, and of each value of the param among the runs
    that kept none there."""
    rows = cat.query(
        "SELECT kept, CASE WHEN kept IS NULL THEN CAST(json_extract(params_json, ?) AS TEXT) END"
        " AS given, max(id) AS id FROM (SELECT id, params_json, CAST(CASE WHEN"
        " json_valid(result_json) THEN json_extract(result_json, ?) END AS TEXT) AS kept"
        " FROM runs WHERE operation = ? ORDER BY id DESC LIMIT ?)"
        " WHERE ? OR json_extract(params_json, '$.dry_run') IS NOT 1 GROUP BY 1, 2",
        (f"$.{p.param or p.key}", f"$.report.{p.key}", operation, LOOKED_AT, p.dry_runs),
    )
    return ((row["kept"], row["given"] if p.param else None, row["id"]) for row in rows)


def _oldest_looked_at(cat: RunCatalog, operation: str) -> list[str]:
    """When the oldest of the operation's runs that were looked at began; none when that was all."""
    rows = cat.query(
        "SELECT started_at FROM runs WHERE operation = ? ORDER BY id DESC LIMIT 2 OFFSET ?",
        (operation, LOOKED_AT - 1),
    )
    return [rows[0]["started_at"]] if len(rows) == 2 else []


def _told(cat: RunCatalog, newest: Mapping[str, str]) -> list[Report]:
    rows = cat.query(
        "SELECT runs.*, wanted.key AS value, (SELECT operation FROM runs u"
        " WHERE u.id = runs.parent_run_id) AS parent_operation"
        " FROM json_each(?) wanted JOIN runs ON runs.id = wanted.value ORDER BY runs.id DESC",
        (json.dumps(newest),),
        row=LatestRow,
    )
    return [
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
