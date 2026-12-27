"""`artifacts.away`: which artifacts of a type no list shows, for a module that counts its own
things without them."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.artifacts.catalog import ArtifactCatalog
from toft.core.params import Params
from toft.dispatch import Handler, Outcome, Request


@dataclass(frozen=True, kw_only=True)
class AwayParams(Params):
    type: str = field(metadata={"help": "The artifact type."})


class Away(Handler):
    """List the level's artifacts of a type that are archived or superseded, by id."""

    name = "artifacts.away"
    module = "artifacts"
    params_cls = AwayParams
    safety_tier = "S0"
    hidden = True
    reads_only = True
    recorded = False

    def on_handle(self, request: Request[AwayParams]) -> Outcome:
        catalog = ArtifactCatalog.existing(self.context.tenant)
        if catalog is None:
            return Outcome(report={"ids": []})
        with catalog:
            rows = catalog.query(
                "SELECT id FROM artifacts WHERE type = ? AND status != 'active'",
                (request.params.type,),
            )
        return Outcome(report={"ids": [row["id"] for row in rows]})
