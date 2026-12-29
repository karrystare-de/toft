"""The runs module: the tenant's run history, each call's log, `toft runs list/show/log`,
`@last-run`, and calls made again: a re-run and the presets (see README.md)."""

from __future__ import annotations

from collections.abc import Callable

from toft.contracts import ExecutionResult
from toft.dispatch import ModuleSpec, NameSource, Shortcut
from toft.runs.catalog import RunCatalog, RunHistory, RunsConfig
from toft.runs.facade import RunsFacade
from toft.runs.handlers import HANDLERS
from toft.runs.listing import IN_RUNS
from toft.runs.presets import ARTIFACT_TYPE
from toft.runs.reading import RUNNING_JOB, no_runs
from toft.runs.tally import TALLIED, TallyRuns


def last_run(dispatch: Callable[..., ExecutionResult], complete: str) -> str:
    """`@last-run`: the id of the latest top-level run at the level of the call it serves;
    NO_RUNS when there is none yet (from personal read from a tenant session, saying where
    the session's runs at personal are)."""
    found = dispatch("runs.recent", limit=1, top_level=True).raise_for_error()
    runs = found.report["runs"]
    if not runs:
        raise no_runs(
            "@last-run names no run: none is recorded here yet",
            "Run an operation first, then @last-run names it; or pass a run's id.",
        )
    return str(runs[0]["run_id"])


MODULE = ModuleSpec(
    "runs",
    RunsConfig,
    (*HANDLERS, TallyRuns),
    catalog=RunCatalog,
    tally=TALLIED,
    artifact_types=(ARTIFACT_TYPE,),
    run_store=RunHistory.for_session,
    names={
        "run": NameSource("runs.recent", key="runs", field="run_id"),
        RUNNING_JOB: NameSource("runs.cancellable", key="runs", field="run_id", beside="operation"),
        # a tenant's own: it runs none of personal's, but reads them by their whole name
        ARTIFACT_TYPE: NameSource("runs.presets", key="presets"),
        **IN_RUNS,
    },
    # `failed_run`: a run too, of a list that a plugin has of those that failed (the day's)
    shortcuts={"@last-run": Shortcut({"run", "failed_run"}, last_run)},
    facade=RunsFacade,  # s.runs.rerun(RUN_ID, name="x")
)

__all__ = ["MODULE", "RunHistory", "RunsConfig", "last_run"]
