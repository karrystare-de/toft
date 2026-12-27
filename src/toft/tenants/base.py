"""The base of the tenant commands: they run on a Dispatcher with no tenant."""

from __future__ import annotations

from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import Handler, HandlerContext


class TenantCommand(Handler):
    """A command that works on every tenant, so a session in one is refused it."""

    module = "tenant"
    needs_tenant = False

    def on_init(self, context: HandlerContext) -> None:
        if context.tenant is not None:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "TENANT_COMMAND_IN_TENANT",
                f"{self.name} runs only without a tenant",
                "The tenant commands work on every tenant, so a session in one cannot run them. "
                "Run them on their own: toft tenant list (or a Dispatcher opened with no tenant).",
            )
