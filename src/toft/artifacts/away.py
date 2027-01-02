"""`artifacts.away`: which artifacts of a type no list shows, for a module that counts its own
things without them. And `artifacts.has`: which of some ids are this level's, for a question from
another level."""

from __future__ import annotations

import json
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


@dataclass(frozen=True, kw_only=True)
class HasParams(Params):
    ids: list[str] = field(metadata={"help": "Artifacts, each by its whole id."})


class Has(Handler):
    """Say which of these ids are artifacts of this level, whatever their state.

    The catalog is read as it is, also one that an older toft made: an artifact had an id from the
    first day, and a tenant that is archived is never brought up to date."""

    name = "artifacts.has"
    module = "artifacts"
    params_cls = HasParams
    safety_tier = "S0"
    hidden = True
    reads_only = True
    recorded = False

    def on_handle(self, request: Request[HasParams]) -> Outcome:
        catalog = ArtifactCatalog.existing(self.context.tenant)
        if catalog is None:
            return Outcome(report={"ids": []})
        with catalog.beside() as there:
            rows = there.query(
                "SELECT id FROM artifacts WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id",
                (json.dumps(request.params.ids),),
            )
        return Outcome(report={"ids": [row["id"] for row in rows]})
