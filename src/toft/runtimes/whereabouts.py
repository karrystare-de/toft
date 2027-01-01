"""`runtimes.whereabouts`: whether a runtime is there, for what is pinned and was opened last. Its
artifact goes with it as it is removed, and no call puts it back: so none of them is in a trash for
its owner. One whose artifact could not be made is asked for by its name."""

from __future__ import annotations

from toft.core.personal import PERSONAL, PREFIX, level_catalog, own_part
from toft.dispatch import Handler, Outcome, Request, Where, Whereabouts, WhereaboutsParams
from toft.runtimes.catalog import RuntimeCatalog
from toft.runtimes.names import MODULE_NAME

UPGRADE = f"toft --tenant {PERSONAL} runtimes list"  # brings personal's catalog up to date


class WhereIs(Handler):
    """Where runtimes are: each there, or gone."""

    name = "runtimes.whereabouts"
    module = MODULE_NAME
    params_cls = WhereaboutsParams
    safety_tier = "S0"
    reads_only = True
    recorded = False
    hidden = True

    def on_handle(self, request: Request[WhereaboutsParams]) -> Outcome:
        p, level = request.params, PREFIX if request.params.personal else ""
        catalog = level_catalog(RuntimeCatalog, self.context.tenant, UPGRADE, personal=p.personal)
        names: set[str] = set()
        if catalog is not None:
            with catalog:
                names = {row.name for row in catalog.all()}
        called = {
            own_part(one["id"]): own_part(one["name"] or "")
            for one in self.context.dispatch(
                "artifacts.named", ids=[level + id_ for id_ in p.ids]
            ).report["artifacts"]
        }  # fmt: skip

        def where(name: str) -> Whereabouts:
            return Whereabouts(Where.THERE if name in names else Where.GONE)

        return Outcome(report=p.told(lambda id_: where(called.get(id_, "")), where))


HANDLERS = (WhereIs,)
