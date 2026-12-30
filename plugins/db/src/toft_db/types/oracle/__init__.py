"""The `oracle` engine: python-oracledb in thin mode, imported when a profile connects.

It reads the `ALL_*` dictionary views, so a login sees what it owns or was granted, and
DBMS_METADATA for DDL (another schema's DDL needs SELECT_CATALOG_ROLE). Nothing here writes.

The caller's query (`query`) runs in `SET TRANSACTION READ ONLY`, which refuses DML and
SELECT ... FOR UPDATE (ORA-01456), and ends in a rollback. Main has screened the text
(`toft_db.queries`): it refused SQL that is no query, PL/SQL declared in it (WITH FUNCTION at
any depth, the WITH_PLSQL hint) and NEXTVAL. A cursor runs one statement, so no `;`-joined
or PL/SQL block follows; Oracle refuses a change a function makes from inside a query
(ORA-14551 for DML, ORA-14552 for DDL or a commit). What none of these stops is a stored
function the login may call that writes in a transaction of its own (PRAGMA
AUTONOMOUS_TRANSACTION): only a login granted READ on what it reads, and EXECUTE on nothing
that writes, stops that. A read-only transaction can't read a table created or altered in
the last few seconds (ORA-01466): that is TABLE_JUST_CHANGED, and a second try reads it.

Each column's Arrow type comes from the cursor's description before a row is fetched: NUMBER(p,s)
is a decimal, NUMBER(p) up to 18 digits an int64, a NUMBER with no scale a decimal at
`number_scale` places (UNCONSTRAINED_NUMBER), DATE and TIMESTAMP timestamps, text and LOBs
text or bytes; numbers are fetched as decimals, so none is rounded through a float.

A text Oracle cannot read is told by its line and its word (`_FAULTS`, `_place`), from the
offset its parser gives.

Ported from debox (dc3289409f21, src/debox/modules/database/types/oracle/): the error codes
(errors.py), the type spelling (catalog.py), the identity and privileges (connection_test.py,
permissions.py), DBMS_METADATA's types (ddl.py) and the type policy of extracts (extract.py).
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sql_text import (
    MISPLACED,
    NO_BRACKET,
    NO_COLUMN,
    NO_TABLE,
    NOT_GROUPED,
    NOT_READ,
    ORACLE,
    OTHER_TYPES,
    OTHER_VALUES,
    TOO_SHORT,
    TWO_COLUMNS,
    Fault,
    letters_in,
    starts_at,
    without_end,
)
from toft_db import rows as arrow
from toft_db import settings as profile_settings
from toft_db.configs import OracleConfig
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
    read_only_sql,
    refused,
    wrong_sql,
)

if TYPE_CHECKING:
    import pyarrow as pa

_CODE = re.compile(r"\b(ORA|DPY|TNS)-(\d+)")
# a database's code -> what kind of refusal it is, and the engine's words for it
_CODES: dict[str, tuple[Refusal, str]] = {
    "ORA-01017": (Refusal.LOGIN, "the user name or password was rejected"),
    "ORA-28000": (Refusal.LOGIN, "the account is locked"),
    "ORA-28001": (Refusal.LOGIN, "the password has expired"),
    "ORA-01005": (Refusal.LOGIN, "no password was given"),
    "DPY-4001": (Refusal.LOGIN, "no password was given"),
    "ORA-01045": (Refusal.LOGIN, "the account may not log in (it lacks CREATE SESSION)"),
    "ORA-01031": (Refusal.PERMISSION, "insufficient privileges"),
    "ORA-00942": (Refusal.PERMISSION, "the table or view does not exist or is not visible"),
    "ORA-04043": (Refusal.PERMISSION, "the object does not exist or is not visible"),
    "ORA-31603": (
        Refusal.PERMISSION,
        "DBMS_METADATA cannot see the object; another schema's DDL needs SELECT_CATALOG_ROLE",
    ),
    "ORA-12514": (Refusal.SETTINGS, "the listener does not know the service"),
    "ORA-12505": (Refusal.SETTINGS, "the listener does not know the SID"),
    "ORA-12154": (Refusal.SETTINGS, "the connect identifier could not be resolved"),
    "DPY-4027": (Refusal.SETTINGS, "the connect identifier could not be resolved"),
    "DPY-4026": (Refusal.SETTINGS, "no tnsnames.ora file was found"),
    "DPY-6001": (Refusal.SETTINGS, "the listener does not know the service"),
    "ORA-12541": (Refusal.NETWORK, "no listener runs at the host and port"),
    "ORA-12543": (Refusal.NETWORK, "the host is unreachable"),
    "ORA-12170": (Refusal.NETWORK, "the connection timed out"),
    "DPY-6005": (Refusal.NETWORK, "the client could not connect"),
    "DPY-6000": (Refusal.NETWORK, "the listener refused the connection"),
    "DPY-4011": (Refusal.NETWORK, "the database or the network closed the connection"),
    "DPY-4024": (Refusal.TIMEOUT, "the call took longer than call_timeout_ms"),
    "ORA-01013": (Refusal.TIMEOUT, "the call was cancelled"),
    "ORA-01456": (Refusal.READ_ONLY, "it tried to write in a read-only transaction"),
    "ORA-01466": (Refusal.CHANGED, "a table's definition changed after the transaction began"),
    "ORA-41900": (Refusal.PERMISSION, "the login lacks the READ privilege on an object"),
    "ORA-14551": (Refusal.READ_ONLY, "a function it called tried to change data in a query"),
    "ORA-14552": (Refusal.READ_ONLY, "a function it called tried DDL or a commit in a query"),
    "ORA-00028": (Refusal.NETWORK, "the server ended the connection"),  # an administrator did
    "ORA-03113": (Refusal.NETWORK, "the server ended the connection"),
    "ORA-01034": (Refusal.NETWORK, "the database is not started"),
    "ORA-00020": (Refusal.NETWORK, "the server has no connection left to give"),
    "ORA-12516": (Refusal.NETWORK, "the server has no connection left to give"),
    "ORA-01476": (Refusal.VALUE, "a division by zero"),
    "ORA-01722": (Refusal.VALUE, "a text that is no number"),
    "ORA-06502": (Refusal.VALUE, "a value that its variable can't hold"),
    "ORA-01426": (Refusal.VALUE, "a number too large"),
    "ORA-01427": (Refusal.VALUE, "a subquery in the place of one value gave several rows"),
    **dict.fromkeys(
        ("ORA-01830", "ORA-01839", "ORA-01840", "ORA-01841", "ORA-01843", "ORA-01847",
         "ORA-01858", "ORA-01861"),
        (Refusal.VALUE, "a text that is no date in the format it is read with"),
    ),
}  # fmt: skip
# what is wrong with a caller's SQL, by the code Oracle's parser gives
_FAULTS: dict[str, Fault] = {
    "ORA-00904": NO_COLUMN,  # a function's name too
    "ORA-00942": replace(
        NO_TABLE,
        why="there is no such table or view, or this login may not see it",
        hint="Look at how it is written, and whether it needs its schema before it. A table of "
        "another schema needs a grant: ask its owner for READ on it.",
    ),
    "ORA-00907": NO_BRACKET,
    "ORA-00906": replace(NO_BRACKET, why="an opening bracket is missing"),
    "ORA-00900": NOT_READ,
    "ORA-00905": replace(NOT_READ, why="a keyword is missing before this"),
    "ORA-00911": NOT_READ,
    "ORA-00920": replace(NOT_READ, why="a comparison is missing before this (=, <, LIKE, IN)"),
    "ORA-00921": TOO_SHORT,
    "ORA-00923": replace(NOT_READ, why="FROM is missing, or stands in the wrong place"),
    "ORA-00933": NOT_READ,
    "ORA-00936": replace(NOT_READ, why="a value or a column is missing before this"),
    "ORA-03048": NOT_READ,  # 23ai's codes for what was ORA-00933
    "ORA-03049": NOT_READ,
    "ORA-03405": NOT_READ,  # the query is over, and more follows: a second statement too
    "ORA-01756": replace(NOT_READ, why="a text in single quotes never ends"),
    "ORA-00918": TWO_COLUMNS,
    "ORA-00979": NOT_GROUPED,
    "ORA-00937": NOT_GROUPED,
    "ORA-00934": MISPLACED,
    "ORA-00909": OTHER_VALUES,
    "ORA-00932": OTHER_TYPES,
}
_PARSER = re.compile(r"ORA-009\d\d")  # the parser's own codes: only its offset is a place
# Oracle describes CAST(x AS NUMBER) and FLOAT with scale -127, and an expression such as
# SUM(x) with no precision or scale at all: both have no declared scale
_NO_SCALE = -127
_SECONDS_DIGITS = 6  # after the second, of a moment that the driver gives
# what makes a text of a type that db does not read
_CAST = "TO_CHAR(x), or CAST(x AS NUMBER)"
_CASTS = {
    "DB_TYPE_JSON": "JSON_SERIALIZE(x RETURNING CLOB)",
    "DB_TYPE_XMLTYPE": "XMLSERIALIZE(CONTENT x AS CLOB)",
    "DB_TYPE_VECTOR": "FROM_VECTOR(x RETURNING CLOB)",
}
# ALL_OBJECTS types `db.list` gives, and the DBMS_METADATA type of each (a package's or a
# type's spec: GET_DDL('PACKAGE') would add the body, which only its owner may see)
_TYPES = {
    "TABLE": "TABLE",
    "VIEW": "VIEW",
    "MATERIALIZED VIEW": "MATERIALIZED_VIEW",
    "SEQUENCE": "SEQUENCE",
    "SYNONYM": "SYNONYM",
    "FUNCTION": "FUNCTION",
    "PROCEDURE": "PROCEDURE",
    "PACKAGE": "PACKAGE_SPEC",
    "TYPE": "TYPE_SPEC",
    "TRIGGER": "TRIGGER",
}
_WITH_COLUMNS = ("table", "view", "materialized view")
# what a login may do, by the privileges (or roles) that grant it
_MAY = (
    ("create table", ("CREATE TABLE", "CREATE ANY TABLE")),
    ("create view", ("CREATE VIEW", "CREATE ANY VIEW")),
    ("create procedure", ("CREATE PROCEDURE", "CREATE ANY PROCEDURE")),
    ("create sequence", ("CREATE SEQUENCE", "CREATE ANY SEQUENCE")),
    ("alter any table", ("ALTER ANY TABLE",)),
    ("read any table", ("SELECT ANY TABLE", "READ ANY TABLE")),
    ("read the dictionary", ("SELECT ANY DICTIONARY", "SELECT_CATALOG_ROLE")),
)
_USER_SCHEMAS = "SELECT username FROM all_users WHERE oracle_maintained = 'N'"
_OBJECTS = (
    "SELECT o.owner, o.object_name, o.object_type FROM all_objects o "
    "WHERE o.object_type IN ({types}) AND o.generated = 'N' AND o.secondary = 'N' "
    "AND o.object_name NOT LIKE 'BIN$%' "
    # a materialized view's container table comes with the view
    "AND NOT (o.object_type = 'TABLE' AND EXISTS (SELECT 1 FROM all_mviews m "
    "WHERE m.owner = o.owner AND m.mview_name = o.object_name)) "
    "AND {owners} ORDER BY {first}o.owner, o.object_name, o.object_type"
)
_OWN_FIRST = "CASE WHEN o.owner = :own THEN 0 ELSE 1 END, "
_COLUMNS = (
    "SELECT column_id, column_name, data_type, data_length, char_length, char_used, "
    "data_precision, data_scale, nullable, data_default FROM all_tab_columns "
    "WHERE owner = :owner AND table_name = :name ORDER BY column_id"
)


@contextlib.contextmanager
def opened(login: Login) -> Iterator[OracleDatabase]:
    """Connect with `login`; the connection closes however the block ends. A refusal is the
    error for its code (LOGIN_FAILED for a refused login), never the driver's message."""
    oracledb = _driver()
    settings = profile_settings.oracle(login.profile, login.settings)
    password = profile_settings.secret_of(login.profile, login.secret)
    config = config_of(login, OracleConfig)
    try:
        conn = oracledb.connect(
            user=settings.user,
            password=password,
            dsn=settings.dsn,
            tcp_connect_timeout=profile_settings.CONNECT_TIMEOUT_S,
        )
    except oracledb.Error as exc:
        raise _refused(login.profile, exc) from None
    try:
        if config.call_timeout_ms is not None:
            conn.call_timeout = config.call_timeout_ms
        yield OracleDatabase(conn, config, login.profile)
    except oracledb.Error as exc:
        raise _refused(login.profile, exc) from None
    finally:
        with contextlib.suppress(oracledb.Error):
            conn.close()


