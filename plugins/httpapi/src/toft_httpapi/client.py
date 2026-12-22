"""What every request of a job goes through (light: a transport sends it): how it logs in,
where it may go, what is tried again and how much of an answer is read.

- **One place.** A request goes to the profile's own scheme, host and port. A redirect or a next
  page that leads anywhere else is not followed (OFF_SITE_URL), so nothing the profile logs in
  with is ever sent elsewhere; within it, a GET follows five redirects at most, and a POST none.
  Only `oauth_client`'s client secret goes to another place, the profile's own `login_url`,
  whose redirects are not followed at all.
- **Tried again** (the connector's `retries`, waiting 1, 2, 4... seconds, or what the API's
  Retry-After asks, 60 at most): a 429, a 5xx, and a connection that failed, timed out or broke
  off; only a call that is safe to repeat (a GET; a POST when the call says `repeat_post`).
  A certificate that does not verify is never tried again, and never let pass.
- **Read to a limit.** An answer is read in pieces, unpacked (gzip, deflate) as it comes, and
  given up at the limit, whichever size reaches it first: as sent, or unpacked. One that ends
  before its Content-Length, or before its packing does, is RESPONSE_INCOMPLETE.

Ported from debox dc3289409f21 (`modules/transfer/types/http.py`).
"""

from __future__ import annotations

import base64
import itertools
import json
import re
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote, quote_plus, unquote_plus, urljoin, urlsplit

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft_httpapi import errors
from toft_httpapi.configs import HttpConfig
from toft_httpapi.settings import PORTS, URL_CHARS, HttpSettings
from toft_httpapi.templates import encoded_query
from toft_httpapi.transport import Answer, Failure, Sent, Transport, TransportFailed

USER_AGENT = "toft"
JSON_TYPE = "application/json"
REDIRECTS = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECTS = 5
MAX_WAIT_S = 60  # the longest wait before a request is tried again, whatever the API asks
READ_BYTES = 64 * 1024
PAGE_SECONDS = 900  # the longest one page may take to come, however steadily it drips
TOKEN_BYTES = 1024 * 1024
_LENGTH = re.compile(r"[0-9]{1,18}")
_ONE_LINE = re.compile(r"[\x21-\x7e](?:[\x20-\x7e]*[\x21-\x7e])?")


@dataclass(frozen=True, kw_only=True)
class Call:
    """One request of a call: what follows the profile's host (`target`: the path and the
    query, encoded, without the profile's key), and whether it may be sent again."""

    method: str
    target: str = field(repr=False)
    body: bytes | None = field(default=None, repr=False)
    accept: str = JSON_TYPE
    repeat: bool = True


class _Again(Exception):
    """An exchange that may be tried again: the error if it is not, and the wait the API
    asked for. `renewed`: the login's token ran out and the API did nothing with the call, so
    any call is sent once more with a new one."""

    def __init__(self, error: HandlerError, wait: float | None = None, *, renewed: bool = False):
        super().__init__(error.code)
        self.error, self.wait, self.renewed = error, wait, renewed


