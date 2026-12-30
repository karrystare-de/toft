"""Fake drivers for the db plugin's tests: `oracledb` and `psycopg` as modules that answer the
engine's queries from a server's state in memory. A test installs one in `sys.modules`; the
job runs inline in the test's process, so the engine's lazy `import oracledb` gets the fake.

A fake answers by the words of each query (`FROM all_objects`, `pg_get_viewdef`), as the
engines write them, and records what it was asked: every login's params, each cursor's
`arraysize` and `prefetchrows`, the connection's `call_timeout`, and that each connection
and each cursor was closed.
`fail` makes each query holding its words raise the error given, with any text a test
plants in it (a password, a dsn), as a real driver's message may hold one.

A caller's query (`db.fetch_*`, `db.download`) is answered from `queries`: its exact text
maps to a `Result`, the columns as the driver describes them and the rows. The fakes record
each query's binds and how it was fetched (`fetches`: the size of each fetchmany), and
whether its cursor was closed before its rows ran out."""

from __future__ import annotations

import contextlib
import re
import types
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Result:
    """A query's answer: its columns as the driver describes them, and its rows."""

    description: list[Any]
    rows: list[tuple[Any, ...]]


@dataclass
class Ran:
    """One run of a caller's query: its binds, each fetchmany's size, and whether its cursor
    was closed, and closed with rows left (the query cut short: cancelled)."""

    sql: str
    binds: Mapping[str, Any]
    fetches: list[int] = field(default_factory=list)
    closed: bool = False
    rows_left: int = 0
    options: dict[str, Any] = field(default_factory=dict)

    @property
    def cancelled(self) -> bool:
        return self.closed and self.rows_left > 0


