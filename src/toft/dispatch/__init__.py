"""toft.dispatch: handlers, the Dispatcher and ModuleSpec (see README.md)."""

from __future__ import annotations

from toft.core.errors import HandlerError
from toft.dispatch.apply import apply_result
from toft.dispatch.connectors import connector_schema_handler, platform_owners
from toft.dispatch.dispatcher import (
    CLI_COMMANDS,
    HISTORY_TEXT_MAX,
    RUNTIMES_FOLDER,
    SESSION_CALLER,
    SESSIONS_MODULE,
    Dispatcher,
    Level,
    NullRunStore,
    RunStart,
    RunStore,
    cancelled_run,
    failed_result,
    refuse_unless_session,
    refuse_unless_sessions_module,
    tenant_archived,
)
from toft.dispatch.doctor import DOCTOR, DoctorNote, is_doctor, notes_of
from toft.dispatch.executor import Executor, RuntimeCall, cursor_not_found
from toft.dispatch.fetch import FetchConfig, FetchHandler
from toft.dispatch.grants import Grants
from toft.dispatch.handler import (
    Handler,
    HandlerContext,
    HandlerState,
    HandlerStateError,
    OperationInfo,
    Outcome,
    Planned,
    Request,
    Returns,
    RunsIn,
    SafetyTier,
    Tenant,
)
from toft.dispatch.module import SHORTCUT_WORDS, ModuleSpec, NameSource, Shortcut
from toft.dispatch.planner import Plan, Planner, call_of, ticket_params
from toft.dispatch.runlog import RunLog

__all__ = [
    "CLI_COMMANDS",
    "DOCTOR",
    "HISTORY_TEXT_MAX",
    "RUNTIMES_FOLDER",
    "SESSION_CALLER",
    "SESSIONS_MODULE",
    "SHORTCUT_WORDS",
    "Dispatcher",
    "DoctorNote",
    "Executor",
    "FetchConfig",
    "FetchHandler",
    "Grants",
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
    "Planned",
    "Planner",
    "Request",
    "Returns",
    "RunLog",
    "RunStart",
    "RunStore",
    "RunsIn",
    "RuntimeCall",
    "SafetyTier",
    "Shortcut",
    "Tenant",
    "apply_result",
    "call_of",
    "cancelled_run",
    "connector_schema_handler",
    "cursor_not_found",
    "failed_result",
    "is_doctor",
    "notes_of",
    "platform_owners",
    "refuse_unless_session",
    "refuse_unless_sessions_module",
    "tenant_archived",
    "ticket_params",
]
