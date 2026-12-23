"""The tenants module's configuration."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from toft.core.config import ModuleConfig


@dataclass(frozen=True, kw_only=True)
class TenantConfig(ModuleConfig):
    """`goes_on`: how many runs still go on in the tenant it is given, and how many jobs there
    have ended and wait to be collected (`running` and `waiting`), for what archiving says. The
    module reads no other module's records, so what opens the tenant commands gives it
    (`toft.session.TenantCommands`); None: archiving says nothing of them."""

    goes_on: Callable[[str], Mapping[str, int]] | None = None