class DbType:
    """One of oracledb's DB_TYPE_* constants."""

    def __init__(self, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:
        return f"<DbType {self.name}>"


ORACLE_TYPES = {
    name: DbType(name)
    for name in (
        "DB_TYPE_NUMBER", "DB_TYPE_BINARY_DOUBLE", "DB_TYPE_BINARY_FLOAT", "DB_TYPE_DATE",
        "DB_TYPE_BOOLEAN", "DB_TYPE_ROWID", "DB_TYPE_TIMESTAMP", "DB_TYPE_TIMESTAMP_LTZ",
        "DB_TYPE_TIMESTAMP_TZ", "DB_TYPE_VARCHAR", "DB_TYPE_NVARCHAR", "DB_TYPE_CHAR",
        "DB_TYPE_NCHAR", "DB_TYPE_LONG", "DB_TYPE_CLOB", "DB_TYPE_NCLOB", "DB_TYPE_RAW",
        "DB_TYPE_LONG_RAW", "DB_TYPE_BLOB", "DB_TYPE_INTERVAL_DS", "DB_TYPE_OBJECT",
        "DB_TYPE_LONG_NVARCHAR", "DB_TYPE_UROWID", "DB_TYPE_JSON", "DB_TYPE_XMLTYPE",
        "DB_TYPE_VECTOR",
    )
}  # fmt: skip

# -- Oracle ---------------------------------------------------------------------------------


class OracleError(Exception):
    """oracledb.Error: its message holds the code, `ORA-01017: ...`."""


class OracleDatabaseError(OracleError):
    pass


@dataclass(frozen=True)
class OracleFault:
    """oracledb's `_Error`, the one argument of an error of its own: the message, and `offset`,
    the place in the SQL it is about (thin mode gives the rows read there when it has none)."""

    message: str
    offset: int = 0

    def __str__(self) -> str:
        return self.message


def refused_at(message: str, sql: str, word: str) -> OracleDatabaseError:
    """The error of a server that could not read `sql` at `word`: Oracle counts bytes, from 0."""
    return OracleDatabaseError(OracleFault(message, len(sql[: sql.rindex(word)].encode())))


@dataclass
class OracleServer:
    user: str = "SCOTT"
    password: str = "tiger"
    version: str = "19.3.0.0.0"
    schema: str = "SCOTT"
    roles: list[str] = field(default_factory=lambda: ["CONNECT", "RESOURCE"])
    privileges: list[str] = field(default_factory=lambda: ["CREATE SESSION", "CREATE TABLE"])
    users: list[str] = field(default_factory=lambda: ["SALES", "SCOTT"])
    # (owner, name, ALL_OBJECTS type)
    objects: list[tuple[str, str, str]] = field(
        default_factory=lambda: [
            ("SCOTT", "EMP", "TABLE"),
            ("SCOTT", "DEPT", "TABLE"),
            ("SCOTT", "EMP_V", "VIEW"),
            ("SCOTT", "EMP_SEQ", "SEQUENCE"),
            ("SALES", "ORDERS", "TABLE"),
            ("SALES", "RAISE_SALARY", "PROCEDURE"),
        ]
    )
    # (owner, table) -> ALL_TAB_COLUMNS rows
    columns: dict[tuple[str, str], list[tuple[Any, ...]]] = field(
        default_factory=lambda: {
            ("SCOTT", "EMP"): [
                (1, "EMPNO", "NUMBER", 22, 0, None, 4, 0, "N", None),
                (2, "ENAME", "VARCHAR2", 40, 10, "C", None, None, "Y", None),
                (3, "SAL", "NUMBER", 22, 0, None, 7, 2, "Y", "0 "),
                (4, "HIRED", "DATE", 7, 0, None, None, None, "Y", "SYSDATE"),
            ],
        }
    )
    # (DBMS_METADATA type, name, owner) -> DDL
    ddl: dict[tuple[str, str, str], str] = field(
        default_factory=lambda: {
            ("TABLE", "EMP", "SCOTT"): '\n  CREATE TABLE "SCOTT"."EMP" ("EMPNO" NUMBER(4,0));\n',
            ("PROCEDURE", "RAISE_SALARY", "SALES"): "CREATE PROCEDURE ...;",
        }
    )
    fail: dict[str, Exception] = field(default_factory=dict)  # query words -> its error
    logins: list[dict[str, Any]] = field(default_factory=list)
    cursors: list[dict[str, Any]] = field(default_factory=list)  # each execute's settings
    connections: list[OracleConnection] = field(default_factory=list)
    login_error: Exception | None = None
    queries: dict[str, Result] = field(default_factory=dict)  # a caller's query -> its rows
    ran: list[Ran] = field(default_factory=list)

    def module(self) -> types.ModuleType:
        fake = types.ModuleType("oracledb")
        for name, kind in ORACLE_TYPES.items():
            setattr(fake, name, kind)
        fake.Error = OracleError  # type: ignore[attr-defined]
        fake.DatabaseError = OracleDatabaseError  # type: ignore[attr-defined]
        fake.connect = self.connect  # type: ignore[attr-defined]
        fake.__version__ = "3.4.2"  # type: ignore[attr-defined]
        return fake

    def connect(self, **params: Any) -> OracleConnection:
        self.logins.append(params)
        if self.login_error is not None:
            raise self.login_error
        if (params["user"].upper(), params["password"]) != (self.user, self.password):
            raise OracleDatabaseError("ORA-01017: invalid username/password; logon denied")
        conn = OracleConnection(self)
        self.connections.append(conn)
        return conn

    def answer(self, sql: str, binds: Mapping[str, Any]) -> list[tuple[Any, ...]]:
        for words, error in self.fail.items():
            if words in sql:
                raise error
        if sql.strip() == "SELECT 1 FROM dual":
            return [(1,)]
        if sql == "SET TRANSACTION READ ONLY":
            return []
        if "SESSION_USER" in sql:
            return [(self.user, self.schema)]
        if "CURRENT_SCHEMA" in sql:
            return [(self.schema,)]
        if "FROM session_roles" in sql:
            return [(r,) for r in sorted(self.roles)]
        if "FROM session_privs" in sql:
            return [(p,) for p in sorted(self.privileges)]
        if "FROM all_objects" in sql:
            owner, types = binds.get("owner"), re.search(r"object_type IN \(([^)]*)\)", sql)
            assert types is not None
            found = [o for o in self.objects if owner is None or o[0] == owner]
            found = [o for o in found if f"'{o[2]}'" in types[1]]
            return sorted(found, key=lambda o: ("own" in binds and o[0] != binds["own"], *o))
        if "FROM all_users" in sql:
            return [(u,) for u in sorted(self.users)]
        if "FROM all_tab_columns" in sql:
            return list(self.columns.get((binds["owner"], binds["name"]), []))
        if "DBMS_METADATA.GET_DDL" in sql:
            key = (binds["kind"], binds["name"], binds["owner"])
            if key not in self.ddl:
                raise OracleDatabaseError("ORA-31603: object not found in schema")
            return [(OracleLob(self.ddl[key]),)]
        raise AssertionError(f"the fake Oracle does not know this query: {sql}")


class OracleLob:
    """A CLOB, read with `read()`."""

    def __init__(self, text: str) -> None:
        self.text = text

    def read(self) -> str:
        return self.text


class OracleConnection:
    def __init__(self, server: OracleServer) -> None:
        self.server = server
        self.version = server.version
        self.call_timeout = 0
        self.closed = False
        self.calls: list[tuple[str, list[Any]]] = []
        self.cursors: list[OracleCursor] = []  # every cursor opened, to check each closed
        self.rollbacks = 0

    def cursor(self) -> OracleCursor:
        cur = OracleCursor(self)
        self.cursors.append(cur)
        return cur

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


class OracleCursor:
    def __init__(self, conn: OracleConnection) -> None:
        self.conn = conn
        self.arraysize = 100
        self.prefetchrows = 2
        self.closed = False
        self.description: list[Any] | None = None
        self._rows: list[tuple[Any, ...]] = []
        self._ran: Ran | None = None
        self._words, self._fetched = "", False  # the engine's own query, and whether some came

    def __enter__(self) -> OracleCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.closed = True
        if self._ran is not None:
            self._ran.closed, self._ran.rows_left = True, len(self._rows)

    def callproc(self, name: str, args: list[Any]) -> None:
        self.conn.calls.append((name, args))

    def execute(self, sql: str, binds: Mapping[str, Any] | None = None, **options: Any) -> None:
        server = self.conn.server
        server.cursors.append(
            {
                "arraysize": self.arraysize,
                "prefetchrows": self.prefetchrows,
                "call_timeout": self.conn.call_timeout,
                "sql": sql,
            }
        )
        if sql in server.queries:
            result = server.queries[sql]
            for words, error in server.fail.items():
                if words in sql:
                    if isinstance(error, ValueError):  # of its first rows: it knows the columns
                        self.description = list(result.description)
                    raise error
            self._ran = Ran(sql, dict(binds or {}), options=options)
            server.ran.append(self._ran)
            self.description, self._rows = list(result.description), list(result.rows)
            return
        self._rows = server.answer(sql, binds or {})
        self._words, self._fetched = "FROM all_objects" * ("FROM all_objects" in sql), False

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        if self._ran is not None:
            self._ran.fetches.append(size)
        for words, error in self.conn.server.fail.items():
            if self._ran is not None and words == f"fetch:{self._ran.sql}":
                raise error
            # of the engine's own query, the second time: what came until then has come
            if self._ran is None and self._fetched and words == f"fetch:{self._words}":
                raise error
        self._fetched = True
        taken, self._rows = self._rows[:size], self._rows[size:]
        return taken

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


# -- PostgreSQL -----------------------------------------------------------------------------


class PgError(Exception):
    """psycopg.Error, with the server's `sqlstate` (None for a failure to connect). An error
    about a query's `word` says where that stands in what was sent (`diag`)."""

    def __init__(self, message: str, sqlstate: str | None = None, word: str | None = None) -> None:
        super().__init__(message)
        self.sqlstate = sqlstate
        self.word = word
        self.diag = types.SimpleNamespace(statement_position=None)


def sent(name: str, sql: str, params: Mapping[str, Any] | None) -> str:
    """What psycopg sends to declare the cursor `name` for `sql`: with binds, each one is `$1`,
    `$2`, ... by its first use, and `%%` is one `%`."""
    if params is not None:
        order: list[str] = []

        def number(found: re.Match[str]) -> str:
            if found[0] == "%%":
                return "%"
            if found[1] not in order:
                order.append(found[1])
            return f"${order.index(found[1]) + 1}"

        sql = re.sub(r"%%|%\((\w+)\)[sbt]", number, sql)
    return f'DECLARE "{name}" CURSOR FOR {sql}'


class PgOperationalError(PgError):
    pass


class PgDataError(PgError):
    """psycopg.DataError: the server's word on a value, or psycopg's own, with no `sqlstate`."""


@dataclass(frozen=True)
class Unread:
    """A value that the server sends as `text` and psycopg has no Python value for."""

    text: str


class PgLoader:
    def load(self, data: Any) -> Any:
        if data is None:  # psycopg gives a loader no null
            raise TypeError("bytes or buffer expected, got <class 'NoneType'>")
        if isinstance(data, Unread):
            raise PgDataError(f"timestamp too large (after year 10K): {data.text!r}")
        return data


class PgTransformer:
    """psycopg.adapt.Transformer: the loader of each type."""

    def __init__(self, context: Any = None) -> None:
        self.context = context

    def get_loader(self, oid: int, format: int) -> PgLoader:
        return PgLoader()


class PgRows:
    """cursor.pgresult: the rows of the last fetch as they came. A null is None."""

    def __init__(self, oids: list[int], rows: list[tuple[Any, ...]]) -> None:
        self._oids, self._rows, self.ntuples = oids, rows, len(rows)

    def ftype(self, column: int) -> int:
        return self._oids[column]

    def fformat(self, column: int) -> int:
        return 0

    def get_value(self, row: int, column: int) -> Any:
        return self._rows[row][column]


@dataclass
class PgServer:
    user: str = "app"
    password: str = "pw"
    version: str = "16.2"
    schema: str = "public"
    superuser: bool = False
    createdb: bool = True
    create_in_schema: bool = True
    roles: list[str] = field(default_factory=lambda: ["pg_read_all_data", "readers"])
    schemas: list[str] = field(default_factory=lambda: ["public", "sales"])
    # (schema, name, relkind)
    relations: list[tuple[str, str, str]] = field(
        default_factory=lambda: [
            ("public", "orders", "p"),  # partitioned
            ("public", "order_totals", "v"),
            ("public", "order_seq", "S"),
            ("sales", "Leads", "r"),
        ]
    )
    routines: list[tuple[str, str, str]] = field(
        default_factory=lambda: [("public", "add_order", "f"), ("public", "add_order", "f")]
    )
    columns: dict[tuple[str, str], list[tuple[Any, ...]]] = field(
        default_factory=lambda: {
            ("public", "orders"): [
                (1, "id", "integer", False, "nextval('order_seq'::regclass)"),
                (2, "amount", "numeric(10,2)", True, None),
                (3, "order", "text", True, None),
            ],
            ("public", "order_totals"): [(1, "total", "numeric", True, None)],
        }
    )
    oids: dict[tuple[str, str], tuple[int, str, str]] = field(
        default_factory=lambda: {
            ("public", "orders"): (101, "p", "public.orders"),
            ("public", "order_totals"): (102, "v", "public.order_totals"),
            ("public", "order_seq"): (103, "S", "public.order_seq"),
            ("sales", "Leads"): (104, "r", 'sales."Leads"'),
        }
    )
    fail: dict[str, Exception] = field(default_factory=dict)
    logins: list[dict[str, Any]] = field(default_factory=list)
    connections: list[PgConnection] = field(default_factory=list)
    login_error: Exception | None = None
    queries: dict[str, Result] = field(default_factory=dict)  # a caller's query -> its rows
    ran: list[Ran] = field(default_factory=list)

    def module(self) -> types.ModuleType:
        fake = types.ModuleType("psycopg")
        fake.Error = PgError  # type: ignore[attr-defined]
        fake.DataError = PgDataError  # type: ignore[attr-defined]
        fake.OperationalError = PgOperationalError  # type: ignore[attr-defined]
        fake.connect = self.connect  # type: ignore[attr-defined]
        return fake

    def data_error(self, message: str, sqlstate: str) -> PgError:
        """The server's word on a value of a row."""
        return PgDataError(message, sqlstate)

    def modules(self) -> dict[str, types.ModuleType]:
        """psycopg and the submodules the engine reads its types from."""
        postgres = types.ModuleType("psycopg.postgres")
        postgres.types = PG_TYPES  # type: ignore[attr-defined]
        string = types.ModuleType("psycopg.types.string")
        string.TextLoader = TextLoader  # type: ignore[attr-defined]
        package = types.ModuleType("psycopg.types")
        package.string = string  # type: ignore[attr-defined]
        adapt = types.ModuleType("psycopg.adapt")
        adapt.Transformer = PgTransformer  # type: ignore[attr-defined]
        main = self.module()
        main.postgres = postgres  # type: ignore[attr-defined]
        main.types = package  # type: ignore[attr-defined]
        main.adapt = adapt  # type: ignore[attr-defined]
        return {
            "psycopg": main,
            "psycopg.postgres": postgres,
            "psycopg.types": package,
            "psycopg.types.string": string,
            "psycopg.adapt": adapt,
        }

    def connect(self, **params: Any) -> PgConnection:
        self.logins.append(params)
        if self.login_error is not None:
            raise self.login_error
        if (params["user"], params["password"]) != (self.user, self.password):
            raise PgOperationalError(
                f'connection to server at "{params["host"]}", port {params["port"]} failed: '
                f'FATAL:  password authentication failed for user "{params["user"]}"'
            )
        conn = PgConnection(self)
        self.connections.append(conn)
        return conn

    def answer(self, sql: str, params: Mapping[str, Any]) -> list[tuple[Any, ...]]:
        for words, error in self.fail.items():
            if words in sql:
                raise error
        schema = params.get("schema")
        if sql.strip() == "SELECT 1":
            return [(1,)]
        if sql.startswith("SET client_connection_check_interval = "):
            return []
        if sql.startswith("SELECT r.rolsuper FROM pg_roles"):
            return [(self.superuser,)]
        if "current_setting('server_version')" in sql:
            flags = (self.superuser, self.createdb, False, False, False)
            return [(self.version, self.user, self.schema, *flags, self.create_in_schema)]
        if "FROM pg_roles b" in sql:
            return [(r,) for r in sorted(self.roles)]
        if sql.strip() == "SELECT current_schema()":
            return [(self.schema,)]
        if "SELECT n.nspname FROM pg_namespace n" in sql:
            return [(s,) for s in sorted(self.schemas)]
        if "SELECT n.nspname, c.relname, c.relkind FROM pg_class" in sql:
            kinds = re.search(r"relkind IN \(([^)]*)\)", sql)
            assert kinds is not None
            found = [r for r in self.relations if f"'{r[2]}'" in kinds[1]]
            if "own" in params:
                return sorted(found, key=lambda r: (r[0] != params["own"], *r))
            return [r for r in found if schema is None or r[0] == schema]
        if "SELECT n.nspname, p.proname, p.prokind FROM pg_proc" in sql:
            return [r for r in self.routines if schema is None or r[0] == schema]
        if "FROM pg_attribute a JOIN pg_class c" in sql:
            return list(self.columns.get((schema, params["name"]), []))
        if "SELECT c.oid, c.relkind" in sql:
            return [self.oids[(schema, params["name"])]]
        if "pg_get_viewdef" in sql:
            return [(" SELECT sum(orders.amount) AS total\n   FROM orders;",)]
        if "SELECT quote_ident(a.attname)" in sql:
            return [
                ('"id"' if n == "id" else n, t, not null, d)
                for _, n, t, null, d in self.columns[("public", "orders")]
            ]
        if "pg_get_indexdef" in sql:  # before pg_constraint: it names that table too
            return [("CREATE INDEX orders_amount ON public.orders USING btree (amount)",)]
        if "FROM pg_constraint" in sql:
            return [("orders_pkey", "PRIMARY KEY (id)")]
        if "pg_get_partkeydef" in sql:
            return [("RANGE (id)",)]
        if "FROM pg_sequence" in sql:
            return [("bigint", 1, 1, 1, 9223372036854775807, 1, False)]
        if "pg_get_functiondef" in sql:
            return [
                (f"CREATE FUNCTION public.add_order(n integer)\n AS $$ {i} $$\n",) for i in range(2)
            ]
        raise AssertionError(f"the fake PostgreSQL does not know this query: {sql}")


@dataclass(frozen=True)
class PgType:
    """One of psycopg.postgres.types: a builtin type's oid and its array's."""

    name: str
    oid: int
    array_oid: int


PG_TYPES = [
    PgType("bool", 16, 1000), PgType("int4", 23, 1007), PgType("numeric", 1700, 1231),
    PgType("text", 25, 1009), PgType("json", 114, 199), PgType("uuid", 2950, 2951),
    PgType("interval", 1186, 1187),
]  # fmt: skip


class TextLoader:
    """psycopg.types.string.TextLoader: a value loaded as its text."""


@dataclass(frozen=True)
class PgColumn:
    """A column as psycopg describes it (cursor.description)."""

    name: str
    type_code: int
    precision: int | None = None
    scale: int | None = None


class PgAdapters:
    def __init__(self) -> None:
        self.loaders: dict[int, type] = {}

    def register_loader(self, oid: int, loader: type) -> None:
        self.loaders[oid] = loader


class PgServerCursor:
    """A named cursor: psycopg declares it (DECLARE name CURSOR FOR sql) when executed, and
    closes it (CLOSE name) when closed. Like PostgreSQL, it runs one query only, and only in a
    transaction."""

    def __init__(self, conn: PgConnection, name: str) -> None:
        self.conn = conn
        self.name = name
        self.itersize = 100
        self.adapters = PgAdapters()
        self.description: list[PgColumn] | None = None
        self.pgresult: PgRows | None = None
        self.closed = False
        self._rows: list[tuple[Any, ...]] = []
        self._ran: Ran | None = None

    def __enter__(self) -> PgServerCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def execute(self, sql: str, params: Mapping[str, Any] | None = None) -> PgServerCursor:
        conn, server = self.conn, self.conn.server
        assert conn.in_transaction, "a server cursor is declared in a transaction"
        conn.queries.append((f"DECLARE {self.name} CURSOR FOR {sql}", params))
        for words, error in server.fail.items():
            if words in sql:
                if isinstance(error, PgError) and error.word is not None:
                    at = sent(self.name, sql, params).rindex(error.word)
                    error.diag.statement_position = str(at + 1)
                raise error
        if sql not in server.queries:  # the engine's own
            self._rows = server.answer(sql, params or {})
            return self
        result = server.queries[sql]
        self._ran = Ran(sql, dict(params or {}), options={
            "read_only": conn.transactions[-1] == "BEGIN READ ONLY",
            "loaders": dict(self.adapters.loaders),
            "itersize": self.itersize,
        })  # fmt: skip
        server.ran.append(self._ran)
        self.description, self._rows = list(result.description), list(result.rows)
        return self

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        if self._ran is not None:
            self._ran.fetches.append(size)
            if error := self.conn.server.fail.get(f"fetch:{self._ran.sql}"):
                raise error
        taken, self._rows = self._rows[:size], self._rows[size:]
        self.pgresult = PgRows([c.type_code for c in self.description or ()], taken)
        loader = PgLoader()
        return [tuple(None if v is None else loader.load(v) for v in row) for row in taken]

    def close(self) -> None:
        self.closed = True
        if self._ran is not None:
            self._ran.closed, self._ran.rows_left = True, len(self._rows)


class PgCursor:
    def __init__(self, conn: PgConnection) -> None:
        self.conn = conn
        self.closed = False
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> PgCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def execute(self, sql: str, params: Mapping[str, Any] | None = None) -> PgCursor:
        self.conn.queries.append((sql, params))
        self._rows = self.conn.server.answer(sql, params or {})
        return self

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def close(self) -> None:
        self.closed = True


class PgConnection:
    def __init__(self, server: PgServer) -> None:
        self.server = server
        self.closed = False
        self.queries: list[tuple[str, Mapping[str, Any] | None]] = []
        self.cursors: list[Any] = []  # every cursor opened, to check each closed
        self.read_only = False
        self.in_transaction = False
        self.transactions: list[str] = []  # BEGIN ..., then COMMIT or ROLLBACK

    def cursor(self, name: str | None = None) -> Any:
        cur = PgCursor(self) if name is None else PgServerCursor(self, name)
        self.cursors.append(cur)
        return cur

    def set_read_only(self, value: bool) -> None:
        self.read_only = value

    @contextlib.contextmanager
    def transaction(self, force_rollback: bool = False) -> Iterator[None]:
        """As psycopg's on an autocommit connection: BEGIN (READ ONLY when `read_only`),
        COMMIT when the block ends (ROLLBACK with `force_rollback`), ROLLBACK when it raises
        (a closed generator too)."""
        self.transactions.append("BEGIN READ ONLY" if self.read_only else "BEGIN")
        self.in_transaction = True
        try:
            yield
        except BaseException:
            self.transactions.append("ROLLBACK")
            raise
        else:
            self.transactions.append("ROLLBACK" if force_rollback else "COMMIT")
        finally:
            self.in_transaction = False

    def execute(self, sql: str, params: Mapping[str, Any] | None = None) -> PgCursor:
        """As psycopg's: a cursor of its own, executed and handed back open, even when its
        query fails (psycopg leaves it to the caller, or to the garbage collector)."""
        return self.cursor().execute(sql, params)

    def close(self) -> None:
        self.closed = True
