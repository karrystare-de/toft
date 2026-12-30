"""The `postgres` engine: psycopg 3, imported when a profile connects.

It reads `pg_catalog`, which lists every object of the database whatever the login may
read, and builds DDL from it (PostgreSQL has no GET_DDL): a table's columns, constraints
and indexes, a view's query, a sequence's options, a function's own definition. Each session
is opened read-only (`default_transaction_read_only=on`): nothing here writes.

The caller's query (`query`) needs more, as any statement can turn that setting off (`SET
default_transaction_read_only = off`, `BEGIN READ WRITE`). It runs only as the query of a
server-side cursor, `DECLARE <name> CURSOR FOR <sql>`, inside `BEGIN READ ONLY`, which
psycopg sends by the extended query protocol. So the server itself refuses a write: DECLARE
takes one SELECT or VALUES, never SET, RESET, BEGIN, COMMIT or a WITH that changes data; the
extended protocol runs one statement, so nothing `;`-joined follows it; and the read-only
transaction refuses a write by any function the query calls, and `transaction_read_only`
can't be turned off once it runs. The transaction ends in ROLLBACK, so a `pg_notify()` the
query sent is never delivered. A superuser login is refused first (SUPERUSER_LOGIN): it may
write past all of this. What none of these stops is a function the login may call that
writes through another connection (dblink) or outside the database, and an advisory lock a
query takes, held until the call ends: only a role that may only read stops those. The
cursor fetches `itersize` rows at a time, no more than the call reads first.

Each column's Arrow type comes from its type's oid before a row is read: integers keep their
width, numeric(p,s) is a decimal and numeric with no scale a decimal at `number_scale`
places (UNCONSTRAINED_NUMBER), timestamptz is UTC, date, time, bool and bytea map directly,
and every other type (json, uuid, arrays, enums, ...) is read as PostgreSQL's own text of it.
A date that Python has not (`infinity`, a day before the year 1) fails, by its column (`_unread`).

A job is ended with the call it is for, and tells the server nothing. So the server is asked to
look, while a query runs, whether its caller is still there (`_LOOKS_EVERY`).

A text PostgreSQL cannot read is told by its line and its word (`_FAULTS`, `_place`), from the
position the server gives in what psycopg sent it.

Ported from debox (dc3289409f21, src/debox/modules/database/types/postgres/): the settings,
the error codes (errors.py), the catalog queries (catalog.py) and the type policy of extracts
(extract.py).
"""

from __future__ import annotations

import contextlib
import re
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.sql_text import (
    NO_COLUMN,
    NO_FUNCTION,
    NO_TABLE,
    NOT_GROUPED,
    NOT_READ,
    OTHER_TYPES,
    POSTGRES,
    TWO_COLUMNS,
    Fault,
    name_at,
    psycopg_at,
)
from toft_db import rows as arrow
from toft_db import settings as profile_settings
from toft_db.configs import PostgresConfig
from toft_db.engines import (
    TABLES_AT_ONCE,
    Access,
    DbObject,
    Login,
    TableColumn,
    config_of,
    fetch_size,
)
from toft_db.errors import (
    Refusal,
    driver_missing,
    placed_sql,
    refused,
    superuser_login,
    superuser_warning,
    wrong_sql,
)

if TYPE_CHECKING:
    import pyarrow as pa

