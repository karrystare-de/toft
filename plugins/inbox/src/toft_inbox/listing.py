"""`inbox.list`: what waits in the level's own Inbox, the last captured first, and what each may be
filed as (`toft_inbox.words`). A suggestion is only said: nothing is filed without the owner."""

from __future__ import annotations

from typing import Any

from toft.core.personal import from_tenant
from toft.core.search import check_limit
from toft.dispatch import Outcome, Request
from toft_inbox import clock
from toft_inbox.base import TASK, InboxHandler, InboxRead, Waiting
from toft_inbox.params import ListParams
from toft_inbox.words import named_in, suggested

LINE = {
    "name": str, "kind": str, "captured": str, "due": str, "tags": str, "suggested": str,
    "initiative": str, "why": str, "id": str,
}  # fmt: skip
OPEN = 2_000  # tasks that are asked for their day


class List(InboxRead):
    """List what waits in the Inbox to be sorted, the last captured first.

    Each comes with what it may be filed as."""

    name = "inbox.list"
    params_cls = ListParams
    tables = {"captures": LINE}

    def on_handle(self, request: Request[ListParams]) -> Outcome:
        limit = request.params.limit
        check_limit(limit)
        waiting = self.waiting(limit=limit)
        initiatives = initiatives_of(self) if waiting else []
        due = self.due() if any(one.type == TASK for one in waiting) else {}
        lines = [self.line(one, initiatives, due) for one in waiting]
        return Outcome(report={"captures": lines}, metrics={"captures": len(lines)})

    def due(self) -> dict[str, Any]:
        """The day of each task that is to be done, by its id."""
        level = "tenant" if from_tenant(self.tenant) else "personal"
        found = self.context.read("work.list", subtasks=True, level=level, limit=OPEN).report
        return {str(one["id"]): one["due"] for one in found["tasks"]}

    @staticmethod
    def line(
        one: Waiting, initiatives: list[dict[str, str]], due: dict[str, Any]
    ) -> dict[str, Any]:
        at = str(one.about["created_at"])
        says = suggested(one.type, one.kind, one.name, clock.day_of(at))
        within = named_in(one.name, initiatives)
        return {
            "name": one.name,
            "kind": one.is_now,
            "captured": at,
            "due": due.get(one.id),
            "tags": one.about["tags"],
            "suggested": None if says is None else says.kind,
            "initiative": None if within is None else within["name"],
            "why": None if says is None else says.why,
            "id": one.id,
            "type": one.type,
            "initiative_id": None if within is None else within["id"],
        }


def initiatives_of(handler: InboxHandler) -> list[dict[str, str]]:
    """The level's own initiatives that are not over, by name and id."""
    level = "tenant" if from_tenant(handler.tenant) else "personal"
    return [
        {"id": str(one["id"]), "name": str(one["name"])}
        for one in handler.context.read("work.initiative_names").report["initiatives"]
        if one["level"] == level and one["status"] not in ("done", "dropped")
    ]


HANDLERS = (List,)
