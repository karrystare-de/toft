"""`inbox.undo`: take back what one capture, one sorting or one deleting did, all of it or nothing.

Each kept what it did step by step (`toft_inbox.base.Record`), and undo goes back through those,
the last first, by the operations of the modules that own the things. Before the first it is seen
to that every one is as it was left: CHANGED_SINCE, and nothing is changed, when a capture that
would go was worked on, or what was sorted was changed in the same thing again. A step that is
refused after that all the same leaves those before it to be undone by the next try."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import HandlerContext, Outcome, Request
from toft_inbox.base import DOCUMENT, FILE, InboxHandler, InboxRead, as_it_is, changed_at, conflict
from toft_inbox.catalog import ChangeRow, InboxCatalog, Step
from toft_inbox.params import UndoParams

DELETE = {DOCUMENT: ("docs.delete", "doc"), FILE: ("docs.library_delete", "file")}
RESTORE = {DOCUMENT: ("docs.restore", "doc"), FILE: ("docs.library_restore", "file")}


def no_change() -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CHANGE_NOT_FOUND",
        "no change to undo by that run here",
        "What the Inbox did can be undone once, for an hour. What was deleted is in the trash.",
    )


def changed_since(why: str) -> HandlerError:
    return conflict(
        "CHANGED_SINCE",
        f"it can't be undone any more: {why}",
        "Undo takes back one change and no later one, so nothing was changed. Change it as you "
        "want it now.",
    )


def take_back(context: HandlerContext, step: Step) -> None:
    """Undo one step, by the operation of the module that owns the thing."""
    dispatch, did = context.dispatch, step["did"]
    if did == "made":
        operation, name = DELETE[step["type"]]
        dispatch(operation, **{name: step["id"]})
    elif did in ("task", "dropped"):
        dispatch("work.undo", run_id=step["run"])
    elif did == "log":
        dispatch("docs.undo", run_id=step["run"])
    elif did == "trashed":
        operation, name = RESTORE[step["type"]]
        dispatch(operation, **{name: step["id"]})
    elif did == "kind":
        dispatch("docs.set_kind", doc=step["id"], kind=step["was"])
    else:  # filed: links and the flag
        try:
            dispatch(
                "artifacts.relink", drop=step.get("added", []), restore=step.get("dropped", []),
                unsort=step.get("sorted", []),
            )  # fmt: skip
        except HandlerError as exc:
            if exc.code == "LINK_GONE":
                raise changed_since("a link that it made is gone") from exc
            raise


class Undo(InboxHandler):
    """Undo a capture, or a sorting or deleting in the Inbox, once and for an hour.

    A capture goes to the trash, or is a task no more; what was sorted waits in the Inbox again, as
    it was."""

    name = "inbox.undo"
    params_cls = UndoParams
    safety_tier = "S1"
    history_keys = ("undone", "run_id", "steps")

    def on_handle(self, request: Request[UndoParams]) -> Outcome:
        run_id = request.params.run_id.strip().upper()
        kept = self.change(run_id)
        steps = kept.did
        for step in steps:
            self.refuse_changed(step)
        left = changed_at(self.context, kept.changed)
        as_left = {id_: at for id_, (_, at) in kept.changed.items() if left.get(id_) == at}
        while steps:
            take_back(self.context, steps[-1])
            steps.pop()
            self.keep(kept, steps)
        self.times_back(kept, as_left)
        report = {"undone": kept.operation, "run_id": run_id, "steps": len(kept.did)}
        touched = (kept.artifact,) if kept.artifact else ()
        return Outcome(report=report, artifacts=touched)

    def change(self, run_id: str) -> ChangeRow:
        catalog = InboxCatalog.existing(self.tenant)
        if catalog is None:
            raise no_change()
        with catalog:
            kept = catalog.change(run_id)
        if kept is None:
            raise no_change()
        return kept

    def keep(self, kept: ChangeRow, steps: Sequence[Step]) -> None:
        with InboxCatalog.for_tenant(self.tenant) as catalog:
            if steps:
                catalog.keep(kept.run_id, kept.operation, kept.artifact, steps, kept.changed)
            else:
                catalog.forget(kept.run_id)

    def refuse_changed(self, step: Step) -> None:
        """CHANGED_SINCE when taking this step back would undo what was done after it. What the
        other modules keep themselves, they refuse themselves."""
        if step["did"] == "made":
            try:
                now = as_it_is(self.context, step["type"], step["id"])
            except HandlerError:
                now = {}
            if not now or now != step.get("left"):
                raise changed_since("what was captured was changed since, or is gone")
        elif step["did"] == "kind":
            now = self.context.read("artifacts.find", ids=[step["id"]], status="all", wide=True)
            kinds = [one["kind"] for one in now.report["artifacts"]]
            if kinds != [step["now"]]:
                raise changed_since("one that was filed is of another kind by now, or is gone")

    def times_back(self, kept: ChangeRow, as_left: dict[str, str]) -> None:
        """Those that nothing else changed since are last changed when they were before, so the
        change before this one finds them as it left them and can be undone next."""
        now = changed_at(self.context, as_left)
        back = {id_: [kept.changed[id_][0], at] for id_, at in now.items()}
        if back:
            self.context.dispatch("artifacts.relink", check=False, takes_back=back)


class Undoable(InboxRead):
    """The changes that `inbox.undo` can still take back, the newest first (screens only)."""

    name = "inbox.undoable"
    params_cls = Params
    hidden = True

    def on_handle(self, request: Request[Params]) -> Outcome:
        catalog = InboxCatalog.existing(self.tenant)
        if catalog is None:
            return Outcome(report={"changes": []})
        with catalog:
            kept = catalog.kept()
        changes: list[dict[str, Any]] = [
            {
                "run_id": one.run_id,
                "operation": one.operation,
                "artifact": one.artifact,
                "made_at": one.made_at,
            }
            for one in kept
        ]
        return Outcome(report={"changes": changes})


HANDLERS = (Undo, Undoable)
