"""toft-echo: a test plugin, one runtime operation for each part of a runtime call; never
installed for users."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec
from toft_echo.handlers import HANDLERS

MODULE = ModuleSpec("echo", ModuleConfig, HANDLERS, artifact_types=("echo",))

__all__ = ["MODULE"]
