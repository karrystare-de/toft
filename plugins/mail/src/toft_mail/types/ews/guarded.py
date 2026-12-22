"""exchangelib's own classes, and requests' under it, where they would take a word for something:
where a request goes, what it asks, how large an answer is, how long it takes, whether it is
whole, and what kinds of attachment there are.

Every request passes `Watch` just before it leaves, whatever in exchangelib made it:

- **it goes to the profile's own server**, whose certificate is verified as every other
  connection of toft's is (the computer's own authorities, or SSL_CERT_FILE);
- **it only reads**: an operation that is not in `READS` is never sent;
- **its answer is counted as it comes**, unpacked, up to what the caller gave, and a page of
  messages within the time a call may take for them;
- **its answer is whole** (`answers`), or it is none.

That rests on exchangelib's own insides, which another version may arrange otherwise. So the
connection an account uses is looked at before anything is sent through it, each method replaced
here must be there to replace, and an answer to a request the watch never saw is none
(`Unfamiliar`).

They are made inside functions, since exchangelib is imported only once a job connects."""

from __future__ import annotations

import ssl
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import cache, partial
from io import BytesIO
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import urlsplit
from xml.etree import ElementTree

from toft.dispatch.http import Failure, HttpErrors, Site, TransportFailed
from toft.dispatch.http.sites import PORTS
from toft.dispatch.http.transport import USER_AGENT
from toft_mail.types.ews import answers

if TYPE_CHECKING:
    import requests
    from exchangelib import Account

READS = frozenset({"GetFolder", "FindFolder", "FindItem", "GetItem", "GetAttachment"})
PIECE = 64 * 1024  # bytes of an answer read at a time
_BODY = "{http://schemas.xmlsoap.org/soap/envelope/}Body"


class NotARead(Exception):
    """A request that is not one of `READS`, or leads elsewhere: a fault of toft's, stopped
    before it was sent."""


class Unfamiliar(Exception):
    """exchangelib is not built as this module knows it, so nothing holds its requests."""


class NoLastPage(Exception):
    """Page after page, and never the last."""


@dataclass
class Watch:
    """What the requests of one mailbox are held to. `asking` sets the rest for one step."""

    site: Site
    errors: HttpErrors
    timeout_s: float
    place: str = ""  # what is asked for, in the words of an error
    limit: int = 0  # bytes one answer may have
    raised_by: str = ""  # the config field that raises it
    preface: int | None = None  # for a file: bytes the answer may have before the file's first
    pages: int | None = None  # answers one step may get
    tick: Callable[[], None] = field(default=lambda: None)  # raises once a step takes too long
    status: int = 0  # the last answer's
    sent: int = 0  # requests of this step
    answered: int = 0  # their answers, but those of a login on its way
    streams: bool = False  # this step's answer is a file, read as it comes

    def asking(
        self,
        place: str,
        limit: int,
        raised_by: str,
        tick: Callable[[], None],
        *,
        pages: int | None = None,
        preface: int | None = None,
    ) -> None:
        """What the next step's requests are held to: one with a `preface` reads a file."""
        self.place, self.limit, self.raised_by, self.tick = place, limit, raised_by, tick
        self.pages, self.preface, self.streams = pages, preface, preface is not None
        self.status = self.sent = self.answered = 0

    def leaving(self, request: requests.PreparedRequest) -> None:
        self.tick()
        self.status = 0
        if self.pages is not None and self.answered >= self.pages:
            raise NoLastPage
        to = urlsplit(request.url or "")
        port = to.port or PORTS.get(to.scheme)
        if (to.scheme, to.hostname, port) != (
            self.site.scheme,
            self.site.host.lower(),
            self.site.port,
        ):
            raise NotARead("a request to another server than the profile's")
        asked = [e.tag.rpartition("}")[2] for e in _body(request.body)]
        if len(asked) != 1 or asked[0] not in READS:
            raise NotARead(f"a request that does not only read: {asked[0] if asked else 'none'}")
        self.sent += 1

    def failed(self, exc: Exception, kind: Failure) -> Exception:
        """The error for a request with no whole answer, told by its type alone."""
        failure = TransportFailed(kind, type(exc).__name__)
        return self.errors.connection_failed(self.place, failure, self.timeout_s)

    def arrived(self, response: requests.Response) -> None:
        """Hold an answer to its limit: by the length it says first, then piece by piece. One
        with a page, or with a failure Exchange has a name for, is read to its end here."""
        self.status = response.status_code
        if self.status != 401:  # one step of the login, or its end
            self.answered += 1
        packed = response.headers.get("Content-Encoding", "identity").strip().lower()
        if packed not in ("", "identity"):
            raise self.errors.encoding_not_supported(self.place)
        said = response.headers.get("Content-Length", "")
        if said.isascii() and said.isdigit() and int(said[:30]) > self.limit:
            raise self._too_large()
        _counted(response.raw, self)
        if self.status == 500 or (self.status == 200 and not self.streams):
            page = answers.well_formed(b"".join(response.raw.stream()))
            response.raw = BytesIO(page)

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


