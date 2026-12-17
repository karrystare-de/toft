"""The sessions module's operations. `open`, `touch` and `close` are the session's own
bookkeeping: hidden, child-only, run only by the session (`Dispatcher.session_call`, caller
`session`). They are S0, as they change nothing of the tenant's work, only the session's own
record, so an archived tenant's sessions record themselves too. `list` shows the open
sessions."""

from __future__ import annotations

import dataclasses
import os
from dataclasses import dataclass, field
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import personal_read_only
from toft.core.tenant import TenantContext
from toft.dispatch import SESSION_CALLER, Handler, Outcome, Request
from toft.sessions.catalog import Opening, SessionRecord, SessionsCatalog, now

type Report = dict[str, Any]


@dataclass(frozen=True, kw_only=True)
class OpenParams(Params):
    notebook: str | None = field(
        default=None, metadata={"help": "The notebook that opened the session, when known."}
    )


class _Bookkeeping(Handler):
    """What the session records of itself, in its own tenant's catalog."""

    module = "sessions"
    safety_tier = "S0"
    hidden = True
    child_only = True
    recorded = False  # it runs around every call: part of the call, never a run of its own

    def on_handle(self, request: Request) -> Outcome:
        if request.caller != SESSION_CALLER:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "SESSION_ONLY",
                f"{self.name} is run by the session itself",
                "Nothing to do here: toft.init() records the session. See the open sessions "
                "with toft.sessions.list(), or in a terminal: toft sessions list",
            )
        tenant: TenantContext = self.context.tenant
        # S0 as a step every call needs (the design's "steps a read needs"), yet it writes:
        # refused on personal read from a tenant session before its catalog is opened, with
        # the error that says why, though that catalog would refuse the write too
        if tenant.read_only:
            raise personal_read_only(tenant.name, self.name)
        with SessionsCatalog.for_tenant(tenant) as catalog:
            record = self.record(catalog, request, self.context.dispatcher.session_id)
        if record is None:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "SESSION_NOT_OPEN",
                f"this session is not open in {tenant.name}",
                "It was closed or finished: open a new session with toft.init().",
            )
        return Outcome(report=_report(record))

    def record(
        self, catalog: SessionsCatalog, request: Request, token: str
    ) -> SessionRecord | None:
        raise NotImplementedError


class Open(_Bookkeeping):
    """Record the session: when it opened, its tenant, environment, notebook and process."""

    name = "sessions.open"
    params_cls = OpenParams

    def record(
        self, catalog: SessionsCatalog, request: Request, token: str
    ) -> SessionRecord | None:
        tenant = self.context.tenant
        opening = Opening(
            token, tenant.name, tenant.environment, request.params.notebook, os.getpid()
        )
        return catalog.opened(opening)


class Touch(_Bookkeeping):
    """Record a call of the session, which moves its expiry."""

    name = "sessions.touch"

    def record(
        self, catalog: SessionsCatalog, request: Request, token: str
    ) -> SessionRecord | None:
        return catalog.called(token)


class Close(_Bookkeeping):
    """Record that the session closed."""

    name = "sessions.close"

    def record(
        self, catalog: SessionsCatalog, request: Request, token: str
    ) -> SessionRecord | None:
        return catalog.closed(token)


class ListSessions(Handler):
    """List the open sessions of this tenant: notebook, environment and expiry."""

    name = "sessions.list"
    module = "sessions"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        catalog = SessionsCatalog.existing(self.context.tenant)
        if catalog is None:
            records = []
        else:
            with catalog:
                records = catalog.open_sessions()
        moment, mine = now(), self.context.dispatcher.session_id
        return Outcome(
            report={
                "sessions": [
                    {**_report(r), "expired": r.expired(moment), "current": r.token == mine}
                    for r in records
                ]
            }
        )


def _report(record: SessionRecord) -> Report:
    return {**dataclasses.asdict(record), "status": record.status.value}


HANDLERS: tuple[type[Handler], ...] = (Open, Touch, Close, ListSessions)