class Body:
    """An answer's body: its bytes unpacked, in pieces, to `limit` at most."""

    def __init__(
        self,
        client: HttpClient,
        answer: Answer,
        place: str,
        limit: int,
        limit_name: str | None,
        seconds: float | None,
    ) -> None:
        self._client, self._answer, self._place = client, answer, place
        self._limit, self._limit_name, self._seconds = limit, limit_name, seconds
        self.size = 0  # the bytes given so far

    def chunks(self) -> Iterator[bytes]:
        expected = self._expected()
        if expected is not None and expected > self._limit:
            raise self._too_large()
        unpack = self._unpacker()
        started, received = self._client.transport.clock(), 0
        while True:
            try:
                data = self._answer.read(READ_BYTES)
            except TransportFailed as exc:
                raise self._client.failed(exc, self._place) from None
            if not data:
                break
            received += len(data)
            if received > self._limit:
                raise self._too_large()
            for piece in unpack.pieces(data):
                self.size += len(piece)
                if self.size > self._limit:
                    raise self._too_large()
                yield piece
            spent = self._client.transport.clock() - started
            if self._seconds is not None and spent > self._seconds:
                raise self._client.too_slow(
                    self._place, self._seconds, "Ask for less at a time: paginate with a limit."
                )
        if (expected is not None and received < expected) or not unpack.whole:
            raise _Again(errors.incomplete(self._client.profile, self._place))

    def read(self) -> bytes:
        return b"".join(self.chunks())

    def _expected(self) -> int | None:
        """The length the API says the body has, when it says one that can be compared."""
        if self._answer.header("Transfer-Encoding"):
            return None
        said = (self._answer.header("Content-Length") or "").strip()
        return int(said) if _LENGTH.fullmatch(said) else None

    def _unpacker(self) -> _Plain | _Packed:
        coding = (self._answer.header("Content-Encoding") or "").strip().lower()
        if coding in ("", "identity"):
            return _Plain()
        if coding in ("gzip", "x-gzip", "deflate"):
            return _Packed(self)
        raise errors.outside(
            "ENCODING_NOT_SUPPORTED",
            f"profile {self._client.profile!r}: {self._place} is packed in a way toft did not ask "
            "for and can't unpack",
            "toft asks for gzip or no packing: the API must answer what is asked of it.",
        )

    def _too_large(self) -> HandlerError:
        return errors.too_large(self._client.profile, self._place, self._limit, self._limit_name)

    def broken(self) -> HandlerError:
        return errors.outside(
            "RESPONSE_UNREADABLE",
            f"profile {self._client.profile!r}: {self._place} is not packed as it says it is",
            "The API says its answer is gzip or deflate, and it is not: run it again, or tell "
            "the API's owner.",
        )


class _Plain:
    whole = True

    def pieces(self, data: bytes) -> Iterator[bytes]:
        yield data


class _Packed:
    """gzip (one member after another) or deflate, unpacked READ_BYTES at a time, so an answer
    that unpacks to a thousand times its size is given up at the limit, never held."""

    def __init__(self, body: Body) -> None:
        self._body = body
        self._inflate = zlib.decompressobj(zlib.MAX_WBITS | 32)  # its header says which
        self._begun = False

    @property
    def whole(self) -> bool:
        return self._inflate.eof or not self._begun

    def pieces(self, data: bytes) -> Iterator[bytes]:
        while data:
            if self._inflate.eof:  # another member follows; zeros after the last are padding
                data = data.lstrip(b"\0")
                if not data:
                    return
                self._inflate = zlib.decompressobj(zlib.MAX_WBITS | 32)
            self._begun = True
            try:
                piece = self._inflate.decompress(data, READ_BYTES)
            except zlib.error:
                raise self._body.broken() from None
            if piece:
                yield piece
            data = self._inflate.unused_data if self._inflate.eof else self._inflate.unconsumed_tail


