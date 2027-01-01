"""What a run says of itself: the lines of its report, and its steps' errors in words that fit a
run.

A run's `steps` and `writes` hold no row, no rule's own text and no value, so run history may
keep them. The rows and the values a report shows are elsewhere in it, under `samples`,
`variable_values` and `verdicts`, for the operation that gives the report to leave out
(`history_keys`).

Light: no driver."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.days import DATE_NAMES, DATES
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.rules import (
    RuleLevel,
    RuleNotRun,
    Verdict,
    failed_rules,
    rule_places,
    warned_rules,
)
from toft.dispatch.fetch import TRUNCATED
from toft.dispatch.handler import with_child_run
from toft_pipeline.ops import StepFile, Unread
from toft_pipeline.steps.joining import LOOKUP_MISSING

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
        "read": dict,
    },
    "variables": {"name": str, "kind": str},
    "dates": DATES,  # of a run with date words alone
    "writes": {"step": str, "table": str, "version": int, "rows": int},
    # a dry run's alone; the values themselves are of any type, and no column's
    "variable_values": {"name": str, "kind": str, "count": int},
}

# What in a run's result is a name: the pipeline's, a step's, an op's, a table's, a variable's, a
# rule's type and level. Never a value given for the run, nor what a source or a driver says
# (`Handler.result_names`)
NAMES = (
    "report.id",
    "report.name",
    "report.sha256",
    "report.failed",
    "report.steps.*.id",
    "report.steps.*.op",
    "report.steps.*.findings.*.type",
    "report.steps.*.findings.*.level",
    "report.steps.*.error.code",
    "report.steps.*.read.table",
    "report.steps.*.read.version_id",
    "report.steps.*.query_read.*.table",
    "report.steps.*.query_read.*.version_id",
    "report.variables.*.name",
    "report.variables.*.kind",
    *DATE_NAMES,
    "report.variable_values.*.name",
    "report.variable_values.*.kind",
    "report.writes.*.step",
    "report.writes.*.table",
    "report.samples",
    "report.verdicts.*.step",
    "report.verdicts.*.type",
    "report.verdicts.*.level",
    "metrics",
)

_SHOWN = 10  # the most writes, or steps, an issue names
BIND = "bind"  # the kind of one of a source's binds, beside the variables'
CHECK_FAILED = "CHECK_FAILED"
CHECK_WARNING = "CHECK_WARNING"
TEXT_NOT_READ = "TEXT_NOT_READ"
TEXT_READ_IN_PART = "TEXT_READ_IN_PART"
# what comes from a rule and rows
_FROM_ROWS = (
    "CONTRACT_FAILED",
    "CONTRACT_WARNING",
    CHECK_FAILED,
    CHECK_WARNING,
    TEXT_NOT_READ,
    TEXT_READ_IN_PART,
)
_NOTHING = "Nothing was written."  # how dataset's hints begin, of the one write they know


@dataclass(frozen=True)
class Finding:
    """A rule that a check's rows or a write's break: its place in the check or the contract (from
    1), its type, its level and how many rows broke it. Its name, its bound and the rows are in
    `verdicts`. Of a step that reads text it is one of the step's own rules (`Unread`)."""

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
    it. `read` is what it read of a lake (`read_from`), as what is newer than that is not in its
    rows; and `query_read` what a query over the lakes read of each table that it names
    (`query_read`), None of any other step and of a query that may have read others too."""

    id: str
    op: str
    seconds: float
    rows: int | None = None
    columns: Mapping[str, str] | None = None
    first_rows: int | None = None
    findings: tuple[Finding, ...] = ()
    error: Issue | None = None
    read: Mapping[str, Any] | None = None
    query_read: tuple[Mapping[str, Any], ...] | None = None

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
            "read": None if self.read is None else dict(self.read),
            "query_read": None if self.query_read is None else [dict(r) for r in self.query_read],
        }


def read_from(report: Mapping[str, Any]) -> dict[str, Any] | None:
    """The version of a lake table that a source's report says it read: the `table`, its `version`,
    and the `version_id` that no other version has, not even the one that comes to have its number
    when the table is made anew. None of what is no lake table's."""
    if not isinstance(report.get("table"), str) or type(report.get("version")) is not int:
        return None
    return {name: report.get(name) for name in ("table", "version", "version_id")}


