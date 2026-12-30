"""A job that goes on though the call which started it is over: the main that waited for it was
killed, as a notebook's kernel is when it is restarted. A saved query's load has one: its run
(`query.fetch_all`) is in main, and the one that has the rows (`db.fetch_all`) is its child.

- **It is listed by itself** while it goes on, as nothing else says that it runs. Once it ended it
  is a part of the run that started it again, as any child is.
- **The run that started it is no failure to look at** until then. After that it is one, as nobody
  knows whether that call had more to do, and its error says how the job ended: whoever makes an
  append again without a look has its rows twice. When somebody cancelled the job it is none: a call
  that still waits for it is cancelled with it (`RunHistory.finished`), and this one can't be."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from toft.runs.catalog import RUNNING, RunCatalog, RunRow, status_of

type Runs = Callable[[int | None, str | None], bool]  # `process_runs`


@dataclass(frozen=True, kw_only=True)
class _Run:
    """A run, as far as its status is told by, and the one that started it."""

    id: str
    by: str | None
    status: str
    pid: int | None
    process_started: str | None
    finished_at: str | None


_AS_RUN = "id, parent_run_id AS by, status, pid, process_started, finished_at FROM runs"


def going_on(cat: RunCatalog, runs: Runs) -> dict[str, str]:
    """The jobs that go on though the run that started them is over, each with that run."""
    live = f"SELECT {_AS_RUN} WHERE status = ? AND finished_at IS NULL"
    started = {
        row.id: row.by
        for row in cat.query(live, (RUNNING,), row=_Run)
        if row.by is not None and status_of(row, runs) == RUNNING
    }
    if not started:
        return {}
    of = f"SELECT {_AS_RUN} WHERE id IN (SELECT value FROM json_each(?))"
    by = cat.query(of, (json.dumps(list(started.values())),), row=_Run)
    over = {row.id for row in by if status_of(row, runs) != RUNNING}
    return {job: by_ for job, by_ in started.items() if by_ in over}


@dataclass(frozen=True, kw_only=True)
class EndedJob:
    """How a job ended."""

    by: str
    id: str
    operation: str
    status: str
    came: int  # `toft.runs.order`

    def said(self) -> str:
        """It, for the run that started it and was cut short."""
        return (
            f"the call was cut short, but the job that it had started has ended: {self.operation}, "
            f"{self.status}. Look at what that did before you run this again: toft runs show "
            f"{self.id}"
        )


def ended_jobs(cat: RunCatalog, run_ids: Iterable[str]) -> dict[str, EndedJob]:
    """The last job of each of these runs that had started one, when it has ended: not an earlier
    one, whose end says nothing of what came after it."""
    rows = cat.query(
        "SELECT parent_run_id AS by, id, operation, status, max(rowid) AS came FROM runs"
        " WHERE parent_run_id IN (SELECT value FROM json_each(?)) AND runtime IS NOT NULL"
        " GROUP BY parent_run_id",
        (json.dumps(list(run_ids)),),
        row=EndedJob,
    )
    return {row.by: row for row in rows if row.status != RUNNING}


def started_by(cat: RunCatalog, run_id: str) -> list[RunRow]:
    """The runs that this one started and that have no end, the last one first."""
    return cat.query(
        "SELECT * FROM runs WHERE parent_run_id = ? AND status = ? AND finished_at IS NULL"
        " ORDER BY rowid DESC",
        (run_id, RUNNING),
        row=RunRow,
    )
