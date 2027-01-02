"""`parcel.undo`: what one take brought, into the trash. It has no hour after which it is too late,
as the trash keeps what goes into it: nothing is lost by it. `parcel.undoable` says which takes
there are, for the page of a run and for Ctrl+Z in the console."""

from __future__ import annotations

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_parcel.base import ParcelHandler
from toft_parcel.catalog import DONE, ParcelCatalog, TakenRow
from toft_parcel.gathering import batches
from toft_parcel.params import UndoParams
from toft_parcel.taking import Take, back, one_at_a_time


class Undo(ParcelHandler):
    """Put what one toft parcel take brought into the trash: that, and nothing else.

    What was here before stays, and so does what a later take brought back. What you changed since
    goes into the trash as it is now, and comes back out of it the same."""

    name = "parcel.undo"
    params_cls = UndoParams
    safety_tier = "S1"
    full_help = True
    history_keys = ("run_id", "trashed", "dry_run")
    tables = {"things": {"type": str, "id": str, "name": str}}

    def on_handle(self, request: Request[UndoParams]) -> Outcome:
        p = request.params
        run_id = p.run_id.strip().upper()
        if p.dry_run:
            rows = self._brought(run_id)
            return self._outcome(run_id, rows, self._named(rows), dry_run=True)
        with one_at_a_time(self.context.tenant):
            rows = self._brought(run_id)
            things = self._named(rows)  # first: one that is deleted for good has no name
            back(self.context, rows, as_came=False)
            with ParcelCatalog.for_tenant(self.context.tenant) as catalog:
                catalog.forget_take(run_id)
        return self._outcome(run_id, rows, things, dry_run=False)

    def _brought(self, run_id: str) -> list[TakenRow]:
        """What the take brought, but for what a later one brought again. CHANGE_NOT_FOUND when
        there is none by that run that can be undone."""
        catalog = ParcelCatalog.existing(self.context.tenant)
        if catalog is None:
            raise _no_take()
        with catalog:
            take = catalog.take(run_id)
            if take is None or take.state != DONE:
                raise _no_take()
            later = catalog.brought_since(run_id)
            return [row for row in catalog.taken(run_id) if row.id not in later]

    def _named(self, rows: list[TakenRow]) -> list[dict[str, str]]:
        """Each that is still there, as it is called now."""
        found = []
        for some in batches([row.id for row in rows]):
            said = self.context.read("artifacts.named", ids=some).report["artifacts"]
            found += [{k: one[k] for k in ("type", "id", "name")} for one in said if one["type"]]
        return found

    @staticmethod
    def _outcome(
        run_id: str, rows: list[TakenRow], things: list[dict[str, str]], *, dry_run: bool
    ) -> Outcome:
        report = {
            "run_id": run_id,
            "undone": Take.name,
            "things": things,
            "trashed": 0 if dry_run else len(things),
            "dry_run": dry_run,
        }
        return Outcome(report=report, artifacts=() if dry_run else tuple(x["id"] for x in things))


def _no_take() -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CHANGE_NOT_FOUND",
        "no parcel was taken in by that run here, or that was undone already",
        "A toft parcel take says its run as `undo`; one that brought nothing has none. Every run: "
        "toft runs list --operation parcel.take",
    )


class Undoable(ParcelHandler):
    """The takes that `parcel.undo` can still take back, the newest first (screens only)."""

    name = "parcel.undoable"
    params_cls = Params
    safety_tier = "S0"
    hidden = True
    reads_only = True
    recorded = False

    def on_handle(self, request: Request[Params]) -> Outcome:
        catalog = ParcelCatalog.existing(self.context.tenant)
        if catalog is None:
            return Outcome(report={"changes": []})
        with catalog:
            changes = [
                {
                    "run_id": one.run_id,
                    "operation": Take.name,
                    "artifact": None,  # a take brings many: its run names them
                    "made_at": one.taken_at,
                }
                for one in catalog.takes(DONE)
            ]
        return Outcome(report={"changes": changes})


HANDLERS = (Undo, Undoable)
