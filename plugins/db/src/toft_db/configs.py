"""The db module's config and its connector configs, one per platform (light: no driver).

A profile's `connector` values are tuning knobs, each with a default: connection details
(dsn, host, service, database, user, an SQLite file's path) are the profile's settings, and
its password is its secret. A call's own values (`oracle={...}`, `postgres={...}`) come last:
class default < the profile's `connector` < the call's (`platforms.layered`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from toft.core.config import (
    ConnectorConfig,
    ProfileForm,
    ProfileSetting,
    at_least,
    typed_default,
)
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import FetchConfig

MAX_SCALE = 38  # the most digits a decimal128 holds, so the most a scale may be
_READER = "Best a login that may only read."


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
            "(connection.call_timeout); null: no limit."
        },
    )
    number_scale: int = field(
        default=10,
        metadata={
            "help": "The scale a NUMBER column with no declared scale gets as a decimal (0 to 38)."
        },
    )

    @classmethod
    def profile_settings(cls) -> Mapping[str, str]:
        return cls.profile_form().helps()

    @classmethod
    def profile_form(cls) -> ProfileForm:
        return ProfileForm(
            settings=(
                ProfileSetting(
                    "dsn",
                    "host:port/service, or a TNS alias. It never holds a login.",
                    "db1.example:1521/ORCL",
                    required=True,
                ),
                ProfileSetting("user", _READER, "toft_reader", required=True),
            ),
            more=(
                ProfileSetting(
                    "host", "The server, with `service`, instead of dsn.", stands_for=("dsn",)
                ),
                ProfileSetting("port", "1521 when left out.", number=True),
                ProfileSetting(
                    "service", "The database's service name, with `host`.", stands_for=("dsn",)
                ),
            ),
            secret="the password",
        )

    def __post_init__(self) -> None:
        super().__post_init__()
        at_least(self, "arraysize", 1)
        at_least(self, "prefetchrows", 0)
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
            "help": "The most milliseconds one statement may run (statement_timeout); null: "
            "the server's own."
        },
    )
    number_scale: int = field(
        default=10,
        metadata={
            "help": "The scale a numeric column with no declared scale gets as a decimal (0 to 38)."
        },
    )

    @classmethod
    def profile_settings(cls) -> Mapping[str, str]:
        return cls.profile_form().helps()

    @classmethod
    def profile_form(cls) -> ProfileForm:
        return ProfileForm(
            settings=(
                ProfileSetting("host", "The server.", "db2.example", required=True),
                ProfileSetting("database", "The database on it.", "shop", required=True),
                ProfileSetting("user", _READER, "toft_reader", required=True),
                ProfileSetting("port", "5432 when left out.", "5432", number=True),
            ),
            more=(
                ProfileSetting(
                    "dsn",
                    "host:port/database, instead of the three.",
                    stands_for=("host", "database"),
                ),
            ),
            secret="the password",
        )

    def __post_init__(self) -> None:
        super().__post_init__()
        at_least(self, "itersize", 1)
        _timeout(self, "statement_timeout_ms")
        _scale(self)


@dataclass(frozen=True, kw_only=True)
class SqliteConfig(ConnectorConfig):
    """The `sqlite` platform has no knobs: its file is the profile's `path` setting."""

    @classmethod
    def profile_settings(cls) -> Mapping[str, str]:
        return cls.profile_form().helps()

    @classmethod
    def profile_form(cls) -> ProfileForm:
        said = "The full path of the file. It has no user and no password."
        path = ProfileSetting("path", said, "C:/data/app.db", required=True)
        return ProfileForm(settings=(path,), secret=None)


def _invalid(config: ConnectorConfig, name: str, rule: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_CONFIG",
        f"{type(config).__name__}.{name} must be {rule}",
        f"Set `{name}` to {rule} (default: {typed_default(type(config), name)}).",
    )


def _timeout(config: ConnectorConfig, name: str) -> None:
    value = getattr(config, name)
    if value is not None and value < 1:
        raise _invalid(config, name, "1 or more milliseconds, or null for no limit")


def _scale(config: ConnectorConfig) -> None:
    if not 0 <= config.number_scale <= MAX_SCALE:  # type: ignore[attr-defined]
        raise _invalid(config, "number_scale", f"0 to {MAX_SCALE}")
