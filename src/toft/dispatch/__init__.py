"""toft.dispatch: handlers, the Dispatcher and ModuleSpec (see README.md)."""

from __future__ import annotations

from toft.core.errors import HandlerError
from toft.dispatch.connectors import platform_owners
from toft.dispatch.dispatcher import (
    HISTORY_TEXT_MAX,
    SESSION_CALLER,
    Dispatcher,
    Level,
    NullRunStore,
    RunStart,
    RunStore,
    cancelled_run,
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
)
from toft.dispatch.module import SHORTCUT_WORDS, ModuleSpec, NameSource, Shortcut
from toft.dispatch.planner import Plan, Planner, call_of, ticket_params
from toft.dispatch.runlog import RunLog

__all__ = [
    "HISTORY_TEXT_MAX",
    "SESSION_CALLER",
    "SHORTCUT_WORDS",
    "Dispatcher",
    "Executor",
    "Handler",
    "HandlerContext",
    "HandlerError",
    "HandlerState",
    "HandlerStateError",
    "Level",
    "ModuleSpec",
    "NameSource",
    "NullRunStore",
    "OperationInfo",
    "Outcome",
    "Plan",
    "Planner",
    "Request",
    "RunLog",
    "RunStart",
    "RunStore",
    "RunsIn",
    "RuntimeCall",
    "SafetyTier",
    "Shortcut",
    "Tenant",
    "call_of",
    "cancelled_run",
    "failed_result",
    "platform_owners",
    "tenant_archived",
    "ticket_params",
]
