"""The runs module: the tenant's run history, each call's log, `toft runs list/show/log` and
`@last-run` (see README.md)."""

from __future__ import annotations

from collections.abc import Callable

from toft.contracts import ExecutionResult
from toft.dispatch import ModuleSpec, NameSource, Shortcut
from toft.runs.catalog import RunHistory, RunsConfig
from toft.runs.handlers import HANDLERS
from toft.runs.reading import no_runs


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
    HANDLERS,
    run_store=RunHistory.for_session,
    names={"run": NameSource("runs.recent", key="runs", field="run_id")},
    shortcuts={"@last-run": Shortcut({"run"}, last_run)},
)

__all__ = ["MODULE", "RunHistory", "RunsConfig", "last_run"]