class OracleDatabase:
    """An open Oracle connection, as the db operations ask of it (`toft_db.engines.Database`)."""

    def __init__(self, conn: Any, config: OracleConfig, profile: str) -> None:
        self._conn = conn
        self._config = config
        self._profile = profile

    def _rows(self, sql: str, binds: dict[str, Any] | None = None) -> list[tuple[Any, ...]]:
        with self._conn.cursor() as cur:
            cur.arraysize = self._config.arraysize
            cur.prefetchrows = self._config.prefetchrows
            cur.execute(sql, binds or {})
            return list(cur.fetchall())

    def access(self) -> Access:
        self._rows("SELECT 1 FROM dual")  # the one trivial call
        ((user, schema),) = self._rows(
            "SELECT SYS_CONTEXT('USERENV', 'SESSION_USER'), "
            "SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA') FROM dual"
        )
        roles = tuple(r for (r,) in self._rows("SELECT role FROM session_roles ORDER BY role"))
        privileges = tuple(
            p for (p,) in self._rows("SELECT privilege FROM session_privs ORDER BY privilege")
        )
        held = {*roles, *privileges}
        may = ("connect", *(word for word, grants in _MAY if held.intersection(grants)))
        return Access(self._conn.version, user, schema, may, roles, privileges)

    def fold(self, name: str) -> str:
        return name.upper()

    def default_schema(self) -> str:
        ((schema,),) = self._rows("SELECT SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA') FROM dual")
        return str(schema)

    def schemas(self) -> list[str]:
        return [s for (s,) in self._rows(f"{_USER_SCHEMAS} ORDER BY username")]

    def objects(self, schema: str | None) -> list[DbObject]:
        types = ", ".join(f"'{t}'" for t in _TYPES)
        owners, binds = f"o.owner IN ({_USER_SCHEMAS})", {}
        if schema is not None:
            owners, binds = "o.owner = :owner", {"owner": schema}
        sql = _OBJECTS.format(types=types, owners=owners, first="")
        return [DbObject(o, n, t.lower()) for o, n, t in self._rows(sql, binds)]

    def tables(self, own: str) -> Iterator[list[DbObject]]:
        types = ", ".join(f"'{t.upper()}'" for t in _WITH_COLUMNS)
        owners = f"o.owner IN ({_USER_SCHEMAS})"
        with self._conn.cursor() as cur:
            cur.arraysize = TABLES_AT_ONCE
            cur.prefetchrows = TABLES_AT_ONCE
            cur.execute(_OBJECTS.format(types=types, owners=owners, first=_OWN_FIRST), {"own": own})
            while rows := cur.fetchmany(TABLES_AT_ONCE):
                yield [DbObject(o, n, t.lower()) for o, n, t in rows]

    def columns(self, obj: DbObject) -> list[TableColumn]:
        if obj.type not in _WITH_COLUMNS:
            return []
        rows = self._rows(_COLUMNS, {"owner": obj.schema, "name": obj.name})
        return [
            TableColumn(
                position=int(position),
                name=name,
                type=native_type(data_type, length, char_length, char_used, precision, scale),
                nullable=nullable == "Y",
                default=default.strip() if isinstance(default, str) else None,
            )
            for (position, name, data_type, length, char_length, char_used, precision, scale,
                 nullable, default) in rows
        ]  # fmt: skip

    def query(
        self,
        sql: str,
        binds: Mapping[str, Any],
        warnings: list[Issue],
        first: int | None = None,
    ) -> Iterator[pa.RecordBatch]:
        oracledb = _driver()
        size = fetch_size(self._config.arraysize, first)
        with self._conn.cursor() as begin:  # the transaction's first statement
            begin.execute("SET TRANSACTION READ ONLY")
        cur = self._conn.cursor()
        try:
            cur.arraysize = size
            # the first round trip's rows: one more than the call reads says whether it ends
            cur.prefetchrows = fetch_size(self._config.prefetchrows, first and first + 1)
            sql = without_end(sql, ORACLE)  # a `;` at the end is no part of a statement here
            try:
                cur.execute(
                    sql, dict(binds), fetch_lobs=self._config.fetch_lobs, fetch_decimals=True
                )
            except oracledb.Error as exc:
                raise _refused_sql(self._profile, exc, sql) from None
            except ValueError as exc:  # of the first rows: the query begins with them
                raise _unread(oracledb, cur, exc) from None
            if cur.description is None:  # it ran, and gave no rows: no query
                raise read_only_sql("the SQL gave no rows: it is not a query")
            scale = self._config.number_scale
            columns = [_column(oracledb, d, scale, warnings) for d in cur.description]
            yield arrow.columns_batch(columns, sql, ORACLE)
            while True:
                try:
                    fetched = cur.fetchmany(size)
                except ValueError as exc:
                    raise _unread(oracledb, cur, exc) from None
                if not fetched:
                    break
                yield arrow.batch_of(fetched, columns)
        finally:  # closing the cursor ends the query; the rollback, its transaction
            with contextlib.suppress(oracledb.Error):
                cur.close()
            with contextlib.suppress(oracledb.Error):
                self._conn.rollback()

    def ddl(self, obj: DbObject) -> str:
        with self._conn.cursor() as cur:
            # -1 is DBMS_METADATA.SESSION_TRANSFORM: end each statement with its terminator
            cur.callproc("DBMS_METADATA.SET_TRANSFORM_PARAM", [-1, "SQLTERMINATOR", True])
            cur.execute(
                "SELECT DBMS_METADATA.GET_DDL(:kind, :name, :owner) FROM dual",
                {"kind": _TYPES[obj.type.upper()], "name": obj.name, "owner": obj.schema},
            )
            (text,) = cur.fetchone()
        text = text.read() if hasattr(text, "read") else text  # a CLOB, unless fetched as text
        return str(text).strip() + "\n"