def query_read(report: Mapping[str, Any]) -> tuple[dict[str, Any], ...] | None:
    """What a query over the lakes says it read: of each table that it names what `read_from` tells
    of one, and whether the query `names` the version, which it reads whatever is newer. None for
    what is no such query's report, and for a query that may have read tables it does not name."""
    versions, ids = report.get("versions"), report.get("version_ids")
    if not isinstance(versions, Mapping) or not isinstance(ids, Mapping) or {*versions} != {*ids}:
        return None
    return tuple(
        {
            "table": name.partition("@")[0],
            "version": version,
            "version_id": ids[name],
            "names": "@" in name,
        }
        for name, version in versions.items()
    )


def version_gone(error: Issue, table: str, version: int) -> Issue:
    """The error of a step that can't read the version of `table` that the run chose, for the owner
    who named none."""
    if error.code not in ("TABLE_VERSION_NOT_FOUND", "TABLE_UNREADABLE"):
        return error
    hint = (
        f"The run reads version {version} of {table} in each step that reads the table: the newest "
        "as it began. That one is gone since, so run the pipeline again: the new run takes the "
        "newest there is then."
    )
    if error.hint:
        hint += f" If that fails too: {error.hint}"
    return dataclasses.replace(error, hint=hint)


def two_versions(table: str, version: int, earlier: int, step: str) -> Issue:
    """The warning of a step that read another version of `table` than the `step` before it, with
    no write of the run between the two. One of the same number is another table's: it was dropped
    and made anew."""
    did = "wrote to the table" if version != earlier else "dropped the table and made it anew"
    return Issue(
        "TWO_VERSIONS_READ",
        f"it read version {version} of {table}, and {step} read version {earlier}: somebody else "
        f"{did} between the two",
        "Their rows may not fit together. Run the pipeline again, or read the table in one step "
        "and give its rows to both (`inputs`).",
    )


def not_as_written(table: str, version: int, wrote: int, step: str) -> Issue:
    """The warning of a step that read `table` after the `step` of the run that wrote to it, and
    not as that one left it."""
    return Issue(
        "TWO_VERSIONS_READ",
        f"it read version {version} of {table}, and {step} wrote version {wrote}: somebody else "
        "wrote to the table between the two",
        "It may have rows that the run did not write, or lack some that it did. Run the pipeline "
        "again, or take the rows from the step that writes them (`inputs`).",
    )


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


