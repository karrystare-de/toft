"""The `oracle` engine: python-oracledb in thin mode, imported when a profile connects.

It reads the `ALL_*` dictionary views, so a login sees what it owns or was granted, and
DBMS_METADATA for DDL (another schema's DDL needs SELECT_CATALOG_ROLE). Nothing here writes.
Ported from debox (dc3289409f21, src/debox/modules/database/types/oracle/): the error codes
(errors.py), the type spelling (catalog.py), the identity and privileges (connection_test.py,
permissions.py) and DBMS_METADATA's types (ddl.py).
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator
from typing import Any

from toft_db import settings as profile_settings
from toft_db.configs import ORACLE, OracleConfig
from toft_db.engines import Access, Column, DbObject, Login
from toft_db.errors import Refusal, driver_missing, refused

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
    "AND {owners} ORDER BY o.owner, o.object_name, o.object_type"
)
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
    config = login.config
    assert isinstance(config, OracleConfig)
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
        yield OracleDatabase(conn, config)
    except oracledb.Error as exc:
        raise _refused(login.profile, exc) from None
    finally:
        with contextlib.suppress(oracledb.Error):
            conn.close()


class OracleDatabase:
    """An open Oracle connection, as the db operations ask of it (`toft_db.engines.Database`)."""

    def __init__(self, conn: Any, config: OracleConfig) -> None:
        self._conn = conn
        self._config = config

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
        if schema is None:
            sql, binds = _OBJECTS.format(types=types, owners=f"o.owner IN ({_USER_SCHEMAS})"), {}
        else:
            sql, binds = _OBJECTS.format(types=types, owners="o.owner = :owner"), {"owner": schema}
        return [DbObject(o, n, t.lower()) for o, n, t in self._rows(sql, binds)]

    def columns(self, obj: DbObject) -> list[Column]:
        if obj.type not in _WITH_COLUMNS:
            return []
        rows = self._rows(_COLUMNS, {"owner": obj.schema, "name": obj.name})
        return [
            Column(
                position=int(position),
                name=name,
                type=native_type(data_type, length, char_length, char_used, precision, scale),
                nullable=nullable == "Y",
                default=default.strip() if isinstance(default, str) else None,
            )
            for (position, name, data_type, length, char_length, char_used, precision, scale,
                 nullable, default) in rows
        ]  # fmt: skip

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


def _driver() -> Any:
    try:
        import oracledb
    except ImportError:
        raise driver_missing(ORACLE, "oracledb") from None
    return oracledb
