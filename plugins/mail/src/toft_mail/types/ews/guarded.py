"""exchangelib's own classes, and requests' under it, where they would take a word for something:
where a request goes, what it asks, how large an answer is, how long it takes, and what kinds of
attachment there are.

Every request passes `Watch` just before it leaves, whatever in exchangelib made it:

- **it goes to the profile's own server**, whose certificate is verified as every other
  connection of toft's is (the computer's own authorities, or SSL_CERT_FILE);
- **it only reads**: an operation that is not in `READS` is never sent;
- **its answer is counted as it comes**, unpacked, up to what the caller gave, and a page of
  messages within the time a call may take for them.

They are made inside functions, since exchangelib is imported only once a job connects."""

from __future__ import annotations

import ssl
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import cache
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import urlsplit
from xml.etree import ElementTree

from toft.dispatch.http import Failure, HttpErrors, Site, TransportFailed
from toft.dispatch.http.transport import USER_AGENT

if TYPE_CHECKING:
    import requests
    from exchangelib import Account

READS = frozenset({"GetFolder", "FindFolder", "FindItem", "GetItem", "GetAttachment"})
PIECE = 64 * 1024  # bytes of an answer read at a time
_BODY = "{http://schemas.xmlsoap.org/soap/envelope/}Body"
_PORTS = {"https": 443, "http": 80}


class NotARead(Exception):
    """A request that is not one of `READS`, or leads elsewhere: a fault of toft's, stopped
    before it was sent."""


@dataclass
class Watch:
    """What the requests of one mailbox are held to. `asking` sets the rest for one step."""

    site: Site
    errors: HttpErrors
    timeout_s: float
    place: str = ""  # what is asked for, in the words of an error
    limit: int = 0  # bytes one answer may have
    raised_by: str = ""  # the config field that raises it
    preface: int | None = None  # bytes it may have so far, while nothing of a file has come
    tick: Callable[[], None] = field(default=lambda: None)  # raises once a step takes too long
    status: int = 0  # the last answer's

    def leaving(self, request: requests.PreparedRequest) -> None:
        self.tick()
        self.status = 0
        to = urlsplit(request.url or "")
        port = to.port or _PORTS.get(to.scheme)
        if (to.scheme, to.hostname, port) != (
            self.site.scheme,
            self.site.host.lower(),
            self.site.port,
        ):
            raise NotARead("a request to another server than the profile's")
        asked = [e.tag.rpartition("}")[2] for e in _body(request.body)]
        if len(asked) != 1 or asked[0] not in READS:
            raise NotARead(f"a request that does not only read: {asked[0] if asked else 'none'}")

    def failed(self, exc: Exception, kind: Failure) -> Exception:
        """The error for a request with no whole answer, told by its type alone."""
        failure = TransportFailed(kind, type(exc).__name__)
        return self.errors.connection_failed(self.place, failure, self.timeout_s, "server")

    def arrived(self, response: requests.Response) -> None:
        """Hold an answer to its limit: by the length it says first, then piece by piece."""
        self.status = response.status_code
        packed = response.headers.get("Content-Encoding", "identity").strip().lower()
        if packed not in ("", "identity"):
            raise self.errors.encoding_not_supported(self.place)
        said = response.headers.get("Content-Length", "")
        if said.isascii() and said.isdigit() and int(said[:30]) > self.limit:
            raise self._too_large()
        _counted(response.raw, self)

    def _too_large(self) -> Exception:
        return self.errors.too_large(self.place, self.limit, self.raised_by)

    def came(self, size: int) -> None:
        """`size` bytes of one answer have come so far."""
        self.tick()
        if self.preface is not None and size > self.preface:
            raise ValueError("an answer that never comes to its file")
        if size > self.limit:
            raise self._too_large()


def _body(document: Any) -> ElementTree.Element | list[ElementTree.Element]:
    """What a request asks: the elements in its SOAP body."""
    if not isinstance(document, bytes):
        return []
    found = ElementTree.fromstring(document).find(_BODY)
    return [] if found is None else found


def _counted(raw: Any, watch: Watch) -> None:
    """Make each piece read from `raw` (urllib3's own answer: the NTLM login reads its socket)
    pass the watch. requests reads a page by `stream`, exchangelib a file by `read`; both wait
    here for what one packet brings, not for as many bytes as they ask: a server that sends one
    a second would else be waited for as long as it likes."""
    from urllib3.exceptions import HTTPError, ReadTimeoutError

    some, total = raw.read1, 0

    def read(most: int = PIECE, **_: Any) -> bytes:
        nonlocal total
        try:
            piece = some(most)
        except HTTPError as exc:
            late = isinstance(exc, ReadTimeoutError)
            raise watch.failed(exc, Failure.TIMEOUT if late else Failure.BROKEN) from None
        total += len(piece)
        watch.came(total)
        return piece

    def stream(most: int = PIECE, **_: Any) -> Iterator[bytes]:
        while piece := read(most):
            yield piece

    raw.read, raw.stream = read, stream


