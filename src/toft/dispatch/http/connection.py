"""A job's connection to a profile's server: a transport, and what each failure of it is worth
(light: a transport sends the request).

`Again` is what may be tried again: a 429, a 5xx, and a connection that failed, timed out or
broke off. A certificate that does not verify is not, and never let pass. `retry_after` is how
long the server asks to wait.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime

from toft.core import ages
from toft.core.errors import HandlerError
from toft.dispatch.http.errors import HttpErrors
from toft.dispatch.http.transport import Answer, Failure, Sent, Transport, TransportFailed

MAX_WAIT_S = 60  # the longest wait before a request is tried again, whatever the server asks


class Again(Exception):
    """An exchange that may be tried again: the error if it is not, and the wait the server
    asked for. `renewed`: the login's token ran out and the server did nothing with the call, so
    any call is sent once more with a new one."""

    def __init__(self, error: HandlerError, wait: float | None = None, *, renewed: bool = False):
        super().__init__(error.code)
        self.error, self.wait, self.renewed = error, wait, renewed


@dataclass(frozen=True, kw_only=True)
class Connection:
    errors: HttpErrors
    transport: Transport
    timeout_s: float

    def send(self, request: Sent, place: str) -> Answer:
        """`request`'s answer, open, whatever its status."""
        try:
            return self.transport.send(request, self.timeout_s)
        except TransportFailed as exc:
            raise self.failed(exc, place) from None

    def failed(self, exc: TransportFailed, place: str) -> Again | HandlerError:
        """What to raise for an exchange the connection failed. TLS's error is itself, for no
        second try makes a certificate good."""
        error = self.errors.connection_failed(place, exc, self.timeout_s)
        return error if exc.kind is Failure.TLS else Again(error)

    def refused(self, answer: Answer, place: str, *, login: bool) -> Again | HandlerError:
        """What to raise for an answer that is no success. `login`: a secret was sent."""
        error = self.errors.status_refused(place, answer.status, login=login)
        return self.later(answer, error) if may_pass(answer) else error

    def later(self, answer: Answer, error: HandlerError) -> Again:
        """`error` for an answer that `may_pass`, and the wait the server asks for."""
        return Again(error, retry_after(answer.header("Retry-After")))


def may_pass(answer: Answer) -> bool:
    """Whether the same request may be answered otherwise a moment later."""
    return answer.status == 429 or answer.status >= 500


def retry_after(value: str | None) -> float | None:
    """How long the server asks to wait, in seconds or until a date, MAX_WAIT_S at most; None
    when it says nothing that can be read."""
    text = (value or "").strip()
    if text.isascii() and text.isdigit():
        return float(min(int(text[:9]), MAX_WAIT_S)) if len(text) < 10 else float(MAX_WAIT_S)
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return min(max((when - ages.now()).total_seconds(), 0.0), float(MAX_WAIT_S))
