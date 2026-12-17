"""toft-echo: a test plugin that proves runtime routing; never installed for users."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec
from toft_echo.handlers import HANDLERS

MODULE = ModuleSpec("echo", ModuleConfig, HANDLERS)

__all__ = ["MODULE"]
