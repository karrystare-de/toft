"""How a job's requests say who asks (light: a token is asked for through the job's connection).

The secret is sent in a header only, never in an address *(owner)*; what a token is asked for
with goes in the body of that request, to the profile's own address for it, whose redirects are
not followed.
"""

from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft.dispatch.http.bodies import Body
from toft.dispatch.http.connection import Again, Connection, may_pass
from toft.dispatch.http.errors import status_text
from toft.dispatch.http.sites import Site, encoded_query
from toft.dispatch.http.transport import USER_AGENT, Answer, Sent

TOKEN_BYTES = 1024 * 1024
TOKEN_SECONDS = 900
# a refusal's answer only says why: no one waits long for it
REFUSAL_BYTES = 64 * 1024
REFUSAL_SECONDS = 10
_ONE_LINE = re.compile(r"[\x21-\x7e](?:[\x20-\x7e]*[\x21-\x7e])?")
# why a token is refused: OAuth's own words for it (RFC 6749 5.2) and OpenID Connect's for a
# person who must do something. A server's answer is told apart by these and never repeated
OAUTH_ERRORS = frozenset(
    {
        "invalid_request",
        "invalid_client",
        "invalid_grant",
        "unauthorized_client",
        "unsupported_grant_type",
        "invalid_scope",
        "interaction_required",
        "login_required",
        "consent_required",
    }
)


@dataclass(frozen=True, kw_only=True)
class Key:
    """A profile's secret in a job, and what a login needs to use it."""

    profile: str
    secret: str = field(repr=False)
    connection: Connection
    mark_secret: Callable[[str], None]  # keeps what is made of the secret out of every output

    def in_a_header(self) -> str:
        """The secret as a header carries it: one line of plain characters."""
        if not _ONE_LINE.fullmatch(self.secret):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "SECRET_INVALID",
                f"the secret of profile {self.profile!r} holds a line break, a space at an end or "
                "a character no header can carry",
                "Copy it again without the line's end: toft vault edit "
                f"{word(self.profile)} --secret -",
            )
        return self.secret


class Access:
    """A login at work in one job."""

    def __init__(self, name: str = "", value: str = "") -> None:
        self._header = (name, value) if name else None

    @property
    def logs_in(self) -> bool:
        """Whether a request carries a secret."""
        return self._header is not None

    def header(self) -> tuple[str, str] | None:
        """The header each request carries; None for none."""
        return self._header

    def worked(self) -> None:
        """An answer came with the header."""

    def renewed(self) -> bool:
        """Whether a 401 only says that what the header held ran out: the next has it anew."""
        return False


@dataclass(frozen=True)
class NoToken:
    """An answer to a token request that holds none: why, in toft's own words, and what the
    server said it with, when that is one of OAUTH_ERRORS."""

    why: str
    error: str | None = None


class TokenAccess(Access):
    """A token asked for with the first request, and once more when one that worked is refused:
    `form` is posted to `site`, which the profile's `login_url` names. `refused` gives the error
    for an answer without a token."""

    PLACE = "its token request"

    def __init__(
        self,
        site: Site,
        form: Sequence[tuple[str, str]],
        key: Key,
        refused: Callable[[NoToken], HandlerError],
    ) -> None:
        super().__init__()
        self._site, self._form, self._key, self._refused = site, tuple(form), key, refused
        there = key.connection.errors.at_sign_in()
        self._connection = dataclasses.replace(key.connection, errors=there)
        self._works = False  # an answer came with it: a later 401 means it ran out

    @property
    def logs_in(self) -> bool:
        return True

    def header(self) -> tuple[str, str] | None:
        if self._header is None:
            self._header = ("Authorization", f"Bearer {self._new()}")
        return self._header

    def worked(self) -> None:
        self._works = True

    def renewed(self) -> bool:
        if not self._works:
            return False
        self._header, self._works = None, False
        return True

    def _new(self) -> str:
        sent = Sent(
            method="POST",
            site=self._site,
            target=self._site.path or "/",
            headers=(
                ("Accept", "application/json"),
                ("User-Agent", USER_AGENT),
                ("Accept-Encoding", "gzip"),
                ("Content-Type", "application/x-www-form-urlencoded"),
            ),
            body=encoded_query(self._form).encode("ascii"),
        )
        with self._connection.send(sent, self.PLACE) as answer:
            token = self._read(answer)
        self._key.mark_secret(token)
        return token

    def _read(self, answer: Answer) -> str:
        if may_pass(answer):
            error = self._connection.errors.token_not_given(self.PLACE, answer.status)
            raise self._connection.later(answer, error)
        if not 200 <= answer.status < 300:
            why = f"was answered with {status_text(answer.status)}"
            raise self._refused(NoToken(why, self._said(answer)))
        token = self._document(answer, TOKEN_BYTES, TOKEN_SECONDS).get("access_token")
        if not isinstance(token, str) or not _ONE_LINE.fullmatch(token):
            raise self._refused(NoToken("was answered without a token"))
        return token

    def _said(self, answer: Answer) -> str | None:
        """OAuth's word for why there is no token, when the answer holds one of them."""
        try:
            said = self._document(answer, REFUSAL_BYTES, REFUSAL_SECONDS).get("error")
        except (Again, HandlerError):  # the refusal is what matters, not that its text is broken
            return None
        return said if isinstance(said, str) and said in OAUTH_ERRORS else None

    def _document(self, answer: Answer, limit: int, seconds: float) -> Mapping[str, object]:
        body = Body(self._connection, answer, self.PLACE, limit, seconds=seconds)
        try:
            document = json.loads(body.read())
        except (ValueError, RecursionError):
            document = None
        return document if isinstance(document, dict) else {}
