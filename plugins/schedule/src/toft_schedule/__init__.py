"""toft-schedule: the owner's meetings, deadlines and time blocks. When each is, how long it lasts
and how it repeats, kept in the schedule catalog; the title, tags and links of each are its
artifact's. It never runs anything."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource, to_undo
from toft_schedule.catalog import ScheduleCatalog
from toft_schedule.changes import HANDLERS as CHANGES
from toft_schedule.configs import ScheduleConfig
from toft_schedule.doctor import Doctor
from toft_schedule.free import HANDLERS as FREE
from toft_schedule.importing import HANDLERS as IMPORTING
from toft_schedule.listing import HANDLERS as READS
from toft_schedule.params import ENTRY
from toft_schedule.saying import HANDLERS as SAYING
from toft_schedule.tally import TALLIED, TallySchedule
from toft_schedule.undo import HANDLERS as UNDOING
from toft_schedule.written import HANDLERS as WRITTEN

MODULE = ModuleSpec(
    "schedule",
    ScheduleConfig,
    (*READS, *FREE, *SAYING, *CHANGES, *WRITTEN, *IMPORTING, *UNDOING, Doctor, TallySchedule),
    artifact_types=(ENTRY,),
    shared_names=(ENTRY,),  # two meetings may have one title
    catalog=ScheduleCatalog,
    tally=TALLIED,
    names={
        # the titles of the entries, those that are not over first: the tenant's, then
        # personal:TITLE
        "schedule_change": to_undo("schedule"),
        ENTRY: NameSource("schedule.names", key="entries", where={"type": ENTRY}, typed="typed"),
    },
)

__all__ = ["MODULE"]
