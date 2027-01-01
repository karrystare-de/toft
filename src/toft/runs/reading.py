"""What every read of run history shares: opening the catalog without making one, finding a
run by its id, and a run as a line of a list. Reading the history is not itself recorded
(`recorded = False`), so `@last-run` names the owner's own last run. Read from a tenant
session, personal's history has none of the session's runs at personal: they are in the
tenant's, and finding nothing there says so (`elsewhere`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from toft.contracts import Issue
from toft.core import ages
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id, made_at
from toft.core.params import Params
from toft.dispatch import Dispatcher, Handler, HandlerContext, Outcome, Request
from toft.dispatch.jobs import JobReport
from toft.runs.catalog import INTERRUPTED, RunCatalog, RunRow
from toft.runs.gone import Deleted, deleted, deleted_since

type Report = dict[str, Any]
MAIN = "main"  # where a run ran that ran in no runtime
# where a tenant session's runs at personal are, for one that looks in personal's history
ELSEWHERE = (
    "Runs made through s.personal are kept in the session's tenant's history, not "
    'personal\'s: s.runs.list(level="personal").'
)


@dataclass(frozen=True, kw_only=True)
class RunParams(Params):
    run_id: str = field(
        metadata={
            "help": "A run's id, the first part of one, or @last-run.",
            "positional": True,
            "complete": "run",
        }
    )


RUNNING_JOB = "running_job"


@dataclass(frozen=True, kw_only=True)
class CancelParams(RunParams):
    run_id: str = field(
        metadata={
            "help": "A run's id, the first part of one, or @last-run.",
            "positional": True,
            "complete": "run",
            "offers": RUNNING_JOB,
        }
    )


def limit_field(default: int) -> Any:
    return field(default=default, metadata={"help": f"At most this many (default {default})."})


def invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def refuse_below_one(limit: int) -> None:
    if limit < 1:
        raise invalid("`limit` is below 1", "Pass 1 or more, e.g. --limit 20.")


def duration(row: RunRow, status: str) -> str | None:
    """How long a run took, or takes until now. None where nobody knows: it was cut short, or the
    clock was put back meanwhile, so that it ended before it began."""
    if status == INTERRUPTED:
        return None
    end = datetime.fromisoformat(row.finished_at) if row.finished_at else ages.now()
    seconds = (end - datetime.fromisoformat(row.started_at)).total_seconds()
    return None if seconds < 0 else lasting(seconds)


def lasting(s: float) -> str:
    if s < 1:
        return f"{s * 1000:.0f}ms"
    if s < 60:
        return f"{s:.2f}s" if s < 10 else f"{s:.0f}s"
    if s < 3600:
        return f"{int(s // 60)}m{int(s % 60):02d}s"
    return f"{int(s // 3600)}h{int(s % 3600 // 60):02d}m"


def local_time(stamp: str) -> str:
    return datetime.fromisoformat(stamp).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def line(row: RunRow, status: str) -> Report:
    return {
        "run_id": row.id,
        "operation": row.operation,
        "level": row.level,
        "status": status,
        "started": local_time(row.started_at),
        "duration": duration(row, status),
    }


def runtime_operations(dispatcher: Dispatcher) -> frozenset[str]:
    """The operations that run in a runtime."""
    return frozenset(
        h.name for m in dispatcher.modules() for h in m.handlers if h.runs_in == "runtime"
    )


def runs_in(row: RunRow, in_runtime: bool) -> str | None:
    """Where a run ran: its runtime, `main`, or None for an operation of a runtime
    (`in_runtime`) that has none yet, or got to none."""
    return row.runtime or (None if in_runtime else MAIN)


def running_job(context: HandlerContext, row: RunRow) -> JobReport | None:
    """The running job of run `row`; None when it is none (or no sessions module is here)."""
    found = context.dispatch("sessions.running_job", check=False, run_id=row.id)
    job = found.report["job"] if found.ok else None
    return JobReport.from_dict(job) if job is not None else None


def find(cat: RunCatalog | None, run_id: str, *, elsewhere: bool = False) -> RunRow:
    """A run by its id or a unique first part of it (ids are upper case). `elsewhere`: the
    history read is personal's from a tenant session, so a miss says where to look."""
    key = run_id.strip().upper()
    if not key:
        raise invalid("`run_id` is empty", "Pass a run id (toft runs list) or @last-run.")
    if cat is not None:
        if row := cat.one("SELECT * FROM runs WHERE id = ?", (key,), row=RunRow):
            return row
        rows = cat.query(
            "SELECT * FROM runs WHERE substr(id, 1, ?) = ? ORDER BY id DESC LIMIT 6",
            (len(key), key),
            row=RunRow,
        )
        if len(rows) == 1:
            return rows[0]
        if rows:
            shown = ", ".join(r.id for r in rows[:5]) + (", ..." if len(rows) > 5 else "")
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "RUN_ID_AMBIGUOUS",
                f"several runs start with {key}: {shown}",
                "Type more of the id, enough to name one of them.",
            )
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "RUN_NOT_FOUND",
        f"no run {key} in this tenant",
        _deleted(cat, key)
        or (
            ELSEWHERE
            if elsewhere
            else "See the recent runs: toft runs list (or name the last one: @last-run)."
        ),
    )


