"""`runs.makers`: what made each of some runs: the run it is a part of and what that was about
(the pipeline's name), or else what its session was opened by, and the notebook. A list of what
runs left behind (a lake table's versions, each with its run's id) asks it for all of them in one
read."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from toft.core.params import Params
from toft.runs.catalog import RunCatalog, RunRow
from toft.runs.listing import about
from toft.runs.reading import Read, Report


@dataclass(frozen=True, kw_only=True)
class MakersParams(Params):
    runs: list[str] = field(metadata={"help": "The runs, each by its whole id."})


@dataclass(frozen=True, kw_only=True)
class MadeRow(RunRow):
    """A run, with the operation and the params of the run it is a child of."""

    parent_operation: str | None
    parent_params_json: str | None


class RunMakers(Read):
    """Say of some runs what made each: the run it is a part of, or where it was started."""

    name = "runs.makers"
    params_cls = MakersParams
    hidden = True

    def run(self, cat: RunCatalog | None, p: MakersParams) -> Report:
        rows = () if cat is None else cat.query(
            "SELECT runs.*, up.operation AS parent_operation, up.params_json AS parent_params_json"
            " FROM (SELECT DISTINCT value FROM json_each(?)) wanted JOIN runs"
            " ON runs.id = wanted.value LEFT JOIN runs up ON up.id = runs.parent_run_id",
            (json.dumps(p.runs),),
            row=MadeRow,
        )  # fmt: skip
        return {"runs": [_told(row) for row in rows]}


def _told(row: MadeRow) -> Report:
    return {
        "run_id": row.id,
        "operation": row.operation,
        "opened_by": row.opened_by,
        "notebook": row.notebook,
        "parent_operation": row.parent_operation,
        "parent_about": about(json.loads(row.parent_params_json or "{}")),
    }
