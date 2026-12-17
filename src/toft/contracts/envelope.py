"""The envelope: what a runtime sends main back for one job, and the effects in it. Versioned
like the ticket: a reader ignores fields it does not know and refuses another schema version
(`RESULT_VERSION`).

The outcome and the child runs are safe to keep (the runtime sanitized the child runs), so
they print; an effect's params can hold secrets, so an effect's repr leaves them out."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar

from toft.contracts._wire import WireContract, listed, plain, read_only
from toft.contracts.result import RESULT_SCHEMA_VERSION, ExecutionResult
from toft.contracts.schema import field_of, refuse_other_version

RUNTIME_RESULT_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Effect(WireContract):
    """A main-side write the job asks main to run once it finishes, as `module`: main owns the
    catalogs. `value_file` names the Arrow file in the job's temp scope that holds the write's
    value, if it has one. Main runs only the effects the ticket granted."""

    WHERE: ClassVar[str] = "effect"

    module: str
    operation: str
    params: Mapping[str, Any] = field(repr=False)
    value_file: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", read_only(self.params))

    def to_dict(self) -> dict[str, Any]:
        return {
            "module": self.module,
            "operation": self.operation,
            "params": plain(self.params),
            "value_file": self.value_file,
        }

    @classmethod
    def from_dict(cls, data: Any, where: str = WHERE) -> Effect:
        return cls(
            field_of(data, "module", str, where),
            field_of(data, "operation", str, where),
            field_of(data, "params", dict[str, Any], where),
            field_of(data, "value_file", str | None, where, None),
        )


@dataclass(frozen=True, kw_only=True)
class RuntimeResult(WireContract):
    """The one result a runtime sends back for a ticket: the outcome (the `ExecutionResult` of
    the ticket's run), the Arrow file in the job's temp scope that holds its output value (if
    any), the records of the child runs it ran, and the effects it asks main to apply, in
    order."""

    WHERE: ClassVar[str] = "runtime result"

    ticket_id: str
    outcome: ExecutionResult
    value_file: str | None = None
    child_runs: tuple[Mapping[str, Any], ...] = ()
    effects: tuple[Effect, ...] = ()
    schema_version: int = RUNTIME_RESULT_SCHEMA_VERSION

    def __post_init__(self) -> None:
        object.__setattr__(self, "child_runs", tuple(read_only(r) for r in self.child_runs))
        object.__setattr__(self, "effects", tuple(self.effects))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "ticket_id": self.ticket_id,
            "outcome": self.outcome.to_dict(),
            "value_file": self.value_file,
            "child_runs": [plain(r) for r in self.child_runs],
            "effects": [e.to_dict() for e in self.effects],
        }

    @classmethod
    def from_dict(cls, data: Any) -> RuntimeResult:
        """Read a runtime result, ignoring fields it does not know. Another schema version, of
        the envelope or of its outcome, is `RESULT_VERSION`; a malformed one is
        `INVALID_CONTRACT`."""
        w = cls.WHERE
        refuse_other_version(data, RUNTIME_RESULT_SCHEMA_VERSION, w, code="RESULT_VERSION")
        return cls(
            ticket_id=field_of(data, "ticket_id", str, w),
            outcome=_outcome(data, w),
            value_file=field_of(data, "value_file", str | None, w, None),
            child_runs=tuple(field_of(data, "child_runs", list[dict[str, Any]], w, [])),
            effects=tuple(Effect.from_dict(x, at) for at, x in listed(data, "effects", w)),
        )


def _outcome(data: Any, where: str) -> ExecutionResult:
    """The envelope's outcome. A result of another version means the runtime runs another
    toft, like an envelope of another version, so it is refused the same way."""
    outcome = field_of(data, "outcome", dict, where)
    at = f"{where}.outcome"
    refuse_other_version(outcome, RESULT_SCHEMA_VERSION, at, code="RESULT_VERSION")
    return ExecutionResult.from_dict(outcome, at)
