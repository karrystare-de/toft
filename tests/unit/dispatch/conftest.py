"""What the Dispatcher's tests share: a tenant, a run store that keeps what it is told, and a
secret that must appear in no result, message or stored run.

The echo plugin's tests keep their own tenant: a plugin's tests stand alone."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

import pytest

from toft.contracts import ExecutionResult
from toft.dispatch import RunLog, RunStart


@dataclass(frozen=True)
class Acme:
    """A tenant, as the Dispatcher sees one."""

    name: str = "acme"
    environment: str | None = None
    archived: bool = False
    read_only: bool = False


class RecordingStore:
    """A run store that keeps what it is told; `fail=True` makes `started` raise. It keeps
    no log unless a test sets `max_log_bytes`."""

    def __init__(self) -> None:
        self.events: list[tuple] = []
        self.started_runs: list[dict] = []
        self.results: dict[str, ExecutionResult] = {}  # what `finished` was given, by run
        self.logs: dict[str, RunLog | None] = {}  # what `finished` or `cancelled` was given
        self.fail = False
        self.max_log_bytes = 0

    def started(self, run: RunStart) -> None:
        if self.fail:
            raise OSError("disk full")
        self.started_runs.append(dataclasses.asdict(run))
        self.events.append(("started", run.run_id, run.operation))

    def finished(self, result: ExecutionResult, *, log: RunLog | None = None) -> None:
        self.results[result.run_id] = result
        self.logs[result.run_id] = log
        self.events.append(("finished", result.run_id, result.status))

    def cancelled(self, run_id: str, reason: str, *, log: RunLog | None = None) -> None:
        self.logs[run_id] = log
        self.events.append(("cancelled", run_id, reason))


@pytest.fixture
def tenant() -> Acme:
    """The tenant `acme`: live, no environment. `dataclasses.replace` it for another."""
    return Acme()


@pytest.fixture
def store() -> RecordingStore:
    return RecordingStore()


@pytest.fixture
def marker() -> str:
    """A secret: it must appear in no result, message or stored run."""
    return "hunter2-marker-secret"