# SQLSTATE -> what kind of refusal it is, and the engine's words for it
_CODES: dict[str, tuple[Refusal, str]] = {
    "28P01": (Refusal.LOGIN, "the user name or password was rejected"),
    "28000": (Refusal.LOGIN, "the login was refused (an unknown role, or a pg_hba.conf rule)"),
    "42501": (Refusal.PERMISSION, "insufficient privileges"),
    "42P01": (Refusal.PERMISSION, "the table or view does not exist or is not visible"),
    "3F000": (Refusal.PERMISSION, "the schema does not exist or is not visible"),
    "3D000": (Refusal.SETTINGS, "the database does not exist"),
    "57014": (Refusal.TIMEOUT, "the statement took longer than statement_timeout_ms"),
    "08006": (Refusal.NETWORK, "the connection to the server was lost"),
    "25001": (Refusal.READ_ONLY, "it tried to change the read-only transaction it runs in"),
    "25006": (Refusal.READ_ONLY, "it tried to write in a read-only transaction"),
    "57P01": (Refusal.NETWORK, "the server ended the connection"),  # an administrator, or a stop
    "57P02": (Refusal.NETWORK, "the server ended the connection"),
    "57P03": (Refusal.NETWORK, "the server is starting or stopping"),
    "53300": (Refusal.NETWORK, "the server has no connection left to give"),
    "22012": (Refusal.VALUE, "a division by zero"),
    "22P02": (Refusal.VALUE, "a text that is not of the type it is cast to"),
    "22003": (Refusal.VALUE, "a number too large for its type"),
    "22007": (Refusal.VALUE, "a text that is no date or time as it is cast"),
    "22008": (Refusal.VALUE, "a date or a time that there is not"),
    "21000": (Refusal.VALUE, "a subquery in the place of one value gave several rows"),
}
# what is wrong with a caller's SQL, by its SQLSTATE
_FAULTS: dict[str, Fault] = {
    "42703": NO_COLUMN,
    "42P01": NO_TABLE,
    "3F000": replace(NO_TABLE, why="there is no such schema"),
    "42883": NO_FUNCTION,  # an operator between two types too
    "42601": NOT_READ,
    "42702": TWO_COLUMNS,
    "42803": NOT_GROUPED,  # an aggregate in WHERE too
    "42804": OTHER_TYPES,
}
# the builtin types' oids read as an Arrow type of their own; every other is read as text
_NUMERIC = 1700
_TEXT_OIDS = frozenset({18, 19, 25, 1042, 1043})  # char, name, text, bpchar, varchar
# A failure to connect has no SQLSTATE on psycopg's error: libpq's words say which it is.
# The server's refusals carry its SQLSTATE in their words, so it is named; they come first,
# as one may name SSL (`no pg_hba.conf entry ..., SSL off`).
_SERVER_WORDS = tuple(
    (re.compile(pattern), code)
    for pattern, code in (
        (r"password authentication failed|no password supplied", "28P01"),
        (r'role ".*" does not exist|no pg_hba\.conf entry', "28000"),
        (r'database ".*" does not exist', "3D000"),
        (r"permission denied for database", "42501"),
    )
)
# a failure on this side, which no SQLSTATE names (first match wins)
_CLIENT_WORDS = tuple(
    (re.compile(pattern), kind, why)
    for pattern, kind, why in (
        (r"gssapi|\bgss\b|sspi", Refusal.KERBEROS, "the Kerberos (GSSAPI) login failed"),
        (r"\bssl\b|certificate", Refusal.ENCRYPTION, "the SSL handshake failed"),
        (
            r"could not receive data|server closed the connection",
            Refusal.NETWORK,
            "the connection to the server was lost",
        ),
        (
            r"timeout expired|connection refused|could not translate host name"
            r"|failed to resolve host|could not connect|connection to server",
            Refusal.NETWORK,
            "the client could not connect to the server",
        ),
    )
)
# whether the login is a superuser, which a read-only transaction does not hold back
_SUPERUSER = "SELECT r.rolsuper FROM pg_roles r WHERE r.rolname = session_user"
# How often the server looks, as it works on a query, whether its caller is still there. Else one
# whose job was ended (Ctrl-C, a closed window) goes on until it has a row to send. A server older
# than PostgreSQL 14, or on Windows, has no such setting: it refuses this, and does without
_LOOKS_EVERY = "SET client_connection_check_interval = '2s'"
_USER_SCHEMAS = "n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'"
_RELATIONS = {"r": "table", "p": "table", "v": "view", "m": "materialized view", "S": "sequence"}
_ROUTINES = {"f": "function", "p": "procedure"}
_WITH_COLUMNS = ("table", "view", "materialized view")
# a role's attributes, and what each lets the login do
_ATTRIBUTES = (
    ("rolsuper", "SUPERUSER", "do anything (superuser)"),
    ("rolcreatedb", "CREATEDB", "create databases"),
    ("rolcreaterole", "CREATEROLE", "create roles"),
    ("rolreplication", "REPLICATION", "replicate"),
    ("rolbypassrls", "BYPASSRLS", "bypass row security"),
)


