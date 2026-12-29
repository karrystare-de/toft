"""The tenants module: the tenant list and the tenant commands (see README.md). Its
operations are `tenant.<operation>`, as the CLI's `toft tenant <operation>` names them."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource
from toft.tenants.configs import TenantConfig
from toft.tenants.handlers import ARCHIVED, HANDLERS, IN_USE
from toft.tenants.use_here import PERSONAL_THING

# what the shell completes and a terminal lists for a tenant field, and for --tenant (which
# takes an active tenant only)
NAMES = {
    "tenant": NameSource("tenant.list", key="tenants"),
    "active-tenant": NameSource("tenant.list", key="tenants", where={"status": "active"}),
    # those that can be put away, or have settings to change: personal is neither
    IN_USE: NameSource("tenant.list", key="tenants", where={"status": "active", "personal": False}),
    ARCHIVED: NameSource("tenant.list", key="tenants", where={"status": "archived"}),
    PERSONAL_THING: NameSource("tenant.personal_things", key="things", typed="typed"),
}

MODULE = ModuleSpec("tenant", TenantConfig, HANDLERS, names=NAMES)
