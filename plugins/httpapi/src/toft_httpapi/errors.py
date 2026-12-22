"""The httpapi module's errors (light: no request is sent). Each names the profile, the place
(`page 3`, `the file`) and the status, in Python's own words for it, never the server's: its
reason, its body, and where a redirect or a next page led are the server's text, and the
address can hold a bind's value. Each hint says how to fix it."""

from __future__ import annotations

from http import HTTPStatus

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft_httpapi.transport import Failure, TransportFailed


def invalid(message: str, hint: str, code: str = "INVALID_PARAMS") -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)


def outside(code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.EXTERNAL, code, message, hint)


def status_text(status: int) -> str:
    """`status 503 (Service Unavailable)`, in Python's words for it."""
    try:
        return f"status {status} ({HTTPStatus(status).phrase})"
    except ValueError:
        return f"status {status}"


def status_refused(profile: str, place: str, status: int, *, login: bool) -> HandlerError:
    """The error for an answer that is no success. `login`: the profile sends a secret."""
    said = f"profile {profile!r}: the API answered {place} with {status_text(status)}"
    name = word(profile)
    if status in (401, 403):
        fix = (
            f"Check how it logs in (toft vault show {name}: `login`), then give its secret "
            f"again: toft vault edit {name} --secret -. A 403 can also mean this login may not "
            "read that path."
            if login
            else "The profile logs in with nothing. Say how it does: toft vault edit "
            f"{name} --settings login=bearer --secret -"
        )
        return HandlerError(ErrorCategory.PERMISSION, "ACCESS_DENIED", said, fix)
    if status in (404, 410):
        return HandlerError(
            ErrorCategory.NOT_FOUND,
            "HTTP_NOT_FOUND",
            said,
            f"Check `path` and the profile's `base_url` (toft vault show {name}): the path is "
            "added to it.",
        )
    if status == 429:
        return outside(
            "RATE_LIMITED",
            said,
            "The API takes no more requests for now: run it again later, or ask for larger pages.",
        )
    if status >= 500:
        return outside(
            "HTTP_ERROR", said, "The API failed on its side: run it again in a few minutes."
        )
    return outside(
        "HTTP_ERROR",
        said,
        "The API refused the request: check `method`, `params` and `body` against its "
        "documentation.",
    )


def off_site(profile: str, place: str, what: str) -> HandlerError:
    """OFF_SITE_URL: the server's `what` leads off the profile's own host, and neither the
    secret nor the call follows it."""
    return outside(
        "OFF_SITE_URL",
        f"profile {profile!r}: {place} came with {what} to another address (host, port or "
        "http/https), which was not followed",
        "A profile's calls go to its base_url's own scheme, host and port only. If the API "
        f"lives there now, correct the profile: toft vault edit {word(profile)} --settings "
        "base_url=https://HOST/PATH; if it is another service, make a profile for it.",
    )


def too_large(profile: str, place: str, limit: int, raised_by: str | None) -> HandlerError:
    """`raised_by`: the config field that raises the limit; None for a token's, which none
    does."""
    return outside(
        "RESPONSE_TOO_LARGE",
        f"profile {profile!r}: {place} is larger than {limit:_} bytes, the most toft reads",
        "No answer with a token is that long: check that login_url is the API's address for one "
        f"(toft vault show {word(profile)})."
        if raised_by is None
        else "Ask for less at a time (paginate with a limit, a filter in params), or raise the "
        f"httpapi config's `{raised_by}`.",
    )


def connection_failed(
    profile: str, place: str, exc: TransportFailed, seconds: float, setting: str
) -> HandlerError:
    """The error for an exchange with no whole answer. `seconds` is how long the server was
    waited for; `setting` names its address."""
    name, said = word(profile), f"profile {profile!r}: {place}"
    match exc.kind:
        case Failure.TLS:
            return outside(
                "TLS_FAILED",
                f"{said}: no verified TLS connection to the server could be made ({exc.error})",
                "toft always verifies a server's certificate, and no setting turns that off. "
                f"Check {setting}'s host and port (toft vault show {name}); for a company's own "
                "certificate, add its authority to this computer's trusted certificates, or name "
                "its file in SSL_CERT_FILE.",
            )
        case Failure.TIMEOUT:
            more = f"toft vault edit {name} --connector timeout_s=120"
            fix = f"Run it again; ask for less at a time, or give the profile more time: {more}"
            return too_slow(profile, place, seconds, fix)
        case Failure.BROKEN:
            return incomplete(profile, place, setting)
        case Failure.UNREACHABLE:
            return outside(
                "HTTP_UNREACHABLE",
                f"{said}: the server could not be reached ({exc.error})",
                f"Check the host and port in {setting} (toft vault show {name}) and that this "
                "machine can reach them (a VPN, a proxy, a firewall); then run it again.",
            )


def too_slow(profile: str, place: str, seconds: float, fix: str) -> HandlerError:
    said = f"profile {profile!r}: {place} took longer than {seconds:g} seconds"
    return outside("HTTP_TIMEOUT", said, fix)


def encoding_not_supported(profile: str, place: str) -> HandlerError:
    return outside(
        "ENCODING_NOT_SUPPORTED",
        f"profile {profile!r}: {place} is packed in a way toft did not ask for and can't unpack",
        "toft asks for gzip or no packing: the API must answer what is asked of it.",
    )


def unreadable(profile: str, place: str) -> HandlerError:
    return outside(
        "RESPONSE_UNREADABLE",
        f"profile {profile!r}: {place} is not packed as it says it is",
        "The API says its answer is gzip or deflate, and it is not: run it again, or tell the "
        "API's owner.",
    )


def incomplete(profile: str, place: str, setting: str) -> HandlerError:
    return outside(
        "RESPONSE_INCOMPLETE",
        f"profile {profile!r}: {place} broke off before its end, or is no HTTP answer",
        f"Run it again. If it goes on, check {setting}'s port and its http or https (toft vault "
        f"show {word(profile)}); an API can also be wrong about an answer's length.",
    )
