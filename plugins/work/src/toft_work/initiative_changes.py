"""The operations that change initiatives, and what belongs to one. Like a task's, a change is
written in two catalogs (`toft_work.halfway`), and `work.undo` takes it back.

Putting one away is `artifacts.set_status`, as it is for a task: an initiative that is archived is
in no list and takes no change, and what belongs to it stays linked."""

from __future__ import annotations

import unicodedata
from collections.abc import Collection, Sequence
from datetime import date
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.days import day_text, parse_day
from toft.core.descriptions import refuse_secret
from toft.core.errors import ErrorCategory, HandlerError, about
from toft.core.ids import is_id
from toft.core.personal import PREFIX, own_part, personal_part
from toft.dispatch import Outcome, Request
from toft_work import clock
from toft_work.base import WorkChange
from toft_work.belonging import RUN, gather, initiatives_of, is_run, link_of
from toft_work.catalog import CLOSED, InitiativeRow
from toft_work.halfway import Making
from toft_work.initiative_params import (
    AT_ONCE,
    INITIATIVE,
    CreateParams,
    LinkParams,
    StatusParams,
    UnlinkParams,
    UpdateParams,
    refuse_changed,
)
from toft_work.initiatives import EXAMPLE, Initiative, Initiatives, gone
from toft_work.params import CLEARED, invalid
from toft_work.tasks import Tasks
from toft_work.undo import changing, undo_id

type Report = dict[str, Any]

GOAL_MAX = 2_000  # characters: what there is more to say is a document of it
# of an artifact that was named, without what was typed: it may be a title of the owner's
_UNSAID = {
    "ARTIFACT_NOT_FOUND": (
        "no artifact has that name or id",
        "Find it by part of its name: toft artifacts search TEXT --part. A run is run:RUN_ID.",
    ),
    "ARTIFACT_ID_AMBIGUOUS": (
        "several artifacts have that name, or an id that begins so",
        "Pass the id of the one you mean: toft artifacts find --name PART lists them.",
    ),
}


def checked_goal(initiatives: Initiatives, text: str) -> str:
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n")).strip()
    initiatives.unsaid(text)
    shown = all(c.isprintable() or c == "\n" for c in text)
    if not 0 < len(text) <= GOAL_MAX or not shown:
        raise invalid(
            f"`goal` must be 1-{GOAL_MAX:,} characters",
            f"Say what is to be so once it is done, e.g. {EXAMPLE}. The rest goes in a document.",
        )
    refuse_secret(text, "goal")
    return text


def day_of(text: str | None, field: str, was: str | None) -> str | None:
    """The day a field is given, None for `none`, and what it `was` when it is not given."""
    if text is None:
        return was
    if text.strip().casefold() in CLEARED:
        return None
    return str(parse_day(text, field, clock.today()))


def refuse_backwards(start: str | None, end: str | None) -> None:
    """INVALID_PARAMS for an end before the start: both are days, as they are kept."""
    if start is not None and end is not None and end < start:
        raise invalid(
            "`end` is before the initiative starts",
            f"It starts on {day_text(date.fromisoformat(start))}: give that day or a later one, "
            "or another --start.",
        )


class Create(WorkChange):
    """Start an initiative: longer work, with a goal. Its tasks and documents are linked to it."""

    name = "work.initiative_create"
    params_cls = CreateParams
    history_keys = ("id", "start", "end")

    def on_handle(self, request: Request[CreateParams]) -> Outcome:
        p, its = request.params, self.initiatives
        with about("name"):
            name = its.new_title(p.name, self.name)
        with about("goal"):
            goal = checked_goal(its, p.goal)
        with about("start"):
            start = day_of(p.start, "start", str(clock.today()))
        with about("end"):
            end = day_of(p.end, "end", None)
            refuse_backwards(start, end)
        making = Making(its, request.run_id)
        try:
            making.begin([name])
            row = InitiativeRow(id=making.one(name), goal=goal, start=start, end=end)
            marks = its.marks([row.id])
            with its.to_write() as catalog, changing(catalog, request, making) as journal:
                catalog.add(row)
                journal.made = marks
        except BaseException:
            making.take_back()
            raise
        report = {
            "id": row.id,
            "name": name,
            "goal": goal,
            "status": row.status,
            "start": start,
            "end": end,
            **undo_id(journal, request),
        }
        return Outcome(report=report, artifacts=(row.id,))


