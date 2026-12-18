"""toft-echo: a test plugin, one runtime operation for each part of a runtime call; never
installed for users."""

from __future__ import annotations

from toft.dispatch import FetchConfig, ModuleSpec
from toft_echo.handlers import HANDLERS

MODULE = ModuleSpec("echo", FetchConfig, HANDLERS, artifact_types=("echo",))

__all__ = ["MODULE"]
