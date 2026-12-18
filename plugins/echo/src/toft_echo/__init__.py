"""toft-echo: a test plugin, one runtime operation for each part of a runtime call; never
installed for users. It owns the connector platform `echo`, so tests have a real platform for
profiles."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec
from toft_echo.configs import EchoConnector
from toft_echo.handlers import HANDLERS

MODULE = ModuleSpec(
    "echo",
    ModuleConfig,
    HANDLERS,
    artifact_types=("echo",),
    connector_configs={"echo": EchoConnector},
)

__all__ = ["MODULE"]
