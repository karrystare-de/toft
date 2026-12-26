"""`schedule.doctor`, which `toft doctor` runs: what is out of step between a level's entries and
their artifacts, and whether this computer says which time zone it is in."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from functools import partial
from itertools import chain

from toft.core.errors import HandlerError
from toft.core.personal import from_tenant
from toft.dispatch import Outcome, Request, refuse_changes
from toft.dispatch.doctor import Finding, of_personal, report_of
from toft_schedule import clock
from toft_schedule.base import ScheduleHandler
from toft_schedule.catalog import BegunRow, EntryRow, ScheduleCatalog
from toft_schedule.entries import REPAIR, UPGRADE, Entries, left_halfway
from toft_schedule.halfway import stopped
from toft_schedule.occurring import last_of, rule_of
from toft_schedule.params import DoctorParams
from toft_schedule.times import zone_of


class Doctor(ScheduleHandler):
    """List what is out of step in the level's schedule, or fix it (--repair).

    ENTRY_UNFINISHED: a change stopped halfway, as a kill does; repair takes back what was not made,
    and ends what was being undone. Or an entry has only its title, as its row was lost: nothing
    knows when it was, so it is yours to remove. ENTRY_UNREGISTERED: an entry's artifact is gone,
    and its title with it; repair lists it again as "Recovered entry ID". ENTRY_DAMAGED: it has a
    repeat rule toft can't read; repair takes the rule away, and it stays on its first day.
    ZONE_UNKNOWN: this computer doesn't say which time zone it is in, or hasn't got the one an entry
    goes by. From a tenant, also why
    personal's entries can't be read, such as CATALOG_OUTDATED."""

    name = "schedule.doctor"
    params_cls = DoctorParams
    changes_with = ("--repair",)
    safety_tier = "S0"
    history_keys = ("found",)

    def on_handle(self, request: Request[DoctorParams]) -> Outcome:
        its, repair = self.entries, request.params.repair
        if repair:
            refuse_changes(its.tenant, self.name)
        return report_of(self.findings(its, request.run_id), repair=repair)

    def findings(self, its: Entries, run_id: str) -> Iterator[Finding]:
        try:
            clock.zone()
        except HandlerError as exc:
            yield Finding(exc.code, exc.message, exc.hint or "")
        found = its.find(False, status="all", wide=True)
        catalog, begun, rows = its.catalog(), list[BegunRow](), list[EntryRow]()
        zones: set[str] = set()
        if catalog is not None:
            with catalog:
                rows, begun = catalog.every(), catalog.begun()
                days = catalog.days([row.id for row in rows])
                zones = {one.zone for one in (*rows, *chain.from_iterable(days.values()))
                         if one.zone is not None}  # fmt: skip
        rowed = {row.id for row in rows}
        without = [one for one in found if one["id"] not in rowed]
        half = list(stopped(begun, without))
        for one in half:
            yield Finding(
                "ENTRY_UNFINISHED",
                f"{'an undo' if one.row.back else 'a change'} of the schedule stopped halfway: the "
                f"run {one.row.run_id}",
                f"{REPAIR} {'ends it' if one.row.back else 'takes back what it began'}",
                partial(one.put_right, its),
            )
        theirs = {id_ for one in half for id_ in (*one.ids, *one.row.left.gone)}
        for one in without:
            if one["id"] in theirs or not left_halfway(one["created_at"]):
                continue
            if one["status"] == "active":
                yield Finding(
                    "ENTRY_UNFINISHED",
                    f"the entry {one['id']} has only its title: when it is was lost",
                    f"Add it again if you know when it is, and put this one away: toft artifacts "
                    f"set-status {one['id']} archived",
                )
        yield from damaged(its, run_id, rows, {one["id"] for one in found})
        for zone in sorted(zones):
            try:
                zone_of(zone)
            except HandlerError as exc:
                yield Finding(exc.code, f"{exc.message}, so no list shows it", exc.hint or "")
        if from_tenant(its.tenant):
            yield from of_personal(ScheduleCatalog, UPGRADE, "entries")


def damaged(
    its: Entries, run_id: str, rows: list[EntryRow], artifacts: set[str]
) -> Iterator[Finding]:
    """The entries whose title or whose rule is lost, or whose last day is wrong."""
    for row in rows:
        if row.id not in artifacts:
            yield Finding(
                "ENTRY_UNREGISTERED",
                f"the entry {row.id} has no artifact, and no title with it: no list has it",
                REPAIR,
                partial(recover, its, row.id),
            )
        if row.repeat is None:
            continue
        try:
            last = last_of(row.time, row.repeat)
        except HandlerError:
            yield Finding(
                "ENTRY_DAMAGED",
                f"the entry {row.id} has a repeat rule toft can't read, so no list shows it",
                f"{REPAIR} takes the rule away; then give it another: toft schedule update "
                f"{row.id} --repeat weekly",
                partial(forget_rule, its, run_id, row),
            )
            continue
        if (None if last is None else str(last)) != row.last:
            yield Finding(
                "ENTRY_DAMAGED",
                f"the entry {row.id} says another last day than its rule, so a list may leave "
                "it out",
                REPAIR,
                partial(right_last, its, run_id, row),
            )


def recover(its: Entries, id_: str) -> None:
    """List one whose artifact is gone again, under a new id: only storage's artifacts keep an id
    they are given. The links to it follow."""
    to = its.register(f"Recovered entry {id_}")
    with its.to_write() as catalog, catalog.transaction():
        catalog.rekey(id_, to)
    links = its.context.dispatch("artifacts.linked", ids=[id_], direction="in").report["links"]
    its.context.dispatch(
        "artifacts.relink",
        drop=[link["link_id"] for link in links],
        add=[{"source": link["id"], "type": link["type"], "target": to} for link in links],
    )


def forget_rule(its: Entries, run_id: str, row: EntryRow) -> None:
    _mend(its, run_id, row, replace(row, repeat=None, last=str(row.time.day)))


def right_last(its: Entries, run_id: str, row: EntryRow) -> None:
    last = None if row.repeat is None else rule_of(row.repeat).last(row.time.day)
    _mend(its, run_id, row, replace(row, last=None if last is None else str(last)))


def _mend(its: Entries, run_id: str, row: EntryRow, to: EntryRow) -> None:
    with its.to_write() as catalog, catalog.transaction():
        now = catalog.entry(row.id)
        if now is not None and now.edit == row.edit:
            catalog.change(now, run_id, repeat=to.repeat, last=to.last)
