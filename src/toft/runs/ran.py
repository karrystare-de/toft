"""`runs.ran`: of each thing that some operations run (a saved query, by the fetches that run it),
how often it ran in the last days, its newest runs, each with how it went, and which notebooks and
presets run it. A list of thousands asks it once, and the page of one thing for that one.

**What a run was of** is the `id` that its report kept, else the `name` it was asked for: a run that
was refused or cancelled kept no id, and one that an older toft made may have none either. Whoever
asks knows which ids and names are one thing, and since when (`after`): the name was another thing's
before it was made. An index holds it for each run (`OF` of `toft.runs.catalog`), so none
but those that are told are read, however long the history is. However many things are asked about,
it takes the same few questions.

**Which notebook made a run** is told by the name of its file, all that a run keeps of it, and by
its place in the level's folder (`sessions.notebooks`). Where several notebooks have the name, each
run is of the one that its session ran in.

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
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache, cached_property
from itertools import chain
from typing import Any, NamedTuple

from toft.core import ages
from toft.core.params import Params
from toft.runs.catalog import BEGAN, INTERRUPTED, OF, RUNNING, RunCatalog, process_runs, status_of
from toft.runs.listing import HISTORY_KEY
from toft.runs.presets import Presets
from toft.runs.reading import Read, Report, invalid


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
        default=ages.LATELY,
        metadata={"help": f"Count the runs of so many days (default {ages.LATELY})."},
    )
    tell: list[str] = field(
        default_factory=list,
        metadata={"help": "Params of a run to give with it, as history keeps them."},
    )
    notebooks: bool = field(
        default=False, metadata={"help": "Tell which notebooks made some of the runs, too."}
    )


class CameRow(NamedTuple):
    """The runs of one thing that were made in notebooks of one name. `newest`: the row of the last
    one; `came`: those of all, as one text, when more than the last one are asked for."""

    of: str
    notebook: str | None
    newest: int
    came: str | None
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
        since = _since(p)
        if cat is None:
            return {"ran": [], "presets": []}
        ran = _ran(cat, p, since)
        places = self.places(cat, ran) if p.notebooks else None
        told = [(one, one.last(p.last)) for one in ran]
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
                    **({} if places is None else {"notebooks": one.notebooks(places)}),
                }
                for one, its in told
            ],
            "presets": self.presets(cat, p),
        }

    def places(self, cat: RunCatalog, ran: Sequence[RanOf]) -> Places:
        """Where the notebooks are that made these runs. The runs of a name that several have are
        looked up one by one, and no others: that reads each of them, not the index alone."""
        names = {name for one in ran for name in one.made_in}
        said = self.context.read("sessions.notebooks", names=sorted(names)).report["notebooks"]
        kept: dict[str, list[Report]] = {}
        for notebook in said:
            kept.setdefault(notebook["name"], []).append(notebook)
        several = {name for name, its in kept.items() if len(its) > 1}
        rows = [came for one in ran for name in several for came in one.made_in.get(name, ())]
        ran_in = {
            token: one["place"] for its in kept.values() for one in its for token in one["sessions"]
        }
        return Places(
            {name: its[0]["place"] for name, its in kept.items() if name not in several},
            {came: ran_in.get(session) for came, session in _sessions(cat, rows).items()},
        )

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


class Places(NamedTuple):
    """Where in the level's folder the notebooks are that made some runs, None for one that is
    elsewhere: by the file's name, and by the run's row where several notebooks have the name."""

    of_name: Mapping[str, str | None]
    of_run: Mapping[int, str | None]


class RanOf:
    """The runs of one thing: in the notebooks of each name that made some, and in none (None)."""

    def __init__(self, of: str) -> None:
        self.of = of
        self._rows: list[CameRow] = []

    def add(self, row: CameRow) -> None:
        self._rows.append(row)

    def last(self, most: int) -> list[int]:
        """The rows of its last runs, up to `most`, the newest first."""
        if most == 1:
            return [self.newest]
        every = chain.from_iterable(_rows_of(row) for row in self._rows)
        return sorted(every, reverse=True)[:most]

    @property
    def newest(self) -> int:
        return max(row.newest for row in self._rows)

    @property
    def times(self) -> int:
        """How many of its runs began in the days that are counted."""
        return sum(row.lately for row in self._rows)

    @cached_property
    def made_in(self) -> dict[str, list[int]]:
        """The rows of its runs by the name of the notebook's file that made them."""
        return {row.notebook: _rows_of(row) for row in self._rows if row.notebook}

    def notebooks(self, places: Places) -> list[Report]:
        """How many each notebook made, the one that did last first."""
        made: dict[tuple[str, str | None], list[int]] = {}
        for name, rows in self.made_in.items():
            for came in rows:
                place = places.of_run[came] if came in places.of_run else places.of_name.get(name)
                made.setdefault((name, place), []).append(came)
        last_first = sorted(made.items(), key=lambda one: max(one[1]), reverse=True)
        return [{"name": n, "place": at, "times": len(its)} for (n, at), its in last_first]


