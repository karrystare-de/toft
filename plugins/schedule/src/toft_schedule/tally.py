"""`schedule.tally`: what the global view shows of a level's schedule."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator

from toft.core.errors import HandlerError
from toft.dispatch import Busy, Daily, Held, Span, Tallied, Tally, TallyHandler
from toft_schedule import clock
from toft_schedule.catalog import ScheduleCatalog
from toft_schedule.entries import Entries
from toft_schedule.occurring import Occurrence
from toft_schedule.params import ENTRY
from toft_schedule.reading import Read, moments

HOURS = {"meeting": Daily.MEETING_SECONDS, "time_block": Daily.BLOCK_SECONDS}


class TallySchedule(TallyHandler):
    """Count the level's entries, and the hours of its meetings and its time blocks (modules only).

    When it is asked to, it says instead when the level's owner is busy, and never with what. Hours
    are told up to now. Two that are on at once both count, and one of whole days has no hours. A
    series counts on each day that it falls on, as it is on that day. A deadline takes no time, nor
    does one that says so of itself (`free`), as a birthday: nobody is busy with these."""

    name = "schedule.tally"
    module = "schedule"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        read = self._read(span)
        now = clock.now()
        hours = {name: defaultdict[int, float](float) for name in HOURS.values()}
        for one in self._taking(read):
            if one.span.all_day:
                continue
            begin, end = moments(one.span)
            for day, took in span.seconds(begin, min(end, now)).items():
                hours[HOURS[one.kind]][day] += took
        for issue in read.warnings():  # one that is left out may be on in any of these hours
            raise HandlerError(issue.category, issue.code, issue.message, issue.hint)
        return Tally(
            {Held.ENTRIES: self._entries()},
            {name: [round(took[day]) for day in range(len(span))] for name, took in hours.items()},
        )

    def busy(self, span: Span) -> Busy:
        read = self._read(span)
        found = [one.span for one in self._taking(read)]
        return Busy(
            sorted(moments(one) for one in found if not one.all_day),
            sorted((one.first, one.last) for one in found if one.all_day),
            left_out=read.lost + read.damaged + read.elsewhere,
        )

    def _read(self, span: Span) -> Read:
        return Read(Entries(self.context), span.since, span.until, clock.zone())

    def _taking(self, read: Read) -> Iterator[Occurrence]:
        """Those of the level's own that take time."""
        found = (one for one, _, _ in read.found(personal=False))
        return (one for one in found if one.kind in HOURS and not one.free)

    def _entries(self) -> int:
        catalog = ScheduleCatalog.existing(self.context.tenant)
        if catalog is None:
            return 0
        with catalog:
            ids = set(catalog.ids())
        return len(ids - self.away(ENTRY))


TALLIED = Tallied(
    TallySchedule.name,
    held=(Held.ENTRIES,),
    daily=(Daily.MEETING_SECONDS, Daily.BLOCK_SECONDS),
    busy=True,
)
