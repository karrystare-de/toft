"""`runs.ended`: what was done in a level since a moment, for a page that says what an undo would
go back past: the runs that ended well, each that nothing else made, the last to end first."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from toft.contracts import Status
from toft.core.ages import parse_moment, stamp
from toft.core.params import Params
from toft.core.search import check_limit
from toft.dispatch import Outcome, Request
from toft.runs.catalog import RunCatalog, RunRow
from toft.runs.listing import about
from toft.runs.order import beginnings, last_to_end
from toft.runs.reading import Read, Report

WELL = (Status.SUCCESS, Status.PARTIAL)  # how a run that did what it was asked ended


@dataclass(frozen=True, kw_only=True)
class EndedParams(Params):
    since: str = field(metadata={"help": "The moment, a UTC timestamp: 2026-12-24T08:00:00+00:00"})
    opened_by: str | None = field(
        default=None, metadata={"help": "Only of sessions that this opened, e.g. console."}
    )
    limit: int = field(default=200, metadata={"help": "At most this many, the last to end first."})


class EndedRuns(Read):
    """The runs that ended well since a moment, but for a part of another run and for a dry run
    (modules only)."""

    name = "runs.ended"
    params_cls = EndedParams
    hidden = True

    def on_handle(self, request: Request[EndedParams]) -> Outcome:
        p, tenant = request.params, self.context.tenant
        check_limit(p.limit)
        since = stamp(parse_moment(p.since, "since"))
        assert tenant is not None  # run history is a level's
        catalog = RunCatalog.existing(tenant)
        if catalog is None:
            return Outcome(report={"runs": []})
        with catalog:
            # what is told of them apart is one index: `runs_told_apart`
            rows = catalog.query(
                "SELECT * FROM runs WHERE id IN (SELECT id FROM runs WHERE parent_run_id IS NULL "
                "AND status IN (?, ?) AND finished_at > ? AND (? IS NULL OR opened_by = ?)) "
                "AND json_extract(params_json, '$.dry_run') IS NOT 1 "
                "ORDER BY rowid DESC LIMIT ?",
                (*WELL, since, p.opened_by, p.opened_by, p.limit),
                row=RunRow,
            )
            in_order = last_to_end(rows, beginnings(catalog, [row.id for row in rows]))
        return Outcome(report={"runs": [_line(row) for row in in_order]})


def _line(row: RunRow) -> Report:
    """A run, with its params and its report as history keeps them."""
    params = json.loads(row.params_json)
    return {
        "run_id": row.id,
        "operation": row.operation,
        "about": about(params),
        "artifacts": json.loads(row.artifacts_json or "[]"),
        "params": params,
        "report": json.loads(row.result_json or "{}").get("report") or {},
        "at": row.finished_at,
    }
