"""`runs.ran`: of each thing that some operations run (a saved query, by the fetches that run it),
how often it ran in the last days, and its newest runs, each with how it went. A list of thousands
asks it once, and the page of one thing for the last few runs of that one.

**What a run was of** is the `id` that its report kept, else the `name` it was asked for: a run that
was refused or cancelled kept no id, and one that an older toft made may have none either. Whoever
asks knows which ids and names are one thing, and whether the name was another thing's then: a
run's id says when it began. An index holds it for each run (`OF` of `toft.runs.catalog`), so none
but those that are told are read, however long the history is.

**A run may have handed its work on** (`handed_by`): a saved query's fetch_many is over once it
found the SQL, and the cursor's own run has the rows, the time and what went wrong. What is told
here is that one's.

**The time of a cursor** is what its source worked (`seconds` of its metrics), never how long it was
open: its reader may look at the first rows for minutes. One that kept none is told without.

The newest run is the one that came in last, as in `toft.runs.order`, and the last days begin with
the first run that the clock had in them."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cache
from typing import NamedTuple

from toft.core import ages
from toft.core.params import Params
from toft.runs.catalog import INTERRUPTED, OF, RUNNING, RunCatalog, process_runs, status_of
from toft.runs.listing import HISTORY_KEY
from toft.runs.reading import Read, Report, invalid

DAYS = 30
DAYS_MAX = 36_500


@dataclass(frozen=True, kw_only=True)
class RanParams(Params):
    operations: list[str] = field(metadata={"help": "Runs of these operations."})
    of: list[str] | None = field(
        default=None,
        metadata={
            "help": "Only the runs of these, each by the id a run keeps or the name it was asked "
            "for, and the notebooks that made them (default: of everything)."
        },
    )
    last: int = field(default=1, metadata={"help": "Tell this many runs of each, the newest."})
    days: int = field(
        default=DAYS, metadata={"help": f"Count the runs of so many days (default {DAYS})."}
    )
    tell: list[str] = field(
        default_factory=list,
        metadata={"help": "Params of a run to give with it, as history keeps them."},
    )


class RanRow(NamedTuple):
    """A run, and how the one stands that did its work: the run it handed it to, or itself. A plain
    tuple, as a list has thousands."""

    came: int
    id: str
    operation: str
    started_at: str
    opened_by: str | None
    notebook: str | None
    work_id: str
    status: str
    pid: int | None
    process_started: str | None
    finished_at: str | None
    rows: int | None
    seconds: float | None
    code: str | None
    told: str  # the params that were asked for, as a list of JSON


class Ran(Read):
    """How often each thing ran lately, and its newest runs (modules only)."""

    name = "runs.ran"
    params_cls = RanParams
    hidden = True

    def run(self, cat: RunCatalog | None, p: RanParams) -> Report:
        _check(p)
        if cat is None:
            return {"ran": []}
        times = _times(cat, p)
        newest = [(of, came) for of, _, came in times]
        if p.last > 1:
            newest = [(of, came) for of, _, _ in times for came in _last(cat, p, of)]
        runs: dict[str, list[Report]] = {}
        processes = cache(process_runs)
        rows = _rows(cat, [came for _, came in newest], p.tell)
        for of, came in newest:
            if (row := rows.get(came)) is not None:  # one that was cleaned away since is not told
                runs.setdefault(of, []).append(_told(row, processes, p.tell))
        ran = [{"of": of, "times": n, "runs": runs.get(of, [])} for of, n, _ in times]
        if p.of is not None:
            ran = [{**one, "notebooks": _notebooks(cat, p, one["of"])} for one in ran]
        return {"ran": ran}


def _check(p: RanParams) -> None:
    if not p.operations:
        raise invalid("`operations` names none", "Name one or more, e.g. query.fetch_many.")
    if p.last < 1:
        raise invalid("`last` is below 1", "Give how many runs to tell of each, e.g. 5.")
    if not 0 < p.days <= DAYS_MAX:
        raise invalid(f"`days` is not 1 to {DAYS_MAX:,}", "Give how many days to count, e.g. 30.")
    if not all(HISTORY_KEY.fullmatch(key) for key in p.tell):
        raise invalid("`tell` has what is no param's name", "Pass params' names, e.g. profile.")


def _which(p: RanParams, of: Sequence[str] | None) -> tuple[str, tuple[str, ...]]:
    """The condition for the runs that are asked about, and its values."""
    operations = tuple(dict.fromkeys(p.operations))
    where = f"operation IN ({', '.join('?' * len(operations))})"
    if of is None:
        return f"{where} AND {OF} IS NOT NULL", operations
    these = tuple(dict.fromkeys(of))
    return f"{where} AND {OF} IN ({', '.join('?' * len(these))})", (*operations, *these)


def _times(cat: RunCatalog, p: RanParams) -> list[tuple[str, int, int]]:
    """Each thing that ran, the one that ran last first: how often in the last days, and the row of
    its newest run. What a run was of is taken from the index first (MATERIALIZED): SQLite would
    read each run again to group by it."""
    began = ages.stamp(ages.now() - timedelta(days=p.days))
    first = cat.query(
        "SELECT rowid AS came FROM runs WHERE started_at >= ? ORDER BY started_at LIMIT 1", (began,)
    )
    since = first[0]["came"] if first else None  # none began in them
    where, values = _which(p, p.of)
    rows = cat.query(
        f"WITH told AS MATERIALIZED (SELECT {OF} AS of, rowid AS came FROM runs WHERE {where})"
        " SELECT of, total(came >= ?) AS times, max(came) AS newest FROM told"
        " GROUP BY of ORDER BY newest DESC",
        (*values, since),
    )
    return [(row["of"], int(row["times"]), row["newest"]) for row in rows]


def _last(cat: RunCatalog, p: RanParams, of: str) -> list[int]:
    where, values = _which(p, (of,))
    rows = cat.query(
        f"SELECT rowid AS came FROM runs WHERE {where} ORDER BY rowid DESC LIMIT ?",
        (*values, p.last),
    )
    return [row["came"] for row in rows]


def _notebooks(cat: RunCatalog, p: RanParams, of: str) -> dict[str, int]:
    """The notebooks whose sessions ran it, and how often each did, as far back as history goes."""
    where, values = _which(p, (of,))
    rows = cat.query(
        f"SELECT notebook, count(*) AS times FROM runs WHERE {where} AND notebook IS NOT NULL"
        " GROUP BY notebook ORDER BY max(rowid) DESC",
        values,
    )
    return {row["notebook"]: row["times"] for row in rows}


# of a result as history keeps it, and of none
_RESULT = "CASE WHEN json_valid(w.result_json) THEN w.result_json ELSE '{}' END"


def _rows(cat: RunCatalog, newest: Sequence[int], tell: Sequence[str]) -> dict[int, RanRow]:
    """The runs of these rows, by their rows. SQLite takes the few words out of each result: it
    does so in a third of the time that Python needs to read them whole."""
    told = ", ".join("json_extract(r.params_json, ?)" for _ in tell)
    rows = cat.query(
        "SELECT r.rowid AS came, r.id, r.operation, r.started_at, r.opened_by, r.notebook,"
        " w.id AS work_id, w.status, w.pid, w.process_started, w.finished_at,"
        f" json_extract({_RESULT}, '$.metrics.rows') AS rows,"
        f" json_extract({_RESULT}, '$.metrics.seconds') AS seconds,"
        f" json_extract({_RESULT}, '$.errors[0].code') AS code, json_array({told}) AS told"
        " FROM json_each(?) wanted JOIN runs r ON r.rowid = wanted.value"
        " JOIN runs w ON w.rowid = coalesce("
        "(SELECT max(h.rowid) FROM runs h WHERE h.handed_by = r.id), r.rowid)",
        (*(f"$.{key}" for key in tell), json.dumps(newest)),
        row=RanRow,
    )
    return {row.came: row for row in rows}


def _told(
    row: RanRow, processes: Callable[[int | None, str | None], bool], tell: Sequence[str]
) -> Report:
    status = status_of(row, processes)
    return {
        "run_id": row.id,
        "operation": row.operation,
        "status": status,
        "started_at": row.started_at,
        "seconds": _seconds(row, status),
        "rows": row.rows,
        "code": row.code,
        "opened_by": row.opened_by,
        "notebook": row.notebook,
        "params": dict(zip(tell, json.loads(row.told), strict=True)) if tell else {},
    }


def _seconds(row: RanRow, status: str) -> float | None:
    """How long it took; None while it runs, and where nobody can tell."""
    if row.seconds is not None:
        return row.seconds
    if row.work_id != row.id or status in (RUNNING, INTERRUPTED) or row.finished_at is None:
        return None
    began, ended = (datetime.fromisoformat(at) for at in (row.started_at, row.finished_at))
    seconds = (ended - began).total_seconds()
    return None if seconds < 0 else round(seconds, 3)  # the clock was put back meanwhile
