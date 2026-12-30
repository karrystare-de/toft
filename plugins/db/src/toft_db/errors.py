"""The db module's errors (light: no driver). Each names the profile and, for a database's
refusal, the database's own code (`ORA-01017`, `SQLSTATE 28P01`), never the driver's message:
that can hold the dsn, the user or a bound value. Each hint says how to fix it. What is wrong
with the caller's own SQL is told by its line and its word (`wrong_sql`)."""

from __future__ import annotations

from enum import StrEnum

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import download_command
from toft.core.shell import word
from toft.core.sql import READ_ONLY_SQL
from toft.core.sql_text import (
    MISPLACED,
    NO_COLUMN,
    NO_FUNCTION,
    NO_TABLE,
    NOT_GROUPED,
    Fault,
    name_at,
    placed,
    refused_sql,
)

# READ_ONLY_SQL's one hint, whichever refused the SQL: the text screen in main, or a server
ONE_QUERY = (
    "A fetch or a download runs one query, read-only: SELECT ... or WITH ... SELECT ..., with "
    "no PL/SQL, no sequence's NEXTVAL, and nothing that changes, sets or calls anything. "
    "Change data with the database's own tools."
)


class Refusal(StrEnum):
    """What kind of failure a database's code is, as an engine's table of codes says."""

    LOGIN = "login"  # the user, the password or the account
    SETTINGS = "settings"  # the server has no such service or database
    NETWORK = "network"  # the server could not be reached, or dropped the connection
    ENCRYPTION = "encryption"  # SSL: the handshake, a certificate, or SSL one side requires
    KERBEROS = "kerberos"  # the server asked for a Kerberos (GSSAPI, SSPI) login
    PERMISSION = "permission"  # the login may not read what was asked
    TIMEOUT = "timeout"  # a call took longer than its timeout, or was cancelled
    READ_ONLY = "read only"  # the caller's SQL tried to write where the session refuses it
    CHANGED = "changed"  # a table's definition changed as the read-only transaction began
    VALUE = "value"  # a value in a row that the caller's SQL can't work with
    OTHER = "other"


def _said(code: str | None) -> str:
    return f" ({code})" if code else ""


def read_only_sql(why: str) -> HandlerError:
    """READ_ONLY_SQL: the caller's SQL is not a plain query, as `why` says (words only)."""
    return HandlerError(ErrorCategory.INVALID_INPUT, READ_ONLY_SQL, why, ONE_QUERY)


def refused(kind: Refusal, profile: str, code: str | None, why: str) -> HandlerError:
    """The error for a database's refusal of profile `profile`'s call: `why` is the engine's
    own words for `code` (never the driver's message)."""
    said = f"{why}{_said(code)}"
    edit = f"toft vault edit {word(profile)}"
    if kind is Refusal.LOGIN:
        return HandlerError(
            ErrorCategory.PERMISSION,
            "LOGIN_FAILED",
            f"the database refused the login of profile {profile!r}, and said: {said}",
            f"Check the user in its settings (toft vault show {word(profile)}), then give its "
            f"password again: {edit} --secret -",
        )
    if kind is Refusal.SETTINGS:
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "DB_SETTINGS_WRONG",
            f"the database of profile {profile!r} was reached, but {said}",
            f"Check its settings (toft vault show {word(profile)}) and correct them: {edit} "
            "--settings KEY=VALUE",
        )
    if kind is Refusal.NETWORK:
        return HandlerError(
            ErrorCategory.EXTERNAL,
            "DB_UNREACHABLE",
            f"the database of profile {profile!r} could not be reached: {said}",
            f"Check its host and port (toft vault show {word(profile)}) and that this machine "
            "can reach them (a VPN, a firewall); then run it again.",
        )
    if kind is Refusal.ENCRYPTION:
        return HandlerError(
            ErrorCategory.EXTERNAL,
            "DB_SSL_FAILED",
            f"the connection to the database of profile {profile!r} failed in SSL: {said}",
            "The server and this connection disagree on SSL, or the server's certificate is "
            "not trusted. A db profile connects with the driver's SSL defaults and has no SSL "
            "setting: ask the database's administrator what the server requires.",
        )
    if kind is Refusal.KERBEROS:
        return HandlerError(
            ErrorCategory.PERMISSION,
            "DB_GSSAPI_FAILED",
            f"the database of profile {profile!r} asked for a Kerberos login: {said}",
            "A db profile logs in with a user and a password, so ask the database's "
            "administrator for a pg_hba.conf rule that takes a password for this user "
            "(scram-sha-256).",
        )
    if kind is Refusal.PERMISSION:
        return HandlerError(
            ErrorCategory.PERMISSION,
            "NOT_PERMITTED",
            f"the login of profile {profile!r} may not read that: {said}",
            f"Ask the database's administrator for the grant, or use a profile whose login "
            f"has it. See what this login may do: toft vault test {word(profile)}",
        )
    if kind is Refusal.TIMEOUT:
        return HandlerError(
            ErrorCategory.EXTERNAL,
            "DB_TIMEOUT",
            f"a call of profile {profile!r} took too long, or was cancelled: {said}",
            "Run it again; raise the timeout for this call (--oracle call_timeout_ms=N or "
            "--postgres statement_timeout_ms=N) or in the profile's connector values.",
        )
    if kind is Refusal.READ_ONLY:
        return read_only_sql(f"the database of profile {profile!r} refused the query: {said}")
    if kind is Refusal.CHANGED:
        return HandlerError(
            ErrorCategory.EXTERNAL,
            "TABLE_JUST_CHANGED",
            f"the database of profile {profile!r} could not read a table: {said}",
            "A table the query reads was created or altered moments ago, and a read-only "
            "transaction reads none changed since it began: run it again in a few seconds.",
        )
    if kind is Refusal.VALUE:  # as SQL over lakes says it
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SQL_ERROR",
            f"the database of profile {profile!r} stopped the query at a value: {said}",
            "Narrow the query to the rows that fail, then leave them out (WHERE) or turn the "
            "value into none first: a / NULLIF(b, 0).",
        )
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "DB_FAILED",
        f"the database of profile {profile!r} failed the call: {said}",
        "Look the code up in the database's documentation; run it again once it is fixed."
        if code
        else "Run it again; if it fails again, ask the database's administrator what the "
        "server logged then.",
    )


