"""toft.dispatch: handlers, the Dispatcher and ModuleSpec (see README.md)."""

from __future__ import annotations

from toft.core.errors import HandlerError
from toft.dispatch.connectors import platform_owners
from toft.dispatch.dispatcher import (
    SESSION_CALLER,
    Dispatcher,
    NullRunStore,
    RunStore,
    failed_result,
    tenant_archived,
)
from toft.dispatch.executor import Executor, RuntimeCall
from toft.dispatch.handler import (
    Handler,
    HandlerContext,
    HandlerState,
    HandlerStateError,
    OperationInfo,
    Outcome,
    Request,
    RunsIn,
    SafetyTier,
    Tenant,
    operation_info,
)
from toft.dispatch.module import ModuleSpec, Names
from toft.dispatch.planner import Plan, Planner, call_of, ticket_params

__all__ = [
    "SESSION_CALLER",
    "Dispatcher",
    "Executor",
    "Handler",
    "HandlerContext",
    "HandlerError",
    "HandlerState",
    "HandlerStateError",
    "ModuleSpec",
    "Names",
    "NullRunStore",
    "OperationInfo",
    "Outcome",
    "Plan",
    "Planner",
    "Request",
    "RunStore",
    "RunsIn",
    "RuntimeCall",
    "SafetyTier",
    "Tenant",
    "call_of",
    "failed_result",
    "operation_info",
    "platform_owners",
    "tenant_archived",
    "ticket_params",
]
