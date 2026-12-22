"""What every request of a job goes through (light: a transport sends it): where it may go and
what is tried again.

- **One place.** A request goes to the profile's own scheme, host and port. A redirect or a next
  page that leads anywhere else is not followed (OFF_SITE_URL), so nothing the profile logs in
  with is ever sent elsewhere; within it, a GET follows five redirects at most, and a POST none.
  Only what a token is asked for with goes to another place, the profile's own address for it
  (`access.TokenAccess`).
- **Tried again** (the connector's `retries`, waiting 1, 2, 4... seconds, or what the
  server's Retry-After asks, 60 at most): what `connection` calls `Again`, and only a call that
  is safe to repeat (`Call.repeat`).

How much of an answer is read is `bodies`' to say.

Ported from debox dc3289409f21 (`modules/transfer/types/http.py`).
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol
from urllib.parse import quote, urljoin, urlsplit

from toft.dispatch.http.access import Access, Key
from toft.dispatch.http.bodies import Body
from toft.dispatch.http.connection import MAX_WAIT_S, Again, Connection
from toft.dispatch.http.errors import HttpErrors
from toft.dispatch.http.sites import PORTS, URL_CHARS, Site, encoded_query
from toft.dispatch.http.transport import USER_AGENT, Answer, Sent, Transport

if TYPE_CHECKING:
    from toft.dispatch.handler import HandlerContext
    from toft.dispatch.profiles import Profile

JSON_TYPE = "application/json"
REDIRECTS = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECTS = 5
PAGE_SECONDS = 900  # the longest one page may take to come, however steadily it drips


@dataclass(frozen=True, kw_only=True)
class Call:
    """One request of a call: what follows the profile's host (`target`: the path and the
    query, encoded), and whether it may be sent again."""

    method: str
    target: str = field(repr=False)
    body: bytes | None = field(default=None, repr=False)
    accept: str = JSON_TYPE
    repeat: bool = True


class HttpClient:
    """The requests of one job, on one profile's `site`. `headers` go with each, beside what
    `access` logs in with and what the connection writes itself."""

    def __init__(
        self,
        site: Site,
        connection: Connection,
        access: Access,
        *,
        retries: int = 0,
        headers: Sequence[tuple[str, str]] = (),
    ) -> None:
        self.profile = connection.errors.profile
        self._site, self._connection, self._access = site, connection, access
        self._retries, self._headers = retries, tuple(headers)

    def target(self, path: str, query: tuple[tuple[str, str], ...] = ()) -> str:
        """What follows the host for a filled `path` and `query`."""
        whole = (self._site.path + path) or "/"
        return f"{whole}?{encoded_query(query)}" if query else whole

    def exchange[T](
        self,
        call: Call,
        read: Callable[[Answer, Body], T],
        *,
        place: str,
        limit: int,
        raised_by: str,
        seconds: float | None = PAGE_SECONDS,
    ) -> T:
        """Send `call` and give what `read` makes of its answer, trying again as the module's
        docstring says: `read` starts anew each time. `place` names the answer in errors;
        `limit` and `raised_by` are `Body`'s."""
        for tried in itertools.count(1):
            try:
                with self._answered(call, place) as answer:
                    body = Body(
                        self._connection, answer, place, limit, raised_by=raised_by, seconds=seconds
                    )
                    return read(answer, body)
            except Again as again:
                if again.renewed:
                    continue
                if not call.repeat or tried > self._retries:
                    if tried > 1:
                        again.error.message += f" (tried {tried} times)"
                    raise again.error from None
                wait = min(2.0 ** (tried - 1), MAX_WAIT_S) if again.wait is None else again.wait
                self._connection.transport.pause(wait)
        raise AssertionError("unreachable")

    def reach(self, call: Call, place: str) -> int:
        """The status `call` is answered with, whatever it is, following no redirect."""
        try:
            with self._send(call, call.target, place) as answer:
                return answer.status
        except Again as again:
            raise again.error from None

    # -- one exchange --------------------------------------------------------------------

    def _answered(self, call: Call, place: str) -> Answer:
        """A success's answer, open; its redirects on the profile's own host followed."""
        target = call.target
        for _ in range(MAX_REDIRECTS + 1):
            answer = self._send(call, target, place)
            if 200 <= answer.status < 300:
                self._access.worked()
                return answer
            with answer:
                target = self._redirected(call, answer, target, place)
        raise self._connection.errors.too_many_redirects(place, MAX_REDIRECTS)

    def _redirected(self, call: Call, answer: Answer, target: str, place: str) -> str:
        """Where an answer that is no success leads on the profile's own host; raises for one
        that leads nowhere or elsewhere."""
        location = answer.header("Location")
        if answer.status in REDIRECTS and location is not None:
            if call.method != "GET":
                raise self._connection.errors.redirected(place, answer.status, call.method)
            return self.same_site(location, target, place, "a redirect")
        refused = self._connection.refused(answer, place, login=self._access.logs_in)
        if answer.status == 401 and not isinstance(refused, Again) and self._access.renewed():
            raise Again(refused, renewed=True)
        raise refused

    def same_site(self, link: str, current: str, place: str, what: str) -> str:
        """The target a server's `link` names, when it is on the profile's own scheme, host
        and port; OFF_SITE_URL otherwise. Only its path and query are kept, so whatever the
        link is made to look like, the request goes where every other does."""
        site, errors = self._site, self._connection.errors
        try:
            parts = urlsplit(urljoin(f"{site.origin}{current}", _ascii(link)))
            port = parts.port or PORTS.get(parts.scheme)
        except ValueError:
            raise errors.off_site(place, what) from None
        host = (parts.hostname or "").lower()
        ours = (site.scheme, site.host.strip("[]").lower(), site.port)
        if (parts.scheme, host, port) != ours or "@" in parts.netloc:
            raise errors.off_site(place, what)
        path = quote(parts.path, safe=URL_CHARS) or "/"
        query = quote(parts.query, safe=URL_CHARS + "?")
        return f"{path}?{query}" if query else path

    def _send(self, call: Call, target: str, place: str) -> Answer:
        headers = {
            "accept": ("Accept", call.accept),
            "user-agent": ("User-Agent", USER_AGENT),
            **{name.lower(): (name, value) for name, value in self._headers},
            "accept-encoding": ("Accept-Encoding", "gzip"),
        }
        if call.body is not None:
            headers["content-type"] = ("Content-Type", JSON_TYPE)
        if (login := self._access.header()) is not None:
            headers[login[0].lower()] = login
        sent = Sent(
            method=call.method,
            site=self._site,
            target=target,
            headers=tuple(headers.values()),
            body=call.body,
        )
        return self._connection.send(sent, place)


