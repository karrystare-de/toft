"""What every storage handler shares: its module, its tier, its tenant, who asks, the
refusal of a change where the tenant takes none (personal read from a tenant session, an
archived tenant), and a scope's artifact kept in step after a change (`synced`)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft.core.tenant import TenantContext
from toft.dispatch import Handler, Outcome, Request, refuse_changes
from toft.storage import moves, registration, scopes
from toft.storage.catalog import ScopeRow

# the metadata of a params field naming a scope, positional, completed from the scopes there
SCOPE_FIELD = {"help": "The scope's name, e.g. work/2026-q3.", "positional": True,
               "complete": "scope"}  # fmt: skip


class StorageHandler(Handler):
    module = "storage"
    safety_tier = "S1"

    @property
    def tenant(self) -> TenantContext:
        return self.context.tenant

    def requester(self, request: Request) -> scopes.Requester:
        """Who asks: the calling module; every module's own scope name -> the module
        (`ModuleSpec.owns_scope`); and each module's operations that change things (S1 and
        S2), which a refusal names."""
        specs = self.context.dispatcher.modules()
        reserved = {spec.scope: spec.name for spec in specs if spec.owns_scope}
        operations = {
            spec.name: tuple(sorted(h.name for h in spec.handlers if h.safety_tier != "S0"))
            for spec in specs
        }
        return scopes.Requester(request.caller, reserved, operations)

    def refuse_changes(self, operation: str | None = None) -> None:
        """Refuse this call, or `operation`, where the Dispatcher refuses any change: for one
        its tier check does not see (an S0 operation that writes, `--write` on a read)."""
        refuse_changes(self.tenant, operation or self.name)

    def synced(self, report: dict[str, Any], row: ScopeRow, changes: Mapping[str, Any]) -> Outcome:
        """The outcome of a change to scope `row` that committed, its artifact brought in
        step (`changes`) when the scope is one."""
        if row.artifact_type is None:
            return Outcome(report=report)
        warnings = registration.changed(self.context, row, dict(changes))
        if "name" in changes:
            moves.followed(self.tenant, moves.What.RENAME, row.id)
        return Outcome(report=report, warnings=warnings, artifacts=(row.id,))
