"""`tenant.elsewhere`: whether another level of this toft has a thing already, by its id. A parcel
that is taken in asks: no thing goes from one of the owner's tenants into another (the design,
"Parcels"). It is the one question about another tenant that a call in a tenant can have answered,
and the answer holds nothing but ids that the caller gave."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.params import Params
from toft.dispatch import Handler, Outcome, Request


@dataclass(frozen=True, kw_only=True)
class ElsewhereParams(Params):
    ids: list[str] = field(metadata={"help": "Things, each by its whole id."})


class Elsewhere(Handler):
    """Say which of these ids are in another level, never in which one (modules only)."""

    name = "tenant.elsewhere"
    module = "tenant"
    params_cls = ElsewhereParams
    safety_tier = "S0"
    reads_only = True
    recorded = False
    hidden = True
    child_only = True

    def on_handle(self, request: Request[ElsewhereParams]) -> Outcome:
        said = self.context.elsewhere(request.params.ids)
        return Outcome(report={"ids": sorted(said.ids), "unread": said.unread})