class Patience(Protocol):
    """What a platform's connector config says of its server: how long a job waits for each part
    of an answer, and how often it asks again."""

    @property
    def timeout_s(self) -> float: ...

    @property
    def retries(self) -> int: ...


def job_client(
    profile: Profile[Any, Patience],
    secret: str,
    context: HandlerContext,
    *,
    site: Site,
    errors: HttpErrors,
    transport: Transport,
    access: Callable[[Key], Access],
    headers: Sequence[tuple[str, str]] = (),
) -> HttpClient:
    """The client of the job in `context`, on `profile`, whose requests go to `site` through
    `transport`. `access` makes what the profile logs in with of its `secret` ("" for none)."""
    connection = Connection(errors=errors, transport=transport, timeout_s=profile.config.timeout_s)
    key = Key(
        profile=profile.name,
        secret=secret,
        connection=connection,
        mark_secret=context.mark_secret,
    )
    return HttpClient(
        site, connection, access(key), retries=profile.config.retries, headers=headers
    )


def _ascii(link: str) -> str:
    """A server's link as plain ASCII, everything else in it percent-encoded: a line break, a
    space or a backslash is then only text."""
    try:
        raw = link.encode("latin-1")  # how a header's bytes are read
    except UnicodeEncodeError:
        raw = link.encode("utf-8", "replace")
    return "".join(chr(b) if 0x21 <= b < 0x7F and b != 0x5C else f"%{b:02X}" for b in raw)
