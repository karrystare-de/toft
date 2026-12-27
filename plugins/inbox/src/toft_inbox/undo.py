"""`inbox.undo`: take back what one capture, one sorting or one deleting did, all of it or nothing.

Each kept what it did step by step (`toft_inbox.base.Record`), and undo goes back through those,
the last first, by the operations of the modules that own the things. **Before the first, every
step is asked for** (`look`): the module that takes it back says whether it would refuse, by the
comparison that it makes then. So CHANGED_SINCE means that nothing was changed, whichever of a
hundred captures is not as it was left.

What another program does between that and a step can still stop it halfway: UNDONE_IN_PART says
how much is as it was, and the next try takes back the rest. A step is written down as begun before
it is taken back (`begun`), so the next try after a kill knows the one that may be done already.
So is the one that the change itself was at when it was ended (`doing`)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from functools import partial
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import HandlerContext, Outcome, Request
from toft_inbox.base import DOCUMENT, FILE, InboxHandler, InboxRead, as_it_is, changed_at, conflict
from toft_inbox.catalog import ChangeRow, InboxCatalog, Step
from toft_inbox.params import UndoParams
from toft_inbox.stopped import TOLD, settled

DELETE = {DOCUMENT: ("docs.delete", "doc"), FILE: ("docs.library_delete", "file")}
RESTORE = {DOCUMENT: ("docs.restore", "doc"), FILE: ("docs.library_restore", "file")}


def no_change() -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CHANGE_NOT_FOUND",
        "no change to undo by that run here",
        "What the Inbox did can be undone once, for an hour. What was deleted is in the trash.",
    )


type Refused = tuple[str, str]  # the code, and why
AGAIN = "it can't be undone any more: "
# what a step's owner answers when the step is taken back already
IS_BACK = {
    "CHANGE_NOT_FOUND", "DOCUMENT_NOT_TRASHED", "LIBRARY_FILE_NOT_TRASHED", "KIND_CHANGED",
    "TITLE_CHANGED", "TAGS_CHANGED", "LINK_GONE", "MADE_GONE",
}  # fmt: skip


def changed_since(whys: Sequence[str], many: int) -> HandlerError:
    """What refuses an undo before anything is taken back; `whys`: of the captures that are not as
    they were left, of `many`. Not which, as a title is the owner's."""
    why = whys[0].removeprefix(AGAIN)
    those = f"{len(whys)} of {many} {'was' if len(whys) == 1 else 'were'} changed since: "
    these = "" if many == 1 else those
    return conflict(
        "CHANGED_SINCE",
        f"{AGAIN}{these}{why}",
        "Undo takes back one change and no later one, so nothing was changed. Change it as you "
        "want it now.",
    )


