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
TEXTS = 6  # of SQL, of those that ran last: how many the console's Scratch page shows


@dataclass(frozen=True, kw_only=True)
class NeedsRunsParams(Params):
    whole: bool = field(
        default=True,
        metadata={
            "help": "False: a quick second look, for what is needed since the first. It may leave "
            "out a thing whose last run many others came after."
        },
    )


def last_texts(found: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The texts of SQL that ran last, each by its newest run: of what `runs.latest` says of the
    runs by their text. One that ran last as a saved query's has a name, and is not among them; nor
    is one that another operation ran."""
    own = [run for run in found["by_param"] if not (run["parent_operation"] or run["handed_by"])]
    return sorted(own, key=lambda run: str(run["run_id"]), reverse=True)[:TEXTS]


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

    def last_texts(self, operation: str) -> list[str]:
        """The runs of `operation` with the texts that Scratch shows: nothing else keeps them."""
        found = self.latest(operations=[operation], key="sql", param="sql")
        return [run["run_id"] for run in last_texts(found)]

    def last_runs(self, **asked: Any) -> list[str]:
        """The runs that `latest` gives for `asked`: of each thing, the last one."""
        said = self.latest(**asked)
        return [run["run_id"] for run in (*said["latest"], *said["by_param"])]
