"""`storage.whereabouts`: where the scope of an artifact is, by the scope's id, as a scope that is
made later may have its name. One without an artifact is asked for by its name. What an entry of
the trash holds is asked for too, as the dataset module does for a table: by the entry's id, or as
`SCOPE/PATH`, and a lake also as `lake:ALIAS`."""

from __future__ import annotations

import contextlib
from datetime import timedelta

from toft.core.personal import level_catalog
from toft.dispatch import Outcome, Request, Where, Whereabouts, WhereaboutsParams
from toft.storage import trash
from toft.storage.base import StorageHandler
from toft.storage.catalog import StorageCatalog
from toft.storage.handlers import UPGRADE

THERE, GONE = Whereabouts(Where.THERE), Whereabouts(Where.GONE)


class WhereIs(StorageHandler):
    """Where scopes are: there, in the trash (until when, and what restores it), or gone."""

    name = "storage.whereabouts"
    params_cls = WhereaboutsParams
    safety_tier = "S0"
    reads_only = True
    recorded = False
    hidden = True

    def on_handle(self, request: Request[WhereaboutsParams]) -> Outcome:
        p, keeps = request.params, timedelta(days=self.context.config.trash_days)
        catalog = level_catalog(StorageCatalog, self.tenant, UPGRADE, personal=p.personal)
        with catalog or contextlib.nullcontext() as cat:
            if cat is None:
                return Outcome(report=p.told(lambda _: GONE, lambda _: GONE))
            held = trash.whereabouts(cat, keeps)
            return Outcome(
                report=p.told(
                    lambda id_: THERE if cat.scope_with_id(id_) else held.get(id_, GONE),
                    lambda name: THERE if cat.scope(name) else held.get(name, GONE),
                )
            )


HANDLERS = (WhereIs,)
