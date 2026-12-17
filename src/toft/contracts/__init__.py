"""toft.contracts: the versioned shapes toft writes down and reads back (see README.md)."""

from __future__ import annotations

from toft.contracts.issue import Issue
from toft.contracts.result import RESULT_SCHEMA_VERSION, ExecutionResult, Status
from toft.core.errors import ErrorCategory

__all__ = [
    "RESULT_SCHEMA_VERSION",
    "ErrorCategory",
    "ExecutionResult",
    "Issue",
    "Status",
]
