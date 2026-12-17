"""What the Dispatcher's tests share: a tenant, a run store that keeps what it is told, a
secret that must appear in no result, message or stored run, and tickets made by hand.

The echo plugin's tests keep their own tenant: a plugin's tests stand alone."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest

from toft.contracts import ExecutionResult, Ticket
from toft.core.ids import new_id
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

    def finished(
        self, result: ExecutionResult, *, log: RunLog | None = None, at: datetime | None = None
    ) -> None:
        self.results[result.run_id] = result
        self.logs[result.run_id] = log
        self.events.append(("finished", result.run_id, result.status))

    def cancelled(
        self, run_id: str, reason: str, *, log: RunLog | None = None, at: datetime | None = None
    ) -> None:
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


@pytest.fixture
def make_ticket(tmp_path):
    """`make_ticket(operation, params, temp=None, **grants)`: a ticket made by hand, as main
    would hand it to a runtime: tenant `acme`, its temp folder `temp` (default the test's
    `temp/`, made), and the `answers`, `children`, `deferred` and `caller` given."""

    def make(operation: str, params: dict | None = None, temp: Path | None = None, **grants):
        if temp is None:
            temp = tmp_path / "temp"
            temp.mkdir(exist_ok=True)
        return Ticket(
            ticket_id=new_id(),
            toft_version="0.0.0",
            tenant="acme",
            run_id=new_id(),
            operation=operation,
            params=params or {},
            caller=grants.get("caller"),
            features=(operation.split(".")[0],),
            answers=grants.get("answers", ()),
            children=grants.get("children", ()),
            deferred=grants.get("deferred", ()),
            temp=str(temp),
            planned_at=datetime.now().astimezone(),
        )

    return make