def _column(oracledb: Any, d: Any, scale: int, warnings: list[Issue]) -> arrow.ResultColumn:
    """The Arrow column of the cursor's description `d` (name, type, display size, internal
    size, precision, scale, null_ok). COLUMN_TYPE_UNSUPPORTED for a type with no Arrow form
    here (an INTERVAL, an object type, XMLTYPE): cast it in the query."""
    import pyarrow as pa

    name, kind, precision, declared = d[0], d[1], d[4], d[5]
    if kind is oracledb.DB_TYPE_NUMBER:
        if declared is None or declared == _NO_SCALE:
            warnings.append(arrow.unconstrained(name, scale))
            return arrow.ResultColumn(name, pa.decimal128(38, scale))
        precision = precision or 38
        if declared == 0 and precision <= 18:
            return arrow.ResultColumn(name, pa.int64(), arrow.as_int)
        return arrow.ResultColumn(name, arrow.decimal_type(precision, declared))
    simple = {
        oracledb.DB_TYPE_BINARY_DOUBLE: pa.float64(),
        oracledb.DB_TYPE_BINARY_FLOAT: pa.float32(),
        oracledb.DB_TYPE_DATE: pa.timestamp("s"),
        oracledb.DB_TYPE_BOOLEAN: pa.bool_(),
        oracledb.DB_TYPE_ROWID: pa.large_string(),
        oracledb.DB_TYPE_UROWID: pa.large_string(),  # of an index-organized table
    }
    if kind in simple:
        return arrow.ResultColumn(name, simple[kind])
    zoned = kind is oracledb.DB_TYPE_TIMESTAMP_TZ
    if zoned or kind in (oracledb.DB_TYPE_TIMESTAMP, oracledb.DB_TYPE_TIMESTAMP_LTZ):
        if zoned:  # the driver gives it without its offset
            warnings.append(_offset_dropped(name))
        if (declared or 0) > _SECONDS_DIGITS:
            warnings.append(_fraction_dropped(name))
        return arrow.ResultColumn(name, pa.timestamp(_unit(declared)))
    if kind in _texts(oracledb):
        return arrow.ResultColumn(name, pa.large_string())
    if kind in (oracledb.DB_TYPE_CLOB, oracledb.DB_TYPE_NCLOB):
        return arrow.ResultColumn(name, pa.large_string(), arrow.read_lob)
    if kind in (oracledb.DB_TYPE_RAW, oracledb.DB_TYPE_LONG_RAW):
        return arrow.ResultColumn(name, pa.large_binary())
    if kind is oracledb.DB_TYPE_BLOB:
        return arrow.ResultColumn(name, pa.large_binary(), arrow.read_lob)
    called = getattr(kind, "name", "a type")
    raise HandlerError(
        ErrorCategory.UNSUPPORTED,
        "COLUMN_TYPE_UNSUPPORTED",
        f"column {name!r} is {called}, which db does not read",
        f"Cast it in the query ({_CASTS.get(called, _CAST)}), or leave it out.",
    )


