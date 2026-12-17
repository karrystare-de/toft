"""What the Dispatcher's tests share: a tenant, a run store that keeps what it is told, and a
secret that must appear in no result, message or stored run.

The echo plugin's tests keep their own tenant: a plugin's tests stand alone."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from toft.contracts import ExecutionResult


@dataclass(frozen=True)
class Acme:
    """A tenant, as the Dispatcher sees one."""

    name: str = "acme"
    environment: str | None = None
    archived: bool = False
    read_only: bool = False


class RecordingStore:
    """A run store that keeps what it is told; `fail=True` makes `started` raise."""

    def __init__(self) -> None:
        self.events: list[tuple] = []
        self.started_runs: list[dict] = []
        self.fail = False

    def started(self, **run) -> None:
        if self.fail:
            raise OSError("disk full")
        self.started_runs.append(run)
        self.events.append(("started", run["run_id"], run["operation"]))

    def finished(self, result: ExecutionResult) -> None:
        self.events.append(("finished", result.run_id, result.status))

    def cancelled(self, run_id: str, reason: str) -> None:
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
