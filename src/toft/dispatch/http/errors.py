"""What can go wrong between a job and a server, as an error (light: no request is sent). Each
names the profile, the place (`page 3`, `the file`) and the status, in Python's own words for it,
never the server's: its reason, its body, and where a redirect or a next page led are the
server's text, and the address can hold a value of the call's. Each hint says how to fix it."""

from __future__ import annotations

from abc import ABC, abstractmethod
from copy import copy
from http import HTTPStatus
from typing import Self

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft.dispatch.http.transport import Failure, TransportFailed


def status_text(status: int) -> str:
    """`status 503 (Service Unavailable)`, in Python's words for it."""
    try:
        return f"status {status} ({HTTPStatus(status).phrase})"
    except ValueError:
        return f"status {status}"


class HttpErrors(ABC):
    """A module's errors for the server of profile `profile`: a subclass says what the module
    calls that server, and what a refusal of its (`status_refused`) means there."""

    module: str  # whose config raises a limit
    server: str  # what the server is called: `the API`
    setting: str  # the profile's setting that says where it is
    less: str  # how a call asks for less at a time, a sentence with no full stop

    def __init__(self, profile: str) -> None:
        self.profile = profile

    def at_sign_in(self) -> Self:
        """These errors, said of the server a token is asked of: another than the profile's
        own, at another address, and of which nobody can ask for less."""
        there = copy(self)
        there.server, there.setting = "the sign-in server", "login_url"
        there.less = "Run it again in a few minutes"
        return there

    @abstractmethod
    def status_refused(self, place: str, status: int, *, login: bool) -> HandlerError:
        """The error for an answer that is no success. `login`: a secret was sent."""

    def token_not_given(self, place: str, status: int) -> HandlerError:
        """The error for a token request that may be sent again: a 429 or a 5xx."""
        busy = status == 429
        return _outside(
            "RATE_LIMITED" if busy else "HTTP_ERROR",
            f"with profile {self.profile!r}, {self.server} answered {place} with "
            f"{status_text(status)}",
            f"{_start(self.server)} "
            + ("takes no more requests for now" if busy else "failed on its side")
            + f": run it again in a few minutes. If it goes on, check {self.setting} (toft vault "
            f"show {word(self.profile)}).",
        )

    def off_site(self, place: str, what: str) -> HandlerError:
        """OFF_SITE_URL: the server's `what` leads off the profile's own host, and neither the
        secret nor the call follows it."""
        return _outside(
            "OFF_SITE_URL",
            f"with profile {self.profile!r}, {place} came with {what} to another address (host, "
            "port or http/https), which was not followed",
            f"A profile's calls go to its {self.setting}'s own scheme, host and port only. If "
            f"{self.server} lives there now, correct the profile: toft vault edit "
            f"{word(self.profile)} --settings {self.setting}=https://HOST/PATH; if it is another "
            "service, make a profile for it.",
        )

    def redirected(self, place: str, status: int, method: str) -> HandlerError:
        return _outside(
            "REDIRECTED",
            f"with profile {self.profile!r}, {self.server} answered {place} with "
            f"{status_text(status)}, and a {method} is not sent on",
            f"Give the path {self.server} answers itself (a missing or extra / at its end is "
            "the usual cause).",
        )

    def too_many_redirects(self, place: str, most: int) -> HandlerError:
        return _outside(
            "TOO_MANY_REDIRECTS",
            f"with profile {self.profile!r}, {place} was redirected more than {most} times",
            f"{_start(self.server)} sends the call in a circle: check its address (toft vault "
            f"show {word(self.profile)}) against its documentation.",
        )

    def too_large(self, place: str, limit: int, raised_by: str | None) -> HandlerError:
        """`raised_by`: the config field that raises the limit; None for a token's, which none
        does."""
        return _outside(
            "RESPONSE_TOO_LARGE",
            f"with profile {self.profile!r}, {place} is larger than {limit:_} bytes, the most toft "
            "reads",
            f"No answer with a token is that long: check that {self.setting} is the address for "
            f"one (toft vault show {word(self.profile)})."
            if raised_by is None
            else f"{self.less}, or raise the {self.module} config's `{raised_by}`.",
        )

    def connection_failed(self, place: str, exc: TransportFailed, seconds: float) -> HandlerError:
        """The error for an exchange with no whole answer. `seconds` is how long the server was
        waited for."""
        name, said, setting = (
            word(self.profile),
            f"with profile {self.profile!r}, {place}",
            self.setting,
        )
        match exc.kind:
            case Failure.TLS:
                return _outside(
                    "TLS_FAILED",
                    f"{said}: no verified TLS connection to the server could be made ({exc.error})",
                    "toft always verifies a server's certificate, and no setting turns that off. "
                    f"Check {setting}'s host and port (toft vault show {name}); for a company's "
                    "own certificate, add its authority to this computer's trusted "
                    "certificates, or name its file in SSL_CERT_FILE.",
                )
            case Failure.TIMEOUT:
                more = f"toft vault edit {name} --connector timeout_s=120"
                fix = f"Run it again; ask for less at a time, or give the profile more time: {more}"
                return self.too_slow(place, seconds, fix)
            case Failure.BROKEN:
                return self.incomplete(place)
            case Failure.UNREACHABLE:
                return _outside(
                    "HTTP_UNREACHABLE",
                    f"{said}: the server could not be reached ({exc.error})",
                    f"Check the host and port in {setting} (toft vault show {name}) and that "
                    "this machine can reach them (a VPN, a proxy, a firewall); then run it "
                    "again.",
                )

    def too_slow(self, place: str, seconds: float, fix: str | None = None) -> HandlerError:
        said = f"with profile {self.profile!r}, {place} took longer than {seconds:g} seconds"
        return _outside("HTTP_TIMEOUT", said, f"{self.less}." if fix is None else fix)

    def encoding_not_supported(self, place: str) -> HandlerError:
        return _outside(
            "ENCODING_NOT_SUPPORTED",
            f"with profile {self.profile!r}, {place} is packed in a way toft did not ask for and "
            "can't unpack",
            f"toft asks for gzip or no packing: {self.server} must answer what is asked of it.",
        )

    def unreadable(self, place: str) -> HandlerError:
        return _outside(
            "RESPONSE_UNREADABLE",
            f"with profile {self.profile!r}, {place} is not packed as it says it is",
            f"{_start(self.server)} says its answer is gzip or deflate, and it is not: run it "
            f"again, or tell {self.server}'s owner.",
        )

    def incomplete(self, place: str) -> HandlerError:
        return _outside(
            "RESPONSE_INCOMPLETE",
            f"with profile {self.profile!r}, {place} broke off before its end, or is no HTTP "
            "answer",
            f"Run it again. If it goes on, check {self.setting}'s port and its http or https (toft "
            f"vault show {word(self.profile)}); a server can also be wrong about an answer's "
            "length.",
        )


def _outside(code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.EXTERNAL, code, message, hint)


def _start(words: str) -> str:
    """`words` as a sentence starts with them."""
    return words[:1].upper() + words[1:]