def _rows_of(row: CameRow) -> list[int]:
    return [int(came) for came in row.came.split(",")] if row.came else [row.newest]


def _since(p: RanParams) -> int:
    """When the days that are counted began, in seconds as the index has them; INVALID_PARAMS for
    what can find nothing."""
    if not p.operations:
        raise invalid("`operations` names none", "Name one or more, e.g. query.fetch_many.")
    if p.last < 1:
        raise invalid("`last` is below 1", "Give how many runs to tell of each, e.g. 5.")
    if not all(HISTORY_KEY.fullmatch(key) for key in p.tell):
        raise invalid("`tell` has what is no param's name", "Pass params' names, e.g. profile.")
    return int(ages.days_back(p.days).timestamp())


# where the runs of some things begin: each with the first run that came after the id it is given
_AFTER = (
    "after AS MATERIALIZED (SELECT key AS name, (SELECT later.rowid FROM runs later"
    " WHERE later.id > asked.value ORDER BY later.id LIMIT 1) AS first FROM json_each(?) asked), "
)


def _ran(cat: RunCatalog, p: RanParams, since: int) -> list[RanOf]:
    """Each thing that ran, the one that ran last first."""
    operations = tuple(dict.fromkeys(p.operations))
    of_these = f"operation IN ({', '.join('?' * len(operations))})"
    which, values = f"{OF} IS NOT NULL", operations
    if p.of is not None:
        these = tuple(dict.fromkeys(p.of))
        which, values = f"{OF} IN ({', '.join('?' * len(these))})", (*operations, *these)
    whole = p.last > 1 or p.notebooks
    rows = _grouped(cat, "", f"runs WHERE {of_these} AND {which}", values, since, whole)
    # they have runs by a name, maybe of a thing that had it before
    older = {row.of: p.after[row.of] for row in rows if row.of in p.after}
    if older:
        rows = [row for row in rows if row.of not in older]
        begins = f"after CROSS JOIN runs WHERE {of_these} AND {OF} = after.name"
        its = (json.dumps(older), *operations)
        rows += _grouped(cat, _AFTER, f"{begins} AND runs.rowid >= after.first", its, since, whole)
    ran: dict[str, RanOf] = {}
    for row in rows:
        ran.setdefault(row.of, RanOf(row.of)).add(row)
    return sorted(ran.values(), key=lambda one: one.newest, reverse=True)


def _grouped(
    cat: RunCatalog, before: str, these: str, values: Sequence[Any], since: int, whole: bool
) -> list[CameRow]:
    """All that is asked of `these` runs in one look at the index, which is taken from it first
    (MATERIALIZED), as SQLite would read each run again to group by it. Their rows come as one
    text, when it is the `whole` of them that is asked for: thousands of them one by one take twice
    as long. `since`: when the days that are counted began, as a run's own start says it: the clock
    may have been wrong for a while. `before`: what the rest looks at."""
    return cat.query(
        f"WITH {before}told AS MATERIALIZED (SELECT {OF} AS of, notebook, runs.rowid AS came,"
        f" {BEGAN} AS began FROM {these}) SELECT of, notebook, max(came) AS newest,"
        f" {'group_concat(came)' if whole else 'NULL'} AS came,"
        " count(*) FILTER (WHERE began >= ?) AS lately FROM told GROUP BY of, notebook",
        (*values, since),
        row=CameRow,
    )


def _sessions(cat: RunCatalog, rows: Sequence[int]) -> dict[int, str | None]:
    """The session that each of these rows' runs was made in."""
    if not rows:
        return {}
    found = cat.query(
        "SELECT r.rowid AS came, r.session_id FROM json_each(?) wanted"
        " JOIN runs r ON r.rowid = wanted.value",
        (json.dumps(rows),),
    )
    return {row["came"]: row["session_id"] for row in found}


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