def version() -> str:
    """exchangelib's own, for an error about it."""
    from importlib import metadata

    try:
        return metadata.version("exchangelib")
    except metadata.PackageNotFoundError:
        return "of no version"


def _in_place_of[C](theirs: type[C], **ours: Any) -> type[C]:
    """`theirs` with some of its own replaced; Unfamiliar when it has no such to replace."""
    if missing := [name for name in ours if not hasattr(theirs, name)]:
        raise Unfamiliar(f"{theirs.__name__} has no {missing[0]}")
    return type(theirs)(theirs.__name__, (theirs,), ours)


def connected(watch: Watch, mailbox: str, user: str, password: str) -> Account:
    """exchangelib's account for `mailbox`, whose every request `watch` sees. Nothing is sent
    yet, and nothing of it is kept for another account: exchangelib keeps each connection it
    makes, with the password, for as long as the process lives. Unfamiliar when the account's
    connection is not the watched one."""
    from exchangelib import DELEGATE, NTLM, UTC, Account, Configuration, Credentials, Version
    from exchangelib.protocol import Protocol, close_connections
    from exchangelib.version import EXCHANGE_2013_SP1

    def raw_session(cls: type[Any], prefix: str, **kwargs: Any) -> requests.Session:
        session = super(watched, cls).raw_session(prefix, **kwargs)
        session.adapters.clear()
        session.mount("", _adapter()(watch))  # for every address, not the server's alone
        return session

    watched = _in_place_of(
        Protocol,
        TIMEOUT=watch.timeout_s,
        USERAGENT=USER_AGENT,
        raw_session=classmethod(raw_session),
    )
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
    account.protocol = type.__call__(watched, config=config)  # past exchangelib's own cache
    close_connections()
    session = account.protocol.get_session()
    adapters = [type(adapter) for adapter in session.adapters.values()]
    account.protocol.release_session(session)
    if adapters != [_adapter()]:
        raise Unfamiliar("a connection the watch does not see")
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
    from exchangelib.errors import ResponseMessageError
    from exchangelib.services import FindFolder, FindItem, GetAttachment, GetFolder, GetItem
    from exchangelib.util import ElementNotFound

    as_it_is = {"_elems_to_objs": lambda self, elems: elems}

    def following(self: Any, page: Any) -> tuple[int, int | None]:
        """How much a page holds (exchangelib drops one of 0, and asks the server how much there
        is in all), and where the next begins; None after the last. exchangelib guesses when
        the two contradict each other, and may then end a list early."""
        held = sum(len(part) for part in page)
        if not len(page) and page.get("TotalItemsInView") != "0":
            raise ValueError("a page that holds nothing, of a list that does")
        if _flag(page.get("IncludesLastItemInRange")):
            return held, None
        after, at = int(page.get("IndexedPagingOffset")), getattr(self, "toft_at", 0)
        if after <= at:  # exchangelib would ask for the same page again
            raise NoLastPage
        self.toft_at = after
        return held, after

    def file(answer: Any) -> Iterator[bytes]:
        """The file's bytes: exchangelib hands on the answer itself while it streams one."""
        try:
            yield from answers.file_in(iter(partial(answer.raw.read, PIECE), b""))
        except answers.NoFile as exc:  # which exchangelib then looks for an error in
            raise ElementNotFound(str(exc), data=exc.answer) from None

    def soap_messages(self: Any, body: Any) -> Any:
        return file(body) if self.streaming else GetAttachment._get_soap_messages(self, body)

    return Services(
        _in_place_of(GetFolder, **as_it_is),
        _in_place_of(FindFolder, **as_it_is, _get_paging_values=following),
        _in_place_of(FindItem, **as_it_is, _get_paging_values=following),
        # each message's own failure comes in its place: exchangelib knows few that are
        _in_place_of(GetItem, **as_it_is, ERRORS_TO_CATCH_IN_RESPONSE=ResponseMessageError),
        _in_place_of(GetAttachment, _get_soap_messages=soap_messages),
    )


def _flag(value: str | None) -> bool:
    """An attribute that says yes or no; ValueError for one that does not."""
    if value not in ("true", "false", "1", "0"):
        raise ValueError("neither yes nor no")
    return value in ("true", "1")
