"""An entry as a call names it: by its id, by its title in any case, or with `personal:` before
either, from a tenant, for one of personal's (to read only).

Each is an artifact, which has its title, its tags and its links, and a row in the schedule catalog
under the artifact's id, which has the rest. The two are brought together here and nowhere else.
Two entries may have one title: a title names the one that has it alone, or alone among those that
are not over; else ENTRY_AMBIGUOUS lists them with their ids. One that was removed is an archived
artifact, which no list shows.

An error never says a title in its message, and what a title is given to (another module's
operation, a hint) is marked first, so run history keeps none (`Entries.unsaid`)."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.personal import (
    PREFIX,
    from_tenant,
    level_catalog,
    own_part,
    personal_part,
    refuse_change,
)
from toft.core.tenant import TenantContext
from toft.core.titles import checked_title, closest, of_title
from toft.dispatch import HandlerContext, Where
from toft_schedule import clock
from toft_schedule.catalog import DayRow, EntryRow, ScheduleCatalog
from toft_schedule.occurring import is_over, rule_of
from toft_schedule.params import ENTRY

UPGRADE = "toft --tenant personal schedule list"
REPAIR = "toft schedule doctor --repair"
SHOW = "toft schedule show"
EXAMPLE = 'toft schedule create "Grants review" --day fri --at 14:30 --length "45 min"'
MAKING_S = 60  # far more than making an entry takes
EVERY = 2**31  # as a limit of artifacts, all there are: a limit never changes what a name means
SHOWN = 10  # of the entries a title names, how many a hint lists


@dataclass(frozen=True)
class Entry:
    """An entry: what its artifact says of it (`name`, `status`, `tags`), its row in the schedule
    catalog (None: a change to it stopped halfway) with the days that are not as the others, and
    whether it is one of personal's, read from a tenant."""

    about: Mapping[str, Any]
    row: EntryRow | None
    days: tuple[DayRow, ...] = ()
    personal: bool = False

    @property
    def ref(self) -> str:
        """Its id, as the call's level names it."""
        return str(self.about["id"])

    @property
    def id(self) -> str:
        """Its id at its own level."""
        return own_part(self.ref)

    @property
    def title(self) -> str:
        return str(self.about["name"])

    @property
    def whole(self) -> EntryRow:
        """Its row; ENTRY_UNFINISHED when it has none: a change stopped halfway, or it was lost;
        ENTRY_DAMAGED when it has a rule nobody can read."""
        if self.row is None:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "ENTRY_UNFINISHED",
                "that entry has only its title: a change to it stopped halfway",
                f"Put it right: {REPAIR} (toft schedule doctor says first what it does).",
            )
        if self.row.repeat is not None:
            try:
                rule_of(self.row.repeat)
            except HandlerError:
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "ENTRY_DAMAGED",
                    "that entry has a repeat rule toft can't read, so nobody knows when it is",
                    f"Take the rule away, and give it another then: {REPAIR}",
                ) from None
        return self.row

    @property
    def to_change(self) -> Entry:
        """Itself, refused before anything is worked out when it takes no change."""
        self.whole  # noqa: B018 - refused when it has no row
        refuse_removed(self.about)
        return self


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


