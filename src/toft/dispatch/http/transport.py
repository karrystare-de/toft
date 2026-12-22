"""One exchange with a server: what `stdlib` does with Python's own client, and what a test does
without a network (light: no request is sent).

A transport sends one request and gives its answer, and knows nothing of what is allowed: it
follows no redirect, tries nothing twice and reads no more than it is asked for. All of that is
`client`'s.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol, Self

from toft.dispatch.http.sites import Site

USER_AGENT = "toft"


@dataclass(frozen=True, kw_only=True)
class Sent:
    """One request as it goes out. `target` is what follows the host, encoded: it can hold a
    value of the call's, and `headers` the secret, so neither is ever shown."""

    method: str
    site: Site
    target: str = field(repr=False)
    headers: tuple[tuple[str, str], ...] = field(repr=False)
    body: bytes | None = field(default=None, repr=False)


class Answer(Protocol):
    """A server's answer, its body unread."""

    @property
    def status(self) -> int: ...

    def header(self, name: str) -> str | None:
        """The header `name`, in any case; several of it joined with a comma; None for none."""

    def read(self, most: int) -> bytes:
        """The next bytes of the body as they came, `most` at most, after waiting for the
        network once at most; b"" at its end."""

    def close(self) -> None: ...

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc: object) -> None: ...


class Transport(Protocol):
    def send(self, request: Sent, timeout_s: float) -> Answer:
        """Send one request and wait for its answer's status and headers. TransportFailed for
        a connection that could not be made or broke."""

    def pause(self, seconds: float) -> None:
        """Wait before a request is tried again."""

    def clock(self) -> float:
        """Seconds on a clock that only goes forward."""


class Failure(StrEnum):
    """Why an exchange had no whole answer."""

    TLS = "tls"  # the certificate, or the handshake
    TIMEOUT = "timeout"
    UNREACHABLE = "unreachable"  # no route, no such host, refused, or dropped before an answer
    BROKEN = "broken"  # the answer is no HTTP, or stopped in the middle


class TransportFailed(Exception):
    """An exchange that failed: `kind`, and the error's type in Python's words, never its
    message (it can hold the address, and so a value of the call's)."""

    def __init__(self, kind: Failure, error: str) -> None:
        super().__init__(kind.value)
        self.kind, self.error = kind, error