class Update(WorkChange):
    """Change what an initiative says: its name, its goal or its days."""

    name = "work.initiative_update"
    params_cls = UpdateParams
    history_keys = ("id", "changed", "only_name", "start", "end")

    def on_handle(self, request: Request[UpdateParams]) -> Outcome:
        p, its = request.params, self.initiatives
        if all(getattr(p, name) is None for name in ("name", "goal", "start", "end")):
            raise invalid(
                "nothing to change is given",
                'Pass what is new, e.g. --end 2027-03-31 or --goal "..."',
            )
        with about("name"):
            name = its.new_title(p.name, self.name) if p.name is not None else None
        with about("goal"):
            goal = checked_goal(its, p.goal) if p.goal is not None else None
        found = its.to_change(p.initiative, self.name)
        if name == found.title:
            name = None
        titled = [] if p.name is None else [found.id]
        making, at = Making(its, request.run_id, titled), None
        try:
            if name is not None:  # the artifact's; put back if the rest can't be changed
                making.begin(renaming={found.id: [name, found.title]})
                at = making.rename(found.id, name, found.title)
            with its.to_write() as catalog, changing(catalog, request, making) as journal:
                row = catalog.initiative(found.id)
                if row is None:  # undone just now
                    raise gone()
                if goal is not None:
                    refuse_changed("goal", "GOAL_CHANGED", p.was, row.goal)
                with about("start"):
                    start = day_of(p.start, "start", row.start)
                with about("end"):
                    end = day_of(p.end, "end", row.end)
                    refuse_backwards(start, end)
                more = catalog.change(row, goal=goal or row.goal, start=start, end=end)
                if name is not None and at is not None:
                    journal.titles[found.id], journal.at[found.id] = [found.title, name], at
        except BaseException:
            making.take_back()
            raise
        changed = more or name is not None
        report = {
            "id": found.id,
            "name": name or found.title,
            "goal": goal or row.goal,
            "status": row.status,
            "start": start,
            "end": end,
            "changed": changed,
            "only_name": name is not None and not more,
            **undo_id(journal, request),
        }
        warnings = its.tell([found.id], request.run_id) if changed else ()
        return Outcome(report=report, warnings=warnings, artifacts=(found.id,))


class SetStatus(WorkChange):
    """Set an initiative's status: active, paused, done or dropped.

    One that is done or dropped while tasks of it are open says how many (TASKS_OPEN): they stay
    open. It stays in the list until it is archived, with toft artifacts set-status ID archived."""

    name = "work.initiative_set_status"
    params_cls = StatusParams
    history_keys = ("id", "status", "was", "changed", "tasks_open")

    def on_handle(self, request: Request[StatusParams]) -> Outcome:
        status, its = request.params.status, self.initiatives
        found = its.to_change(request.params.initiative, self.name)
        warnings: list[Issue] = []
        open_ = 0
        if status in CLOSED:
            open_ = tasks_open(self.tasks, found, warnings)
        with its.to_write() as catalog, changing(catalog, request) as journal:
            row = catalog.initiative(found.id)
            if row is None:  # undone just now
                raise gone()
            new: dict[str, Any] = {"status": status}
            if row.status != status:
                new["closed_at"] = stamp(clock.now()) if status in CLOSED else None
            changed = catalog.change(row, **new)
        if changed:
            warnings += its.tell([found.id], request.run_id)
        report = {
            "id": found.id,
            "name": found.title,
            "was": row.status,
            "status": status,
            "changed": changed,
            "tasks_open": open_,
            **undo_id(journal, request),
        }
        return Outcome(report=report, warnings=tuple(warnings), artifacts=(found.id,))


