"""What the db operations need from an engine, and how they load one (light: no driver).

Each platform's engine lives in `types/<platform>/` and imports its driver lazily. A server's
`opened(login)` connects with a profile's settings and secret (SQLite's `opened(path)` opens
its file) and gives a `Database`, which answers the few questions `probe`, `list` and `show`
ask; `opened` closes the connection however the block ends. One connection per call: the
worker exits afterwards.

`query` runs the caller's own SQL for the fetch verbs and `download`: read-only, on the
driver's own cursor, a fetch of `arraysize` (Oracle) or `itersize` (PostgreSQL) rows at a
time. Closing the iterator it gives ends the query on the server.

An engine raises only `HandlerError`s, made by `toft_db.errors`: a driver's own message can
hold the dsn, the user or a bound value, so no message of a driver ever reaches a result.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, cast

from toft.contracts import Issue
from toft.core.config import ConnectorConfig
from toft.core.errors import ErrorCategory, HandlerError

if TYPE_CHECKING:
    import pyarrow as pa

    from toft_db.platforms import Platform


TABLES_AT_ONCE = 1_000  # how many tables' names an engine reads at a time (`Database.tables`)


@dataclass(frozen=True)
class Login:
    """What an engine connects with: the profile's name (for messages), its settings, its
    secret and the call's connector config. The secret never shows in a repr."""

    profile: str
    settings: Mapping[str, Any]
    secret: str | None = field(repr=False)
    config: ConnectorConfig


def config_of[C: ConnectorConfig](login: Login, cls: type[C]) -> C:
    """`login`'s connector config as the engine's own class `cls`. Another platform's is a
    bug in db (the job layers the profile's platform's), so WRONG_CONNECTOR_CONFIG, before
    anything connects."""
    if isinstance(login.config, cls):
        return login.config
    raise HandlerError(
        ErrorCategory.INTERNAL,
        "WRONG_CONNECTOR_CONFIG",
        f"profile {login.profile!r} came with a {type(login.config).__name__}, not the "
        f"{cls.__name__} its engine reads",
        "This is a bug in toft-db, not in the profile: report it with the command you ran.",
    )


@dataclass(frozen=True)
class DbObject:
    """One object at the source: its schema, its name and its type, in lower case words
    (`table`, `view`, `materialized view`, `sequence`, `function`, ...)."""

    schema: str
    name: str
    type: str

    def row(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class TableColumn:
    """One column of a table or view, as the database declares it."""

    position: int
    name: str
    type: str
    nullable: bool
    default: str | None = None

    def row(self) -> dict[str, Any]:
        return asdict(self)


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
    warnings: tuple[Issue, ...] = ()  # what the login is that other calls refuse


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

    def tables(self, own: str) -> Iterator[list[DbObject]]:
        """Every table and view that `objects` gives and nothing else of it, TABLES_AT_ONCE at a
        time, those of the schema `own` first: for a schema too large to be asked for whole."""
        ...

    def columns(self, obj: DbObject) -> list[TableColumn]:
        """`obj`'s columns, in order; none for an object without columns."""
        ...

    def ddl(self, obj: DbObject) -> str:
        """`obj`'s DDL as SQL text that runs, each statement ended."""
        ...


class ServerDatabase(Database, Protocol):
    """An open server database: a Database that runs the caller's queries too (an SQLite
    file's are `types.sqlite.SqliteRows`, made by the child `db.sqlite`)."""

    def query(
        self,
        sql: str,
        binds: Mapping[str, Any],
        warnings: list[Issue],
        first: int | None = None,
    ) -> Iterator[pa.RecordBatch]:
        """The rows of the caller's query `sql` with `binds`, read-only, as record batches of
        one schema (with no rows, one empty batch with the columns); what it meets on the way
        (a number read at a scale it did not declare) is added to `warnings`. `first`: how
        many rows the call reads first (`FetchHandler.first_rows`), so no more are fetched
        at a time. Closing the iterator ends the query."""
        ...


def fetch_size(configured: int, first: int | None) -> int:
    """The rows to fetch at a time: the config's, but no more than the call reads first."""
    return configured if first is None else min(configured, first)


class Engine(Protocol):
    def opened(self, login: Login) -> AbstractContextManager[ServerDatabase]: ...


def engine(platform: Platform) -> Engine:
    """The engine of a server platform, `toft_db.types.<name>`, imported now; its driver is
    imported when it connects. (An SQLite file is opened by `db.sqlite`.)"""
    return cast(Engine, importlib.import_module(f"toft_db.types.{platform.name}"))
