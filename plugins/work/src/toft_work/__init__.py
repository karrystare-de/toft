"""toft-work: the owner's tasks and initiatives. What is to be done, by when, how it repeats and
what it waits for, and the longer work it is part of, kept in the work catalog; the title, tags and
links of each are its artifact's."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec, NameSource, to_undo
from toft_work.catalog import WorkCatalog
from toft_work.changes import HANDLERS as CHANGES
from toft_work.doctor import Doctor
from toft_work.initiative_changes import HANDLERS as INITIATIVE_CHANGES
from toft_work.initiative_lists import HANDLERS as INITIATIVE_READS
from toft_work.initiative_params import INITIATIVE
from toft_work.lines import ReadLine
from toft_work.listing import HANDLERS as READS
from toft_work.many import CreateFor, MadeFor, UndoFor
from toft_work.params import TASK, TASK_NAMES
from toft_work.searching import HANDLERS as SEARCHES
from toft_work.several import HANDLERS as SEVERAL
from toft_work.tally import TALLIED, TallyTasks
from toft_work.undo import Undo, Undoable, UndoRefused

MODULE = ModuleSpec(
    "work",
    ModuleConfig,
    (
        *READS,
        *SEARCHES,
        ReadLine,
        *CHANGES,
        CreateFor,
        UndoFor,
        MadeFor,
        *SEVERAL,
        *INITIATIVE_READS,
        *INITIATIVE_CHANGES,
        Undo,
        Undoable,
        UndoRefused,
        TallyTasks,
        Doctor,
    ),
    artifact_types=(TASK, INITIATIVE),
    shared_names=(TASK,),  # a task that repeats has one title each time
    catalog=WorkCatalog,
    tally=TALLIED,
    names={
        "work_change": to_undo("work"),
        # the titles of the tasks left to do: the tenant's, then personal:TITLE
        TASK_NAMES: NameSource("work.names", key="tasks", where={"type": TASK}, typed="typed"),
        # the initiatives that are not put away: the tenant's, then personal:NAME
        INITIATIVE: NameSource(
            "work.initiative_names", key="initiatives", where={"type": INITIATIVE}, typed="typed"
        ),
    },
)

__all__ = ["MODULE"]
