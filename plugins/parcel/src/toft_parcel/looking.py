"""`parcel.look`: what a parcel's file holds, from its head alone, so that one of any size says it
at once."""

from __future__ import annotations

from toft.contracts import Issue
from toft.dispatch import Outcome, Request
from toft_parcel.base import ParcelHandler, sized
from toft_parcel.opening import from_another_tenant, newer_parts, opened, shown, unreadable
from toft_parcel.params import FileParams
from toft_parcel.zipped import size_of


class Look(ParcelHandler):
    """Say what a parcel holds, who it is from, how large it is and which toft made it.

    Nothing of it is taken in, and nothing but its head is read: that each thing is what the head
    says is proved as it is taken in, and by a dry run. Who it is from is told by how it came: only
    one that is for you, and that opens with its password, is from you. What would become of each
    thing here says toft parcel take FILE --dry-run."""

    name = "parcel.look"
    params_cls = FileParams
    safety_tier = "S0"
    reads_only = True
    full_help = True
    history_keys = ("sealed", "from", "count", "bytes")
    tables = {
        "things": {
            "type": str, "id": str, "name": str, "kind": str, "bytes": int, "size": str,
            "personal": bool, "readable": bool,
        }
    }  # fmt: skip

    def on_handle(self, request: Request[FileParams]) -> Outcome:
        p = request.params
        with opened(p.file, p.password) as parcel:
            head = parcel.head
            newer = newer_parts(head, self.carried)
            report = {
                **parcel.said(),
                "things": [
                    shown(one) | {"readable": unreadable(head, one, self.carried) is None}
                    for one in head.things
                ],
                "count": len(head.things),
                **sized(size_of(head.things)),
            }
            warnings = (*parcel.warnings, *from_another_tenant(self.context, parcel))
        if newer is not None:
            warnings += (Issue.from_error(newer),)
        return Outcome(report=report, warnings=warnings)


HANDLERS = (Look,)