@contextlib.contextmanager
def opened(login: Login) -> Iterator[PostgresDatabase]:
    """Connect with `login`, read-only; the connection closes however the block ends. A
    refusal is the error for its SQLSTATE (LOGIN_FAILED for a refused login), never the
    driver's message."""
    psycopg = _driver()
    settings = profile_settings.postgres(login.profile, login.settings)
    password = profile_settings.secret_of(login.profile, login.secret)
    config = config_of(login, PostgresConfig)
    options = ["-c default_transaction_read_only=on"]
    if config.statement_timeout_ms is not None:
        options.append(f"-c statement_timeout={config.statement_timeout_ms}")
    try:
        conn = psycopg.connect(
            host=settings.host,
            port=settings.port,
            dbname=settings.database,
            user=settings.user,
            password=password,
            connect_timeout=profile_settings.CONNECT_TIMEOUT_S,
            application_name="toft",
            options=" ".join(options),
            autocommit=True,
        )
    except psycopg.Error as exc:
        raise _refused(login.profile, exc) from None
    try:
        with contextlib.suppress(psycopg.Error), conn.cursor() as cur:
            cur.execute(_LOOKS_EVERY)
        yield PostgresDatabase(conn, config, login.profile)
    except psycopg.Error as exc:
        raise _refused(login.profile, exc) from None
    finally:
        with contextlib.suppress(psycopg.Error):
            conn.close()


