"""`work.create_for`: the first tasks of something new, for the module that makes it (a project
started from a design: `docs.start_project`), all of them or none.

Each task is `part_of` the new thing, and is put with it into the initiatives that what it comes
from belongs to. They are made as one is (`toft_work.halfway`), so a call that is killed leaves
none once `work.doctor --repair` ran. The module takes them back with `work.undo` and the run it
names as `change`, which is its own: that is the one it has after a kill, too."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_work.base import WorkChange
from toft_work.belonging import link_of
from toft_work.catalog import TaskRow
from toft_work.changes import checked_description
from toft_work.halfway import Making
from toft_work.params import AT_ONCE, invalid
from toft_work.undo import changing

GIVEN = {"title", "description"}


@dataclass(frozen=True, kw_only=True)
class CreateForParams(Params):
    thing: str = field(metadata={"help": "The id of the new thing the tasks are part of."})
    change: str = field(metadata={"help": "The run that takes them back: work.undo RUN."})
    tasks: list[dict[str, str]] = field(
        metadata={"help": "Each task's title and its description.", "unrecorded": True}
    )
    initiatives: list[str] = field(
        default_factory=list,
        metadata={"help": "The ids of the initiatives the thing and its tasks belong to."},
    )
    dry_run: bool = field(default=False, metadata={"help": "Only say whether they would be made."})


class CreateFor(WorkChange):
    """Make the first tasks of a new thing, all of them or none (modules only)."""

    name = "work.create_for"
    params_cls = CreateForParams
    hidden = True
    child_only = True
    history_keys = ("thing", "made", "dry_run")

    def on_handle(self, request: Request[CreateForParams]) -> Outcome:
        p, tasks = request.params, self.tasks
        if len(p.tasks) > AT_ONCE:
            raise invalid(
                f"`tasks` holds more than {AT_ONCE}", "Leave some out, and add them after."
            )
        rows = [self.checked(at, one, len(p.tasks)) for at, one in enumerate(p.tasks, 1)]
        within = [self.initiatives.to_change(one, self.name) for one in p.initiatives]
        report: dict[str, Any] = {
            "thing": p.thing, "made": len(rows), "tasks": [], "dry_run": p.dry_run,
        }  # fmt: skip
        if p.dry_run:
            return Outcome(report=report)
        making = Making(tasks, request.run_id)
        try:
            making.begin(title for title, _ in rows)
            new = [TaskRow(id=making.one(title), description=text) for title, text in rows]
            ids = [row.id for row in new]
            add = [{"source": id_, "type": "part_of", "target": p.thing} for id_ in ids]
            add += [link_of(one.id, id_) for one in within for id_ in (p.thing, *ids)]
            if add:  # they go with the artifacts, if those are taken back
                self.context.dispatch("artifacts.relink", add=add)
            marks = tasks.marks(ids)
            with (
                tasks.to_write() as catalog,
                changing(catalog, request, making, kept_as=p.change) as journal,
            ):
                for row in new:
                    catalog.add(row)
                journal.made = marks
        except BaseException:
            making.take_back()
            raise
        titles = [title for title, _ in rows]
        report["tasks"] = [
            {"id": id_, "title": title} for id_, title in zip(ids, titles, strict=True)
        ]
        return Outcome(report=report, artifacts=tuple(ids))

    def checked(self, at: int, one: dict[str, str], many: int) -> tuple[str, str]:
        """A task's title and description, refused as those of one task are, with which it is."""
        try:
            if not one.keys() <= GIVEN or "title" not in one:
                raise invalid(
                    "a task is a title and a description",
                    'Pass {"title": ..., "description": ...}.',
                )
            title = self.tasks.new_title(one["title"], self.name)
            return title, checked_description(self.tasks, one.get("description", ""))
        except HandlerError as exc:
            if many > 1:
                exc.message = f"task {at} of {many}: {exc.message}"
            raise
