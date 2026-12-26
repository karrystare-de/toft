"""`dataset.tally`: what the global view shows of a level's lake tables."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from itertools import pairwise
from typing import Any

from toft.core.errors import HandlerError
from toft.core.scoped_paths import ReadOnlyPath
from toft.dispatch import Daily, Held, Span, Tallied, Tally, TallyHandler
from toft_dataset import refs
from toft_dataset.handlers import DatasetHandler, Reading, delta_sizes

UNREADABLE = "LAKE_UNREADABLE"  # as the doctor calls it


class TallyTables(TallyHandler, DatasetHandler):
    """Count the lakes' tables and, when asked, how large they were on each day (modules only).

    That is as the day ended, with how much they grew on it. A table is as large as the files of its
    version of then: an older version's, which stay in its folder, are not in it. Each table's own
    log tells, and no table is opened. A dropped table is in none of the days. A day is not known
    when the log of one table doesn't go back to it, or can't be read. Nothing is known of the
    tables while the folder of one lake is not there, or something in it can't be looked into."""

    name = "dataset.tally"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        ask = Reading(self.context)
        lakes = [refs.with_folder(ask, row) for row in refs.lakes(ask)]
        tables, unread = _tables(lakes)
        held = {Held.LAKE_TABLES: None if unread else len(tables)}
        if not sizes:
            return Tally(held, unread=unread)
        if unread:
            none = [None] * len(span)
            return Tally(held, {Daily.LAKE_SIZE: none, Daily.LAKE_GROWTH: none}, unread=unread)
        roots = {lake.alias: lake.root.os_path_to_read() for lake, _ in tables}
        each = [_sizes(refs.log_of(lake, roots[lake.alias], name), span) for lake, name in tables]
        if None in each:
            unread = UNREADABLE
        known = [[None] * len(span.moments) if one is None else one for one in each]
        ends = _in_all(known, len(span.moments))
        grew = [None if was is None or now is None else now - was for was, now in pairwise(ends)]
        return Tally(held, {Daily.LAKE_SIZE: ends[1:], Daily.LAKE_GROWTH: grew}, unread=unread)


def _tables(lakes: Iterable[refs.VisibleLake]) -> tuple[list[tuple[refs.VisibleLake, str]], Any]:
    """The tables of the lakes; and why there may be more of them than these, None when there are
    not. A link, and a name that no table has, are none: that much is known of them."""
    tables, unread = [], None
    for lake in lakes:
        names, skipped = refs.scan(lake.root)
        tables += [(lake, name) for name in names]
        if any(isinstance(why, OSError) for why in skipped.values()):
            unread = UNREADABLE
        if not names and not skipped and not lake.root.is_dir():
            return tables, refs.folder_missing(lake.alias, lake.lake.scope).code
    return tables, unread


def _sizes(log: ReadOnlyPath | None, span: Span) -> Sequence[int | None] | None:
    """The table's bytes at each midnight of `span`; None when its log can't be read."""
    if log is None:  # dropped just now
        return [0] * len(span.moments)
    try:
        return delta_sizes().sizes_at(log, span.moments)
    except (OSError, ValueError, KeyError, TypeError, HandlerError):  # half an entry, say
        return None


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