def _texts(oracledb: Any) -> tuple[Any, ...]:
    # with `fetch_lobs` off, a CLOB and an NCLOB come as the two long ones
    return (oracledb.DB_TYPE_VARCHAR, oracledb.DB_TYPE_NVARCHAR, oracledb.DB_TYPE_CHAR,
            oracledb.DB_TYPE_NCHAR, oracledb.DB_TYPE_LONG,
            oracledb.DB_TYPE_LONG_NVARCHAR)  # fmt: skip


def _unread(oracledb: Any, cur: Any, exc: ValueError) -> HandlerError:
    """A value that the driver can't make: a text whose bytes are of another encoding, or a day that
    Python has not (4712 BC). It says that, and not in which column: those of `cur`'s query that
    hold such a kind are named."""
    text = isinstance(exc, UnicodeDecodeError)
    moments = (oracledb.DB_TYPE_DATE, oracledb.DB_TYPE_TIMESTAMP, oracledb.DB_TYPE_TIMESTAMP_LTZ,
               oracledb.DB_TYPE_TIMESTAMP_TZ)  # fmt: skip
    kinds = _texts(oracledb) if text else moments
    names = [d[0] for d in cur.description or () if d[1] in kinds]
    if not text:
        return arrow.no_such_moment(names)
    said = " or ".join(repr(name) for name in names)
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "COLUMN_NOT_UTF8",
        f"{f'column {said}' if said else 'a column'} holds bytes that are no UTF-8, so it can't be "
        "read as text",
        "An old program may have put its letters there as they were. Those of Windows are read by "
        "CONVERT(name, 'AL32UTF8', 'WE8MSWIN1252') in the query, and the bytes themselves by "
        "UTL_RAW.CAST_TO_RAW(name).",
    )


