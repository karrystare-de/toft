"""The tenant commands: the only operations without a tenant context. They run on a
Dispatcher with no tenant (`needs_tenant = False`) and are refused on a tenant's, so a session
in one tenant cannot see, archive or make another."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Handler, HandlerContext, Outcome, Request
from toft.tenants import service

_NAME = {"help": "The tenant's name.", "positional": True, "complete": "tenant"}


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str = field(metadata=_NAME)


@dataclass(frozen=True, kw_only=True)
class CreateParams(Params):
    name: str = field(
        metadata={
            "help": "The new tenant's name: lower-case letters, digits, `_` and `-`.",
            "positional": True,
        }
    )
    display_name: str | None = field(
        default=None, metadata={"help": "A name to show for it, such as `Acme Corp`."}
    )


class _TenantHandler(Handler):
    module = "tenant"
    needs_tenant = False
    params_cls = NameParams

    def on_init(self, context: HandlerContext) -> None:
        if context.tenant is not None:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "TENANT_COMMAND_IN_TENANT",
                f"{self.name} runs only without a tenant",
                "The tenant commands work on every tenant, so a session in one cannot run them. "
                "Run them on their own: toft tenant list (or a Dispatcher opened with no tenant).",
            )


class Create(_TenantHandler):
    """Create a tenant with its folders; the first one also creates personal, your own level."""

    name = "tenant.create"
    params_cls = CreateParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        return Outcome(report=service.create(toft_home(), p.name, p.display_name))


class ListTenants(_TenantHandler):
    """List the tenants, personal first, and mark the current one."""

    name = "tenant.list"
    params_cls = Params
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"tenants": service.list_tenants(toft_home())})


class Show(_TenantHandler):
    """Show one tenant: its status, when it was created and archived, and its folder."""

    name = "tenant.show"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=service.show(toft_home(), request.params.name))


class Archive(_TenantHandler):
    """Archive a tenant: sessions opened in it from now on can read but not change it."""

    name = "tenant.archive"
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=service.set_archived(toft_home(), request.params.name, True))


class Unarchive(_TenantHandler):
    """Unarchive a tenant, so its sessions can change it again."""

    name = "tenant.unarchive"
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=service.set_archived(toft_home(), request.params.name, False))


HANDLERS = (Create, ListTenants, Show, Archive, Unarchive)
