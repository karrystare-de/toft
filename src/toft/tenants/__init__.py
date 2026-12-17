"""The tenants module: the tenant list and the tenant commands (see README.md). Its
operations are `tenant.<operation>`, as the CLI's `toft tenant <operation>` names them."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec
from toft.tenants.handlers import HANDLERS

MODULE = ModuleSpec("tenant", ModuleConfig, HANDLERS)
