"""An entry as a call names it: an artifact with a title, and a row in the schedule catalog
(`toft.core.titled`).

Two entries may have one title: a title names the one that has it alone, or alone among those that
are not over; else ENTRY_AMBIGUOUS lists them with their ids. One that was removed is an archived
artifact, which no list shows."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft.contracts import Issue
from toft.core import titled
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.titled import EVERY, HeldRow, Titled, Words
from toft.dispatch import HandlerContext, Where
from toft_schedule import clock
from toft_schedule.catalog import DayRow, EntryRow, Left, ScheduleCatalog
from toft_schedule.occurring import is_over, rule_of
from toft_schedule.params import ENTRY

UPGRADE = "toft --tenant personal schedule list"
REPAIR = "toft schedule doctor --repair"
SHOW = "toft schedule show"
WORDS = Words(
    code="ENTRY",
    a="an entry",
    many="entries",
    show=SHOW,
    every="toft schedule list month",
    find="toft schedule list --title PART",
    example='toft schedule create "Grants review" --day fri --at 14:30 --length "45 min"',
    repair=REPAIR,
    upgrade=UPGRADE,
)


@dataclass(frozen=True)
class Entry(HeldRow[EntryRow]):
    """An entry: its artifact, its row in the schedule catalog, and the `days` that are not as the
    others."""

    days: tuple[DayRow, ...] = ()

    words = WORDS

    @property
    def whole(self) -> EntryRow:
        """Its row, as `HeldRow` has it; ENTRY_DAMAGED when it has a rule nobody can read."""
        row = super().whole
        if row.repeat is not None:
            try:
                rule_of(row.repeat)
            except HandlerError:
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "ENTRY_DAMAGED",
                    "that entry has a repeat rule toft can't read, so nobody knows when it is",
                    f"Take the rule away, and give it another then: {REPAIR}",
                ) from None
        return row

    def refuse_away(self) -> None:
        refuse_removed(self.about)


def refuse_removed(about: Mapping[str, Any]) -> None:
    """ENTRY_REMOVED for one that was removed, which no list shows: a change of it would be seen
    by nobody."""
    if about["status"] != "active":
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "ENTRY_REMOVED",
            f"the entry {about['id']} was removed, so it takes no change",
            f"Bring it back first: toft artifacts set-status {about['id']} active",
        )


class Entries(Titled[Entry, ScheduleCatalog]):
    """The entries a call reaches: its level's own and, from a tenant, personal's."""

    TYPE = ENTRY
    CATALOG = ScheduleCatalog
    NAMES = ("schedule.names", "entries")
    words = WORDS
    context: HandlerContext

    def to_change(self, entry: str, operation: str, seen: str | None = None) -> Entry:
        """The entry `entry` names, whole and not removed, for `operation` to change:
        PERSONAL_READ_ONLY for one of personal's, before anything is looked up, and ENTRY_CHANGED
        when it is not as it was `seen`."""
        self.refuse_personal(entry, operation)
        found = self.named(entry).to_change
        if seen is not None and found.whole.edit != seen:
            raise changed_meanwhile(found.id)
        return found

    def by_id(self, id_: str, *, personal: bool = False) -> Entry | None:
        got = self.got(id_, personal=personal)
        row, days = None, list[DayRow]()
        if (catalog := self.catalog(personal=personal)) is not None:
            with catalog:
                row, days = catalog.entry(id_), catalog.days([id_])[id_]
        about = self.said(got, id_, lambda: row is not None)
        if about is None:
            return None
        self.unsaid(*(day.title for day in days if day.title))
        return Entry(about, personal, row, tuple(days))

    def apart(self, ids: Collection[str], *, personal: bool) -> dict[str, tuple[bool, str]]:
        """Whether an entry is not over yet; its first day."""
        catalog = self.catalog(personal=personal)
        rows, days = dict[str, EntryRow](), dict[str, list[DayRow]]()
        if catalog is not None:
            with catalog:
                rows = catalog.entries(ids)
                days = catalog.days(rows)
        today, zone = clock.today(), clock.zone()
        return {
            id_: (not is_over(row, days[id_], today, zone), f" ({row.start.replace('T', ' ')})")
            for id_, row in rows.items()
        }

    # -- what artifacts keep of them -------------------------------------------------------------

    def written(self, documents: Collection[str]) -> dict[str, str]:
        """Of the documents that have meeting notes, the title of each that is there, by its id:
        not of one that is gone, or in the trash."""
        if not documents:
            return {}
        found = self.context.dispatch(
            "artifacts.find", type="document", ids=list(documents), status="all",
            level=self.level(False), limit=EVERY,
        ).report["artifacts"]  # fmt: skip
        self.unsaid(*(one["name"] for one in found))
        return {
            one["id"]: str(one["name"])
            for one in found
            if one["status"] == "active" or self.where(one["id"])["state"] == Where.THERE
        }

    def where(self, document: str) -> dict[str, Any]:
        """Whether a document is there, in the trash or gone, and what brings it back: an archived
        one is there."""
        said = self.context.dispatch("docs.whereabouts", ids=[document]).report
        return dict(said["ids"][document])

    def register_all(self, titles: Sequence[str]) -> list[str]:
        """Make an artifact for each of `titles`, all or none; their ids."""
        self.unsaid(*titles)
        try:
            made = self.context.dispatch("artifacts.register_all", type=ENTRY, names=list(titles))
        except HandlerError as exc:
            raise self.refused(exc) from None
        return list(made.report["ids"])

    def set_stage(self, id_: str, status: str, takes_back: list[str] | None = None) -> list[str]:
        """Remove an entry or bring it back: its artifact's `status` (archived, active). When that
        was last changed before, and when now. `takes_back`: those of the change that this one
        undoes; nothing changed it since, so it is last changed when it was before that."""
        before = self.marks([id_]).get(id_, {}).get("changed", "")
        self.context.dispatch("artifacts.set_status", id=id_, status=status)
        after = self.marks([id_]).get(id_, {}).get("changed", "")
        if takes_back is not None and before == takes_back[1]:
            back = {id_: [takes_back[0], after]}
            self.context.dispatch("artifacts.touch", ids=[id_], takes_back=back)
        return [before, after]

    def put_back(self, left: Left) -> None:
        """Bring back what was removed, or remove it again, where it is as the change left it."""
        about = self.about(left.stages)
        for id_, (has, back) in left.stages.items():
            if id_ in about and about[id_]["status"] == has:
                self.set_stage(id_, back, left.at.get(id_))

    def unregister(self, ids: Iterable[str]) -> list[HandlerError]:
        """Remove the artifacts of those that have no row (any more), all at once; why that can't
        be."""
        if not (gone := list(ids)):
            return []
        done = self.context.dispatch("artifacts.remove_all", check=False, ids=gone)
        return [
            HandlerError(e.category or ErrorCategory.CONFLICT, e.code,
                         f"{len(gone)} taken away still have their titles: {e.message}",
                         f"Take those away too: {REPAIR}")
            for e in done.errors
        ]  # fmt: skip

    def tell(
        self, ids: Sequence[str], run_id: str, takes_back: Mapping[str, list[str]] | None = None
    ) -> tuple[Issue, ...]:
        """Say that the run changed these, so each is the first of a list by its last change; or
        that it took back the change of the times `takes_back`, so each is where it was, when
        nothing else changed it since. They are changed already: a failure is a warning."""
        if not ids:
            return ()
        told = self.context.dispatch(
            "artifacts.touch", check=False, ids=list(ids), takes_back=dict(takes_back or {})
        )
        said = "made, but a list by the last change has it where it was"
        failed = [(said, error) for error in told.errors]
        if takes_back is None and told.report.get("times"):
            try:
                with self.to_write() as catalog, catalog.transaction():
                    catalog.keep_times(run_id, told.report["times"])
            except HandlerError as exc:
                said = "made, but a list by the last change has it first after an undo too"
                failed.append((said, Issue.from_error(exc)))
        return tuple(
            Issue(e.code, f"the change is {said}: {e.message}", "Nothing else is missing.",
                  e.category)
            for said, e in failed
        )  # fmt: skip


def changed_meanwhile(id_: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "ENTRY_CHANGED",
        "the entry was changed since you read it, so nothing was changed now",
        f"See what it says now, then change that: {SHOW} {id_}",
    )


def left_halfway(created_at: str) -> bool:
    """`toft.core.titled.left_halfway` by this module's clock."""
    return titled.left_halfway(created_at, clock.now())
