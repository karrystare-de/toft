"""The platforms db connects to, in one table (light: no driver). Every place that differs
by platform reads `PLATFORMS`: planning (the settings check), the job (an engine or the file
child), a call's own connector values and their help, and the module's connector configs.

A server platform's profile logs in with its settings and secret through the engine in
`types/<name>/`, whose driver is the feature `db[<name>]`; a call takes its own connector
values for it (`--<name> KEY=VALUE`). SQLite's profile names a file, which the child
`db.sqlite` opens.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.config import ConnectorConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sql_text import ORACLE, POSTGRES, SQLITE
from toft_db import settings
from toft_db.configs import OracleConfig, PostgresConfig, SqliteConfig


@dataclass(frozen=True)
class Platform:
    """One platform: its name, its connector config, the check of a profile's settings
    (SETTINGS_INVALID while planning; it gives what it checked), whether it is a server, and
    for a server the call values the help gives as examples: one that acts on every call of
    list and show, and one that acts on a query's cursor (a fetch, a download).
    `bytes_as_text` is how its SQL gives a column of bytes as text, for a CSV."""

    name: str
    config: type[ConnectorConfig]
    check: Callable[[str, Mapping[str, Any]], Any]
    server: bool
    bytes_as_text: str
    example: str | None = None
    query_example: str | None = None


PLATFORMS: Mapping[str, Platform] = {
    p.name: p
    for p in (
        Platform(
            ORACLE,
            OracleConfig,
            settings.oracle,
            True,
            "RAWTOHEX(x)",
            "arraysize=500",
            "arraysize=50000",
        ),
        # list and show open no server-side cursor, so itersize would do nothing there
        Platform(
            POSTGRES,
            PostgresConfig,
            settings.postgres,
            True,
            "encode(x, 'hex')",
            "statement_timeout_ms=30000",
            "itersize=50000",
        ),  # fmt: skip
        Platform(SQLITE, SqliteConfig, settings.sqlite_path, False, "hex(x)"),
    )
}
SERVERS: tuple[Platform, ...] = tuple(p for p in PLATFORMS.values() if p.server)
CONNECTORS: Mapping[str, type[ConnectorConfig]] = {n: p.config for n, p in PLATFORMS.items()}


def platform_of(profile: str, resolved: Mapping[str, Any]) -> Platform:
    """The profile's platform; NOT_A_DATABASE_PROFILE, naming it, for one db has no row for."""
    name = resolved.get("platform")
    found = PLATFORMS.get(name) if isinstance(name, str) else None
    if found is None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NOT_A_DATABASE_PROFILE",
            f"profile {profile!r} is on platform {name!r}, which is no database's",
            f"Use a profile on {', '.join(PLATFORMS)}; toft vault list shows each profile's "
            "platform.",
        )
    return found


def layered(
    platform: str, profile: Mapping[str, Any], call: Mapping[str, Mapping[str, Any]]
) -> ConnectorConfig:
    """`platform`'s connector config: its class defaults, then the profile's `connector`
    values over them, then the call's own for that platform (`call[platform]`) over both.
    INVALID_CONFIG, with the close name of a misspelt field, never its value."""
    return PLATFORMS[platform].config.from_dict({**profile, **call.get(platform, {})})
