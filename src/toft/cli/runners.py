"""What runs a command's operation: a session on the chosen tenant, or for an operation that
needs no tenant (the tenant commands), a Dispatcher with none. Running an operation and
`toft doctor` both choose it here."""

from __future__ import annotations

import argparse
from typing import Protocol

from toft.contracts import ExecutionResult
from toft.session import Session, TenantCommands


class Runner(Protocol):
    """What dispatches an operation, and steps the cursor one opened (fetch-many): a session,
    or the tenant commands' runner."""

    def dispatch(self, operation: str, /, **params: object) -> ExecutionResult: ...

    def next_batch(self, cursor_id: str, size: int | None = None) -> ExecutionResult: ...

    def close_cursor(self, cursor_id: str) -> ExecutionResult: ...

    def close(self) -> None: ...


def runner_for(needs_tenant: bool, args: argparse.Namespace) -> Runner:
    """A session that records nothing of itself on the tenant the global flags chose, or
    for an operation that needs no tenant, the tenant commands' runner. TENANT_REQUIRED
    when the session finds no tenant to choose."""
    if not needs_tenant:
        return TenantCommands()
    return Session(args.tenant, args.environment, record=False)
