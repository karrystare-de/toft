"""The db module's config and its connector configs, one per platform (light: no driver).

A profile's `connector` values are tuning knobs, each with a default: connection details
(dsn, host, service, database, user, an SQLite file's path) are the profile's settings, and
its password is its secret. A call's own values (`oracle={...}`, `postgres={...}`) come last:
class default < the profile's `connector` < the call's (`layered`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.core.config import ConnectorConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import FetchConfig

ORACLE = "oracle"
POSTGRES = "postgres"
SQLITE = "sqlite"
MAX_SCALE = 38  # the most digits a decimal128 holds, so the most a scale may be


@dataclass(frozen=True, kw_only=True)
class DbConfig(FetchConfig):
    """The fetch verbs' limits (`max_rows`, `fetch_size`, `cursor_idle_s`)."""


@dataclass(frozen=True, kw_only=True)
class OracleConfig(ConnectorConfig):
    """The `oracle` platform's knobs (python-oracledb, thin mode)."""

    arraysize: int = field(
        default=10_000,
        metadata={"help": "Rows the driver fetches in each round trip (cursor.arraysize)."},
    )
    prefetchrows: int = field(
        default=10_001,
        metadata={
            "help": "Rows the driver fetches with a query's first round trip "
            "(cursor.prefetchrows); one more than arraysize saves a round trip."
        },
    )
    fetch_lobs: bool = field(
        default=False,
        metadata={
            "help": "Fetch CLOB and BLOB values as LOB objects (true) or as text and bytes "
            "(false, faster for values that fit in memory)."
        },
    )
    call_timeout_ms: int | None = field(
        default=None,
        metadata={
            "help": "The most milliseconds one round trip to the database may take "
            "(connection.call_timeout); none: no limit."
        },
    )
    number_scale: int = field(
        default=10,
        metadata={
            "help": "The scale a NUMBER column with no declared scale gets as a decimal (0 to 38)."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        _at_least(self, "arraysize", 1)
        _at_least(self, "prefetchrows", 0)
        _timeout(self, "call_timeout_ms")
        _scale(self)


@dataclass(frozen=True, kw_only=True)
class PostgresConfig(ConnectorConfig):
    """The `postgres` platform's knobs (psycopg 3)."""

    itersize: int = field(
        default=10_000,
        metadata={"help": "Rows a server-side cursor fetches in each round trip."},
    )
    statement_timeout_ms: int | None = field(
        default=None,
        metadata={
            "help": "The most milliseconds one statement may run (statement_timeout); none: "
            "the server's own."
        },
    )
    number_scale: int = field(
        default=10,
        metadata={
            "help": "The scale a numeric column with no declared scale gets as a decimal (0 to 38)."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        _at_least(self, "itersize", 1)
        _timeout(self, "statement_timeout_ms")
        _scale(self)


@dataclass(frozen=True, kw_only=True)
class SqliteConfig(ConnectorConfig):
    """The `sqlite` platform has no knobs: its file is the profile's `path` setting."""


CONNECTORS: Mapping[str, type[ConnectorConfig]] = {
    ORACLE: OracleConfig,
    POSTGRES: PostgresConfig,
    SQLITE: SqliteConfig,
}


def layered(
    platform: str, profile: Mapping[str, Any], call: Mapping[str, Mapping[str, Any]]
) -> ConnectorConfig:
    """`platform`'s connector config: its class defaults, then the profile's `connector`
    values over them, then the call's own for that platform (`call[platform]`) over both.
    INVALID_CONFIG, with the close name of a misspelt field, never its value."""
    cls = CONNECTORS[platform]
    return cls.from_dict({**profile, **call.get(platform, {})})


def _invalid(config: ConnectorConfig, name: str, rule: str, default: Any) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_CONFIG",
        f"{type(config).__name__}.{name} must be {rule}",
        f"Set `{name}` to {rule} (default: {default}).",
    )


def _at_least(config: ConnectorConfig, name: str, least: int) -> None:
    if getattr(config, name) < least:
        default = type(config).__dataclass_fields__[name].default
        raise _invalid(config, name, f"{least} or more", f"{default:_}")


def _timeout(config: ConnectorConfig, name: str) -> None:
    value = getattr(config, name)
    if value is not None and value < 1:
        raise _invalid(config, name, "1 or more milliseconds, or none for no limit", "none")


def _scale(config: ConnectorConfig) -> None:
    if not 0 <= config.number_scale <= MAX_SCALE:  # type: ignore[attr-defined]
        raise _invalid(config, "number_scale", f"0 to {MAX_SCALE}", 10)
