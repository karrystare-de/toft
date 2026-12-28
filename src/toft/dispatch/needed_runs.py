"""What a module needs of run history (the design, "Runs": "Cleaning up run history"). `runs.gc`
deletes old runs for good, and asks each module first which ones it still needs."""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.core.params import Params
from toft.dispatch.handler import Handler, Outcome, Request

NEEDS_RUNS = "needs_runs"  # `<module>.needs_runs`, a `NeedsRuns`


@dataclass(frozen=True, kw_only=True)
class NeedsRunsParams(Params):
    whole: bool = field(
        default=True,
        metadata={
            "help": "False: a quick second look, for what is needed since the first. It may leave "
            "out a thing whose last run many others came after."
        },
    )


class NeedsRuns(Handler):
    """Tell which runs of the call's level the module still needs.

    A module that keeps the id of a run and follows it later, or shows how the last run of each of
    its things went, has a `<module>.needs_runs` of this base. `runs.gc` asks each for all of them
    first, and quickly again before every part that it deletes. What can't be read is its failure,
    never left out: gc then deletes nothing. A module that uses a run's id for its undo alone needs
    none: gc takes no run of the last hour."""

    safety_tier = "S0"
    params_cls = NeedsRunsParams
    hidden = True
    reads_only = True
    recorded = False

    def on_handle(self, request: Request[NeedsRunsParams]) -> Outcome:
        self._whole = request.params.whole
        return Outcome(report={"runs": sorted(set(self.needed()))})

    @abstractmethod
    def needed(self) -> Iterable[str]:
        """The whole id of each run that the module needs."""

    def latest(self, **asked: Any) -> Mapping[str, Any]:
        """What `runs.latest` says for `asked`, over the whole history. A page asks it for the
        newest few thousand runs alone, so it may show less than this."""
        return self.context.read("runs.latest", whole=self._whole, **asked).report

    def last_runs(self, **asked: Any) -> list[str]:
        """The runs that `latest` gives for `asked`: of each thing, the last one."""
        said = self.latest(**asked)
        return [run["run_id"] for run in (*said["latest"], *said["by_param"])]
