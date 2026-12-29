"""`runs.latest`: for each value that the runs of some operations kept under a key, the newest of
those runs: one that runs now, or the one that ended last. A run that was interrupted has no end,
and counts from when it began. A list of things that run (the console's saved queries) asks it when
each last ran, and a list of lake tables how each one's last write went, in one read. A run may have
kept nothing there: it was cancelled as it began, it failed, or an older toft made it. Such a one is
found by a param instead, and told apart, as a name may have been another thing's then.

Only the newest `LOOKED_AT` runs of each operation are looked at, which takes well under a tenth of
a second however long the history is; `since` says from when on that was. `whole` looks at all of
them, for who must miss none (`runs.gc`)."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from toft.core.params import Params
from toft.runs.catalog import RUNNING, RunCatalog, RunRow, process_runs, status_of
from toft.runs.listing import HISTORY_KEY
from toft.runs.order import beginnings, by_index, last_to_end
from toft.runs.reading import Read, Report, invalid

LOOKED_AT = 3000
EVERY = -1  # as a statement's LIMIT has it
ID = 26  # characters of a run's id
_ITS = by_index("operation = ?")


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
    tell: list[str] = field(
        default_factory=list,
        metadata={"help": "More keys of a run's report to give with it, as history keeps them."},
    )
    whole: bool = field(
        default=False,
        metadata={"help": "Look at every run of the operations, and not only at the newest."},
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
        if not all(HISTORY_KEY.fullmatch(key) for key in (p.key, p.param or p.key, *p.tell)):
            raise invalid(
                "`key`, `param` or `tell` has no key run history keeps",
                "Pass a report's keys and a param's name, e.g. id and name.",
            )
        if cat is None:
            return {"latest": [], "by_param": [], "since": None}
        latest: list[tuple[str, str]] = []  # a value, with the id of a run that may be its newest
        by_param: list[tuple[str, str]] = []
        since: list[str] = []
        for operation in dict.fromkeys(p.operations):
            for kept, given, *newest in _newest(cat, operation, p):
                found, value = (by_param, given) if kept is None else (latest, kept)
                if value is not None:
                    found += ((value, run_id) for run_id in dict.fromkeys(newest))
            since += [] if p.whole else _oldest_looked_at(cat, operation)
        return {
            "latest": _told(cat, latest, p.tell),
            "by_param": _told(cat, by_param, p.tell),
            "since": max(since, default=None),
        }


def _newest(
    cat: RunCatalog, operation: str, p: LatestParams
) -> Iterator[tuple[Any, Any, str, str]]:
    """Of each value under the key, and of each value of the param among the runs that kept none
    there, the run that ended last by the clock and the one that came in last, one of which is the
    newest (`_told`); and each that says it is running: whether it is, only its process can say."""
    rows = cat.query(
        "SELECT kept, CASE WHEN kept IS NULL THEN CAST(json_extract(params_json, ?) AS TEXT) END"
        " AS given, max(coalesce(finished_at, '') || id) AS ended,"
        " max(printf('%020d', came) || id) AS last FROM"
        " (SELECT id, rowid AS came, status, finished_at, params_json, CAST(CASE WHEN"
        " json_valid(result_json) THEN json_extract(result_json, ?) END AS TEXT) AS kept"
        f" FROM runs WHERE {_ITS} ORDER BY rowid DESC LIMIT ?)"
        " WHERE ? OR json_extract(params_json, '$.dry_run') IS NOT 1"
        " GROUP BY 1, 2, CASE WHEN status = ? THEN id END",
        (
            f"$.{p.param or p.key}",
            f"$.report.{p.key}",
            operation,
            EVERY if p.whole else LOOKED_AT,
            p.dry_runs,
            RUNNING,
        ),
    )
    return (
        (row["kept"], row["given"] if p.param else None, row["ended"][-ID:], row["last"][-ID:])
        for row in rows
    )


def _oldest_looked_at(cat: RunCatalog, operation: str) -> list[str]:
    """When the oldest of the operation's runs that were looked at began; none when that was all."""
    rows = cat.query(
        f"SELECT started_at FROM runs WHERE {_ITS} ORDER BY rowid DESC LIMIT 2 OFFSET ?",
        (operation, LOOKED_AT - 1),
    )
    return [rows[0]["started_at"]] if len(rows) == 2 else []


def _told(cat: RunCatalog, found: Sequence[tuple[str, str]], tell: Sequence[str]) -> list[Report]:
    """The newest run of each value among the ones `found`."""
    rows = cat.query(
        "SELECT runs.*, json_extract(wanted.value, '$[0]') AS value, (SELECT operation FROM runs u"
        " WHERE u.id = runs.parent_run_id) AS parent_operation FROM json_each(?) wanted"
        " JOIN runs ON runs.id = json_extract(wanted.value, '$[1]')",
        (json.dumps(found),),
        row=LatestRow,
    )
    runs = cache(process_runs)
    began = beginnings(cat, [row.id for row in rows])
    in_order = [(status_of(row, runs), row) for row in last_to_end(rows, began)]
    in_order.sort(key=lambda one: one[0] != RUNNING)  # those that run come first
    newest: dict[str, Report] = {}
    for status, row in in_order:
        if row.value not in newest:
            newest[row.value] = _run(row, status, began[row.id].came, tell)
    return list(newest.values())


def _run(row: LatestRow, status: str, came: int, tell: Sequence[str]) -> Report:
    result: Mapping[str, Any] = json.loads(row.result_json or "{}")
    report = result.get("report") or {}
    return {
        "value": row.value,
        "run_id": row.id,
        "came": came,
        "operation": row.operation,
        "status": status,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "opened_by": row.opened_by,
        "parent_operation": row.parent_operation,
        "handed_by": row.handed_by,  # the run that handed this one its work: it is no child of it
        "codes": [error.get("code") for error in result.get("errors") or ()],
        "report": {key: report.get(key) for key in tell},
    }
