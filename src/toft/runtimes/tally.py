"""`runtimes.tally`: what the global view shows of a level's runtimes."""

from __future__ import annotations

from toft.dispatch import Held, Span, Tallied, Tally, TallyHandler
from toft.runtimes.catalog import RuntimeCatalog
from toft.runtimes.names import MODULE_NAME


class TallyRuntimes(TallyHandler):
    """Count the level's runtimes, whatever state each is in (modules only)."""

    name = "runtimes.tally"
    module = MODULE_NAME

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        catalog = RuntimeCatalog.existing(self.context.tenant)
        if catalog is None:
            return Tally({Held.RUNTIMES: 0})
        with catalog:
            found = catalog.one("SELECT count(*) AS n FROM runtimes")
        assert found is not None  # a count always has a row
        return Tally({Held.RUNTIMES: found["n"]})


TALLIED = Tallied(TallyRuntimes.name, held=(Held.RUNTIMES,))
