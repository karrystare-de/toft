"""What a call was doing when a kill or Ctrl-C ended it: whether that last step was done, and what
the call had no time to write down of it.

`toft_inbox.base.Record` wrote down what it was about to do. The step was a call of another module's
operation, which run history has as a part of this one, and that module or artifacts has what came
of it. A document or a task that is made only halfway is not done: its own doctor sees to it."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from toft.core.errors import HandlerError
from toft.dispatch import HandlerContext
from toft_inbox.base import DOCUMENT, FILE, as_it_is, ended, marks
from toft_inbox.catalog import Step

SHOW = {DOCUMENT: ("docs.show", "doc"), FILE: ("docs.library_show", "file")}
TOLD = ("kind", "title", "trashed")  # what these did, their undo sees by itself


def settled(context: HandlerContext, run_id: str, steps: Sequence[Step]) -> Step | None:
    """The last of the `steps` that the run `run_id` wrote down, as it would have written it once
    it was done; None when it was not done."""
    step = dict(steps[-1])
    run = shown(context, run_id)
    if step["did"] == "filed":
        return filed(context, step, run["run_id"])
    known = {one.get("run") for one in steps}
    calls = [
        one["run_id"] for one in run["children"]
        if one["operation"] == step["by"] and one["run_id"] not in known
    ]  # fmt: skip
    if not calls:
        return None
    call = shown(context, calls[-1])
    said = (call["result"] or {}).get("report") or {}
    if "id" not in said and step["did"] != "dropped":  # it was ended itself, maybe at its very end
        find = line_by if step["did"] == "log" else made_by
        if (said := find(context, call)) is None:
            return None
    if not ended(step, call["run_id"], said) or not is_there(context, step):
        return None
    if step["did"] == "made":
        step["left"] = as_made(context, step, call, said.get("by") or call["finished_at"])
    return step


def shown(context: HandlerContext, run_id: str) -> Mapping[str, Any]:
    return context.read("runs.show", run_id=run_id).report


def made_by(context: HandlerContext, call: Mapping[str, Any]) -> Step | None:
    """The artifact that a call listed, or that it went on with, before it was ended; and `by` when
    it had done that."""
    for one in reversed(call["children"]):
        if one["operation"] in ("artifacts.register", "artifacts.update"):
            its = shown(context, one["run_id"])
            for id_ in its["artifacts"]:
                return {"id": id_, "by": its["finished_at"]}
    return None


def line_by(context: HandlerContext, call: Mapping[str, Any]) -> Step | None:
    """The line that a call wrote into a day's log before it was ended."""
    for one in context.read("docs.undoable").report["changes"]:
        if one["run_id"] == call["run_id"]:
            at = datetime.fromisoformat(one["made_at"]).astimezone()
            return {"id": one["artifact"], "day": at.date().isoformat(), "at": f"{at:%H:%M}"}
    return None


def is_there(context: HandlerContext, step: Step) -> bool:
    """Whether the module has all of it."""
    if step["did"] == "made":
        operation, name = SHOW[step["type"]]
        try:
            return context.read(operation, **{name: step["id"]}).ok
        except HandlerError:
            return False
    if step["did"] == "log":
        return True
    refused = context.read("work.undo_refused", run_ids=[step["run"]]).report["refused"]
    return all(one["code"] != "CHANGE_NOT_FOUND" for one in refused)


def as_made(
    context: HandlerContext, step: Step, call: Mapping[str, Any], at: str
) -> dict[str, Any] | None:
    """What tells later that nobody did anything to it since, when nobody did by now: the `call`
    that made it, which had done that `at` then, was the last to change it, and what was typed,
    pinned or saved again is the owner's."""
    now = as_it_is(context, step["type"], step["id"])
    changed, _, _ = now["changed"].partition(" ")  # the time of its mark (`artifacts.marks`)
    same = changed < at or (changed == at and made_last(context, step["id"], call))
    same = same and now.get("edit", 1) == 1 and not now["pinned"]
    return now if same and "typed" not in now else None


def made_last(context: HandlerContext, id_: str, call: Mapping[str, Any]) -> bool:
    """Whether no run changed it after the `call` that made it and that call's parts. Run history
    has them in their order, also those that ended in one millisecond."""
    last = context.read(
        "runs.touching", artifacts={id_: [id_]}, leave_out={"*.undo": {}}, limit=1
    ).report["groups"][0]["runs"]
    its = {call["run_id"], *(one["run_id"] for one in call["children"])}
    return all(run["run_id"] in its for run in last)


def filed(context: HandlerContext, step: Step, run_id: str) -> Step | None:
    """A change of artifacts' that was made whole or not at all: it was when a link that it wanted
    is there which was made after the call `run_id` began, or when what was to leave the Inbox is
    out of it. Their ids say which was first, also in one millisecond (`toft.core.ids`)."""
    wanted = {(link["source"], link["type"], link["target"]) for link in step["wanted"]}
    sources = sorted({source for source, _, _ in wanted})
    links = []
    if sources:
        links = context.read("artifacts.linked", ids=sources, direction="out").report["links"]
    added = [
        {"id": link["link_id"]} for link in links
        if (link["of"], link["type"], link["id"]) in wanted and link["link_id"] > run_id
    ]  # fmt: skip
    if not added and not is_out(context, step["sorted"]):
        return None
    ended(step, "", {"added": added, "dropped": step["dropped"], "sorted": step["sorted"]})
    return step


def is_out(context: HandlerContext, ids: Sequence[str]) -> bool:
    if not ids:
        return False
    waits = context.read("artifacts.find", ids=list(ids), unsorted=True, status="all").report
    return bool(marks(context, ids)) and not waits["artifacts"]
