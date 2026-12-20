"""The result contract every call returns. Versioned: a reader ignores fields it does not know
and refuses other schema versions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Self

from toft.contracts.issue import Issue
from toft.contracts.schema import enum_of, field_of, located_items, refuse_other_version
from toft.core.errors import ErrorCategory, HandlerError

RESULT_SCHEMA_VERSION = 1


class Status(StrEnum):
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"


def _empty() -> Mapping[str, Any]:
    return MappingProxyType({})


@dataclass(frozen=True, kw_only=True)
class ExecutionResult:
    """What one call returned: its run, its status, a report, its warnings and errors, its
    metrics, the classification of the data it gave (None when it gave none) and the ids of
    the artifacts it touched. Mappings are read-only copies, so a result never changes after
    the fact (and is not hashable). `value` is in-process data, such as an Arrow table: it is
    never written down, compared or shown. `executor_keys` names the report's keys an
    executor added to say how it ran the call (`runtime`, `installed`, `ticket_id`), so a
    listing keeps its shape; in-process too, never written down."""

    run_id: str
    operation: str
    status: Status
    report: Mapping[str, Any] = field(default_factory=_empty)
    warnings: tuple[Issue, ...] = ()
    errors: tuple[Issue, ...] = ()
    metrics: Mapping[str, int | float] = field(default_factory=_empty)
    classification: str | None = None
    artifacts: tuple[str, ...] = ()
    schema_version: int = RESULT_SCHEMA_VERSION
    value: Any = field(default=None, compare=False, repr=False)
    executor_keys: tuple[str, ...] = field(default=(), compare=False, repr=False)

    def own_report(self) -> dict[str, Any]:
        """The report without the keys an executor added to say where it ran the call
        (`executor_keys`): what decides how the report shows."""
        return {k: v for k, v in self.report.items() if k not in self.executor_keys}

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", Status(self.status))
        object.__setattr__(self, "report", MappingProxyType(dict(self.report)))
        object.__setattr__(self, "metrics", MappingProxyType(dict(self.metrics)))

    @classmethod
    def failed(cls, run_id: str, operation: str, error: Issue) -> Self:
        """A call that failed with `error` alone: no report, warnings, metrics or value."""
        return cls(run_id=run_id, operation=operation, status=Status.FAILED, errors=(error,))

    @property
    def ok(self) -> bool:
        """Whether the call did not fail (a partial result is ok)."""
        return self.status is not Status.FAILED

    def raise_for_error(self) -> Self:
        """The result itself, or its first error raised as a HandlerError when it failed."""
        if self.status is not Status.FAILED:
            return self
        e = self.errors[0] if self.errors else failed_without_error(self.operation, self.run_id)
        raise HandlerError(e.category or ErrorCategory.INTERNAL, e.code, e.message, e.hint)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "operation": self.operation,
            "status": self.status.value,
            "report": dict(self.report),
            "warnings": [w.to_dict() for w in self.warnings],
            "errors": [e.to_dict() for e in self.errors],
            "metrics": dict(self.metrics),
            "classification": self.classification,
            "artifacts": list(self.artifacts),
        }

    @classmethod
    def from_dict(
        cls, data: Any, where: str = "result", *, code: str = "UNSUPPORTED_SCHEMA_VERSION"
    ) -> ExecutionResult:
        """Read a result, ignoring fields it does not know. Another schema version is `code`;
        a malformed one is `INVALID_CONTRACT`. Inside another contract, `where` names it in a
        refusal (`runtime result.outcome`) and `code` is that contract's (`RESULT_VERSION`)."""
        w = where
        refuse_other_version(data, RESULT_SCHEMA_VERSION, w, code=code)
        return cls(
            run_id=field_of(data, "run_id", str, w),
            operation=field_of(data, "operation", str, w),
            status=enum_of(data, "status", Status, w),
            report=field_of(data, "report", dict[str, Any], w, {}),
            warnings=_issues(data, "warnings", w),
            errors=_issues(data, "errors", w),
            metrics=field_of(data, "metrics", dict[str, int | float], w, {}),
            classification=field_of(data, "classification", str | None, w, None),
            artifacts=tuple(field_of(data, "artifacts", list[str], w, [])),
        )


def _issues(data: Any, key: str, where: str) -> tuple[Issue, ...]:
    return tuple(Issue.from_dict(x, at) for at, x in located_items(data, key, where))


def failed_without_error(operation: str, run_id: str) -> Issue:
    """The error of a run that failed without saying why: a bug in its handler."""
    return Issue(
        "FAILED_WITHOUT_ERROR",
        f"{operation} failed without saying why",
        f"This is a bug in toft or its plugin; report it with run id {run_id}.",
        ErrorCategory.INTERNAL,
    )
