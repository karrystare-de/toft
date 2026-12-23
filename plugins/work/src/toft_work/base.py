"""What the work operations start from: the tasks a call reaches."""

from __future__ import annotations

from toft.dispatch import Handler
from toft_work.tasks import Tasks


class WorkHandler(Handler):
    module = "work"

    @property
    def tasks(self) -> Tasks:
        return Tasks(self.context)


class WorkRead(WorkHandler):
    """Base of what only reads: it makes no catalog, and is never recorded."""

    safety_tier = "S0"
    reads_only = True
    recorded = False


class WorkChange(WorkHandler):
    safety_tier = "S1"
