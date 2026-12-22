"""The db module's errors (light: no driver). Each names the profile and, for a database's
refusal, the database's own code (`ORA-01017`, `SQLSTATE 28P01`), never the driver's message:
that can hold the dsn, the user or a bound value. Each hint says how to fix it."""

from __future__ import annotations

from enum import StrEnum

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import download_command
from toft.core.shell import word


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
    OTHER = "other"


def _said(code: str | None) -> str:
    return f" ({code})" if code else ""


def refused(kind: Refusal, profile: str, code: str | None, why: str) -> HandlerError:
    """The error for a database's refusal of profile `profile`'s call: `why` is the engine's
    own words for `code` (never the driver's message)."""
    said = f"{why}{_said(code)}"
    edit = f"toft vault edit {word(profile)}"
    if kind is Refusal.LOGIN:
        return HandlerError(
            ErrorCategory.PERMISSION,
            "LOGIN_FAILED",
            f"the database refused the login of profile {profile!r}: {said}",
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
            "A db profile logs in with a user and a password: ask the database's "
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
        return HandlerError(
            ErrorCategory.PERMISSION,
            "READ_ONLY_SQL",
            f"the database of profile {profile!r} refused the query: {said}",
            "A fetch or a download runs one query and only reads, in a read-only "
            "transaction: pass one SELECT, and change data with the database's own tools.",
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


def settings_invalid(profile: str, what: str, fix: str) -> HandlerError:
    """SETTINGS_INVALID: profile `profile`'s settings can't make a connection; `what` names
    the setting (never its value), `fix` the settings to give."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "SETTINGS_INVALID",
        f"profile {profile!r}: {what}",
        f"Give it: toft vault edit {word(profile)} {fix}",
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
