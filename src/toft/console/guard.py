"""Which requests the console answers: those of the page it opened, on its own address.

A page of any site can make the owner's browser send a request to this machine. So every
request, a page's, a file's or a web socket's, passes these before anything reads it further:

- **Host** is `127.0.0.1:PORT`, given once. Another name that leads here (`localhost`, or a
  site's own name after DNS rebinding) is refused: its page would be another site's.
- **Origin**, when there is one, is the console's own; a request that changes something has
  one. `Sec-Fetch-Site`, when the browser says it, is the console's own page or the owner's own
  typing.
- **The token**, made at each start, in a cookie only the console's own requests carry
  (HttpOnly, SameSite=Strict). The link the console opens carries it once, and leads to an
  address without it. Anywhere else (an address, a query) it is refused: there it would be
  kept, in the browser's history or a run's params."""

from __future__ import annotations

import hmac
import secrets
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import unquote

HERE = "127.0.0.1"
CHANGES = frozenset({"POST"})
OWN_SITES = frozenset({"same-origin", "none"})  # none: typed, or opened by another program


class Headers(Protocol):
    def get_list(self, name: str) -> Sequence[str]: ...


@dataclass(frozen=True)
class Refusal:
    """Why a request is refused, and what to do."""

    code: str
    message: str
    hint: str


REOPEN = "Open the link toft console printed, or start it again: toft console"
NOT_HERE = Refusal("NOT_THIS_ADDRESS", "the request names another host than the console's", REOPEN)
NOT_OURS = Refusal("ANOTHER_SITE", "the request comes from another site than the console", REOPEN)
NO_TOKEN = Refusal("NO_TOKEN", "the request does not carry this console's token", REOPEN)
MISPLACED = Refusal(
    "TOKEN_MISPLACED",
    "the console's token is where it would be kept",
    "Leave the token out: the browser sends it by itself.",
)


@dataclass(frozen=True)
class Guard:
    """The console's address and token, and what it refuses."""

    port: int
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)

    @property
    def host(self) -> str:
        return f"{HERE}:{self.port}"

    @property
    def origin(self) -> str:
        return f"http://{self.host}"

    @property
    def link(self) -> str:
        """What the browser is opened with. It lets whoever has it in, while the console runs."""
        return f"{self.origin}{self.entry}"

    @property
    def entry(self) -> str:
        return f"/?token={self.token}"

    @property
    def cookie(self) -> str:
        """The cookie's name: it has the port, as cookies ignore ports and two consoles of
        this machine share one jar."""
        return f"toft_console_{self.port}"

    @property
    def set_cookie(self) -> str:
        return f"{self.cookie}={self.token}; Path=/; HttpOnly; SameSite=Strict"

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
        if self.enters(method, target):
            return None
        if not any(self._is_token(v) for v in self._cookies(headers)):
            return NO_TOKEN
        if self.token in target or self.token in unquote(target):
            return MISPLACED
        return None

    def enters(self, method: str, target: str) -> bool:
        """Whether the request is the console's link, opened."""
        return method == "GET" and _same(target, self.entry)

    def _is_token(self, value: str) -> bool:
        return _same(value, self.token)

    def _cookies(self, headers: Headers) -> list[str]:
        """Every value the request gives the console's cookie: another program of this machine
        may have set one of the same name."""
        sent = ";".join(headers.get_list("Cookie"))
        pairs = (part.partition("=") for part in sent.split(";"))
        return [value.strip() for name, _, value in pairs if name.strip() == self.cookie]


def _same(given: str, wanted: str) -> bool:
    """Compared in a time that tells nothing of `wanted`."""
    return hmac.compare_digest(given.encode("utf-8", "surrogatepass"), wanted.encode())