def tasks_open(tasks: Tasks, found: Initiative, warnings: list[Issue]) -> int:
    """How many of its tasks are still to do; a warning says so when there are any."""
    gathered, more = gather(tasks.context, [found.id])
    warnings += more
    its, more = tasks.each([one.id for one in gathered[found.id].tasks])
    warnings += more
    left = sum(not one.row.closed for one in its.values())
    if left:
        warnings.append(
            Issue(
                "TASKS_OPEN",
                f"{left} task{' of it is' if left == 1 else 's of it are'} still open",
                f"They stay open: toft work list --initiative {found.id}. Close them, or link them "
                "to another initiative.",
                ErrorCategory.CONFLICT,
            )
        )
    return left


class _Things(WorkChange):
    """What changes which things belong to an initiative: their links, in one change."""

    history_keys = ("id", "changed", "unchanged", "dry_run")
    tables = {
        "things": {"id": str, "type": str, "name": str, "changes": bool, "note": str},
    }

    def begin(self, request: Request[Any]) -> tuple[Initiative, dict[str, dict[str, Any]]]:
        """The initiative, and each thing by its id."""
        p: LinkParams | UnlinkParams = request.params
        if not 0 < len(p.things) <= AT_ONCE:
            raise invalid(
                f"`things` takes 1 to {AT_ONCE} things",
                "Pass the id of each: toft artifacts find, or run:RUN_ID (toft runs list)",
            )
        found = self.initiatives.to_change(p.initiative, self.name)
        return found, self.known([thing.strip() for thing in p.things], request.run_id)

    def last_run(self, mine: str) -> str:
        """`@last-run`, as runs names it for a param that is one: here it is in a thing's name. The
        call's own run, `mine`, is in history by now."""
        said = self.context.dispatch("runs.recent", limit=2, top_level=True).report["runs"]
        last = next((run["run_id"] for run in said if run["run_id"] != mine), None)
        if last is None:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "NO_RUNS",
                "@last-run names no run: none is recorded here yet",
                "Run an operation first, then run:@last-run names it.",
            )
        return str(last)

    def known(self, given: Sequence[str], mine: str) -> dict[str, dict[str, Any]]:
        """What each of `given` names, by its id as a link of the level keeps it, for the run
        `mine`."""
        runs = [thing for thing in given if thing.startswith(RUN)]
        ids = [thing for thing in given if is_id(own_part(thing))]
        by_id = {}
        if ids:
            said = self.context.dispatch("artifacts.named", ids=ids).report["artifacts"]
            by_id = {one: line for one, line in zip(ids, said, strict=True) if line["type"]}
        found: dict[str, dict[str, Any]] = {}
        for at, thing in enumerate(given, 1):
            try:
                if thing in runs:
                    ref = thing[len(RUN) :]
                    ref = self.last_run(mine) if ref == "@last-run" else ref
                    said = self.context.dispatch("runs.show", run_id=ref).report
                    one = {
                        "id": RUN + str(said["run_id"]),
                        "type": "run",
                        "name": said["operation"],
                    }
                elif is_run(thing):
                    raise invalid(
                        "a run of personal's belongs to an initiative of personal's",
                        "Link it in a personal session: toft --tenant personal work "
                        "initiative-link.",
                    )
                else:
                    one = by_id.get(thing) or self.artifact(thing)
                if one["type"] == INITIATIVE:
                    raise HandlerError(
                        ErrorCategory.INVALID_INPUT,
                        "NOT_FOR_AN_INITIATIVE",
                        "an initiative does not belong to another one",
                        "There is one level of them: link its tasks and documents instead.",
                    )
            except HandlerError as exc:
                if len(given) > 1:
                    exc.message = f"thing {at} of {len(given)}: {exc.message}"
                raise
            found.setdefault(one["id"], {k: one[k] for k in ("id", "type", "name")})
        self.initiatives.unsaid(*(own_part(str(one["name"])) for one in found.values()))
        return found

    def artifact(self, thing: str) -> Report:
        self.initiatives.unsaid(thing, own_part(thing))
        try:
            return self.context.dispatch("artifacts.get", id=thing).report
        except HandlerError as exc:
            if exc.code in _UNSAID:
                exc.message, exc.hint = _UNSAID[exc.code]
            raise

    def said(
        self,
        request: Request[Any],
        found: Initiative,
        lines: list[Report],
        *,
        alone: bool = False,
        **asked: list[Any],
    ) -> Outcome:
        """The report, once `artifacts.relink` did what it is `asked`, but in a dry run. `alone`:
        the things belong to no other initiative from now on."""
        changed = sum(line["changes"] for line in lines)
        report = {
            "id": found.id,
            "name": found.title,
            "changed": changed,
            "unchanged": len(lines) - changed,
            "dry_run": request.params.dry_run,
            "things": lines,
        }
        if not request.params.dry_run:
            its = self.initiatives
            linked = [{line["id"]} if alone else {line["id"], found.id} for line in lines]
            making = Making(its, request.run_id, linked=linked)
            try:
                if links := making.to_relink(**asked):
                    making.begin(linking=links)
                    making.relink(**asked)
                with its.to_write() as catalog, changing(catalog, request, making) as journal:
                    journal.links = making.links
            except BaseException:
                making.take_back()
                raise
            report |= undo_id(journal, request)
        return Outcome(report=report, artifacts=(found.id,))


