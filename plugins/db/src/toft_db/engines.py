"""What the db operations need from an engine, and how they load one (light: no driver).

Each platform's engine lives in `types/<platform>/` and imports its driver lazily. A server's
`opened(login)` connects with a profile's settings and secret (SQLite's `opened(path)` opens
its file) and gives a `Database`, which answers the few questions `probe`, `list` and `show`
ask; `opened` closes the connection however the block ends. One connection per call: the
worker exits afterwards.

An engine raises only `HandlerError`s, made by `toft_db.errors`: a driver's own message can
hold the dsn, the user or a bound value, so no message of a driver ever reaches a result.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any, Protocol

from toft.core.config import ConnectorConfig
from toft_db.configs import ORACLE, POSTGRES


@dataclass(frozen=True)
class Login:
    """What an engine connects with: the profile's name (for messages), its settings, its
    secret and the call's connector config. The secret never shows in a repr."""

    profile: str
    settings: Mapping[str, Any]
    secret: str | None = field(repr=False)
    config: ConnectorConfig


@dataclass(frozen=True)
class DbObject:
    """One object at the source: its schema, its name and its type, in lower case words
    (`table`, `view`, `materialized view`, `sequence`, `function`, ...)."""

    schema: str
    name: str
    type: str

    def row(self) -> dict[str, str]:
        return {"schema": self.schema, "name": self.name, "type": self.type}


@dataclass(frozen=True)
class Column:
    """One column of a table or view, as the database declares it."""

    position: int
    name: str
    type: str
    nullable: bool
    default: str | None = None

    def row(self) -> dict[str, Any]:
        return {
            "position": self.position,
            "name": self.name,
            "type": self.type,
            "nullable": self.nullable,
            "default": self.default,
        }


@dataclass(frozen=True)
class Access:
    """What a login may do, as `probe` reports it: the server, who the database says is
    logged in and in which schema, what it may do (`may`: short words such as `read`, `create
    table`), its roles and its privileges."""

    server: str | None
    user: str | None
    schema: str | None
    may: tuple[str, ...]
    roles: tuple[str, ...] = ()
    privileges: tuple[str, ...] = ()


class Database(Protocol):
    """An open database: what probe, list and show ask of it."""

    def access(self) -> Access:
        """Run one trivial call, then say what the login may do."""
        ...

    def fold(self, name: str) -> str:
        """An unquoted identifier as the database keeps it (Oracle: upper case; PostgreSQL:
        lower case; SQLite: as typed)."""
        ...

    def default_schema(self) -> str:
        """The schema a name without one is looked up in: the login's own."""
        ...

    def schemas(self) -> list[str]:
        """Every schema the login sees that is not the database's own."""
        ...

    def objects(self, schema: str | None) -> list[DbObject]:
        """The objects of `schema` (None: of every schema `schemas` gives), by schema, name."""
        ...

    def columns(self, obj: DbObject) -> list[Column]:
        """`obj`'s columns, in order; none for an object without columns."""
        ...

    def ddl(self, obj: DbObject) -> str:
        """`obj`'s DDL as SQL text that runs, each statement ended."""
        ...


class Engine(Protocol):
    def opened(self, login: Login) -> AbstractContextManager[Database]: ...


def engine(platform: str) -> Engine:
    """The engine of a server platform, imported now; its driver is imported when it
    connects. (An SQLite file is opened by `db.sqlite`, which takes it as an outside path.)"""
    if platform == ORACLE:
        from toft_db.types import oracle

        return oracle
    if platform == POSTGRES:
        from toft_db.types import postgres

        return postgres
    raise ValueError(f"no server engine for platform {platform!r}")  # refused while planning
