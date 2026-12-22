"""A profile's settings as each platform connects with them (light: no driver).

They are checked while a call is planned, in main, so a profile that can't connect fails
before any runtime is chosen or built: its settings, and a server profile with no secret
(`NO_SECRET`, from `vault.resolve`'s `has_secret`). A refusal names the setting, never its
value: a dsn typed in the wrong place may hold a login.

- **oracle:** `dsn` (Easy Connect `host[:port]/service`, or a TNS alias), or `host` and
  `service` (`port` 1521 by default); `user`. The password is the profile's secret.
- **postgres:** `host` and `database` (`port` 5432 by default), or `dsn`
  (`host[:port]/database`); `user`. The password is the profile's secret.
- **sqlite:** `path`, the database file. It has no user or password.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError, with_names
from toft.core.shell import word
from toft_db.errors import settings_invalid

ORACLE_PORT = 1521
POSTGRES_PORT = 5432
CONNECT_TIMEOUT_S = 10  # how long a connection may take to open
# host[:port]/database, with no user, password, scheme or options
_POSTGRES_DSN = re.compile(
    r"^(?P<host>\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9._-]+)(?::(?P<port>\d{1,5}))?/(?P<database>[^\s/@:?=]+)$"
)
# the settings each platform takes; any other is refused with its close name
_ORACLE_KEYS = ("dsn", "host", "port", "service", "user")
_POSTGRES_KEYS = ("dsn", "host", "port", "database", "user")
_SQLITE_KEYS = ("path",)


@dataclass(frozen=True)
class OracleSettings:
    dsn: str
    user: str


@dataclass(frozen=True)
class PostgresSettings:
    host: str
    port: int
    database: str
    user: str


def oracle(profile: str, settings: Mapping[str, Any]) -> OracleSettings:
    """An oracle profile's dsn and user: `dsn`, or `host`, `port` and `service`."""
    _known(profile, settings, "oracle", _ORACLE_KEYS)
    user = _text(profile, settings, "user", "--settings user=USER")
    _either(profile, settings, "--settings dsn=HOST:1521/SERVICE")
    dsn = settings.get("dsn")
    if dsn is not None:
        if any(k in settings for k in ("host", "service")):
            raise settings_invalid(
                profile,
                "has both `dsn` and `host`/`service`",
                "--settings host=null --settings service=null (or --settings dsn=null)",
            )
        dsn = _text(profile, settings, "dsn", "--settings dsn=HOST:1521/SERVICE")
        if "@" in dsn:
            raise settings_invalid(
                profile,
                "its `dsn` holds a login (user@ or user/password@): the user is the `user` "
                "setting and the password the secret",
                "--settings dsn=HOST:1521/SERVICE --secret -",
            )
        return OracleSettings(dsn, user)
    host = _text(profile, settings, "host", "--settings host=HOST")
    service = _text(profile, settings, "service", "--settings service=SERVICE")
    port = _port(profile, settings, ORACLE_PORT)
    return OracleSettings(f"{host}:{port}/{service}", user)


def postgres(profile: str, settings: Mapping[str, Any]) -> PostgresSettings:
    """A postgres profile's host, port, database and user: `host`, `port` and `database`, or
    `dsn` (`host[:port]/database`)."""
    _known(profile, settings, "postgres", _POSTGRES_KEYS)
    user = _text(profile, settings, "user", "--settings user=USER")
    _either(profile, settings, "--settings host=HOST --settings database=DATABASE")
    dsn = settings.get("dsn")
    if dsn is not None:
        fix = "--settings dsn=HOST:5432/DATABASE"
        found = _POSTGRES_DSN.match(_text(profile, settings, "dsn", fix).strip())
        if found is None or any(k in settings for k in ("host", "database")):
            raise settings_invalid(
                profile,
                "its `dsn` is not host[:port]/database alone (no user, password, scheme or "
                "options), or comes with `host` or `database` too",
                "--settings dsn=HOST:5432/DATABASE",
            )
        port = int(found["port"] or POSTGRES_PORT)
        _port_in_range(profile, port)
        return PostgresSettings(found["host"].strip("[]"), port, found["database"], user)
    host = _text(profile, settings, "host", "--settings host=HOST")
    database = _text(profile, settings, "database", "--settings database=DATABASE")
    return PostgresSettings(host, _port(profile, settings, POSTGRES_PORT), database, user)


def sqlite_path(profile: str, settings: Mapping[str, Any]) -> str:
    """An sqlite profile's database file, as its `path` setting gives it: a full path (or
    one from `~`), as a profile is used from any folder and a relative one would name a
    different file in each."""
    fix = "--settings path=C:/data/app.db"
    _known(profile, settings, "sqlite", _SQLITE_KEYS)
    path = _text(profile, settings, "path", fix)
    if not (path.startswith("~") or PurePath(path).is_absolute()):
        raise settings_invalid(profile, "its `path` setting is not a full path", fix)
    return path


def secret_of(profile: str, secret: str | None) -> str:
    """A server profile's password: NO_SECRET when it has none."""
    if not secret:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NO_SECRET",
            f"profile {profile!r} has no password to log in with",
            f"Give it one: toft vault edit {word(profile)} --secret -",
        )
    return secret


def _known(profile: str, settings: Mapping[str, Any], platform: str, keys: tuple[str, ...]) -> None:
    """SETTINGS_INVALID for a setting no profile on `platform` takes, with its close name:
    one misspelt would be ignored, and the one meant found missing."""
    for key in settings:
        if key not in keys:
            near = difflib.get_close_matches(key, keys, n=1)  # with_names' own rule
            fix = f"--settings {key}=null" + (f" --settings {near[0]}=VALUE" if near else "")
            what = f"`{key}` is no setting of a profile on {platform}."
            raise settings_invalid(profile, with_names(what, key, keys, "Settings"), fix)


def _either(profile: str, settings: Mapping[str, Any], fix: str) -> None:
    """SETTINGS_INVALID when a server profile has neither a `dsn` nor a `host`."""
    if settings.get("dsn") is None and settings.get("host") is None:
        raise settings_invalid(profile, "its settings have neither `dsn` nor `host`", fix)


def _text(profile: str, settings: Mapping[str, Any], key: str, fix: str) -> str:
    value = settings.get(key)
    if value is None:
        raise settings_invalid(profile, f"its settings have no `{key}`", fix)
    if not isinstance(value, str) or not value.strip():
        raise settings_invalid(profile, f"its `{key}` setting is not text", fix)
    return value.strip()


def _port(profile: str, settings: Mapping[str, Any], default: int) -> int:
    value = settings.get("port", default)
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int):
        raise settings_invalid(profile, "its `port` setting is not a number", "--settings port=N")
    _port_in_range(profile, value)
    return value


def _port_in_range(profile: str, port: int) -> None:
    if not 0 < port < 65536:
        raise settings_invalid(profile, "its port is not 1 to 65535", "--settings port=N")
