"""The result contract every call returns. Versioned: a reader ignores fields it does not know
and refuses other schema versions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from toft.contracts.issue import Issue
from toft.contracts.schema import check_version, field_of, invalid_contract, items_of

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
    metrics and the ids of the artifacts it touched. Mappings are read-only copies, so a
    result never changes after the fact (and is not hashable)."""

    run_id: str
    operation: str
    status: Status
    report: Mapping[str, Any] = field(default_factory=_empty)
    warnings: tuple[Issue, ...] = ()
    errors: tuple[Issue, ...] = ()
    metrics: Mapping[str, int | float] = field(default_factory=_empty)
    artifacts: tuple[str, ...] = ()
    schema_version: int = RESULT_SCHEMA_VERSION

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", Status(self.status))
        object.__setattr__(self, "report", MappingProxyType(dict(self.report)))
        object.__setattr__(self, "metrics", MappingProxyType(dict(self.metrics)))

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
            "artifacts": list(self.artifacts),
        }

    @classmethod
    def from_dict(cls, data: Any) -> ExecutionResult:
        """Read a result, ignoring fields it does not know. Another schema version is
        `UNSUPPORTED_SCHEMA_VERSION`; a malformed one is `INVALID_CONTRACT`."""
        w = "result"
        check_version(
            data,
            RESULT_SCHEMA_VERSION,
            w,
            code="UNSUPPORTED_SCHEMA_VERSION",
            hint=f"This toft reads result schema version {RESULT_SCHEMA_VERSION} only. "
            "A result from a newer toft needs that toft: upgrade this one to read it.",
        )
        try:
            status = Status(field_of(data, "status", str, w))
        except ValueError:
            raise invalid_contract(
                w, "unknown status", f"Use one of: {', '.join(Status)}."
            ) from None
        metrics = field_of(data, "metrics", dict, w, {})
        items_of(metrics.values(), (int, float), "metrics", w)
        artifacts = field_of(data, "artifacts", list, w, [])
        items_of(artifacts, str, "artifacts", w)
        return cls(
            run_id=field_of(data, "run_id", str, w),
            operation=field_of(data, "operation", str, w),
            status=status,
            report=field_of(data, "report", dict, w, {}),
            warnings=_issues(data, "warnings", w),
            errors=_issues(data, "errors", w),
            metrics=metrics,
            artifacts=tuple(artifacts),
        )


def _issues(data: Any, key: str, where: str) -> tuple[Issue, ...]:
    raw = field_of(data, key, list, where, [])
    return tuple(Issue.from_dict(x, f"{where}.{key}[{i}]") for i, x in enumerate(raw))
