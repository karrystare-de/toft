"""What a line of the day's plan is about: the task that it links to.

**Every link of the line counts**, also behind what is shown of it.

**A title is no name of one task alone.** A task that repeats has the same one each time, and any
two may. Everywhere else a link leads to the one made first (`artifacts.mentioned`); a plan is about
what is to be done, so here (`meant`):

- one of that title is to do: that one, whichever was made first;
- several are: none of them, and the line says how many there are;
- none is: the one that was done last.

But one that was done on the log's day is what the line was about, once the line is ticked or what
is left to do is for a later day. So a daily task that was done today shows as done, and a second
tick doesn't close tomorrow's.

What a line shows, where a press on it leads and what a tick of it closes are always this one."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from toft_day.asked import Asked, Report

CLOSED = ("done", "dropped")
KEY = 6  # characters of a line's key that a terminal lists, for a tick of that line and no other
SHOWN = 3  # of the open tasks that a line may mean, how many it shows; `alike` counts them

type Line = Mapping[str, Any]


@dataclass(frozen=True)
class About:
    """What a line is about. `tasks`: those that it shows. `links`: how many things of that kind it
    links to. `alike`: how many open tasks have a title that it links to, when it is not clear which
    is meant. `named`: what each link means, by the id that `artifacts` gives for it; None for one
    that may mean several. `closed`: those of its titles closed since the log's day began."""

    tasks: Sequence[Report] = ()
    links: int = 0
    alike: int = 0
    named: Mapping[str, Report | None] | None = None
    closed: frozenset[str] = frozenset()


class Plan:
    """The tasks that some lines of the log of `day` link to, as they are now."""

    def __init__(self, day: date, groups: Mapping[str, Sequence[str]], tasks: Iterable[Report]):
        self.began = datetime.combine(day, time.min).astimezone()
        self.day = str(day)
        self.groups = groups
        self.tasks = {one["id"]: one for one in tasks}

    @classmethod
    def read(
        cls, lines: Iterable[Line], day: date, at: datetime, ask: Callable[..., Report | None]
    ) -> Plan | None:
        """`ask` asks another module (`Asked.read`); None when it can't say."""
        groups = {one["id"]: (one["id"], *one["alike"]) for line in lines for one in _links(line)}
        plan = cls(day, groups, ())
        # what is to do, and what was closed since the day began: a title that comes back every day
        # has been done a thousand times
        hours = max(0, (at - plan.began) // timedelta(hours=1)) + 1
        every = {id_ for ids in groups.values() for id_ in ids}
        for ids, only in ((every, {"closed": f"{hours}h"}), (None, {})):
            if ids is None:
                ids = {id_ for its in groups.values() if not plan.known(its) for id_ in its}
            if not ids:
                break
            said = ask("work.list", ids=sorted(ids), status="all", limit=len(ids), **only)
            if said is None:
                return None
            plan.tasks |= {one["id"]: one for one in said["tasks"]}
        return plan

    def known(self, ids: Iterable[str]) -> list[Report]:
        return [self.tasks[id_] for id_ in ids if id_ in self.tasks]

    def about(self, line: Line) -> About:
        shown: list[Report] = []
        named: dict[str, Report | None] = {}
        alike, closed = 0, set()
        for link in _links(line):
            its = self.known(self.groups[link["id"]])
            meant = self.meant(its, bool(line["ticked"]))
            closed |= {one["id"] for one in its if self.is_done_since(one)}
            if len(meant) > 1:
                alike += len(meant)
            if meant:
                named[link["id"]] = meant[0] if len(meant) == 1 else None
            shown += meant[:SHOWN]
        return About(shown, len(_links(line)), alike, named, frozenset(closed))

    def meant(self, its: Sequence[Report], is_ticked: bool) -> list[Report]:
        """Of the tasks with one title, the one that is meant; or all that may be."""
        left = [one for one in its if one["status"] not in CLOSED]
        done = max(
            (one for one in its if one["status"] in CLOSED),
            key=lambda one: str(one["closed_at"]), default=None,
        )  # fmt: skip
        is_later = all(one["due"] and one["due"] > self.day for one in left)
        if done is not None and self.is_done_since(done) and (is_ticked or is_later):
            return [done]
        left.sort(key=lambda one: (one["due"] is None, one["due"] or ""))
        return left or ([done] if done is not None else [])

    def is_done_since(self, task: Report) -> bool:
        """Whether it was closed since the log's day began."""
        at = task["closed_at"]
        return at is not None and datetime.fromisoformat(at) >= self.began


def _links(line: Line) -> list[Mapping[str, Any]]:
    """The tasks that all of a line links to, as `artifacts` reads them."""
    return [one for one in line["links"] if one["type"] == "task"]


def closes(line: Line, about: About | None) -> str | None:
    """The task that a tick of `line` marks done: none when it links to several, when that one may
    be several, when it is closed or read-only here, or when the line says more than is shown."""
    if about is None or about.links != 1 or len(about.tasks) != 1:
        return None
    (task,) = about.tasks
    if line["more"] or line["ticked"] or task["status"] in CLOSED or task["read_only"]:
        return None
    return str(task["id"])


def words(line: Line) -> str:
    return "".join(part["text"] for part in line["says"])


def says(line: Line, about: About | None) -> list[Report]:
    """The words of `line`, each link to a task leading to the one that is meant; to none where
    that is not clear."""
    named = {} if about is None else about.named or {}

    def leads(part: Mapping[str, Any]) -> Report:
        to = part["to"]
        if to is None or to["id"] not in named:
            return dict(part)
        task = named[to["id"]]
        return {**part, "to": task and {**to, "id": task["id"], "name": task["title"]}}

    return [leads(part) for part in line["says"]]


def read_plan(asked: Asked, lines: Iterable[Line], day: date) -> Plan | None:
    """`Plan.read` for who only looks: None when it is not known, as a warning says then."""

    def ask(operation: str, **params: Any) -> Report | None:
        return asked.read_beside("the state of the tasks in the plan", operation, **params)

    return Plan.read(lines, day, asked.at, ask)
