"""`parcel.plan`: what a parcel of some things would hold."""

from __future__ import annotations

from toft.dispatch import Outcome, Request
from toft_parcel.base import ParcelHandler
from toft_parcel.gathering import Gathering
from toft_parcel.params import PlanParams

GOING = {
    "type": str, "id": str, "name": str, "kind": str, "bytes": int, "size": str, "why": str,
    "needed_by": str, "personal": bool, "without": str,
}  # fmt: skip
LEFT_OUT = {"type": str, "id": str, "name": str, "why": str}


class Plan(ParcelHandler):
    """Say what a parcel of these things would hold, how large it is, and what stays out and why.

    What a thing needs comes along: a document the pictures and files that it shows. What it is only
    linked to is offered (`linked`): name it too, and it is in. `without` is what of a thing stays
    out of a parcel for someone else: a document's draft."""

    name = "parcel.plan"
    params_cls = PlanParams
    safety_tier = "S0"
    reads_only = True
    full_help = True
    history_keys = ("for_whom", "count", "bytes")
    tables = {
        "things": GOING,
        "linked": {"type": str, "id": str, "name": str, "kind": str, "link": str, "of": str},
        "left_out": LEFT_OUT,
    }

    def on_handle(self, request: Request[PlanParams]) -> Outcome:
        p = request.params
        gathering = Gathering(self.context, self.carried, for_someone=p.for_whom == "someone")
        gathered = gathering.gather(p.things)
        report = {
            "for_whom": p.for_whom,
            **gathered.said(),
            "linked": gathering.linked(gathered),
        }
        return Outcome(report=report, warnings=gathered.warnings())


HANDLERS = (Plan,)