def in_part(kept: ChangeRow, back: int, many: int, exc: HandlerError) -> HandlerError:
    """What stopped an undo after it had taken back something."""
    these = f"{back} of {many} are as they were before" if many > 1 else "a part of it was undone"
    return HandlerError(
        exc.category,
        "UNDONE_IN_PART",
        f"{these}, and then it stopped: {exc.message}",
        f"{exc.hint} The rest: toft inbox undo {kept.run_id}",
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
    elif did == "title":
        dispatch("docs.rename", doc=step["id"], to=step["was"])
    else:
        dispatch("artifacts.relink", **relinked([step]))


def go_back(context: HandlerContext, steps: list[Step], to: int, keep: Callable[[], None]) -> None:
    """Take back the steps after the first `to`, the last first. `keep` writes down what is left of
    them after each, and before each that it is begun: a kill leaves no step that nobody knows of.
    One that is refused is refused as a whole, and stays with those before it."""
    while len(steps) > to:
        steps[-1]["begun"] = True
        keep()
        try:
            take_back(context, steps[-1])
        except HandlerError:
            del steps[-1]["begun"]
            keep()
            raise
        steps.pop()


def relinked(steps: Iterable[Step]) -> dict[str, Any]:
    """What takes back the links, the flags and the tags of `steps`, as `artifacts.relink` is
    asked."""
    filed = [step for step in steps if step["did"] == "filed"]
    tags = [one for step in filed for one in step.get("tags", {}).items()]
    lists = {
        name: [one for step in filed for one in step.get(did, [])]
        for name, did in (("drop", "added"), ("restore", "dropped"), ("unsort", "sorted"))
    }
    return lists | {"tags": {id_: {"was": one["now"], "now": one["was"]} for id_, one in tags}}


class TakesBack(InboxHandler):
    """What takes back steps that were written down, of a change that went through or was ended."""

    def keep(self, kept: ChangeRow, steps: Sequence[Step]) -> None:
        with InboxCatalog.for_tenant(self.tenant) as catalog:
            if steps:
                catalog.keep(kept.run_id, kept.operation, kept.artifact, steps, kept.changed)
            else:
                catalog.forget(kept.run_id)

    def finish_begun(self, run_id: str, steps: list[Step]) -> list[Step]:
        """The steps that are to be taken back: without the one that the change was at when it was
        ended, if that was not done; and without the one that an undo before this one was at, if
        that was done. The owner of the thing says so now."""
        if not steps:
            return []
        *before, last = steps
        if last.get("doing") and last["did"] not in TOLD:
            ended = settled(self.context, run_id, steps)
            return before if ended is None else [*before, ended]
        if last.pop("doing", False) or last.pop("begun", False):
            codes = {code for code, _ in self.look([last]).values()}
            return before if codes & IS_BACK else steps
        return steps

    def look(self, steps: Sequence[Step]) -> dict[str, Refused]:
        """Which captures can't be as they were before, and why: none, most times. Each step is
        asked for with those after it taken back: the links that a task was given since are no
        change of somebody else's."""
        refused: dict[str, Refused] = {}
        of = {step["run"]: step["of"] for step in steps if step["did"] in ("task", "dropped")}
        links = relinked(steps)
        if of:
            said = self.context.read("work.undo_refused", run_ids=list(of), but=links["drop"])
            for one in said.report["refused"]:
                refused[of[one["run_id"]]] = one["code"], one["why"]
        docs: dict[str, Any] = {"restore": [], "restore_files": [], "kinds": {}, "titles": {}}
        for step in steps:
            if step["did"] == "trashed":
                docs["restore" if step["type"] == DOCUMENT else "restore_files"].append(step["id"])
            elif step["did"] == "kind":
                docs["kinds"][step["id"]] = step["now"]
            elif step["did"] == "title":
                docs["titles"][step["id"]] = {"now": step["now"], "was": step["was"]}
            elif step["did"] == "made" and not self.is_as_made(step):
                code = "MADE_CHANGED" if self.is_there(step["id"]) else "MADE_GONE"
                refused[step["of"]] = code, "what was captured was changed since, or is gone"
        if any(docs.values()):
            said = self.context.read("docs.undo_refused", **docs)
            refused |= {one["id"]: (one["code"], one["why"]) for one in said.report["refused"]}
        if any(links.values()):
            refused |= self.links_refused(steps, links)
        return refused

    def links_refused(self, steps: Sequence[Step], links: dict[str, Any]) -> dict[str, Refused]:
        def why(asked: dict[str, Any]) -> Refused | None:
            seen = self.context.dispatch("artifacts.relink", check=False, look=True, **asked)
            if seen.ok:
                return None
            code, said = seen.errors[0].code, seen.errors[0].message
            return code, "a link that it made is gone" if code == "LINK_GONE" else said

        if why(links) is None:
            return {}
        whys = {step["of"]: why(relinked([step])) for step in steps if step["did"] == "filed"}
        return {of: one for of, one in whys.items() if one is not None}

    def is_as_made(self, step: Step) -> bool:
        try:
            now = as_it_is(self.context, step["type"], step["id"])
        except HandlerError:
            return False
        return bool(now) and now == step.get("left")

    def is_there(self, id_: str) -> bool:
        """Whether it is not in the trash, nor deleted for good."""
        try:
            found = self.context.read("artifacts.get", id=id_).report
        except HandlerError:
            return False
        return bool(found["archived_because"] != "gone")

    def take_back_ended(self, id_: str) -> None:
        """Take back the task that a call made of the note `id_`, and was ended before it put the
        note away: that waits still, and would become two. A task that was changed since stays."""
        if (catalog := InboxCatalog.existing(self.tenant)) is None:
            return
        with catalog:
            changes = catalog.last_of(id_)
        for kept in changes:
            steps = kept.did
            first = next(at for at, step in enumerate(steps) if step["of"] == id_)
            if steps[first]["did"] != "task":
                continue
            if steps[-1]["did"] == "trashed" and "doing" not in steps[-1]:
                continue  # it was whole: the owner took the note out of the trash
            steps = self.finish_begun(kept.run_id, steps)
            if not self.look(steps[first:]):
                go_back(self.context, steps, first, partial(self.keep, kept, steps))
                self.keep(kept, steps)


class Undo(TakesBack):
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
        steps = self.finish_begun(run_id, kept.did)
        many = len(steps)  # none when it was ended before it did anything
        captures = {step["of"] for step in steps}
        first = kept.artifact or next(iter(captures), None)
        if refused := self.look(steps):
            raise changed_since([why for _, why in refused.values()], len(captures))
        left = changed_at(self.context, kept.changed)
        as_left = {id_: at for id_, (_, at) in kept.changed.items() if left.get(id_) == at}
        try:
            go_back(self.context, steps, 0, partial(self.keep, kept, steps))
        except HandlerError as exc:
            if len(steps) == many:
                raise
            still = {step["of"] for step in steps}
            raise in_part(kept, len(captures - still), len(captures), exc) from exc
        self.times_back(kept, as_left)
        self.keep(kept, [])
        report = {"undone": kept.operation, "run_id": run_id, "steps": many}
        touched = (first,) if first else ()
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