class HttpClient:
    """The requests of one job, on one profile."""

    def __init__(
        self,
        *,
        profile: str,
        settings: HttpSettings,
        secret: str | None,
        config: HttpConfig,
        transport: Transport,
        mark_secret: Callable[[str], None],
    ) -> None:
        self.profile, self.settings, self.config = profile, settings, config
        self.transport = transport
        self._secret, self._mark_secret = secret, mark_secret
        self._token: str | None = None
        self._token_works = False  # an answer came with it: a later 401 means it ran out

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
        limit_name: str,
        seconds: float | None = PAGE_SECONDS,
    ) -> T:
        """Send `call` and give what `read` makes of its answer, trying again as the module's
        docstring says: `read` starts anew each time. `place` names the answer in errors."""
        for tried in itertools.count(1):
            try:
                with self._answered(call, place) as answer:
                    body = Body(self, answer, place, limit, limit_name, seconds)
                    return read(answer, body)
            except _Again as again:
                if again.renewed:
                    continue
                if not call.repeat or tried > self.config.retries:
                    if tried > 1:
                        again.error.message += f" (tried {tried} times)"
                    raise again.error from None
                wait = again.wait
                self.transport.pause(min(2.0 ** (tried - 1), MAX_WAIT_S) if wait is None else wait)
        raise AssertionError("unreachable")

    def reach(self, call: Call, place: str) -> int:
        """The status `call` is answered with, whatever it is, following no redirect."""
        try:
            with self._send(call, call.target) as answer:
                return answer.status
        except TransportFailed as exc:
            raise self.failed(exc, place).error from None
        except _Again as again:  # its token request
            raise again.error from None

    # -- one exchange --------------------------------------------------------------------

    def _answered(self, call: Call, place: str) -> Answer:
        """A success's answer, open; its redirects on the profile's own host followed."""
        target = call.target
        for _ in range(MAX_REDIRECTS + 1):
            try:
                answer = self._send(call, target)
            except TransportFailed as exc:
                raise self.failed(exc, place) from None
            if 200 <= answer.status < 300:
                self._token_works = self._token is not None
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
        status, location = answer.status, answer.header("Location")
        if status in REDIRECTS and location is not None:
            if call.method != "GET":
                raise errors.outside(
                    "REDIRECTED",
                    f"profile {self.profile!r}: the API answered {place} with "
                    f"{errors.status_text(status)}, and a {call.method} is not sent on",
                    "Give the path the API answers itself (a missing or extra / at its end is "
                    "the usual cause).",
                )
            return self.same_site(location, target, place, "a redirect")
        error = errors.status_refused(self.profile, place, status, login=self.settings.logs_in)
        if status == 401 and self._token_works:  # the token ran out: get another, once
            self._token, self._token_works = None, False
            raise _Again(error, renewed=True)
        if status == 429 or status >= 500:
            raise _Again(error, retry_after(answer.header("Retry-After")))
        raise error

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

    def _send(self, call: Call, target: str) -> Answer:
        headers = {
            "accept": ("Accept", call.accept),
            "user-agent": ("User-Agent", USER_AGENT),
            **{name.lower(): (name, value) for name, value in self.settings.headers},
            "accept-encoding": ("Accept-Encoding", "gzip"),
        }
        if call.body is not None:
            headers["content-type"] = ("Content-Type", JSON_TYPE)
        for name, value in self._login():
            headers[name.lower()] = (name, value)
        sent = Sent(
            method=call.method,
            site=self.settings.site,
            target=self._with_key(target),
            headers=tuple(headers.values()),
            body=call.body,
        )
        return self.transport.send(sent, self.config.timeout_s)

    # -- the login -------------------------------------------------------------------------

    def _login(self) -> tuple[tuple[str, str], ...]:
        """The header that logs a request in, when a header does."""
        s = self.settings
        if s.login == "bearer":
            return (("Authorization", f"Bearer {self._header_secret()}"),)
        if s.login == "api_key_header":
            return ((s.login_header, self._header_secret()),)
        if s.login == "basic":
            pair = base64.b64encode(f"{s.user}:{self._secret or ''}".encode()).decode("ascii")
            self._mark_secret(pair)
            return (("Authorization", f"Basic {pair}"),)
        if s.login == "oauth_client":
            if self._token is None:
                self._token = self._new_token()
            return (("Authorization", f"Bearer {self._token}"),)
        return ()

    def _with_key(self, target: str) -> str:
        """`target` with the profile's key as its parameter, in place of any it has."""
        if self.settings.login != "api_key_query":
            return target
        name = self.settings.login_param
        path, _, query = target.partition("?")
        kept = [p for p in query.split("&") if p and unquote_plus(p.partition("=")[0]) != name]
        return f"{path}?{'&'.join([*kept, f'{quote_plus(name)}={quote_plus(self._secret or "")}'])}"

    def _header_secret(self) -> str:
        """The secret as a header carries it: one line of plain characters."""
        secret = self._secret or ""
        if not _ONE_LINE.fullmatch(secret):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "SECRET_INVALID",
                f"the secret of profile {self.profile!r} holds a line break, a space at an end or "
                "a character no header can carry",
                "Copy it again without the line's end: toft vault edit "
                f"{word(self.profile)} --secret -",
            )
        return secret

    def _new_token(self) -> str:
        """A token for the profile's client, from its `login_url`."""
        s, place = self.settings, "its token request"
        assert s.login_site is not None, "oauth_client's settings name a login_url"
        form = [("grant_type", "client_credentials"), ("client_id", s.client_id or "")]
        form.append(("client_secret", self._secret or ""))
        if s.scope:
            form.append(("scope", s.scope))
        sent = Sent(
            method="POST",
            site=s.login_site,
            target=s.login_site.path or "/",
            headers=(
                ("Accept", JSON_TYPE),
                ("User-Agent", USER_AGENT),
                ("Accept-Encoding", "gzip"),
                ("Content-Type", "application/x-www-form-urlencoded"),
            ),
            body=encoded_query(form).encode("ascii"),
        )
        try:
            with self.transport.send(sent, self.config.timeout_s) as answer:
                if answer.status == 429 or answer.status >= 500:
                    error = errors.status_refused(self.profile, place, answer.status, login=True)
                    raise _Again(error, retry_after(answer.header("Retry-After")))
                if not 200 <= answer.status < 300:
                    raise self._no_token(f"was answered with {errors.status_text(answer.status)}")
                data = Body(self, answer, place, TOKEN_BYTES, None, PAGE_SECONDS).read()
        except TransportFailed as exc:
            raise self.failed(exc, place) from None
        token = _access_token(data)
        if token is None:
            raise self._no_token("was answered without a token")
        self._mark_secret(token)
        return token

    def _no_token(self, why: str) -> HandlerError:
        name = word(self.profile)
        return HandlerError(
            ErrorCategory.PERMISSION,
            "TOKEN_REFUSED",
            f"profile {self.profile!r}: its token request {why}",
            f"Check its login_url, client_id and scope (toft vault show {name}), then give its "
            f"client secret again: toft vault edit {name} --secret -",
        )

    # -- words -------------------------------------------------------------------------------

    def failed(self, exc: TransportFailed, place: str) -> _Again:
        """An exchange the connection failed: what to raise for it. A failure of TLS is raised
        as itself, for no second try makes a certificate good."""
        name, said = word(self.profile), f"profile {self.profile!r}: {place}"
        if exc.kind is Failure.TLS:
            raise errors.outside(
                "TLS_FAILED",
                f"{said}: no verified TLS connection to the server could be made ({exc.error})",
                "toft always verifies a server's certificate, and no setting turns that off. "
                f"Check base_url's host and port (toft vault show {name}); for a company's own "
                "certificate, add its authority to this computer's trusted certificates, or name "
                "its file in SSL_CERT_FILE.",
            )
        if exc.kind is Failure.TIMEOUT:
            more = f"toft vault edit {name} --connector timeout_s=120"
            fix = f"Run it again; ask for less at a time, or give the profile more time: {more}"
            return _Again(self.too_slow(place, self.config.timeout_s, fix))
        if exc.kind is Failure.BROKEN:
            return _Again(errors.incomplete(self.profile, place))
        return _Again(
            errors.outside(
                "HTTP_UNREACHABLE",
                f"{said}: the server could not be reached ({exc.error})",
                f"Check the host and port in base_url (toft vault show {name}) and that this "
                "machine can reach them (a VPN, a proxy, a firewall); then run it again.",
            )
        )

    def too_slow(self, place: str, seconds: float, fix: str) -> HandlerError:
        return errors.outside(
            "HTTP_TIMEOUT",
            f"profile {self.profile!r}: {place} took longer than {seconds:g} seconds",
            fix,
        )


def retry_after(value: str | None) -> float | None:
    """How long the API asks to wait, in seconds or until a date, MAX_WAIT_S at most; None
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
    return min(max((when - datetime.now(UTC)).total_seconds(), 0.0), float(MAX_WAIT_S))


def _ascii(link: str) -> str:
    """A server's link as plain ASCII, everything else in it percent-encoded: a line break, a
    space or a backslash is then only text."""
    try:
        raw = link.encode("latin-1")  # how a header's bytes are read
    except UnicodeEncodeError:
        raw = link.encode("utf-8", "replace")
    return "".join(chr(b) if 0x21 <= b < 0x7F and b != 0x5C else f"%{b:02X}" for b in raw)


def _access_token(data: bytes) -> str | None:
    try:
        document = json.loads(data)
    except (ValueError, RecursionError):
        return None
    token = document.get("access_token") if isinstance(document, dict) else None
    return token if isinstance(token, str) and _ONE_LINE.fullmatch(token) else None