class Link(_Things):
    """Link things to an initiative: tasks, documents, projects, lake tables, pipelines or runs.

    All of them or none. A thing that waits in the inbox leaves it: this sorts it. A thing may
    belong to several initiatives; --instead takes it out of the others."""

    name = "work.initiative_link"
    params_cls = LinkParams

    def on_handle(self, request: Request[LinkParams]) -> Outcome:
        p = request.params
        found, things = self.begin(request)
        gathered, _ = gather(self.context, [found.id])
        has = {thing.id for thing in gathered[found.id].things}
        others = {
            id_: [one for one in each if one.id != found.id and personal_part(one.id) is None]
            for id_, each in (initiatives_of(self.context, things) if p.instead else {}).items()
        }
        waiting = self.in_inbox(things)
        lines = []
        for id_, thing in things.items():
            left = others.get(id_, ())
            notes = [f"taken out of {one.name}" for one in left]
            notes += ["sorted: it left the inbox"] if id_ in waiting else []
            notes += ["it belongs to it already"] if id_ in has else []
            changes = id_ not in has or bool(left) or id_ in waiting
            lines.append(thing | {"changes": changes, "note": "; ".join(notes) or None})
        self.initiatives.unsaid(*(one.name for each in others.values() for one in each))
        return self.said(
            request,
            found,
            lines,
            alone=p.instead,
            add=[link_of(found.id, id_) for id_ in things if id_ not in has],
            drop=[one.link_id for each in others.values() for one in each],
            sort=list(waiting),
        )

    def in_inbox(self, things: Collection[str]) -> set[str]:
        """Which of the things wait in the inbox: the level's own, as only those can be sorted."""
        ids = [id_ for id_ in things if not id_.startswith((RUN, PREFIX))]
        if not ids:
            return set()
        level = "tenant" if self.initiatives.level(False) == "tenant" else "personal"
        found = self.context.dispatch(
            "artifacts.find", ids=ids, unsorted=True, status="all", level=level, limit=len(ids)
        )
        return {one["id"] for one in found.report["artifacts"]}


class Unlink(_Things):
    """Take things out of an initiative. They stay as they are; only the link goes."""

    name = "work.initiative_unlink"
    params_cls = UnlinkParams

    def on_handle(self, request: Request[UnlinkParams]) -> Outcome:
        found, things = self.begin(request)
        gathered, _ = gather(self.context, [found.id])
        has = {thing.id: thing.link_id for thing in gathered[found.id].things}
        lines = [
            thing
            | {"changes": id_ in has, "note": None if id_ in has else "it does not belong to it"}
            for id_, thing in things.items()
        ]
        return self.said(request, found, lines, drop=[has[id_] for id_ in things if id_ in has])


HANDLERS = (Create, Update, SetStatus, Link, Unlink)
