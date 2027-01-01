"""`runs.ran`: of each thing that some operations run (a saved query, by the fetches that run it),
how often it ran in the last days, its newest runs, each with how it went, and which notebooks and
presets run it. A list of thousands asks it once, and the page of one thing for that one.

**What a run was of** is the `id` that its report kept, else the `name` it was asked for: a run that
was refused or cancelled kept no id, and one that an older toft made may have none either. Whoever
asks knows which ids and names are one thing, and since when (`after`): the name was another thing's
before it was made. An index holds it for each run (`OF` of `toft.runs.catalog`), so none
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
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import cache
from itertools import chain
from typing import Any, NamedTuple

from toft.core import ages
from toft.core.params import Params
from toft.runs.catalog import BEGAN, INTERRUPTED, OF, RUNNING, RunCatalog, process_runs, status_of
from toft.runs.listing import HISTORY_KEY
from toft.runs.presets import Presets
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
            "for (default: of everything)."
        },
    )
    after: Mapping[str, str] = field(
        default_factory=dict,
        metadata={
            "help": "By what a run was of, an id: only its runs that came after it, as another "
            "thing had that name until then."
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


class CameRow(NamedTuple):
    """The runs of one thing that were made in one place. `newest`: the row of the last one;
    `came`: those of all, as one text, when more than the last one are to be told."""

    of: str
    notebook: str | None
    newest: int
    came: str | None
    runs: int
    lately: int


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
    """How often each thing ran lately, its newest runs, and what runs it (modules only)."""

    name = "runs.ran"
    params_cls = RanParams
    hidden = True

    def run(self, cat: RunCatalog | None, p: RanParams) -> Report:
        _check(p)
        if cat is None:
            return {"ran": [], "presets": []}
        ran = _ran(cat, p)
        told = [(one, one.came[: p.last]) for one in ran]
        processes = cache(process_runs)
        rows = _rows(cat, [came for _, its in told for came in its], p.tell)
        return {
            "ran": [
                {
                    "of": one.of,
                    "times": one.times,
                    "runs": [  # one that was cleaned away since is not told
                        _told(row, processes, p.tell)
                        for came in its
                        if (row := rows.get(came)) is not None
                    ],
                    "notebooks": one.notebooks,
                }
                for one, its in told
            ],
            "presets": self.presets(cat, p),
        }

    def presets(self, cat: RunCatalog, p: RanParams) -> list[Report]:
        """The level's own presets of these operations, each with what its run would be of."""
        kept = [
            (row, of)
            for row in cat.presets().values()
            if row.operation in p.operations
            and (of := _of(json.loads(row.params_json))) is not None
            and (p.of is None or of in p.of)
        ]
        if not kept:
            return []
        names = {
            one.id: one.name.shown for one in Presets(self.context).named.every(personal=False)[0]
        }
        found = [
            {"id": row.id, "name": names[row.id], "operation": row.operation, "of": of}
            for row, of in kept
            if row.id in names  # one in the trash makes no run
        ]
        return sorted(found, key=lambda one: str(one["name"]))


def _of(params: Mapping[str, Any]) -> str | None:
    """What a run with these params is of, before it has a report: as `OF` has it of one that kept
    no id, but for the id it is asked to hold the name to."""
    of = params.get("id") or params.get("name")
    return of if isinstance(of, str) else None


class RanOf:
    """The runs of one thing: in each notebook that made some, and in none (None)."""

    def __init__(self, of: str) -> None:
        self.of = of
        self._rows: list[CameRow] = []

    def add(self, row: CameRow) -> None:
        self._rows.append(row)

    @property
    def came(self) -> list[int]:
        """The rows of its runs, the newest first: of all of them, or only of the last one."""
        rows = (row.came.split(",") if row.came else [row.newest] for row in self._rows)
        return sorted(map(int, chain.from_iterable(rows)), reverse=True)

    @property
    def newest(self) -> int:
        return max(row.newest for row in self._rows)

    @property
    def times(self) -> int:
        """How many of its runs began in the days that are counted."""
        return sum(row.lately for row in self._rows)

    @property
    def notebooks(self) -> dict[str, int]:
        """How many each notebook made, the one that did last first."""
        made = sorted(((row.newest, row.notebook, row.runs) for row in self._rows), reverse=True)
        return {name: runs for _, name, runs in made if name}


def _check(p: RanParams) -> None:
    if not p.operations:
        raise invalid("`operations` names none", "Name one or more, e.g. query.fetch_many.")
    if p.last < 1:
        raise invalid("`last` is below 1", "Give how many runs to tell of each, e.g. 5.")
    if not 0 < p.days <= DAYS_MAX:
        raise invalid(f"`days` is not 1 to {DAYS_MAX:,}", "Give how many days to count, e.g. 30.")
    if not all(HISTORY_KEY.fullmatch(key) for key in p.tell):
        raise invalid("`tell` has what is no param's name", "Pass params' names, e.g. profile.")


def _which(p: RanParams) -> tuple[str, tuple[str, ...]]:
    """The condition for the runs that are asked about, and its values."""
    operations = tuple(dict.fromkeys(p.operations))
    where = f"operation IN ({', '.join('?' * len(operations))})"
    if p.of is None:
        return f"{where} AND {OF} IS NOT NULL", operations
    these = tuple(dict.fromkeys(p.of))
    return f"{where} AND {OF} IN ({', '.join('?' * len(these))})", (*operations, *these)


def _ran(cat: RunCatalog, p: RanParams) -> list[RanOf]:
    """Each thing that ran, the one that ran last first."""
    since = int((ages.now() - timedelta(days=p.days)).timestamp())
    where, values = _which(p)
    ran: dict[str, RanOf] = {}
    older = set()  # has runs by a name, maybe of a thing that had it before
    for row in _grouped(cat, where, values, since, p.last):
        if row.of in p.after:
            older.add(row.of)
        else:
            ran.setdefault(row.of, RanOf(row.of)).add(row)
    for of in older:
        first = cat.one("SELECT rowid AS came FROM runs WHERE id > ? LIMIT 1", (p.after[of],))
        if first is None:
            continue
        its, given = _which(replace(p, of=[of]))
        for row in _grouped(cat, f"{its} AND rowid >= ?", (*given, first["came"]), since, p.last):
            ran.setdefault(of, RanOf(of)).add(row)
    return sorted(ran.values(), key=lambda one: one.newest, reverse=True)


def _grouped(
    cat: RunCatalog, where: str, values: Sequence[Any], since: int, last: int
) -> list[CameRow]:
    """All that is asked of the runs in one look at the index, which is taken from it first
    (MATERIALIZED), as SQLite would read each run again to group by it. Their rows come as one
    text: thousands of them one by one take twice as long. `since`: when the days that are counted
    began, as a run's own start says it: the clock may have been wrong for a while."""
    return cat.query(
        f"WITH told AS MATERIALIZED (SELECT {OF} AS of, notebook, rowid AS came, {BEGAN} AS began"
        f" FROM runs WHERE {where}) SELECT of, notebook, max(came) AS newest,"
        f" {'group_concat(came)' if last > 1 else 'NULL'} AS came, count(*) AS runs,"
        " count(*) FILTER (WHERE began >= ?) AS lately FROM told GROUP BY of, notebook",
        (*values, since),
        row=CameRow,
    )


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
