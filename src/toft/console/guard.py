"""Which requests the console answers: those of the page it opened, on its own address.

A page of any site can make the owner's browser send a request to this machine. So every
request, a page's, a file's or a web socket's, passes these before anything reads it further:

- **Host** is `127.0.0.1:PORT`, given once. Another name that leads here (`localhost`, or a
  site's own name after DNS rebinding) is refused: its page would be another site's.
- **Origin**, when there is one, is the console's own; a request that changes something has
  one. `Sec-Fetch-Site`, when the browser says it, is the console's own page or the owner's own
  typing.
- **The cookie** holds a token made at each start, and only the console's own requests carry it
  (HttpOnly, SameSite=Strict).
- **The link** the console opens carries another token, and works once: it gives the browser the
  cookie, leads to an address without a token, and another link takes its place. The one that
  the browser keeps in its history is worth nothing. A browser that has the cookie is let in by
  any link. One that a page opens, or a service worker, lets nobody in and is used up: the
  console's page does neither, so it is of another program that had this address before.

Neither token is taken in another place (an address, a query, a body): there it would be kept,
in the browser's history or a run's params."""

from __future__ import annotations

import hmac
import re
import secrets
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import unquote

HERE = "127.0.0.1"
CHANGES = frozenset({"POST"})
OWN_SITES = frozenset({"same-origin", "none"})  # none: typed, or opened by another program
LINK = re.compile(r"/\?token=[\w-]*", re.ASCII)  # used or not
REDACTED = "<redacted>"


class Headers(Protocol):
    def get_list(self, name: str) -> Sequence[str]: ...


@dataclass(frozen=True)
class Refusal:
    """Why a request is refused, and what to do."""

    code: str
    message: str
    hint: str


REOPEN = (
    "Open the newest link in the terminal toft console runs in: each works once, and a fresh "
    "one shows when it was used. Or start it again: toft console"
)
NOT_HERE = Refusal("NOT_THIS_ADDRESS", "the request names another host than the console's", REOPEN)
NOT_OURS = Refusal("ANOTHER_SITE", "the request comes from another site than the console", REOPEN)
NO_TOKEN = Refusal(
    "NO_TOKEN", "this browser was not let in here, or the link it opened was used before", REOPEN
)
PASSED_ON = Refusal(
    "LINK_PASSED_ON",
    "the link was opened by a page that another program left at this address, and not by you",
    "What it left in this browser is removed now. Close its tabs, and open the newest link in the "
    "terminal toft console runs in. If this shows again, delete what the browser keeps of "
    "127.0.0.1 in its settings.",
)
MISPLACED = Refusal(
    "TOKEN_MISPLACED",
    "the console's token is where it would be kept",
    "Leave the token out: the browser sends it by itself.",
)


def _new_token() -> str:
    return secrets.token_urlsafe(32)


