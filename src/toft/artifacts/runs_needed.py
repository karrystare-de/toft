"""The runs that artifacts lead to: `runs.gc` leaves them (`toft.dispatch.needed_runs`)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import cast

from toft.artifacts.catalog import ArtifactCatalog
from toft.core.tenant import TenantContext
from toft.dispatch.needed_runs import NeedsRuns


class NeedsRunsOfArtifacts(NeedsRuns):
    """Tell the runs that a link leads to, and those that were started to save a draft."""

    name = "artifacts.needs_runs"
    module = "artifacts"

    def needed(self) -> Iterable[str]:
        catalog = ArtifactCatalog.existing(cast(TenantContext, self.context.tenant))
        if catalog is None:
            return []
        with catalog:
            return catalog.runs_named()


HANDLERS = (NeedsRunsOfArtifacts,)