class PostgresDatabase:
    """An open PostgreSQL connection, as the db operations ask of it."""

    def __init__(self, conn: Any, config: PostgresConfig, profile: str) -> None:
        self._conn = conn
        self._config = config
        self._profile = profile

    def _rows(self, sql: str, params: dict[str, Any] | None = None) -> list[tuple[Any, ...]]:
        # a cursor of its own, closed however the query ends: connection.execute hands its
        # cursor back open, and leaves it so when the query fails
        with self._conn.cursor() as cur:
            cur.execute(sql, params or None)
            return list(cur.fetchall())

    def access(self) -> Access:
        self._rows("SELECT 1")  # the one trivial call
        ((server, user, schema, *attributes, create),) = self._rows(
            "SELECT current_setting('server_version'), current_user, current_schema(), "
            + ", ".join(f"r.{a}" for a, _, _ in _ATTRIBUTES)
            + ", has_schema_privilege(current_schema(), 'CREATE') "
            "FROM pg_roles r WHERE r.rolname = current_user"
        )
        roles = tuple(
            r
            for (r,) in self._rows(
                "SELECT b.rolname FROM pg_roles b WHERE b.rolname <> current_user "
                "AND pg_has_role(current_user, b.oid, 'member') ORDER BY b.rolname"
            )
        )
        held = [(f, w) for (_, f, w), on in zip(_ATTRIBUTES, attributes, strict=True) if on]
        may = ["connect", *(word for _, word in held)]
        if create and schema:
            may.append(f"create in schema {schema}")
        if "pg_read_all_data" in roles:
            may.append("read any table")
        privileges = tuple(flag for flag, _ in held)
        warned = (superuser_warning(self._profile),) if "SUPERUSER" in privileges else ()
        return Access(server, user, schema, tuple(may), roles, privileges, warned)

    def fold(self, name: str) -> str:
        return name.lower()

    def query(
        self,
        sql: str,
        binds: Mapping[str, Any],
        warnings: list[Issue],
        first: int | None = None,
    ) -> Iterator[pa.RecordBatch]:
        size = fetch_size(self._config.itersize, first)
        ((superuser,),) = self._rows(_SUPERUSER)
        if superuser:
            raise superuser_login(self._profile)
        conn = self._conn
        conn.set_read_only(True)  # the transaction psycopg begins is BEGIN READ ONLY
        # rolled back however it ends: what the query sent (pg_notify) is never delivered
        with (
            conn.transaction(force_rollback=True),
            conn.cursor(name=f"toft_{uuid.uuid4().hex}") as cur,
        ):
            _as_text(cur)
            cur.itersize = size
            try:
                cur.execute(sql, dict(binds) or None)  # DECLARE ... CURSOR FOR, one statement
            except _driver().Error as exc:
                at = _place(exc, sql, cursor_text(cur.name), with_binds=bool(binds))
                raise _refused_sql(self._profile, exc, sql, at) from None
            scale = self._config.number_scale
            columns = [_column(d, scale, warnings) for d in cur.description or ()]
            yield arrow.columns_batch(columns, sql, POSTGRES)
            while fetched := _fetched(cur, size):
                yield arrow.batch_of(fetched, columns)
        # closing it early leaves the block too: psycopg closes the cursor and rolls back

    def default_schema(self) -> str:
        ((schema,),) = self._rows("SELECT current_schema()")
        return str(schema)

    def schemas(self) -> list[str]:
        sql = f"SELECT n.nspname FROM pg_namespace n WHERE {_USER_SCHEMAS} ORDER BY 1"
        return [s for (s,) in self._rows(sql)]

    def objects(self, schema: str | None) -> list[DbObject]:
        where, params = _USER_SCHEMAS, {}
        if schema is not None:
            where, params = "n.nspname = %(schema)s", {"schema": schema}
        relations = self._rows(
            "SELECT n.nspname, c.relname, c.relkind FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            f"WHERE c.relkind IN ('r', 'p', 'v', 'm', 'S') AND NOT c.relispartition AND {where}",
            params,
        )
        routines = self._rows(
            "SELECT n.nspname, p.proname, p.prokind FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace "
            f"WHERE p.prokind IN ('f', 'p') AND {where} "
            # an extension's functions are the extension's, not the schema's
            "AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass "
            "AND d.objid = p.oid AND d.deptype = 'e')",
            params,
        )
        found = {DbObject(s, n, _RELATIONS[k]) for s, n, k in relations}
        found |= {DbObject(s, n, _ROUTINES[k]) for s, n, k in routines}  # once per overload
        return sorted(found, key=lambda o: (o.schema, o.name, o.type))

    def tables(self, own: str) -> Iterator[list[DbObject]]:
        kinds = ", ".join(f"'{k}'" for k, t in _RELATIONS.items() if t in _WITH_COLUMNS)
        # a cursor of the server's, as `query`'s: psycopg's own would hold every row at once
        with (
            self._conn.transaction(force_rollback=True),
            self._conn.cursor(name=f"toft_{uuid.uuid4().hex}") as cur,
        ):
            cur.itersize = TABLES_AT_ONCE
            cur.execute(
                "SELECT n.nspname, c.relname, c.relkind FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                f"WHERE c.relkind IN ({kinds}) AND NOT c.relispartition AND {_USER_SCHEMAS} "
                "ORDER BY n.nspname <> %(own)s, n.nspname, c.relname",
                {"own": own},
            )
            while rows := cur.fetchmany(TABLES_AT_ONCE):
                yield [DbObject(s, n, _RELATIONS[k]) for s, n, k in rows]

    def columns(self, obj: DbObject) -> list[TableColumn]:
        if obj.type not in _WITH_COLUMNS:
            return []
        rows = self._rows(
            "SELECT a.attnum, a.attname, format_type(a.atttypid, a.atttypmod), "
            "NOT a.attnotnull, pg_get_expr(d.adbin, d.adrelid) FROM pg_attribute a "
            "JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
            "LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
            "WHERE n.nspname = %(schema)s AND c.relname = %(name)s AND a.attnum > 0 "
            "AND NOT a.attisdropped ORDER BY a.attnum",
            {"schema": obj.schema, "name": obj.name},
        )
        return [
            TableColumn(int(p), n, kind, bool(null), default) for p, n, kind, null, default in rows
        ]

    def ddl(self, obj: DbObject) -> str:
        if obj.type in _ROUTINES.values():
            return self._routine(obj)
        named = {"schema": obj.schema, "name": obj.name}
        ((oid, kind, qualified),) = self._rows(
            "SELECT c.oid, c.relkind, quote_ident(n.nspname) || '.' || quote_ident(c.relname) "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %(schema)s AND c.relname = %(name)s",
            named,
        )
        if kind in ("v", "m"):
            ((query,),) = self._rows("SELECT pg_get_viewdef(%(oid)s::oid, true)", {"oid": oid})
            what = "VIEW" if kind == "v" else "MATERIALIZED VIEW"
            return f"CREATE {what} {qualified} AS\n{_ended(query)}"
        if kind == "S":
            return self._sequence(oid, qualified)
        return self._table(oid, kind, qualified)

    def _table(self, oid: int, kind: str, qualified: str) -> str:
        at = {"oid": oid}
        columns = self._rows(
            "SELECT quote_ident(a.attname), format_type(a.atttypid, a.atttypmod), a.attnotnull, "
            "pg_get_expr(d.adbin, d.adrelid) FROM pg_attribute a LEFT JOIN pg_attrdef d "
            "ON d.adrelid = a.attrelid AND d.adnum = a.attnum WHERE a.attrelid = %(oid)s::oid "
            "AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum",
            at,
        )
        lines = [
            f"{name} {kind_}{' NOT NULL' if not_null else ''}"
            + (f" DEFAULT {default}" if default is not None else "")
            for name, kind_, not_null, default in columns
        ]
        lines += [
            f"CONSTRAINT {name} {definition}"
            for name, definition in self._rows(
                "SELECT quote_ident(conname), pg_get_constraintdef(oid, true) FROM pg_constraint "
                "WHERE conrelid = %(oid)s::oid AND contype IN ('p', 'u', 'f', 'c', 'x') "
                "ORDER BY contype = 'f', conname",
                at,
            )
        ]
        body = ",\n".join(f"    {line}" for line in lines)
        text = f"CREATE TABLE {qualified} (\n{body}\n)"
        if kind == "p":
            ((key,),) = self._rows("SELECT pg_get_partkeydef(%(oid)s::oid)", at)
            text += f" PARTITION BY {key}"
        indexes = self._rows(
            "SELECT pg_get_indexdef(i.indexrelid) FROM pg_index i WHERE i.indrelid = %(oid)s::oid "
            "AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conindid = i.indexrelid) "
            "ORDER BY i.indexrelid",
            at,
        )
        return "".join([f"{text};\n", *(f"{index};\n" for (index,) in indexes)])

    def _sequence(self, oid: int, qualified: str) -> str:
        ((kind, start, step, least, most, cache, cycle),) = self._rows(
            "SELECT format_type(seqtypid, NULL), seqstart, seqincrement, seqmin, seqmax, "
            "seqcache, seqcycle FROM pg_sequence WHERE seqrelid = %(oid)s::oid",
            {"oid": oid},
        )
        return (
            f"CREATE SEQUENCE {qualified} AS {kind} INCREMENT BY {step} MINVALUE {least} "
            f"MAXVALUE {most} START WITH {start} CACHE {cache}{'' if cycle else ' NO'} CYCLE;\n"
        )

    def _routine(self, obj: DbObject) -> str:
        texts = self._rows(
            "SELECT pg_get_functiondef(p.oid) FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = %(schema)s AND p.proname = %(name)s AND p.prokind = %(kind)s "
            "ORDER BY p.oid",
            {
                "schema": obj.schema,
                "name": obj.name,
                "kind": "f" if obj.type == "function" else "p",
            },
        )
        return "".join(_ended(text) for (text,) in texts)  # every overload


