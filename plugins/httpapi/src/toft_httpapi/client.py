"""What every request of a job goes through (light: a transport sends it): where it may go and
what is tried again.

- **One place.** A request goes to the profile's own scheme, host and port. A redirect or a next
  page that leads anywhere else is not followed (OFF_SITE_URL), so nothing the profile logs in
  with is ever sent elsewhere; within it, a GET follows five redirects at most, and a POST none.
  Only `oauth_client`'s client secret goes to another place, the profile's own `login_url`
  (`toft_httpapi.logins`).
- **Tried again** (the connector's `retries`, waiting 1, 2, 4... seconds, or what the API's
  Retry-After asks, 60 at most): what `toft_httpapi.connection` calls `Again`, and only a call
  that is safe to repeat (a GET; a POST when the call says `repeat_post`).

How much of an answer is read is `toft_httpapi.bodies`' to say.

Ported from debox dc3289409f21 (`modules/transfer/types/http.py`).
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import quote, urljoin, urlsplit

from toft.contracts import Issue
from toft.core.shell import word
from toft_httpapi import errors
from toft_httpapi.bodies import Body
from toft_httpapi.connection import MAX_WAIT_S, Again, Connection
from toft_httpapi.logins import Key
from toft_httpapi.settings import HttpSettings
from toft_httpapi.sites import PORTS, URL_CHARS
from toft_httpapi.templates import encoded_query
from toft_httpapi.transport import USER_AGENT, Answer, Sent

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
    """The requests of one job, on one profile."""

    def __init__(self, settings: HttpSettings, key: Key, retries: int) -> None:
        self.profile, self.settings = key.profile, settings
        self._connection: Connection = key.connection
        self._access = settings.login.access(key)
        self._retries = retries

    @property
    def warnings(self) -> tuple[Issue, ...]:
        setting = self.settings.in_the_clear
        if setting is None:
            return ()
        return (
            Issue(
                "SECRET_NOT_ENCRYPTED",
                f"profile {self.profile!r} sends its secret over plain http, which anyone on the "
                "way can read, and a proxy this computer is set up with",
                f"Use the API's https address: toft vault edit {word(self.profile)} --settings "
                f"{setting}=https://HOST/PATH",
            ),
        )

    def target(self, path: str, query: tuple[tuple[str, str], ...] = ()) -> str:
        """What follows the host for a filled `path` and `query`."""
        whole = (self.settings.site.path + path) or "/"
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
        raise errors.outside(
            "TOO_MANY_REDIRECTS",
            f"profile {self.profile!r}: {place} was redirected more than {MAX_REDIRECTS} times",
            "The API sends the call in a circle: check `path` against its documentation.",
        )

    def _redirected(self, call: Call, answer: Answer, target: str, place: str) -> str:
        """Where an answer that is no success leads on the profile's own host; raises for one
        that leads nowhere or elsewhere."""
        location = answer.header("Location")
        if answer.status in REDIRECTS and location is not None:
            if call.method != "GET":
                raise errors.outside(
                    "REDIRECTED",
                    f"profile {self.profile!r}: the API answered {place} with "
                    f"{errors.status_text(answer.status)}, and a {call.method} is not sent on",
                    "Give the path the API answers itself (a missing or extra / at its end is "
                    "the usual cause).",
                )
            return self.same_site(location, target, place, "a redirect")
        refused = self._connection.refused(answer, place, login=self.settings.logs_in)
        if answer.status == 401 and not isinstance(refused, Again) and self._access.renewed():
            raise Again(refused, renewed=True)
        raise refused

    def same_site(self, link: str, current: str, place: str, what: str) -> str:
        """The target a server's `link` names, when it is on the profile's own scheme, host
        and port; OFF_SITE_URL otherwise. Only its path and query are kept, so whatever the
        link is made to look like, the request goes where every other does."""
        site = self.settings.site
        try:
            parts = urlsplit(urljoin(f"{site.origin}{current}", _ascii(link)))
            port = parts.port or PORTS.get(parts.scheme)
        except ValueError:
            raise errors.off_site(self.profile, place, what) from None
        host = (parts.hostname or "").lower()
        ours = (site.scheme, site.host.strip("[]").lower(), site.port)
        if (parts.scheme, host, port) != ours or "@" in parts.netloc:
            raise errors.off_site(self.profile, place, what)
        path = quote(parts.path, safe=URL_CHARS) or "/"
        query = quote(parts.query, safe=URL_CHARS + "?")
        return f"{path}?{query}" if query else path

    def _send(self, call: Call, target: str, place: str) -> Answer:
        headers = {
            "accept": ("Accept", call.accept),
            "user-agent": ("User-Agent", USER_AGENT),
            **{name.lower(): (name, value) for name, value in self.settings.headers},
            "accept-encoding": ("Accept-Encoding", "gzip"),
        }
        if call.body is not None:
            headers["content-type"] = ("Content-Type", JSON_TYPE)
        if (login := self._access.header()) is not None:
            headers[login[0].lower()] = login
        sent = Sent(
            method=call.method,
            site=self.settings.site,
            target=target,
            headers=tuple(headers.values()),
            body=call.body,
        )
        return self._connection.send(sent, place)


def _ascii(link: str) -> str:
    """A server's link as plain ASCII, everything else in it percent-encoded: a line break, a
    space or a backslash is then only text."""
    try:
        raw = link.encode("latin-1")  # how a header's bytes are read
    except UnicodeEncodeError:
        raw = link.encode("utf-8", "replace")
    return "".join(chr(b) if 0x21 <= b < 0x7F and b != 0x5C else f"%{b:02X}" for b in raw)