@cache
def _adapter() -> type[requests.adapters.HTTPAdapter]:
    import requests

    class Watched(requests.adapters.HTTPAdapter):
        """Sends what `watch` lets through, with this computer's own certificate authorities."""

        def __init__(self, watch: Watch) -> None:
            self._watch, self._tls = watch, ssl.create_default_context()
            # one connection: NTLM signs in the connection, not a request
            super().__init__(pool_connections=1, pool_maxsize=1, max_retries=0, pool_block=True)

        def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
            super().init_poolmanager(*args, ssl_context=self._tls, **kwargs)

        def proxy_manager_for(self, proxy: str, **kwargs: Any) -> Any:
            return super().proxy_manager_for(proxy, ssl_context=self._tls, **kwargs)

        def cert_verify(self, *args: Any, **kwargs: Any) -> None:
            """Nothing to add to the context: requests would bring authorities of its own."""

        def send(
            self,
            request: requests.PreparedRequest,
            stream: bool = False,
            timeout: Any = None,
            verify: Any = True,
            cert: Any = None,
            proxies: Any = None,
        ) -> requests.Response:
            watch = self._watch
            watch.leaving(request)
            request.headers["Accept-Encoding"] = "identity"
            if watch.site.loopback:  # a proxy would only carry the login off this computer
                proxies = {}
            try:
                response = super().send(request, stream, timeout, True, None, proxies)
            except requests.exceptions.SSLError as exc:
                raise watch.failed(exc, Failure.TLS) from None
            except requests.exceptions.Timeout as exc:
                raise watch.failed(exc, Failure.TIMEOUT) from None
            except requests.exceptions.RequestException as exc:
                raise watch.failed(exc, Failure.UNREACHABLE) from None
            try:
                watch.arrived(response)
            except BaseException:
                response.close()
                raise
            return response

    return Watched


def connected(watch: Watch, mailbox: str, user: str, password: str) -> Account:
    """exchangelib's account for `mailbox`, whose every request `watch` sees. Nothing is sent
    yet, and nothing of it is kept for another account: exchangelib keeps each connection it
    makes, with the password, for as long as the process lives."""
    from exchangelib import DELEGATE, NTLM, UTC, Account, Configuration, Credentials, Version
    from exchangelib.protocol import Protocol, close_connections
    from exchangelib.version import EXCHANGE_2013_SP1

    class Watched(Protocol):
        TIMEOUT = watch.timeout_s
        USERAGENT = USER_AGENT

        @classmethod
        def raw_session(cls, prefix: str, **kwargs: Any) -> requests.Session:
            session = super().raw_session(prefix, **kwargs)
            session.adapters.clear()
            session.mount("", _adapter()(watch))  # for every address, not the server's alone
            return session

    config = Configuration(
        service_endpoint=f"{watch.site.origin}{watch.site.path}",
        credentials=Credentials(user, password),
        auth_type=NTLM,  # not asked of the server, which could ask for the password itself
        version=Version(EXCHANGE_2013_SP1),  # where to start: the server says which it is
    )
    account = Account(
        mailbox,
        config=config,
        autodiscover=False,
        access_type=DELEGATE,
        locale="en_US",
        default_timezone=UTC,
    )
    account.protocol = type.__call__(Watched, config=config)  # past exchangelib's own cache
    close_connections()
    return account


class Services(NamedTuple):
    """exchangelib's services, each giving the server's own elements in place of an object: of
    an attachment exchangelib knows two kinds, and leaves out any other without a word."""

    folder: type[Any]
    folders: type[Any]
    messages: type[Any]
    message: type[Any]
    content: type[Any]


@cache
def services() -> Services:
    from exchangelib.services import FindFolder, FindItem, GetAttachment, GetFolder, GetItem

    def as_it_is(service: type[Any]) -> type[Any]:
        return type(service.__name__, (service,), {"_elems_to_objs": lambda self, elems: elems})

    return Services(
        as_it_is(GetFolder),
        as_it_is(FindFolder),
        as_it_is(FindItem),
        as_it_is(GetItem),
        GetAttachment,
    )
