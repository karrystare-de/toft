"""Which of two runs is the newer one. The clock doesn't say it: a computer's clock may be put back,
by its owner, or once another system on it left it hours ahead, and a run's id, its start and its
end are all of the clock's time. The newest run is the one that came in last. SQLite gives each new
row of `runs` a number above every other (`rowid`), and keeps them in that order.

Two things need more than that:

- a runtime call's child runs. Main hears of them once the call is over, and another run may have
  come in by then. They came in with the outermost run that they are a part of (`beginnings`);
- two runs that went on at one time: the one that began first may have ended last
  (`last_to_end`)."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

from toft.runs.catalog import RunCatalog, RunRow

PUT_BACK = timedelta(minutes=1)


def by_index(condition: str) -> str:
    """A condition on a column that has an index, for what is read in the order the runs came in.
    That index has them in the order of their ids: SQLite would read each run of an operation that
    ran often, to sort them."""
    return f"rowid IN (SELECT r.rowid FROM runs r WHERE r.{condition})"


class Began(NamedTuple):
    """When a run came in, or the outermost one that it is a part of: which row that is, and what
    the clock said."""

    came: int
    at: str


def beginnings(cat: RunCatalog, ids: Iterable[str]) -> dict[str, Began]:
    rows = cat.query(
        "WITH RECURSIVE up (of, came, at, parent) AS ("
        " SELECT id, rowid, started_at, parent_run_id FROM runs"
        " WHERE id IN (SELECT value FROM json_each(?))"
        " UNION ALL SELECT up.of, r.rowid, r.started_at, r.parent_run_id"
        " FROM up JOIN runs r ON r.id = up.parent)"
        " SELECT of, came, at FROM up",
        (json.dumps(list(ids)),),
    )
    return {row["of"]: Began(row["came"], row["at"]) for row in rows}  # the outermost comes last


def last_to_end[R: RunRow](runs: Iterable[R], began: Mapping[str, Began]) -> list[R]:
    """The runs, the last to end first; one that was cut short counts from when it began, and of two
    that ended at once the one that came in later is first.

    A run that says it began `PUT_BACK` before one that came in before it shows that the clock was
    put back between the two. Nothing says by how much, so it and all that came in after it count as
    later than all before. By less than that two runs may be out of order anyway: a run came in once
    no other process wrote the catalog."""
    back, came = timedelta(), datetime.min.replace(tzinfo=UTC)
    last = came  # to begin, and to end
    ended: list[tuple[datetime, int, str, R]] = []
    for run in sorted(runs, key=lambda run: began[run.id].came):
        at = datetime.fromisoformat(began[run.id].at)
        if came - (at + back) > PUT_BACK:
            back = last - at
        came = max(came, at + back)
        end = datetime.fromisoformat(run.finished_at or run.started_at) + back
        last = max(last, end)
        ended.append((end, began[run.id].came, run.id, run))
    ended.sort(key=lambda one: one[:3], reverse=True)
    return [run for *_, run in ended]
