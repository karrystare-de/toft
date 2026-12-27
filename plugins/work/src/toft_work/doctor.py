"""`work.doctor`, which `toft doctor` runs: what is out of step between a level's tasks and
initiatives and their artifacts."""

from __future__ import annotations

from collections.abc import Iterator
from functools import partial
from typing import Any

from toft.core.errors import HandlerError
from toft.core.personal import from_tenant
from toft.core.repeats import parse_repeat
from toft.core.titled import stopped
from toft.core.undo_store import BegunRow
from toft.dispatch import Outcome, Request, refuse_changes
from toft.dispatch.doctor import Finding, of_personal, report_of
from toft_work import clock
from toft_work.base import WorkHandler
from toft_work.catalog import InitiativeRow, Left, TaskRow, WorkCatalog
from toft_work.initiative_params import INITIATIVE
from toft_work.params import TASK, DoctorParams
from toft_work.tasks import Tasks
from toft_work.titled import REPAIR, UPGRADE, Titled, left_halfway

GOAL_LOST = "Its goal was lost: write it again."


class Doctor(WorkHandler):
    """List what is out of step in the level's tasks and initiatives, or fix it (--repair).

    TASK_UNFINISHED: a change stopped halfway, as a kill does; repair takes back what was not made,
    and ends what was being undone. Or a task has only its title, as its row was lost; repair makes
    it an open task. TASK_UNREGISTERED: a task's artifact is gone, and its title with it; repair
    lists it again as "Recovered task ID". TASK_DAMAGED: a task has a repeat rule toft can't read;
    repair takes the rule away. INITIATIVE_UNFINISHED and INITIATIVE_UNREGISTERED: the same of an
    initiative or of what was linked to it. One that lost its row is active again with its goal to
    write, and one that lost its artifact keeps what belongs to it. From a tenant, also why
    personal's tasks can't be read, such as CATALOG_OUTDATED."""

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
        kinds: tuple[Titled[Any], ...] = (tasks, self.initiatives)
        found = {its.TYPE: its.find(False, status="all", wide=True) for its in kinds}
        catalog, begun = tasks.catalog(), list[BegunRow[Left]]()
        ids, rules = {its.TYPE: list[str]() for its in kinds}, dict[str, str]()
        if catalog is not None:
            with catalog:
                ids = {its.TYPE: catalog.ids(its.ROW) for its in kinds}
                rules, begun = catalog.rules(), catalog.begun()
        rowed = {id_ for each in ids.values() for id_ in each}
        without = [one for each in found.values() for one in each if one["id"] not in rowed]
        half = list(stopped(begun, without, clock.now()))
        for one in half:
            kind = self.initiatives if one.row.left.of == INITIATIVE else tasks
            yield Finding(
                f"{kind.words.code}_UNFINISHED",
                f"{'an undo' if one.row.back else 'a change'} of {kind.words.noun}s stopped "
                f"halfway: the run {one.row.run_id}",
                f"{REPAIR} {'ends it' if one.row.back else 'takes back what it began'}",
                partial(one.put_right, kind),
            )
        its = {id_ for one in half for id_ in (*one.ids, *one.row.left.gone)}
        for kind in kinds:
            words, artifacts = kind.words, {one["id"] for one in found[kind.TYPE]}
            lost = [one["id"] for one in without if left_halfway(one["created_at"])]
            for id_ in sorted(artifacts.intersection(lost).difference(its)):
                again = "an open task" if kind is tasks else "active again, with its goal to write"
                yield Finding(
                    f"{words.code}_UNFINISHED",
                    f"the {words.noun} {id_} has only its {words.called}: the rest of it is lost",
                    f"{REPAIR} makes it {again}",
                    partial(finish, kind, id_),
                )
            for id_ in ids[kind.TYPE]:
                if id_ not in artifacts:
                    yield Finding(
                        f"{words.code}_UNREGISTERED",
                        f"the {words.noun} {id_} has no artifact, and no {words.called} with it, "
                        "so nothing lists it",
                        REPAIR,
                        partial(recover, kind, id_),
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
            yield from of_personal(WorkCatalog, UPGRADE, "tasks and initiatives")


def finish(its: Titled[Any], id_: str) -> None:
    row = TaskRow(id=id_) if its.TYPE == TASK else InitiativeRow(id=id_, goal=GOAL_LOST)
    with its.to_write() as catalog, catalog.transaction():
        if id_ not in catalog.either([id_]):
            catalog.add(row)


def recover(its: Titled[Any], id_: str) -> None:
    """List one whose artifact is gone again, under a new id: only storage's artifacts keep an id
    they are given. The links to it follow, by which things belong to an initiative."""
    to = its.register(f"Recovered {its.words.noun} {id_}")
    with its.to_write() as catalog:
        catalog.rekey(its.ROW, id_, to)
    links = its.context.dispatch("artifacts.linked", ids=[id_], direction="in").report["links"]
    its.context.dispatch(
        "artifacts.relink",
        drop=[link["link_id"] for link in links],
        add=[{"source": link["id"], "type": link["type"], "target": to} for link in links],
    )


def forget_rule(tasks: Tasks, id_: str) -> None:
    with tasks.to_write() as catalog, catalog.transaction():
        row = catalog.task(id_)
        if row is not None:
            catalog.change(row, repeat=None)
