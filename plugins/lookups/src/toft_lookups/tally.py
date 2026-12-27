"""`lookups.tally`: what the global view shows of a level's lookups."""

from __future__ import annotations

from toft.dispatch import Held, Span, Tallied, Tally, TallyHandler
from toft_lookups.catalog import LookupCatalog


class TallyLookups(TallyHandler):
    """Count the level's lookups (modules only)."""

    name = "lookups.tally"
    module = "lookups"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        catalog = LookupCatalog.existing(self.context.tenant)
        if catalog is None:
            return Tally({Held.LOOKUPS: 0})
        with catalog:
            found = catalog.one("SELECT count(*) AS n FROM lookups")
        assert found is not None  # a count always has a row
        return Tally({Held.LOOKUPS: found["n"]})


TALLIED = Tallied(TallyLookups.name, held=(Held.LOOKUPS,))