def wrong_sql(
    sql: str,
    platform: str,
    profile: str,
    fault: Fault,
    at: int | None,
    code: str = "",
    name: str = "",
) -> HandlerError:
    """The error for SQL that profile `profile`'s database cannot run: `fault`, by the engine's
    table of codes, at letter `at` of `sql` (None: it gave no place, and `name` is the one it says
    is wrong). A code that a database has for two faults is told by what stands there: a function,
    or no function."""
    there = name_at(sql, platform, at)
    if there and there.called:
        fault = {NO_COLUMN: NO_FUNCTION, NOT_GROUPED: MISPLACED}.get(fault, fault)
    of = f"--profile {word(profile)}"
    more = {
        NO_COLUMN.code: f" See a table's columns: toft db show TABLE {of}",
        NO_TABLE.code: f" See what this login can read: toft db list {of} --pattern 'ord*'",
    }.get(fault.code, "")
    # with nothing of its own to add, the hint is `refused_sql`'s, which knows two statements in one
    # text and a missing bracket from a word that is spelled wrong
    return refused_sql(sql, platform, fault, at, code, more and f"{fault.hint}{more}", name)


def placed_sql(error: HandlerError, sql: str, platform: str, at: int | None) -> HandlerError:
    """`error`, a refusal that toft has no sentence of its own for, with the line and the word."""
    return error if at is None else placed(error, sql, platform, at)


def superuser_login(profile: str) -> HandlerError:
    """SUPERUSER_LOGIN: profile `profile` logs in to PostgreSQL as a superuser, which may
    write past a read-only transaction (lo_export() writes a server file, dblink connects
    anew)."""
    issue = superuser_warning(profile)
    return HandlerError(ErrorCategory.PERMISSION, issue.code, issue.message, issue.hint)


def superuser_warning(profile: str) -> Issue:
    """SUPERUSER_LOGIN as `db.probe` warns of it: the fetches and downloads refuse it."""
    return Issue(
        "SUPERUSER_LOGIN",
        f"the login of profile {profile!r} is a PostgreSQL superuser, which may write past a "
        "read-only transaction: a fetch or a download refuses to run a query with it",
        "Give the profile a login that may only read: CREATE ROLE toft_reader LOGIN PASSWORD "
        "'...'; GRANT pg_read_all_data TO toft_reader; (or GRANT SELECT on each table), then "
        f"toft vault edit {word(profile)} --settings user=toft_reader --secret - (the db "
        "plugin's README: a login that may only read).",
    )


def driver_missing(platform: str, package: str) -> HandlerError:
    """DRIVER_MISSING: the runtime lacks the driver of `platform`, so it was built without
    the platform's feature (a feature is installed with its driver)."""
    feature = f"db[{platform}]"
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "DRIVER_MISSING",
        f"{package} is not installed here, so no {platform} profile can connect",
        f"A runtime gets {word(feature)} for a profile on {platform}: download it while "
        f"online ({download_command([feature])}) and run the call again.",
    )
