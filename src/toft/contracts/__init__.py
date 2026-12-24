"""toft.contracts: the versioned shapes toft writes down and reads back (see README.md)."""

from __future__ import annotations

from toft.contracts._wire import canonical, json_value, refuse_not_json
from toft.contracts.cursor import BatchMessage, BatchRequest
from toft.contracts.envelope import RUNTIME_RESULT_SCHEMA_VERSION, Effect, RuntimeResult
from toft.contracts.issue import Issue
from toft.contracts.result import RESULT_SCHEMA_VERSION, ExecutionResult, Status
from toft.contracts.schema import not_json
from toft.contracts.ticket import (
    TICKET_SCHEMA_VERSION,
    Answer,
    AnsweredPath,
    Call,
    DeferredGrant,
    PlannedOutside,
    RefusedCall,
    Ticket,
)
from toft.core.errors import ErrorCategory

__all__ = [
    "RESULT_SCHEMA_VERSION",
    "RUNTIME_RESULT_SCHEMA_VERSION",
    "TICKET_SCHEMA_VERSION",
    "Answer",
    "AnsweredPath",
    "BatchMessage",
    "BatchRequest",
    "Call",
    "DeferredGrant",
    "Effect",
    "ErrorCategory",
    "ExecutionResult",
    "Issue",
    "PlannedOutside",
    "RefusedCall",
    "RuntimeResult",
    "Status",
    "Ticket",
    "canonical",
    "json_value",
    "not_json",
    "refuse_not_json",
]