def _arrow_types() -> dict[int, Any]:
    import pyarrow as pa

    return {
        16: pa.bool_(),
        17: pa.large_binary(),
        20: pa.int64(),
        21: pa.int16(),
        23: pa.int32(),
        26: pa.int64(),  # oid
        700: pa.float32(),
        701: pa.float64(),
        1082: pa.date32(),
        1083: pa.time64("us"),
        1114: pa.timestamp("us"),
        1184: pa.timestamp("us", tz="UTC"),
    }


def _column(d: Any, scale: int, warnings: list[Issue]) -> arrow.ResultColumn:
    """The Arrow column of a server cursor's described column `d` (name, type oid, numeric
    precision and scale)."""
    import pyarrow as pa

    if d.type_code == _NUMERIC:
        if d.precision is None:
            warnings.append(arrow.unconstrained(d.name, scale))
            return arrow.ResultColumn(d.name, pa.decimal128(38, scale))
        return arrow.ResultColumn(d.name, arrow.decimal_type(d.precision, d.scale or 0))
    return arrow.ResultColumn(d.name, _arrow_types().get(d.type_code, pa.large_string()))


def _as_text(cur: Any) -> None:
    """Load every builtin type that has no Arrow type of its own as PostgreSQL's text of it
    (json, uuid, interval, arrays), not as the Python object psycopg would make; a type
    psycopg does not know (an enum, a domain) is text already."""
    from psycopg.postgres import types
    from psycopg.types.string import TextLoader

    own = {*_arrow_types(), _NUMERIC, *_TEXT_OIDS}
    for info in types:
        for oid in (info.oid, info.array_oid):
            if oid and oid not in own:
                cur.adapters.register_loader(oid, TextLoader)