def _unit(digits: int | None) -> str:
    """The timestamp unit that keeps `digits` fractional digits of a second, or the six of them that
    the driver gives. One of nanoseconds would hold no more, and no day after 2262."""
    if digits is None:
        return "us"
    if digits == 0:
        return "s"
    return "ms" if digits <= 3 else "us"


def _fraction_dropped(name: str) -> Issue:
    return Issue(
        "FRACTION_DROPPED",
        f"{name}: a TIMESTAMP of more than 6 digits after the second is read to the sixth",
        f"Select TO_CHAR({name}, 'YYYY-MM-DD HH24:MI:SS.FF9') to read them all, as text.",
    )


def _offset_dropped(name: str) -> Issue:
    return Issue(
        "TZ_OFFSET_DROPPED",
        f"{name}: a TIMESTAMP WITH TIME ZONE is read without its offset",
        f"Select SYS_EXTRACT_UTC({name}) to read the instant in UTC.",
    )


def native_type(
    data_type: str,
    length: int | None,
    char_length: int | None,
    char_used: str | None,
    precision: int | None,
    scale: int | None,
) -> str:
    """The type as DDL spells it, e.g. `VARCHAR2(200 CHAR)` or `NUMBER(10,2)`."""
    if data_type in ("VARCHAR2", "CHAR"):
        unit = "CHAR" if char_used == "C" else "BYTE"
        return f"{data_type}({char_length if char_used == 'C' else length} {unit})"
    if data_type in ("NVARCHAR2", "NCHAR"):
        return f"{data_type}({char_length})"
    if data_type == "RAW":
        return f"RAW({length})"
    if data_type == "NUMBER":
        if precision is None and scale is None:
            return "NUMBER"
        if precision is None:
            return f"NUMBER(*,{scale})"
        return f"NUMBER({precision})" if not scale else f"NUMBER({precision},{scale})"
    if data_type == "FLOAT" and precision is not None:
        return f"FLOAT({precision})"
    return data_type