def kept(report: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """A run's `steps` and `writes`, from its report or a job's progress, as the run index keeps
    them: no step's columns, as a wide table's are most of it and its lake has them, and of an
    error its code alone, as its message may quote a secret, which the Dispatcher takes out of the
    run's own. What is no record of either is left out."""
    steps = _records(report.get("steps"), "id", "op")
    writes = _records(report.get("writes"), "step", "table")
    for line in steps:
        line.pop("columns", None)
        if isinstance(error := line.get("error"), Mapping):
            line["error"] = {"code": error.get("code")}
    return steps, writes


def _records(found: Any, *names: str) -> list[dict[str, Any]]:
    """The records in `found`, a list as JSON holds one: each says its `names`, in text."""
    return [
        dict(line)
        for line in (found if isinstance(found, list | tuple) else ())
        if isinstance(line, Mapping) and all(isinstance(line.get(name), str) for name in names)
    ]


def findings(verdicts: Sequence[Mapping[str, Any]]) -> tuple[Finding, ...]:
    """The rules of a check, or of a write's contract, that failed, from all its `verdicts`."""
    return tuple(
        Finding(place, v["type"], v["level"], v["violations"])
        for place, v in enumerate(verdicts, 1)
        if not v["passed"]
    )


def is_cut(result: ExecutionResult) -> bool:
    """Whether a source's operation says that it gave a part of what it had."""
    return result.status is Status.PARTIAL or any(w.code == TRUNCATED for w in result.warnings)


def source_truncated() -> Issue:
    return Issue(
        "SOURCE_TRUNCATED",
        "the source gave a part of its rows, and has more",
        "The run stops here, so that no lake takes a part for the whole. If a part is what is "
        "meant, say how much in the step: max_rows=1000. Else ask for less in each run, such as a "
        "day of it with a bind.",
        ErrorCategory.EXTERNAL,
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


def check_failed(verdicts: Sequence[Verdict]) -> Issue | None:
    """CHECK_FAILED, when the rows of a check break a rule of level error. No rule's name or bound
    is in it, as each may hold a value: the `verdicts` have them."""
    failed = failed_rules(verdicts)
    if not failed:
        return None
    n = len(failed)
    return Issue(
        CHECK_FAILED,
        f"{n} rule{'s' * (n != 1)} failed: {rule_places(verdicts, failed)}",
        "The report's `verdicts` hold each rule's result and some of the rows that break it "
        "(--json; from Python, OperationError's .result.report; in a notebook sys.last_value is "
        "that error). Fix the rows, or take them out in a step before this one. A rule with "
        "level='warn' lets a run go on.",
        ErrorCategory.CONFLICT,
    )


def check_warnings(verdicts: Sequence[Verdict]) -> list[Issue]:
    """CHECK_WARNING for each rule of level warn that the rows of a check break."""
    return [
        Issue(
            CHECK_WARNING,
            f"a warn-level rule failed: {rule_places(verdicts, [verdict])}",
            "It stops no run; the report's `verdicts` hold some of the rows that break it.",
        )
        for verdict in warned_rules(verdicts)
    ]


def unread_verdicts(unread: Sequence[Unread]) -> list[dict[str, Any]]:
    """What a step says of the text it read, as verdicts of rules of its own: each of level warn, as
    the rows went on."""
    return [
        Verdict(
            f"{n}:{one.rule}", one.rule, None, RuleLevel.WARN, not one.rows, one.rows, []
        ).to_dict()
        for n, one in enumerate(unread, 1)
    ]


def not_read(unread: Sequence[Unread]) -> list[Issue]:
    """TEXT_NOT_READ for each kind of text that a step could not read in some row, and
    TEXT_READ_IN_PART for what it says of a text that it read."""
    return [
        Issue(
            TEXT_READ_IN_PART if one.in_part else TEXT_NOT_READ,
            f"{one.rows:,} row{'s' * (one.rows != 1)} {one.why}",
            one.hint,
        )
        for one in unread
        if one.rows
    ]


def rule_not_run(exc: RuleNotRun) -> HandlerError:
    """The error of a check whose rule can't be tested on its rows. A reason that repeats the
    rule, which may hold a value, is left out: a direct function says it."""
    what, hint = f"rule {exc.place} ({exc.rule['type']}) can't run on its rows", exc.safe_hint
    if exc.safe:
        return HandlerError(exc.category, exc.code, f"{what}: {exc.safe}", hint)
    why = "To see why, test rows you hold with the same rules: toft.pipeline.check(table, [...])."
    return HandlerError(exc.category, exc.code, what, f"{hint} {why}".lstrip())


def not_looked_up(rows: int) -> Issue:
    """The warning of a dry run's lookup that found no entry for a key in a table it did not read
    to its end."""
    return Issue(
        LOOKUP_MISSING,
        f"a source key has no entry in the first {rows:,} rows of the table it is looked up in, "
        "which are all this dry run read: its value is null here",
        "A real run reads the whole table, and fails when the key is not in it. Give the dry run "
        "a higher `rows` to read more.",
    )


def no_value_yet(name: str, rows: int) -> Issue:
    """The warning of a dry run's scalar slice with no row, of a source it did not read to its
    end."""
    return Issue(
        "NO_VALUE_YET",
        f"no value for `{name}` is in the first {rows:,} rows of a source, which are all this dry "
        "run read: it is null here, and a comparison with it keeps no row",
        "A real run reads the whole source, and fails when there is no value in it. Give the dry "
        "run a higher `rows` to read more.",
    )


def not_one_value(name: str, count: int, *, in_a_run: bool = True) -> HandlerError:
    """The error of a slice with `scalar` that has no row, or several."""
    has = f"{count:,} rows" if count else "no row with a value"
    hint = (
        "Make one row of them in a step before it, such as `sql` with SELECT max(amount) AS top, "
        "or keep one with length=1. Without `scalar` the values are a list, for `in`."
    )
    if not count:
        hint = "Look at the slice's `where`, and at the rows it cuts: a null is no value."
        if in_a_run:
            hint += f" Or give this run the value: p.run({name}=...)."
    message = f"`{name}` is one value, and the slice has {has}"
    return HandlerError(ErrorCategory.CONFLICT, "NOT_ONE_VALUE", message, hint)


def rows_multiplied(rows: int, inputs: Sequence[int]) -> Issue:
    """ROWS_MULTIPLIED: a step made more rows than its inputs have together, which a join does only
    where a key is more than once in both."""
    return Issue(
        "ROWS_MULTIPLIED",
        f"it made {rows:,} rows of {' and '.join(f'{count:,}' for count in inputs)}: keys are "
        "more than once in both inputs, and each of their rows is joined with each",
        "If that is not meant, add a column to `on`, or keep one row of each key in an input "
        "with a `dedupe` step first.",
    )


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
    if first_rows is not None and issue.code in _FROM_ROWS:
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
