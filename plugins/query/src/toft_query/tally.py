"""`query.tally`: what the global view shows of a level's saved queries."""

from __future__ import annotations

from toft.dispatch import Held, Span, Tallied, Tally, TallyHandler
from toft_query.catalog import QueryCatalog
from toft_query.saved import ARTIFACT_TYPE


class TallyQueries(TallyHandler):
    """Count the level's saved queries (modules only)."""

    name = "query.tally"
    module = "query"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        catalog = QueryCatalog.existing(self.context.tenant)
        if catalog is None:
            return Tally({Held.QUERIES: 0})
        with catalog:
            ids = {row["id"] for row in catalog.query("SELECT id FROM queries")}
        return Tally({Held.QUERIES: len(ids - self.away(ARTIFACT_TYPE))})


TALLIED = Tallied(TallyQueries.name, held=(Held.QUERIES,))
