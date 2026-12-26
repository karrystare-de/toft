"""What the schedule operations start from: the entries a call reaches."""

from __future__ import annotations

from toft.dispatch import Handler
from toft_schedule.entries import Entries


class ScheduleHandler(Handler):
    module = "schedule"

    @property
    def entries(self) -> Entries:
        return Entries(self.context)


class ScheduleRead(ScheduleHandler):
    """Base of what only reads: it makes no catalog, and is never recorded."""

    safety_tier = "S0"
    reads_only = True
    recorded = False


class ScheduleChange(ScheduleHandler):
    safety_tier = "S1"
