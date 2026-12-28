"""The runs that artifacts lead to: `runs.gc` leaves those that a person linked
(`toft.dispatch.needed_runs`), and takes toft's own link to a run away with the run."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import cast

from toft.artifacts.catalog import ArtifactCatalog
from toft.core.params import Params
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, Outcome, Request
from toft.dispatch.needed_runs import NeedsRuns


class NeedsRunsOfArtifacts(NeedsRuns):
    """Tell the runs that a person's link leads to, and those that were started to save a draft."""

    name = "artifacts.needs_runs"
    module = "artifacts"

    def needed(self) -> Iterable[str]:
        catalog = ArtifactCatalog.existing(cast(TenantContext, self.context.tenant))
        if catalog is None:
            return []
        with catalog:
            return catalog.runs_named()


@dataclass(frozen=True, kw_only=True)
class ForgetRunsParams(Params):
    runs: list[str] = field(metadata={"help": "The runs that go, each by its whole id."})


class ForgetRuns(Handler):
    """Drop toft's own links to runs that are about to be deleted (`runs.gc` only).

    A link that a person made stays, and keeps its run: `artifacts.needs_runs` says so. No undo
    brings one back, as none brings back the run."""

    name = "artifacts.forget_runs"
    module = "artifacts"
    safety_tier = "S1"
    params_cls = ForgetRunsParams
    hidden = True
    child_only = True
    recorded = False  # a part of the clean-up, which is a run

    def on_handle(self, request: Request[ForgetRunsParams]) -> Outcome:
        catalog = ArtifactCatalog.existing(cast(TenantContext, self.context.tenant))
        if catalog is None:
            return Outcome(report={"dropped": 0})
        with catalog:
            return Outcome(report={"dropped": catalog.forget_runs(request.params.runs)})


HANDLERS = (NeedsRunsOfArtifacts, ForgetRuns)
