"""Fake drivers for the db plugin's tests: `oracledb` and `psycopg` as modules that answer the
engine's queries from a server's state in memory. A test installs one in `sys.modules`; the
job runs inline in the test's process, so the engine's lazy `import oracledb` gets the fake.

A fake answers by the words of each query (`FROM all_objects`, `pg_get_viewdef`), as the
engines write them, and records what it was asked: every login's params, each cursor's
`arraysize` and `prefetchrows`, the connection's `call_timeout`, and that each connection
and each cursor was closed.
`fail` makes each query holding its words raise the error given, with any text a test
plants in it (a password, a dsn), as a real driver's message may hold one."""

from __future__ import annotations

import types
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

# -- Oracle ---------------------------------------------------------------------------------


class OracleError(Exception):
    """oracledb.Error: its message holds the code, `ORA-01017: ...`."""


class OracleDatabaseError(OracleError):
    pass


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

    def module(self) -> types.ModuleType:
        fake = types.ModuleType("oracledb")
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
        if "SESSION_USER" in sql:
            return [(self.user, self.schema)]
        if "CURRENT_SCHEMA" in sql:
            return [(self.schema,)]
        if "FROM session_roles" in sql:
            return [(r,) for r in sorted(self.roles)]
        if "FROM session_privs" in sql:
            return [(p,) for p in sorted(self.privileges)]
        if "FROM all_objects" in sql:
            owner = binds.get("owner")
            found = [o for o in self.objects if owner is None or o[0] == owner]
            return sorted(found)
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

    def cursor(self) -> OracleCursor:
        cur = OracleCursor(self)
        self.cursors.append(cur)
        return cur

    def close(self) -> None:
        self.closed = True


class OracleCursor:
    def __init__(self, conn: OracleConnection) -> None:
        self.conn = conn
        self.arraysize = 100
        self.prefetchrows = 2
        self.closed = False
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> OracleCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.closed = True

    def callproc(self, name: str, args: list[Any]) -> None:
        self.conn.calls.append((name, args))

    def execute(self, sql: str, binds: Mapping[str, Any] | None = None) -> None:
        self.conn.server.cursors.append(
            {
                "arraysize": self.arraysize,
                "prefetchrows": self.prefetchrows,
                "call_timeout": self.conn.call_timeout,
                "sql": sql,
            }
        )
        self._rows = self.conn.server.answer(sql, binds or {})

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


# -- PostgreSQL -----------------------------------------------------------------------------


class PgError(Exception):
    """psycopg.Error, with the server's `sqlstate` (None for a failure to connect)."""

    def __init__(self, message: str, sqlstate: str | None = None) -> None:
        super().__init__(message)
        self.sqlstate = sqlstate


class PgOperationalError(PgError):
    pass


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

    def module(self) -> types.ModuleType:
        fake = types.ModuleType("psycopg")
        fake.Error = PgError  # type: ignore[attr-defined]
        fake.OperationalError = PgOperationalError  # type: ignore[attr-defined]
        fake.connect = self.connect  # type: ignore[attr-defined]
        return fake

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
            return [r for r in self.relations if schema is None or r[0] == schema]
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
        self.cursors: list[PgCursor] = []  # every cursor opened, to check each closed

    def cursor(self) -> PgCursor:
        cur = PgCursor(self)
        self.cursors.append(cur)
        return cur

    def execute(self, sql: str, params: Mapping[str, Any] | None = None) -> PgCursor:
        """As psycopg's: a cursor of its own, executed and handed back open, even when its
        query fails (psycopg leaves it to the caller, or to the garbage collector)."""
        return self.cursor().execute(sql, params)

    def close(self) -> None:
        self.closed = True
