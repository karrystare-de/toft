"""What a run says of itself: the lines of its report, and its steps' errors in words that fit a
run.

A run's `steps` and `writes` hold no row, no rule's own text and no value, so run history may
keep them. The rows a report shows are elsewhere in it, under `samples` and `verdicts`, for the
operation that gives the report to leave out (`history_keys`).

Light: no driver."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft.contracts import ExecutionResult, Issue
from toft.core.errors import HandlerError
from toft.dispatch.handler import with_child_run
from toft_pipeline.ops import StepFile

# The report's tables, for the operation that gives it (`Handler.tables`): a notebook shows each
# as one, and `.to_arrow()` types them. A line's `findings` are records too, which no type of a
# table's column is: they show, and are left out of the Arrow table.
TABLES: Mapping[str, Mapping[str, type]] = {
    "steps": {
        "id": str,
        "op": str,
        "rows": int,
        "columns": dict,
        "first_rows": int,
        "seconds": float,
        "error": dict,
    },
    "variables": {"name": str, "kind": str},
    "writes": {"step": str, "table": str, "version": int, "rows": int},
}

_SHOWN = 10  # the most writes, or steps, an issue names
_CONTRACT = ("CONTRACT_FAILED", "CONTRACT_WARNING")  # what comes from a rule and rows
_NOTHING = "Nothing was written."  # how dataset's hints begin, of the one write they know


@dataclass(frozen=True)
class Finding:
    """A contract rule a write failed: its place in the contract (from 1), its type, its level
    and how many rows broke it. Its name, its bound and the rows are in `verdicts`."""

    rule: int
    type: str
    level: str
    violations: int


@dataclass(frozen=True)
class StepLine:
    """One step that ran. `rows` is how many a source or an SQL step made, or a write wrote (in
    a dry run, would write); `columns` those of its rows, or of the rows a write was given.
    `first_rows` is a dry run's cap when it cut a source the step's rows come from, so they are
    not all a real run would have. `error` is the step's own, without the run's words round
    it."""

    id: str
    op: str
    seconds: float
    rows: int | None = None
    columns: Mapping[str, str] | None = None
    first_rows: int | None = None
    findings: tuple[Finding, ...] = ()
    error: Issue | None = None

    def to_dict(self) -> dict[str, Any]:
        error = self.error
        return {
            "id": self.id,
            "op": self.op,
            "rows": self.rows,
            "columns": None if self.columns is None else dict(self.columns),
            "first_rows": self.first_rows,
            "seconds": self.seconds,
            "findings": [dataclasses.asdict(finding) for finding in self.findings],
            "error": None if error is None else {"code": error.code, "message": error.message},
        }


@dataclass(frozen=True)
class Write:
    """A write that is committed (in a dry run, that would be)."""

    step: str
    table: str
    version: int
    rows: int

    @property
    def place(self) -> str:
        return f"{self.table} version {self.version}"

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def findings(verdicts: Sequence[Mapping[str, Any]]) -> tuple[Finding, ...]:
    """The rules of a write's contract that failed, from all its `verdicts`."""
    return tuple(
        Finding(place, v["type"], v["level"], v["violations"])
        for place, v in enumerate(verdicts, 1)
        if not v["passed"]
    )


def child_error(result: ExecutionResult, rows: StepFile | None) -> Issue | None:
    """The error of a step's operation, its hint in a run's words and naming the child run. One
    that did a part of its work has an error too. `rows` is what a write was given."""
    try:
        result.raise_for_error()
    except HandlerError as exc:
        error = Issue.from_error(exc)
    else:
        if not result.errors:
            return None
        error = result.errors[0]
    return dataclasses.replace(error, hint=with_child_run(child_hint(error, rows), result.run_id))


def child_hint(error: Issue, rows: StepFile | None) -> str:
    """The hint of a lake read or write, for the owner of a pipeline: a step takes no flag, and
    a level override is the run's to give, never a saved step's. `rows` is what a write was
    given."""
    hint = error.hint or ""
    if error.code == "CLASSIFICATION_BLOCKED" and rows is not None:
        return (
            f"The rows are {rows.level} because of {rows.level_from}. Write them to a lake that "
            f"holds {rows.level} data: toft storage create SCOPE --kind lake --classification "
            f"{rows.level} makes one. Or raise the level of the scope that blocked it: toft "
            f"storage mark SCOPE --classification {rows.level}. Or let this one run write them "
            f"there: --allow-classification {rows.level}, or "
            f"p.run(allow_classification={str(rows.level)!r})."
        )
    if hint.startswith(_NOTHING):
        hint = f"This step wrote nothing.{hint.removeprefix(_NOTHING)}"
    return hint.replace("--mode overwrite", '`mode="overwrite"` in this step')


def level_changed(rows: StepFile) -> Issue:
    """The error of a write whose rows are at another level than the run was planned with, so it
    was not made: a lake was marked anew as the run read it, or a source did not say, as the
    run was planned, how strict its rows are."""
    return Issue(
        "LEVEL_NOT_PLANNED",
        f"its rows are {rows.level} because of {rows.level_from}, and the run was planned with "
        "them at another level",
        "It wrote nothing. Run the pipeline again: the new run is planned with the level the "
        "source has now.",
    )


def of_step(issue: Issue, step: str, first_rows: int | None) -> Issue:
    """A step's error or warning as the run's: it names the step, and says when it judges only
    the first rows of a source."""
    seen = ""
    if first_rows is not None and issue.code in _CONTRACT:
        seen = f" (seen with only the first {first_rows:,} rows of a source: a real run may differ)"
    return dataclasses.replace(issue, message=f"{step}: {issue.message}{seen}")


def with_writes(error: Issue, before: Sequence[Write], own: Write | None) -> Issue:
    """The error that ended a real run, saying what stays: the writes `before` the step that
    failed, and its `own` when that was committed and something after it failed."""
    said = []
    if own is not None:
        said.append(
            f"This step's rows are in {own.place} all the same: running the pipeline again "
            "writes them again."
        )
    if before:
        said.append(f"Written before it, and kept: {_few([w.place for w in before])}.")
    return dataclasses.replace(error, hint=" ".join([*said, error.hint or ""]).strip() or None)


def first_rows_only(steps: Sequence[str], rows: int) -> Issue:
    """FIRST_ROWS_ONLY: the source `steps` a dry run read no further than its cap."""
    return Issue(
        "FIRST_ROWS_ONLY",
        f"this dry run read only the first {rows:,} rows of {_few(steps)}",
        "A count, a total or a contract may come out otherwise in a real run, which reads them "
        "all. Give the dry run a higher `rows` to read more.",
    )


def _few(names: Sequence[str]) -> str:
    more = len(names) - _SHOWN
    return ", ".join([*names[:_SHOWN], *([f"{more} more"] if more > 0 else [])])
