"""`pipeline.tally`: what the global view shows of a level's saved pipelines."""

from __future__ import annotations

from toft.dispatch import Held, Span, Tallied, Tally, TallyHandler
from toft_pipeline.catalog import PipelineCatalog
from toft_pipeline.saved import ARTIFACT_TYPE


class TallyPipelines(TallyHandler):
    """Count the level's saved pipelines (modules only)."""

    name = "pipeline.tally"
    module = "pipeline"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        catalog = PipelineCatalog.existing(self.context.tenant)
        if catalog is None:
            return Tally({Held.PIPELINES: 0})
        with catalog:
            ids = {row["id"] for row in catalog.query("SELECT id FROM pipelines")}
        return Tally({Held.PIPELINES: len(ids - self.away(ARTIFACT_TYPE))})


TALLIED = Tallied(TallyPipelines.name, held=(Held.PIPELINES,))
