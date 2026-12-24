"""The envelope: what a runtime sends main back for one job, and the effects in it. Versioned
like the ticket: a reader ignores fields it does not know and refuses another schema version
(`RESULT_VERSION`).

The outcome and the child runs are safe to keep (the runtime sanitized the child runs), so
they print; an effect's params can hold secrets, so an effect's repr leaves them out."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

from toft.contracts._wire import WireContract, json_value
from toft.contracts.result import ExecutionResult
from toft.contracts.schema import field_of, frozen, located_items, refuse_other_version
from toft.contracts.ticket import Call

RUNTIME_RESULT_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Effect(WireContract):
    """A main-side write the job asks main to run once it finishes: its `call`, as the call's
    module (main owns the catalogs). `value_file` names the Arrow file in the job's temp scope
    that holds the write's value, if it has one. `grant` is the place of the ticket's `deferred`
    grant it is under: the call's params are scrubbed on the way, and main has those it planned
    there. Main runs only the effects the ticket granted. Its bytes are the call's fields with
    `value_file` and `grant` beside them."""

    WHERE: ClassVar[str] = "effect"

    call: Call
    value_file: str | None = None
    grant: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {**self.call.to_dict(), "value_file": self.value_file, "grant": self.grant}

    @classmethod
    def from_dict(cls, data: Any, where: str = WHERE) -> Effect:
        return cls(
            Call.from_dict(data, where),
            field_of(data, "value_file", str | None, where, None),
            field_of(data, "grant", int | None, where, None),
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
        object.__setattr__(self, "child_runs", frozen(self.child_runs, self.WHERE))
        object.__setattr__(self, "effects", tuple(self.effects))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "ticket_id": self.ticket_id,
            "outcome": self.outcome.to_dict(),
            "value_file": self.value_file,
            "child_runs": json_value(self.child_runs),
            "effects": [e.to_dict() for e in self.effects],
        }

    @classmethod
    def from_dict(cls, data: Any, where: str = WHERE) -> RuntimeResult:
        """Read a runtime result, ignoring fields it does not know. Another schema version, of
        the envelope or of its outcome, is `RESULT_VERSION`: either means the runtime runs
        another toft. A malformed one is `INVALID_CONTRACT`."""
        w = where
        refuse_other_version(data, RUNTIME_RESULT_SCHEMA_VERSION, w, code="RESULT_VERSION")
        outcome = field_of(data, "outcome", dict, w)
        return cls(
            ticket_id=field_of(data, "ticket_id", str, w),
            outcome=ExecutionResult.from_dict(outcome, f"{w}.outcome", code="RESULT_VERSION"),
            value_file=field_of(data, "value_file", str | None, w, None),
            child_runs=tuple(field_of(data, "child_runs", list[dict[str, Any]], w, [])),
            effects=tuple(Effect.from_dict(x, at) for at, x in located_items(data, "effects", w)),
        )
