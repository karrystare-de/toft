"""The one way from a call at one level into another: promote's copies reach personal through it.

A tenant is sealed: a Dispatcher runs for one level, and a handler's child calls run on it. The
tenants module alone works across levels, and `HandlerContext.dispatch_in` is how: one operation,
run in a session of the other level's own (`TenantGateway`, which the session gives its
Dispatcher). The operation meets every refusal of that level and is recorded in its history as a
call of the owner's, with nothing of where it came from; in the caller's history it is a child of
the call that made it. The gateway opens no catalog, and knows no operation by name."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory, HandlerError

GATEWAY_MODULE = "tenant"  # the tenants module: the one that works across levels


class TenantGateway(Protocol):
    """What runs an operation at another level."""

    def refuse(self, level: str) -> None:
        """Raise when the level this gateway was given at may not reach `level`."""

    def dispatch(
        self, level: str, operation: str, value: Any, params: Mapping[str, Any]
    ) -> ExecutionResult:
        """Run `operation` in a session of `level`'s own; a failure is in the result."""
        ...


def gateway_owned(module: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "GATEWAY_OWNED",
        f"module {module!r} cannot run an operation at another level",
        "Only a call of the tenants module reaches another level (toft tenant promote); dispatch "
        "at your own with self.context.dispatch(operation, ...).",
    )


def no_gateway() -> HandlerError:
    return HandlerError(
        ErrorCategory.INTERNAL,
        "NO_GATEWAY",
        "nothing here opens another level",
        "Run it in a session: the console's, toft.init()'s, or a toft command's.",
    )