def _deleted(cat: RunCatalog | None, key: str) -> str | None:
    """That the run whose whole id is `key` may have been deleted; None for one that is newer than
    what `runs.gc` deleted."""
    if cat is None or not is_id(key):
        return None
    gone = deleted(cat)
    if gone is None or stamp(made_at(key)) >= gone.before:
        return None
    return f"It is from {local_time(stamp(made_at(key)))}. {_said(gone)}"


def _said(gone: Deleted) -> str:
    return (
        f"The runs from before {local_time(gone.before)} were deleted on {local_time(gone.at)} "
        "(toft runs gc), but for those that something still needed."
    )


def older_deleted(cat: RunCatalog | None, since: str | None = None) -> str | None:
    """That runs of the time asked for, from `since` on, were deleted, and when: whoever says that
    there is nothing of then, or no more, says this too. None when there were none to delete."""
    gone = deleted_since(cat, since)
    return None if gone is None else _said(gone)


def no_runs(message: str, hint: str) -> HandlerError:
    """NO_RUNS: nothing recorded here."""
    return HandlerError(ErrorCategory.NOT_FOUND, "NO_RUNS", message, hint)


class Read(Handler):
    """A read of run history: it opens the catalog there is, and runs SELECTs on it."""

    module = "runs"
    safety_tier = "S0"
    reads_only = True
    recorded = False

    @property
    def elsewhere(self) -> bool:
        """Whether this reads personal's history from a tenant session, which keeps the
        session's runs at personal in its own."""
        tenant = self.context.tenant
        return tenant is not None and tenant.read_only

    def on_handle(self, request: Request) -> Outcome:
        cat = RunCatalog.existing(self.context.tenant)
        if cat is None:  # nothing recorded yet: nothing to read, and nothing is made
            return Outcome(report=self.run(None, request.params))
        with cat:
            report = self.run(cat, request.params)
            return Outcome(report=report, warnings=self.warnings(cat, request.params, report))

    def run(self, cat: RunCatalog | None, p: Any) -> Report:
        raise NotImplementedError

    def warnings(self, cat: RunCatalog, p: Any, report: Report) -> tuple[Issue, ...]:
        """What is to be said beside `report`, the answer to `p`."""
        return ()

    def found(self, runs: list[Report]) -> Report:
        """`runs` as the report; from personal read from a tenant session, none is NO_RUNS
        naming where they are."""
        if not runs and self.elsewhere:
            raise no_runs("personal's own history holds no such run", ELSEWHERE)
        return {"runs": runs}