@dataclass
class Guard:
    """The console's address and tokens, and what it refuses."""

    port: int
    _cookie_token: str = field(default_factory=_new_token, repr=False)
    _link_token: str = field(default_factory=_new_token, repr=False)

    @property
    def host(self) -> str:
        return f"{HERE}:{self.port}"

    @property
    def origin(self) -> str:
        return f"http://{self.host}"

    @property
    def link(self) -> str:
        """What a browser is opened with: it lets in the first that opens it (`use`)."""
        return f"{self.origin}{self._entry}"

    @property
    def _entry(self) -> str:
        return f"/?token={self._link_token}"

    @property
    def cookie(self) -> str:
        """The cookie's name: it has the port, as cookies ignore ports and two consoles of
        this machine share one jar."""
        return f"toft_console_{self.port}"

    @property
    def set_cookie(self) -> str:
        return f"{self.cookie}={self._cookie_token}; Path=/; HttpOnly; SameSite=Strict"

    def refusal(self, method: str, target: str, headers: Headers) -> Refusal | None:
        """Why the request for `target` (its path and query, as sent) is refused; None when
        it is not."""
        if list(headers.get_list("Host")) != [self.host]:
            return NOT_HERE
        origins = list(headers.get_list("Origin"))
        if origins != [self.origin] and (origins or method in CHANGES):
            return NOT_OURS
        if not OWN_SITES.issuperset(headers.get_list("Sec-Fetch-Site")):
            return NOT_OURS
        if self.is_link(method, target) and _same(target, self._entry):
            return None
        if not self.let_in(headers):
            return NO_TOKEN
        if self.is_link(method, target):  # one used before, or another console's
            return None
        return self.misplaced(target)

    def misplaced(self, target: str) -> Refusal | None:
        """Why an address is refused that has the token in it."""
        return MISPLACED if any(map(self.holds_token, (target, unquote(target)))) else None

    def is_link(self, method: str, target: str) -> bool:
        """Whether the request opens a link of a console, used or not."""
        return method == "GET" and LINK.fullmatch(target) is not None

    def passed_on(self, headers: Headers) -> bool:
        """Whether a link is opened by a page or by a service worker, as the browser says it: the
        owner's own opening is no site's, and shows a page."""
        by = headers.get_list("Sec-Fetch-Site"), headers.get_list("Sec-Fetch-Dest")
        return not ({"none"}.issuperset(by[0]) and {"document"}.issuperset(by[1]))

    def use(self, target: str) -> bool:
        """A browser is let in by the link `target`. True when that was the one that works,
        which another then takes the place of: the browser gets the cookie."""
        if not _same(target, self._entry):
            return False
        self._link_token = _new_token()
        return True

    def holds_token(self, text: str) -> bool:
        """Whether `text` holds what would let a browser in."""
        return self._cookie_token in text or self._link_token in text

    def redacted(self, text: str) -> str:
        """`text` without what would let a browser in."""
        return text.replace(self._cookie_token, REDACTED).replace(self._link_token, REDACTED)

    def let_in(self, headers: Headers) -> bool:
        """Whether the request has the cookie of a browser that was let in."""
        return any(_same(v, self._cookie_token) for v in self._cookies(headers))

    def _cookies(self, headers: Headers) -> list[str]:
        """Every value the request gives the console's cookie: another program of this machine
        may have set one of the same name."""
        sent = ";".join(headers.get_list("Cookie"))
        pairs = (part.partition("=") for part in sent.split(";"))
        return [value.strip() for name, _, value in pairs if name.strip() == self.cookie]


READS = frozenset({"GET", "HEAD"})
IN_FRAME = re.compile(r"/lab(/tree/[^?]*)?")  # what the console's page puts in its frame


@dataclass(frozen=True)
class LabGuard:
    """Which requests a level's JupyterLab gets through the console (`toft.console.labs`): those of
    JupyterLab's own page, on the level's own address, from a browser that the console let in. As
    `Guard` does it: **Host** is that address; **Origin**, when there is one, is that address's,
    and a change or a web socket has one; the **cookie** is the console's (cookies ignore ports).

    That address is no other's, so `Sec-Fetch-Site` tells its own page from any other on this
    machine: the console's page, another level's JupyterLab, another program's. Those may do one
    thing, put JupyterLab's page in a frame. The console does, and for any other the browser then
    shows nothing, as the page says who may be around it (`frame-ancestors`)."""

    port: int
    console: Guard

    @property
    def host(self) -> str:
        return f"{HERE}:{self.port}"

    @property
    def origin(self) -> str:
        return f"http://{self.host}"

    def refusal(self, method: str, target: str, headers: Headers) -> Refusal | None:
        """Why the request for `target` is refused; None when it is not."""
        if list(headers.get_list("Host")) != [self.host]:
            return NOT_HERE
        origins = list(headers.get_list("Origin"))
        reads = method in READS and not headers.get_list("Upgrade")
        if origins != [self.origin] and (origins or not reads):
            return NOT_OURS
        own = OWN_SITES.issuperset(headers.get_list("Sec-Fetch-Site"))
        if not own and not (method == "GET" and self._in_frame(target, headers)):
            return NOT_OURS
        return self.console.misplaced(target) if self.console.let_in(headers) else NO_TOKEN

    def _in_frame(self, target: str, headers: Headers) -> bool:
        """Whether a page of this machine puts JupyterLab's page in a frame."""
        how = [headers.get_list(f"Sec-Fetch-{name}") for name in ("Site", "Mode", "Dest")]
        return how == [["same-site"], ["navigate"], ["iframe"]] and (
            IN_FRAME.fullmatch(target) is not None
        )


def _same(given: str, wanted: str) -> bool:
    """Compared in a time that tells nothing of `wanted`."""
    return hmac.compare_digest(given.encode("utf-8", "surrogatepass"), wanted.encode())
