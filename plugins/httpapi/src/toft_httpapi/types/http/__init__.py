"""The `http` engine: one exchange over Python's own `http.client`, through urllib's opener.

The opener is made of three handlers and no more: this computer's proxy settings
(HTTP_PROXY, HTTPS_PROXY, NO_PROXY; Windows' and macOS' own), http, and https with Python's
default TLS context, which verifies the certificate and the host's name. An address on this
computer is asked without the first: a proxy would only carry the secret off it. So no redirect is
followed here, no other kind of address (`file:`, `ftp:`) can be opened, no cookie is kept and
no login in the user's `.netrc` or a password manager is read. What is allowed, tried again and
read is `toft_httpapi.client`'s to say.

An error is told by its type alone: Python's own messages can hold the address, and an address
can hold a bind's value.
"""

from __future__ import annotations

import http.client
import ssl
import time
import urllib.error
import urllib.request
from typing import Self

from toft_httpapi.transport import Failure, Sent, TransportFailed


class HttpTransport:
    """The real transport (`toft_httpapi.transport.Transport`)."""

    def __init__(self) -> None:
        tls = ssl.create_default_context()
        self._far = _opener(tls, urllib.request.ProxyHandler())
        self._here = _opener(tls)

    def send(self, request: Sent, timeout_s: float) -> HttpAnswer:
        opener = self._here if request.site.loopback else self._far
        try:
            answer = opener.open(
                urllib.request.Request(
                    f"{request.site.origin}{request.target}",
                    data=request.body,
                    headers=dict(request.headers),
                    method=request.method,
                ),
                timeout=timeout_s,
            )
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise _failed(exc, Failure.UNREACHABLE, Failure.TLS) from None
        if not isinstance(answer, http.client.HTTPResponse):
            raise TransportFailed(Failure.UNREACHABLE, "no answer")
        return HttpAnswer(answer)

    def pause(self, seconds: float) -> None:
        time.sleep(seconds)

    def clock(self) -> float:
        return time.monotonic()


def _opener(
    tls: ssl.SSLContext, *more: urllib.request.BaseHandler
) -> urllib.request.OpenerDirector:
    opener = urllib.request.OpenerDirector()
    for handler in (
        *more,
        urllib.request.HTTPHandler(),
        urllib.request.HTTPSHandler(context=tls),
    ):
        opener.add_handler(handler)
    opener.addheaders = []  # not urllib's own User-Agent
    return opener


class HttpAnswer:
    """An answer whose body is read as it is asked for."""

    def __init__(self, response: http.client.HTTPResponse) -> None:
        self._response = response

    @property
    def status(self) -> int:
        return self._response.status

    def header(self, name: str) -> str | None:
        return self._response.getheader(name)

    def read(self, most: int) -> bytes:
        try:
            return self._response.read1(most)
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise _failed(exc, Failure.BROKEN, Failure.BROKEN) from None

    def close(self) -> None:
        self._response.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _failed(exc: Exception, otherwise: Failure, tls: Failure) -> TransportFailed:
    """What kind of failure `exc` is: `tls` for one of TLS (before the answer a certificate or
    a handshake, after it a connection cut), a timeout, or `otherwise`."""
    cause = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if not isinstance(cause, BaseException):  # a reason urllib gives as text
        cause = exc
    kind = otherwise
    if isinstance(cause, ssl.SSLError):
        kind = tls
    elif isinstance(cause, TimeoutError):
        kind = Failure.TIMEOUT
    elif isinstance(cause, http.client.HTTPException) and not isinstance(cause, OSError):
        kind = Failure.BROKEN  # it answered, and not in HTTP
    return TransportFailed(kind, type(cause).__name__)
