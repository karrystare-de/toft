"""The database block: a URL to a connection on Oracle, PostgreSQL, MySQL, SQL Server or
SQLite, with the drivers' error rules. The database utilities carry it.

A carrier imports ``sqlite3`` and names its settings ``<SCRIPT>_URL`` and ``<SCRIPT>_PASSWORD``
(``CHARSETCHECK_URL``), which the hints name. A carrier with other settings, or two databases,
names them: ``open_database(..., keys=("SCHEMADIFF_SOURCE", "SCHEMADIFF_SOURCE_PASSWORD"))``,
and ``db_errors`` and ``db_rules`` with both, so its README and its stops say which to fix.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from kit_util import (
    EXIT_FAILED,
    EXIT_INPUT,
    EXIT_REFUSED,
    SCRIPT_NAME,
    Ctx,
    Rule,
    bad_input,
    classify_error,
    local_path,
    need,
    network_hint,
)

# --- database block: begin (from template/blocks/database.py; do not edit) ---
ENGINES = {
    "oracle": "oracle",
    "postgresql": "postgres",
    "postgres": "postgres",
    "mysql": "mysql",
    "mariadb": "mysql",
    "mssql": "mssql",
    "sqlserver": "mssql",
    "sqlite": "sqlite",
}
DEFAULT_PORTS = {"oracle": 1521, "postgres": 5432, "mysql": 3306, "mssql": 1433}
# The settings a carrier reads unless it names others: CHARSETCHECK_URL, CHARSETCHECK_PASSWORD.
DB_URL, DB_PASSWORD = f"{SCRIPT_NAME.upper()}_URL", f"{SCRIPT_NAME.upper()}_PASSWORD"


def db_rules(url: str = DB_URL, password: str = DB_PASSWORD) -> tuple[Rule, ...]:
    """What the drivers say, as codes, with hints naming the settings ``url`` and ``password``
    (a carrier with two databases names both: "SCHEMADIFF_SOURCE or SCHEMADIFF_TARGET")."""
    return (
        (
            r"ORA-01017|ORA-28000|password authentication failed|Access denied for user|"
            r"Login failed|Authentication failed",
            "LOGIN_FAILED",
            EXIT_REFUSED,
            "The database refused the login",
            f"Check the user in {url} and {password}.",
        ),
        # Before NO_TABLE: pymssql says "TDS server is unavailable or does not exist".
        (
            r"DPY-6005|DPY-6000|connection refused|timed out|timeout expired|could not connect|"
            r"Can't connect|Unable to connect|Adaptive Server is unavailable|TDS server is "
            r"unavailable|No route to host",
            "UNREACHABLE",
            EXIT_FAILED,
            "The database did not answer",
            network_hint(f"the host and port in {url}"),
        ),
        (
            r"ORA-00942|ORA-04043|does not exist|no such table|Invalid object name|doesn't exist",
            "NO_TABLE",
            EXIT_INPUT,
            "A table does not exist, or this login cannot see it",
            "Check the name (schema.table) and the grants.",
        ),
    )


def db_errors(
    url: str = DB_URL, password: str = DB_PASSWORD
) -> tuple[tuple[str, int, str, str], ...]:
    """The block's rows for the carrier's ERRORS table, so its README lists every code the
    block can stop with: ERRORS = (..., *DB_ERRORS), or *db_errors(...) with the carrier's
    settings. MISSING_SETTING is a common row already."""
    return (
        ("BAD_URL", EXIT_INPUT, f"{url} cannot be read.",
         f"Set {url} like postgresql://user@host:5432/db."),
        ("FILE_NOT_FOUND", EXIT_INPUT,
         f"A file does not exist: one given, or the SQLite file in {url}.",
         "Check the path; sqlite:///app.db is next to the script."),
        *((code, exit_code, f"{meaning}.", hint)
          for _, code, exit_code, meaning, hint in db_rules(url, password)),
    )  # fmt: skip


DB_RULES = db_rules()
DB_ERRORS = db_errors()


@dataclass(frozen=True)
class DbTarget:
    engine: str
    host: str
    port: int
    database: str
    user: str
    password: str | None
    path: Path | None = None
    keys: tuple[str, str] = (DB_URL, DB_PASSWORD)  # the settings that hold the URL and password


def db_target(
    url: str, password: str | None, keys: tuple[str, str] = (DB_URL, DB_PASSWORD)
) -> DbTarget:
    """The database ``url`` names, read from the settings ``keys`` (URL, password)."""
    parts = urlsplit(url)
    engine = ENGINES.get(parts.scheme.lower().split("+")[0])
    if engine is None:
        raise bad_input(
            "BAD_URL",
            f"Unsupported database URL scheme {parts.scheme!r}.",
            f"Use oracle://, postgresql://, mysql://, mssql:// or sqlite:/// in {keys[0]}.",
        )
    if engine == "sqlite":
        # As in SQLAlchemy: sqlite:///app.db is relative (to this folder), sqlite:////srv/app.db
        # and sqlite:///C:/data/app.db are absolute.
        raw = unquote(url.split("://", 1)[1]).removeprefix("/")
        path = Path(raw) if Path(raw).is_absolute() else local_path(raw)
        if not raw or path is None or not path.is_file():
            raise bad_input("FILE_NOT_FOUND", f"SQLite file {raw or '(none)'} does not exist.",
                            f"Check the path in {keys[0]}; sqlite:///app.db is next to the "
                            "script.")  # fmt: skip
        return DbTarget("sqlite", "", 0, "", "", None, path, keys)
    if not parts.hostname:
        raise bad_input("BAD_URL", f"The {engine} URL has no host.",
                        f"Set {keys[0]} like {engine}://user@host/db.")  # fmt: skip
    try:
        port = parts.port or DEFAULT_PORTS[engine]
    except ValueError:
        raise bad_input("BAD_URL", f"The {engine} URL has an invalid port.",
                        f"Check the port in {keys[0]}.") from None  # fmt: skip
    return DbTarget(
        engine=engine,
        host=parts.hostname,
        port=port,
        database=unquote(parts.path.lstrip("/")),
        user=unquote(parts.username or ""),
        password=password if password is not None else unquote(parts.password or "") or None,
        keys=keys,
    )


def db_connect(target: DbTarget, timeout: float, write: bool = False) -> Any:
    """A connection to ``target``; SQLite opens read-only unless ``write``."""
    if target.engine == "sqlite":
        assert target.path is not None
        if write:
            return sqlite3.connect(str(target.path), timeout=timeout)
        return sqlite3.connect(f"{target.path.resolve().as_uri()}?mode=ro", uri=True)
    if target.engine == "oracle":
        if not target.password:  # oracledb says only DPY-4001: no credentials specified
            url_key, password_key = target.keys
            raise bad_input("MISSING_SETTING", "The Oracle login has no password.",
                            f"Set {password_key}, or the password in {url_key}.")  # fmt: skip
        oracledb = need("oracledb")
        dsn = f"{target.host}:{target.port}/{target.database}"
        return oracledb.connect(
            user=target.user, password=target.password, dsn=dsn, tcp_connect_timeout=timeout
        )
    if target.engine == "postgres":
        psycopg = need("psycopg")
        return psycopg.connect(
            host=target.host,
            port=target.port,
            dbname=target.database or None,
            user=target.user or None,
            password=target.password,
            connect_timeout=max(1, int(timeout)),
        )
    if target.engine == "mysql":
        pymysql = need("pymysql")
        return pymysql.connect(
            host=target.host,
            port=target.port,
            user=target.user,
            password=target.password or "",
            database=target.database or None,
            connect_timeout=timeout,
        )
    pymssql = need("pymssql")
    return pymssql.connect(
        server=target.host,
        port=str(target.port),
        user=target.user,
        password=target.password or "",
        database=target.database or "",
        login_timeout=max(1, int(timeout)),
    )


DB_DEFAULT_SCHEMA = {"postgres": "public", "mssql": "dbo", "sqlite": "main"}


def db_schema(engine: str, given: str | None, con: Any) -> str:
    """The schema to look in: ``given`` (upper case on Oracle, unless quoted: "Sales"), else
    the login's own on Oracle and MySQL, else the engine's default (public, dbo, main)."""
    if given:
        if given.startswith('"'):
            return given.strip('"')
        return given.upper() if engine == "oracle" else given
    if engine == "oracle":
        return str(db_fetch(con, engine, "SELECT user FROM dual")[0][0])
    if engine == "mysql":
        return str(db_fetch(con, engine, "SELECT database()")[0][0] or "")
    return DB_DEFAULT_SCHEMA[engine]


def quote_ident(engine: str, name: str) -> str:
    if engine == "mysql":
        return "`" + name.replace("`", "``") + "`"
    if engine == "mssql":
        return "[" + name.replace("]", "]]") + "]"
    return '"' + name.replace('"', '""') + '"'


def bind(engine: str, sql: str) -> str:
    """Turn ? placeholders into the driver's style (no ? or % may appear in literals)."""
    if engine == "sqlite":
        return sql
    if engine == "oracle":
        parts = sql.split("?")
        return "".join(p + (f":{i}" if i < len(parts) else "") for i, p in enumerate(parts, 1))
    return sql.replace("%", "%%").replace("?", "%s")


def db_fetch(con: Any, engine: str, sql: str, params: Sequence[Any] = ()) -> list[tuple]:
    cursor = con.cursor()
    try:
        if params:
            cursor.execute(bind(engine, sql), tuple(params))
        else:
            cursor.execute(sql)
        return [tuple(row) for row in cursor.fetchall()]
    finally:
        cursor.close()


def open_database(
    ctx: Ctx,
    url: str,
    password: str | None,
    timeout: float,
    write: bool = False,
    keys: tuple[str, str] = (DB_URL, DB_PASSWORD),
) -> tuple[Any, str]:
    """Connect to ``url`` (closed when the run ends); returns the connection and the engine.
    ``keys`` are the settings that hold the URL and the password, which a refused or
    unanswered login names."""
    target = db_target(url, password, keys)
    ctx.report.add_secret(target.password)
    try:
        con = db_connect(target, timeout, write)
    except Exception as exc:  # noqa: BLE001 - told with this database's settings, or raised on
        error = classify_error(exc, db_rules(*keys), ctx.report.secrets)
        if error.code == "UNEXPECTED":
            raise
        raise error from None
    ctx.stack.callback(con.close)
    return con, target.engine


# --- database block: end ---
