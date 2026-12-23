"""toft-work: the owner's tasks. What is to be done, by when, how it repeats and what it waits
for, kept in the work catalog; its title, tags and links are its artifact's."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec, NameSource
from toft_work.catalog import WorkCatalog
from toft_work.changes import HANDLERS as CHANGES
from toft_work.doctor import Doctor
from toft_work.listing import HANDLERS as READS
from toft_work.params import TASK, TASK_NAMES
from toft_work.undo import Undo

MODULE = ModuleSpec(
    "work",
    ModuleConfig,
    (*READS, *CHANGES, Undo, Doctor),
    artifact_types=(TASK,),
    shared_names=(TASK,),  # a task that repeats has one title each time
    catalog=WorkCatalog,
    names={
        # the titles of the tasks left to do: the tenant's, then personal:TITLE
        TASK_NAMES: NameSource("work.names", key="tasks", where={"type": TASK}, typed="typed"),
    },
)

__all__ = ["MODULE"]
