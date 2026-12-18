"""What every storage handler shares: its module, its tier, its tenant, who asks, the
refusal of a change where the tenant takes none (personal read from a tenant session, an
archived tenant), and a scope's artifact kept in step after a change (`synced`)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft.core.personal import personal_read_only
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, Outcome, Request, tenant_archived
from toft.storage import registration, scopes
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
        """PERSONAL_READ_ONLY in personal read from a tenant session, TENANT_ARCHIVED in an
        archived tenant: for a change the Dispatcher's tier check does not see (an S0
        operation that writes, `--write` on a read)."""
        what = operation or self.name
        if self.tenant.read_only:
            raise personal_read_only(self.tenant.name, what)
        if self.tenant.archived:
            raise tenant_archived(self.tenant.name, what)

    def synced(self, report: dict[str, Any], row: ScopeRow, changes: Mapping[str, Any]) -> Outcome:
        """The outcome of a change to scope `row` that committed, its artifact brought in
        step (`changes`) when the scope is one."""
        if row.artifact_type is None:
            return Outcome(report=report)
        warnings = registration.changed(self.context, row, dict(changes))
        return Outcome(report=report, warnings=warnings, artifacts=(row.id,))
