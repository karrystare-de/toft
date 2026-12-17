"""The tenants module: the tenant list and the tenant commands (see README.md). Its
operations are `tenant.<operation>`, as the CLI's `toft tenant <operation>` names them."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec, Names
from toft.tenants.handlers import HANDLERS

# what the shell completes and a terminal lists for a tenant field, and for --tenant (which
# takes an active tenant only)
NAMES = {
    "tenant": Names("tenant.list", key="tenants"),
    "active-tenant": Names("tenant.list", key="tenants", where={"status": "active"}),
}

MODULE = ModuleSpec("tenant", ModuleConfig, HANDLERS, names=NAMES)