class Entries:
    """The entries a call of `context` reaches: its level's own and, from a tenant, personal's."""

    def __init__(self, context: HandlerContext) -> None:
        self.context = context
        assert isinstance(context.tenant, TenantContext)  # every schedule operation needs one
        self.tenant: TenantContext = context.tenant

    # -- the catalog -------------------------------------------------------------------------

    def catalog(self, *, personal: bool = False) -> ScheduleCatalog | None:
        """The level's catalog, or personal's read-only; None when it has none yet. The caller
        closes it."""
        return level_catalog(ScheduleCatalog, self.tenant, UPGRADE, personal=personal)

    def to_write(self) -> ScheduleCatalog:
        """The level's own catalog, made when it is missing. The caller closes it."""
        return ScheduleCatalog.for_tenant(self.tenant)

    def read_only(self, personal: bool) -> bool:
        """Whether nothing here can be changed by this call's session: one of personal's from a
        tenant, or an archived tenant's."""
        return personal or self.tenant.read_only or self.tenant.archived

    def level(self, personal: bool) -> str:
        return "personal" if personal or not from_tenant(self.tenant) else "tenant"

    # -- which one -----------------------------------------------------------------------------

    def unsaid(self, *words: str) -> None:
        """Keep each of the owner's words out of this call's run history and log."""
        for text in words:
            self.context.mark_secret(text)

    def is_personal(self, ref: str) -> bool:
        return personal_part(ref) is not None and from_tenant(self.tenant)

    def refuse_personal(self, ref: str, operation: str) -> None:
        """PERSONAL_READ_ONLY when `ref` names one of personal's from a tenant."""
        refuse_change(self.is_personal(ref.strip()), operation)

    def new_title(self, title: str, operation: str) -> str:
        """`checked_title` of what `operation` was given, kept out of run history."""
        self.refuse_personal(title, operation)
        title = checked_title(title, "title", EXAMPLE)
        self.unsaid(title)
        return title

    def to_change(self, entry: str, operation: str, seen: str | None = None) -> Entry:
        """The entry `entry` names, whole and not removed, for `operation` to change:
        PERSONAL_READ_ONLY for one of personal's, before anything is looked up, and ENTRY_CHANGED
        when it is not as it was `seen`."""
        self.refuse_personal(entry, operation)
        found = self.named(entry).to_change
        if seen is not None and found.whole.edit != seen:
            raise changed_meanwhile(found.id)
        return found

    def named(self, entry: str) -> Entry:
        """The entry `entry` names."""
        personal, key = self.is_personal(entry), own_part(entry)
        if is_id(key) and (found := self.by_id(key, personal=personal)) is not None:
            return found
        self.unsaid(entry, key)
        found = self.by_id(self.titled(key, personal=personal), personal=personal)
        if found is None:  # it went between the two reads
            raise self.not_found(key, personal=personal)
        return found

    def by_id(self, id_: str, *, personal: bool = False) -> Entry | None:
        """The one with the id `id_`, or None when no artifact has it."""
        ref = PREFIX + id_ if personal else id_
        got = self.context.dispatch("artifacts.get", check=False, id=ref)
        row, days = None, list[DayRow]()
        if (catalog := self.catalog(personal=personal)) is not None:
            with catalog:
                row, days = catalog.entry(id_), catalog.days([id_])[id_]
        if not got.ok:
            if got.errors[0].code != "ARTIFACT_NOT_FOUND":
                got.raise_for_error()
            if row is not None:
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "ENTRY_UNREGISTERED",
                    "that entry is here, but toft's artifacts lost it, and its title with it",
                    f"Bring it back into the lists: {REPAIR}",
                )
            return None
        about = got.report
        if own_part(str(about["id"])) != id_:
            return None  # it named another one, by the first part of its name
        if about["type"] != ENTRY:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "NOT_AN_ENTRY",
                f"that id is a {about['type']}'s, not an entry's",
                "Find the entry: toft schedule list --title PART",
            )
        self.unsaid(str(about["name"]), *(day.title for day in days if day.title))
        return Entry(about, row, tuple(days), personal)

    def titled(self, title: str, *, personal: bool) -> str:
        """The id of the entry `title` names; ENTRY_AMBIGUOUS, with each one's id and first day,
        when it names several."""
        with_title = self.find(personal, name=title, exact=True, status="all")
        here = [one for one in with_title if one["status"] == "active"] or with_title
        if not here:
            raise self.not_found(title, personal=personal)
        catalog = self.catalog(personal=personal)
        rows, days = dict[str, EntryRow](), dict[str, list[DayRow]]()
        if catalog is not None:
            with catalog:
                rows = catalog.entries([own_part(one["id"]) for one in here])
                days = catalog.days(rows)
        today, zone = clock.today(), clock.zone()
        left = [id_ for id_, row in rows.items() if not is_over(row, days[id_], today, zone)]
        ids = left if len(left) == 1 else [own_part(one["id"]) for one in here]
        if len(ids) == 1:
            return ids[0]
        listed = []
        for id_ in sorted(ids, key=lambda i: i in left, reverse=True)[:SHOWN]:
            row = rows.get(id_)
            says = "" if row is None else f" ({row.start.replace('T', ' ')})"
            listed.append((PREFIX if personal else "") + id_ + says)
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "ENTRY_AMBIGUOUS",
            f"{len(ids)} entries have that title",
            f"Pass the id of the one you mean: {', '.join(listed)}",
        )

    def not_found(self, title: str, *, personal: bool) -> HandlerError:
        """ENTRY_NOT_FOUND, with the closest title there is at that level."""
        listed = self.context.dispatch("schedule.names", check=False).report.get("entries", ())
        titles = [one["name"] for one in listed]
        level = [t for t in titles if t.startswith(PREFIX) == personal]
        near = closest(title, level)
        if not near and not personal:  # is it one of personal's?
            near = closest(title, [t for t in titles if t.startswith(PREFIX)])
        return HandlerError(
            ErrorCategory.NOT_FOUND,
            "ENTRY_NOT_FOUND",
            "no entry has that title or id",
            f"{near} List them: toft schedule list month".lstrip(),
        )

    # -- what artifacts keep of them -------------------------------------------------------------

    def find(self, personal: bool, **params: Any) -> list[dict[str, Any]]:
        """The artifacts of one level that `artifacts.find` finds, their titles kept out of run
        history."""
        if "name" in params:
            self.unsaid(params["name"])
            if personal:
                params["name"] = PREFIX + params["name"]
        level = self.level(personal)
        found = self.context.dispatch(
            "artifacts.find", type=ENTRY, level=level, limit=EVERY, **params
        )
        return list(found.report["artifacts"])

    def about(self, ids: Collection[str], *, personal: bool = False) -> dict[str, dict[str, Any]]:
        """What the artifacts of `ids` say (their title in `name`), by their id."""
        if not ids:
            return {}
        rows = self.find(personal, ids=list(ids), status="all")
        self.unsaid(*(own_part(one["name"]) for one in rows))
        return {own_part(one["id"]): one for one in rows}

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
        return dict(self.context.dispatch("docs.whereabouts", id=document).report)

    def marks(self, ids: Collection[str]) -> dict[str, dict[str, Any]]:
        """What tells whether anyone did anything to each of `ids` by another door than this
        module's: a tag, a link, a description, a pin (`artifacts.marks`)."""
        if not ids:
            return {}
        found = self.context.dispatch("artifacts.marks", ids=list(ids)).report["artifacts"]
        return {one["id"]: dict(one) for one in found}

    def register(self, title: str) -> str:
        """Make an artifact; its id. Its row is written after it, so what is in the schedule
        catalog always has its title (`toft_schedule.halfway`: one that gets no further)."""
        self.unsaid(title)
        try:
            made = self.context.dispatch("artifacts.register", type=ENTRY, name=title)
        except HandlerError as exc:
            raise _of_title(exc) from None
        return str(made.report["id"])

    def register_all(self, titles: Sequence[str]) -> list[str]:
        """Make an artifact for each of `titles`, all or none; their ids."""
        self.unsaid(*titles)
        try:
            made = self.context.dispatch("artifacts.register_all", type=ENTRY, names=list(titles))
        except HandlerError as exc:
            raise _of_title(exc) from None
        return list(made.report["ids"])

    def rename(
        self, id_: str, title: str, was: str, takes_back: list[str] | None = None
    ) -> list[str]:
        """Give the one that has the title `was` another; when its artifact was last changed before
        that, and when now: what `takes_back` is of the rename that this one undoes. ENTRY_RENAMED
        when someone else did meanwhile: theirs stays."""
        self.unsaid(title, was)
        try:
            done = self.context.dispatch(
                "artifacts.rename", id=id_, name=title, expected=was, takes_back=takes_back
            )
        except HandlerError as exc:
            if exc.code != "ARTIFACT_RENAMED":
                raise _of_title(exc) from None
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "ENTRY_RENAMED",
                "someone else gave the entry another title meanwhile, so it keeps that one",
                f"See the title it has: {SHOW} {id_}",
            ) from None
        return list(done.report["times"])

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

    def unregister(self, ids: Iterable[str]) -> list[Issue]:
        """Remove the artifacts of those that have no row (any more); why that can't be."""
        if not (gone := list(ids)):
            return []
        done = self.context.dispatch("artifacts.remove_all", check=False, ids=gone)
        return [
            Issue(e.code, f"{len(gone)} taken away still have their titles: {e.message}",
                  f"Take those away too: {REPAIR}", e.category)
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

    def put_away(self, *, personal: bool = False) -> set[str]:
        """The entries no list shows: removed, or superseded by another door."""
        away = [
            one for status in ("archived", "superseded")
            for one in self.find(personal, status=status)
        ]  # fmt: skip
        return {own_part(one["id"]) for one in away}


def _of_title(error: HandlerError) -> HandlerError:
    """What artifacts refused of a title, as a person who gave it reads it, with the param it is
    about when it is the title."""
    said = of_title(error)
    if said is not error:
        said.param = "title"
    return said


def changed_meanwhile(id_: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "ENTRY_CHANGED",
        "the entry was changed since you read it, so nothing was changed now",
        f"See what it says now, then change that: {SHOW} {id_}",
    )


def left_halfway(created_at: str) -> bool:
    """Whether one with no row yet, made then, was left so: one that another process is making has
    its row within the second."""
    return created_at < stamp(clock.now() - timedelta(seconds=MAKING_S))
