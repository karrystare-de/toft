"""`storage.whereabouts`: where the scope of an artifact is, by the scope's id: a scope that is
made later may have its name."""

from __future__ import annotations

from datetime import timedelta

from toft.dispatch import Outcome, Request, Where, Whereabouts, WhereaboutsParams
from toft.storage import trash
from toft.storage.base import StorageHandler
from toft.storage.catalog import read_catalog


class WhereIs(StorageHandler):
    """Where a scope is: there, in the trash (until when, and what restores it), or gone."""

    name = "storage.whereabouts"
    params_cls = WhereaboutsParams
    safety_tier = "S0"
    reads_only = True
    recorded = False
    hidden = True

    def on_handle(self, request: Request[WhereaboutsParams]) -> Outcome:
        id_, keeps = request.params.id, timedelta(days=self.context.config.trash_days)
        with read_catalog(self.tenant) as cat:
            at = Whereabouts(Where.GONE) if cat is None else trash.whereabouts(cat, id_, keeps)
        return Outcome(report={"id": id_, **at.report()})


HANDLERS = (WhereIs,)
