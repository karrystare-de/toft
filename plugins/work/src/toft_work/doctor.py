"""`work.doctor`, which `toft doctor` runs: what is out of step between a level's tasks and their
artifacts."""

from __future__ import annotations

from collections.abc import Iterator
from functools import partial

from toft.core.errors import HandlerError
from toft.core.personal import from_tenant
from toft.core.repeats import parse_repeat
from toft.dispatch import Outcome, Request, refuse_changes
from toft.dispatch.doctor import Finding, of_personal, report_of
from toft_work import clock
from toft_work.base import WorkHandler
from toft_work.catalog import BegunRow, TaskRow, WorkCatalog
from toft_work.halfway import stopped
from toft_work.params import DoctorParams
from toft_work.tasks import REPAIR, UPGRADE, Tasks, left_halfway


class Doctor(WorkHandler):
    """List what is out of step in the level's tasks, each with its fix; --repair fixes it.

    TASK_UNFINISHED: a change stopped halfway, as a kill does; repair takes back what was not made,
    and ends what was being undone. Or a task has only its title, as its row was lost; repair makes
    it an open task. TASK_UNREGISTERED: a task's artifact is gone, and its title with it; repair
    lists it again as "Recovered task ID". TASK_DAMAGED: a task has a repeat rule toft can't read;
    repair takes the rule away. From a tenant, also why personal's tasks can't be read, such as
    CATALOG_OUTDATED."""

    name = "work.doctor"
    params_cls = DoctorParams
    changes_with = ("--repair",)
    safety_tier = "S0"
    history_keys = ("found",)

    def on_handle(self, request: Request[DoctorParams]) -> Outcome:
        tasks, repair = self.tasks, request.params.repair
        if repair:
            refuse_changes(tasks.tenant, self.name)
        return report_of(self.findings(tasks), repair=repair)

    def findings(self, tasks: Tasks) -> Iterator[Finding]:
        found = tasks.find(False, status="all", wide=True)
        artifacts = {one["id"] for one in found}
        catalog, begun = tasks.catalog(), list[BegunRow]()
        ids, rules = list[str](), dict[str, str]()
        if catalog is not None:
            with catalog:
                ids, rules, begun = catalog.ids(), catalog.rules(), catalog.begun()
        rowed = set(ids)
        without = [one for one in found if one["id"] not in rowed]
        half = list(stopped(begun, without))
        for one in half:
            yield Finding(
                "TASK_UNFINISHED",
                f"{'an undo' if one.row.back else 'a change'} of tasks stopped halfway: the run "
                f"{one.row.run_id}",
                f"{REPAIR} {'ends it' if one.row.back else 'takes back what it began'}",
                partial(one.put_right, tasks),
            )
        its = {id_ for one in half for id_ in (*one.ids, *one.row.left.gone)}
        for id_ in sorted(one["id"] for one in without if left_halfway(one["created_at"])):
            if id_ not in its:
                yield Finding(
                    "TASK_UNFINISHED",
                    f"the task {id_} has only its title: the rest of it is lost",
                    f"{REPAIR} makes it an open task",
                    partial(finish, tasks, id_),
                )
        for id_ in ids:
            if id_ not in artifacts:
                yield Finding(
                    "TASK_UNREGISTERED",
                    f"the task {id_} has no artifact, and no title with it, so nothing lists it",
                    REPAIR,
                    partial(recover, tasks, id_),
                )
        for id_, rule in rules.items():
            try:
                parse_repeat(rule, "repeat", clock.today())
            except HandlerError:
                yield Finding(
                    "TASK_DAMAGED",
                    f"the task {id_} has a repeat rule toft can't read, so it doesn't come back",
                    f"{REPAIR} takes the rule away; then give it another: toft work update {id_} "
                    "--repeat weekly",
                    partial(forget_rule, tasks, id_),
                )
        if from_tenant(tasks.tenant):
            yield from of_personal(WorkCatalog, UPGRADE, "tasks")


def finish(tasks: Tasks, id_: str) -> None:
    with tasks.to_write() as catalog, catalog.transaction():
        if catalog.task(id_) is None:
            catalog.add(TaskRow(id=id_))


def recover(tasks: Tasks, id_: str) -> None:
    """List a task whose artifact is gone again, under a new id: only storage's artifacts keep an
    id they are given."""
    to = tasks.register(f"Recovered task {id_}")
    with tasks.to_write() as catalog:
        catalog.rekey(id_, to)


def forget_rule(tasks: Tasks, id_: str) -> None:
    with tasks.to_write() as catalog, catalog.transaction():
        row = catalog.task(id_)
        if row is not None:
            catalog.change(row, repeat=None)
