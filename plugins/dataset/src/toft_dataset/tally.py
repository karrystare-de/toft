"""`dataset.tally`: what the global view shows of a level's lake tables."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from itertools import pairwise

from toft.core.errors import HandlerError
from toft.core.scoped_paths import ReadOnlyPath
from toft.dispatch import Daily, Held, Span, Tallied, Tally, TallyHandler
from toft_dataset import refs
from toft_dataset.handlers import DatasetHandler, Reading, delta_sizes


class TallyTables(TallyHandler, DatasetHandler):
    """Count the lakes' tables and, when asked, how large they were on each day (modules only).

    That is as the day ended, with how much they grew on it. A table is as large as the files of its
    version of then: an older version's, which stay in its folder, are not in it. Each table's own
    log tells, and no table is opened. A dropped table is in none of the days. A day is not known
    when the log of one table doesn't go back to it, or can't be read."""

    name = "dataset.tally"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        ask = Reading(self.context)
        lakes = [refs.with_folder(ask, row) for row in refs.lakes(ask)]
        tables = [(lake, name) for lake in lakes for name in refs.scan(lake.root)[0]]
        held = {Held.LAKE_TABLES: len(tables)}
        if not sizes:
            return Tally(held)
        roots = {lake.alias: lake.root.os_path_to_read() for lake, _ in tables}
        each = (_sizes(refs.log_of(lake, roots[lake.alias], name), span) for lake, name in tables)
        ends = _in_all(each, len(span.moments))
        grew = [None if was is None or now is None else now - was for was, now in pairwise(ends)]
        return Tally(held, {Daily.LAKE_SIZE: ends[1:], Daily.LAKE_GROWTH: grew})


def _sizes(log: ReadOnlyPath | None, span: Span) -> Sequence[int | None]:
    """The table's bytes at each midnight of `span`; not known at any when its log can't be read."""
    if log is None:  # dropped just now
        return [0] * len(span.moments)
    try:
        return delta_sizes().sizes_at(log, span.moments)
    except (OSError, ValueError, KeyError, TypeError, HandlerError):  # half an entry, say
        return [None] * len(span.moments)


def _in_all(each: Iterable[Sequence[int | None]], moments: int) -> list[int | None]:
    """The tables' bytes together; of a moment that one can't tell of, nothing is known."""
    total: list[int | None] = [0] * moments
    for one in each:
        total = [
            None if was is None or more is None else was + more
            for was, more in zip(total, one, strict=True)
        ]
    return total


TALLIED = Tallied(
    TallyTables.name, held=(Held.LAKE_TABLES,), daily=(Daily.LAKE_SIZE, Daily.LAKE_GROWTH)
)
