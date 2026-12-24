"""What belongs to an initiative: one rule, here and nowhere else.

**A thing belongs to an initiative when it is `part_of` it**, by a link from the thing: a task, a
document, a project, a lake table, a pipeline, any artifact of the initiative's own level. So a
repeating task's next one belongs to it as the done one does, for it takes its links along. What
can't make a link of the level belongs when the initiative is `related_to` it: a run, and one of
personal's, in a tenant's initiative.

Nothing else belongs, however near it is: a subtask of a task that does (what is done to it moves
the initiative all the same: `toft_work.moved`), a document that such a document mentions, what is
linked to the initiative by another type, or another initiative: there is one level of them. The
initiative's page says how many such links there are, and its artifact's page shows them. A thing
may belong to several initiatives, and counts in each. What is in the trash or gone belongs to none
until it is back."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.personal import PREFIX
from toft.dispatch import HandlerContext
from toft_work.initiative_params import INITIATIVE
from toft_work.params import TASK

RUN = "run:"
PART, NEAR = "part_of", "related_to"
AWAY = ("missing", "trashed", "unread")


@dataclass(frozen=True, slots=True)
class Thing:
    """What belongs to an initiative, by the link that says so: its id as the call's level names
    it, what it is, and since when it belongs."""

    id: str
    type: str
    kind: str | None
    name: str
    stage: str | None
    status: str | None
    link_id: str
    since: str


@dataclass
class Gathered:
    """What belongs to one initiative, the first linked first, and how many links it has that
    make nothing belong to it."""

    things: list[Thing] = field(default_factory=list)
    otherwise: int = 0

    def of(self, type_: str) -> list[Thing]:
        return [thing for thing in self.things if thing.type == type_]

    @property
    def tasks(self) -> list[Thing]:
        """Its tasks, without those put away."""
        return [thing for thing in self.of(TASK) if thing.status == "active"]


def away(ref: str) -> bool:
    """Whether a link of a level can't start at it: a run, or one of personal's."""
    return ref.startswith((RUN, PREFIX))


def link_of(initiative: str, thing: str) -> dict[str, str]:
    """The link that makes `thing` belong to the level's own `initiative`, as `artifacts.relink`
    takes it."""
    if away(thing):
        return {"source": initiative, "type": NEAR, "target": thing}
    return {"source": thing, "type": PART, "target": initiative}


def initiative_in(link: Mapping[str, Any]) -> str:
    """The level's own initiative in a link that `link_of` made."""
    return str(link["source_id"] if link["type"] == NEAR else link["target"])


def gather(
    context: HandlerContext, initiatives: Collection[str]
) -> tuple[dict[str, Gathered], tuple[Issue, ...]]:
    """What belongs to each of `initiatives` (their ids, as the call's level names them)."""
    gathered = {ref: Gathered() for ref in initiatives}
    if not initiatives:
        return gathered, ()
    said = context.dispatch("artifacts.linked", ids=list(initiatives))
    for link in said.report["links"]:
        one = gathered[link["of"]]
        if link["status"] in AWAY:
            continue
        if belongs(link["of"], link):
            one.things.append(_thing(link))
        else:
            one.otherwise += 1
    return gathered, said.warnings


def belongs(initiative: str, link: Mapping[str, Any]) -> bool:
    """Whether a link of `initiative` (`artifacts.linked`) says that its other end belongs."""
    its_level = initiative.startswith(PREFIX) == link["id"].startswith(PREFIX)
    if link["direction"] == "<-":
        return link["type"] == PART and its_level and link["end_type"] != INITIATIVE
    if link["type"] != NEAR:
        return False
    return link["end_type"] == "run" or (not its_level and link["end_type"] != INITIATIVE)


def _thing(link: Mapping[str, Any]) -> Thing:
    return Thing(
        link["id"], link["end_type"], link["kind"], link["name"], link["stage"], link["status"],
        link["link_id"], link["created_at"],
    )  # fmt: skip


@dataclass(frozen=True)
class In:
    """An initiative a thing belongs to, and the link that says so."""

    id: str
    name: str
    link_id: str


def initiatives_of(context: HandlerContext, things: Iterable[str]) -> dict[str, list[In]]:
    """The initiatives each of `things` belongs to (ids as the call's level names them), without
    those put away: a thing of an old initiative is free for another."""
    refs: Sequence[str] = list(dict.fromkeys(things))
    found: dict[str, list[In]] = {ref: [] for ref in refs}
    if not refs:
        return found
    links = context.dispatch("artifacts.linked", ids=list(refs)).report["links"]
    for link in links:
        if link["end_type"] != INITIATIVE or link["status"] != "active":
            continue
        thing = {**link, "id": link["of"], "end_type": "run" if is_run(link["of"]) else "-",
                 "direction": "<-" if link["direction"] == "->" else "->"}  # fmt: skip
        if belongs(link["id"], thing):
            found[link["of"]].append(In(link["id"], link["name"], link["link_id"]))
    return found


def is_run(ref: str) -> bool:
    return ref.startswith((RUN, PREFIX + RUN))