def codes(exc: BaseException) -> list[str]:
    """The database's codes in a driver error (ORA-, TNS- and DPY-): only the codes are read
    from its message, which never goes further."""
    return [f"{p}-{n}" for p, n in _CODE.findall(str(exc))]


def _refused(profile: str, exc: BaseException) -> Exception:
    found = codes(exc)
    # a driver often wraps the server's error in its own (DPY-6005 around ORA-12514): the
    # server's code says more
    for code in sorted(found, key=lambda c: c.startswith("DPY")):
        if code in _CODES:
            kind, why = _CODES[code]
            return refused(kind, profile, code, why)
    return refused(Refusal.OTHER, profile, found[0] if found else None, "the call failed")


def _refused_sql(profile: str, exc: BaseException, sql: str) -> Exception:
    """What a refusal of the caller's `sql` is told as, with the line and the word it is about
    when Oracle gave a place."""
    code = next(iter(codes(exc)), "")
    at = _place(exc, sql) if code in _FAULTS or _PARSER.fullmatch(code) else None
    if code in _FAULTS:
        return wrong_sql(sql, ORACLE, profile, _FAULTS[code], at, code)
    return placed_sql(_refused(profile, exc), sql, ORACLE, at)


def _place(exc: BaseException, sql: str) -> int | None:
    """The letter of `sql`, from 0, that a parser's error is about. Oracle counts bytes from 0
    (DBMS_SQL.LAST_ERROR_POSITION), those of UTF-8 as thin mode sends that. A database that
    keeps another character set may count its own: where no word starts at the byte, it is taken
    for a letter. 0 is no place, but the rows read, and a longer text's places do not fit the
    two bytes they come in."""
    offset = getattr(exc.args[0], "offset", 0) if exc.args else 0
    if not isinstance(offset, int) or offset <= 0 or len(sql.encode("utf-8", "replace")) > 65535:
        return None
    letter = letters_in(sql, offset)
    if letter is not None and (letter == offset or starts_at(sql, ORACLE, letter)):
        return letter
    if offset <= len(sql) and starts_at(sql, ORACLE, offset):
        return offset
    return letter


def _driver() -> Any:
    try:
        import oracledb
    except ImportError:
        raise driver_missing(ORACLE, "oracledb") from None
    return oracledb