def _fetched(cur: Any, size: int) -> list[tuple[Any, ...]]:
    """The next rows of the server cursor `cur`, `size` at most."""
    try:
        return list(cur.fetchmany(size))
    except _driver().DataError as exc:
        if exc.sqlstate is not None:  # the server's own word on a value
            raise
        raise arrow.no_such_moment(_unread(cur)) from None


def _unread(cur: Any) -> list[str]:
    """The columns of the rows that `cur` fetched last that hold a value psycopg can't read. Its
    error names none, so each value is read once more by itself."""
    from psycopg.adapt import Transformer

    rows, types = cur.pgresult, Transformer(cur)

    def fails(column: int) -> bool:
        loader = types.get_loader(rows.ftype(column), rows.fformat(column))
        values = (rows.get_value(row, column) for row in range(rows.ntuples))
        try:
            for value in values:
                if value is not None:
                    loader.load(value)
        except _driver().DataError:
            return True
        return False

    return [d.name for column, d in enumerate(cur.description or ()) if fails(column)]


def _ended(text: str) -> str:
    """`text` as one statement ending with `;` and a new line."""
    return text.strip().rstrip(";").rstrip() + ";\n"


def sqlstate(exc: BaseException) -> str | None:
    """The error's SQLSTATE; for a failure to connect, which has none on the error, the
    server's own that its words name. Only libpq's words are read, and its message goes no
    further. None for a failure on this side (`_CLIENT_WORDS`)."""
    code = getattr(exc, "sqlstate", None)
    if code:
        return str(code)
    text = str(exc).lower()
    return next((code for pattern, code in _SERVER_WORDS if pattern.search(text)), None)


def _refused(profile: str, exc: BaseException) -> Exception:
    code = sqlstate(exc)
    said = f"SQLSTATE {code}" if code else None
    if code in _CODES:
        kind, why = _CODES[code]
        return refused(kind, profile, said, why)
    if code and code.startswith("08"):
        return refused(Refusal.NETWORK, profile, said, "the connection failed")
    if code is None:
        text = str(exc).lower()
        for pattern, kind, why in _CLIENT_WORDS:
            if pattern.search(text):
                return refused(kind, profile, None, why)
    return refused(Refusal.OTHER, profile, said, "the call failed")


def _refused_sql(profile: str, exc: BaseException, sql: str, at: int | None) -> Exception:
    """What a refusal of the caller's `sql` is told as, about its letter `at` when the server
    gave a place."""
    code = sqlstate(exc) or ""
    fault = _FAULTS.get(code)
    if fault is None:
        return placed_sql(_refused(profile, exc), sql, POSTGRES, at)
    if fault is NO_FUNCTION and at is not None:
        there = name_at(sql, POSTGRES, at)
        fault = fault if there and there.called else OTHER_TYPES
    return wrong_sql(sql, POSTGRES, profile, fault, at, f"SQLSTATE {code}")


def cursor_text(name: str) -> str:
    """What psycopg sends before the text of a query that the cursor `name` runs."""
    return f'DECLARE "{name}" CURSOR FOR '


def _place(exc: BaseException, sql: str, before: str, *, with_binds: bool) -> int | None:
    """The letter of `sql`, from 0, that an error is about. The server counts letters from 1, in
    what it was sent: `before`, then the text with `$1` for its first bind."""
    position = getattr(getattr(exc, "diag", None), "statement_position", None)
    if position is None or not str(position).isdigit():
        return None
    at = int(position) - 1 - len(before)
    if at < 0:
        return None
    return psycopg_at(sql, at) if with_binds else at


def _driver() -> Any:
    try:
        import psycopg
    except ImportError:
        raise driver_missing(POSTGRES, "psycopg") from None
    return psycopg
