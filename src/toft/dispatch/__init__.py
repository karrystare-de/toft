"""toft.dispatch: handlers, the Dispatcher and ModuleSpec (see README.md)."""

from __future__ import annotations

from toft.core.errors import HandlerError
from toft.dispatch.apply import apply_result
from toft.dispatch.connectors import platform_owners
from toft.dispatch.dispatcher import (
    CLI_COMMANDS,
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
from toft.dispatch.doctor import DOCTOR, DoctorNote, is_doctor, notes_of
from toft.dispatch.executor import Executor, RuntimeCall
from toft.dispatch.grants import Grants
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
from toft.dispatch.inline import InlineExecutor
from toft.dispatch.module import SHORTCUT_WORDS, ModuleSpec, NameSource, Shortcut
from toft.dispatch.planner import Plan, Planner, call_of, ticket_params
from toft.dispatch.runlog import RunLog
from toft.dispatch.ticketrun import BufferedRunStore, StandIn, TicketRun

__all__ = [
    "CLI_COMMANDS",
    "DOCTOR",
    "HISTORY_TEXT_MAX",
    "SESSION_CALLER",
    "SHORTCUT_WORDS",
    "BufferedRunStore",
    "Dispatcher",
    "DoctorNote",
    "Executor",
    "Grants",
    "Handler",
    "HandlerContext",
    "HandlerError",
    "HandlerState",
    "HandlerStateError",
    "InlineExecutor",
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
    "StandIn",
    "Tenant",
    "TicketRun",
    "apply_result",
    "call_of",
    "cancelled_run",
    "failed_result",
    "is_doctor",
    "notes_of",
    "platform_owners",
    "tenant_archived",
    "ticket_params",
]
