"""The ways a profile's secret is sent, one class for each `login` (light: a login that asks
for a token does so through the job's connection).

A `Login` is a profile's own settings for its way of logging in, read while a call is planned.
In the job `Login.access` gives the header each request carries. The secret itself is sent in a
header only, never in an address *(owner)*; `oauth_client`'s goes in the body of its token
request, to its own `login_url`, whose redirects are not followed.

Ported from debox dc3289409f21 (`modules/transfer/types/http.py`).
"""

from __future__ import annotations

import base64
import dataclasses
import json
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, ClassVar, Self

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft.dispatch.profiles import settings_invalid, text_setting
from toft_httpapi import errors
from toft_httpapi.bodies import Body
from toft_httpapi.connection import Again, Connection
from toft_httpapi.sites import Site, parse_site
from toft_httpapi.templates import encoded_query
from toft_httpapi.transport import USER_AGENT, Answer, Sent

TOKEN_BYTES = 1024 * 1024
TOKEN_SECONDS = 900
HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]{1,100}")
# what a profile's own header may not be: a login, and what the connection itself writes
NOT_HEADERS = frozenset(
    {
        "accept-encoding",
        "authorization",
        "connection",
        "content-encoding",
        "content-length",
        "cookie",
        "expect",
        "host",
        "keep-alive",
        "proxy-authorization",
        "proxy-connection",
        "range",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)
_ONE_LINE = re.compile(r"[\x21-\x7e](?:[\x20-\x7e]*[\x21-\x7e])?")


class LoginKind(StrEnum):
    """What a profile's `login` setting may say."""

    NONE = "none"
    BEARER = "bearer"
    BASIC = "basic"
    API_KEY_HEADER = "api_key_header"
    OAUTH_CLIENT = "oauth_client"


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

    def header(self) -> tuple[str, str] | None:
        """The header each request carries; None for none."""
        return self._header

    def worked(self) -> None:
        """An answer came with the header."""

    def renewed(self) -> bool:
        """Whether a 401 only says that what the header held ran out: the next has it anew."""
        return False


class Login(ABC):
    """One way of logging in: the profile's settings for it."""

    kind: ClassVar[LoginKind]
    uses: ClassVar[tuple[str, ...]] = ()  # its settings, beside base_url, login and the headers

    @classmethod
    def read(cls, profile: str, settings: Mapping[str, Any], site: Site) -> Self:
        """The login as a profile on `site` sets it, SETTINGS_INVALID for one it can't use."""
        return cls()

    @abstractmethod
    def access(self, key: Key) -> Access: ...

    @property
    def token_site(self) -> Site | None:
        """The other place the secret goes, when there is one."""
        return None


@dataclass(frozen=True)
class NoLogin(Login):
    kind = LoginKind.NONE

    def access(self, key: Key) -> Access:
        return Access()


@dataclass(frozen=True)
class Bearer(Login):
    kind = LoginKind.BEARER

    def access(self, key: Key) -> Access:
        return Access("Authorization", f"Bearer {key.in_a_header()}")


@dataclass(frozen=True)
class Basic(Login):
    kind = LoginKind.BASIC
    uses = ("user",)
    user: str

    @classmethod
    def read(cls, profile: str, settings: Mapping[str, Any], site: Site) -> Self:
        user = text_setting(profile, settings, "user", "--settings user=USER")
        if ":" in user:
            raise settings_invalid(
                profile,
                "its `user` holds a colon, which a basic login has no way to send",
                "--settings user=USER",
            )
        return cls(user)

    def access(self, key: Key) -> Access:
        pair = base64.b64encode(f"{self.user}:{key.secret}".encode()).decode("ascii")
        key.mark_secret(pair)
        return Access("Authorization", f"Basic {pair}")


@dataclass(frozen=True)
class ApiKeyHeader(Login):
    kind = LoginKind.API_KEY_HEADER
    uses = ("login_header",)
    name: str = "X-API-Key"

    @classmethod
    def read(cls, profile: str, settings: Mapping[str, Any], site: Site) -> Self:
        if settings.get("login_header") is None:
            return cls()
        fix = "--settings login_header=X-API-Key"
        name = text_setting(profile, settings, "login_header", fix)
        if not HEADER_NAME.fullmatch(name) or name.lower() in NOT_HEADERS - {"authorization"}:
            raise settings_invalid(
                profile, "its `login_header` is no header's name a key goes in", fix
            )
        return cls(name)

    def access(self, key: Key) -> Access:
        return Access(self.name, key.in_a_header())


@dataclass(frozen=True)
class OAuthClient(Login):
    kind = LoginKind.OAUTH_CLIENT
    uses = ("login_url", "client_id", "scope")
    login_url: Site  # its path is the whole path
    client_id: str
    scope: str | None = None

    @classmethod
    def read(cls, profile: str, settings: Mapping[str, Any], site: Site) -> Self:
        fix = "--settings login_url=https://HOST/oauth/token"
        login_url = parse_site(profile, settings, "login_url", fix)
        if login_url.scheme != "https" and site.scheme == "https":
            raise settings_invalid(profile, "its `login_url` is not https, and base_url is", fix)
        client_id = text_setting(profile, settings, "client_id", "--settings client_id=CLIENT_ID")
        scope = None
        if settings.get("scope") is not None:
            scope = text_setting(profile, settings, "scope", "--settings scope=SCOPE")
        return cls(login_url, client_id, scope)

    @property
    def token_site(self) -> Site | None:
        return self.login_url

    def access(self, key: Key) -> Access:
        return _Token(self, key)


LOGINS: dict[LoginKind, type[Login]] = {
    login.kind: login for login in (NoLogin, Bearer, Basic, ApiKeyHeader, OAuthClient)
}


class _Token(Access):
    """A token for the profile's client, asked for with the first request, and once more when
    one that worked is refused."""

    PLACE = "its token request"

    def __init__(self, login: OAuthClient, key: Key) -> None:
        super().__init__()
        self._login, self._key = login, key
        self._connection = dataclasses.replace(key.connection, setting="login_url")
        self._works = False  # an answer came with it: a later 401 means it ran out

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
        form = [
            ("grant_type", "client_credentials"),
            ("client_id", self._login.client_id),
            ("client_secret", self._key.secret),
            *([("scope", self._login.scope)] if self._login.scope else []),
        ]
        sent = Sent(
            method="POST",
            site=self._login.login_url,
            target=self._login.login_url.path or "/",
            headers=(
                ("Accept", "application/json"),
                ("User-Agent", USER_AGENT),
                ("Accept-Encoding", "gzip"),
                ("Content-Type", "application/x-www-form-urlencoded"),
            ),
            body=encoded_query(form).encode("ascii"),
        )
        with self._connection.send(sent, self.PLACE) as answer:
            token = self._read(answer)
        self._key.mark_secret(token)
        return token

    def _read(self, answer: Answer) -> str:
        if not 200 <= answer.status < 300:
            refused = self._connection.refused(answer, self.PLACE, login=True)
            if isinstance(refused, Again):
                raise refused
            raise self._none(f"was answered with {errors.status_text(answer.status)}")
        body = Body(self._connection, answer, self.PLACE, TOKEN_BYTES, seconds=TOKEN_SECONDS)
        try:
            document = json.loads(body.read())
        except (ValueError, RecursionError):
            document = None
        token = document.get("access_token") if isinstance(document, dict) else None
        if not isinstance(token, str) or not _ONE_LINE.fullmatch(token):
            raise self._none("was answered without a token")
        return token

    def _none(self, why: str) -> HandlerError:
        name = word(self._key.profile)
        return HandlerError(
            ErrorCategory.PERMISSION,
            "TOKEN_REFUSED",
            f"profile {self._key.profile!r}: {self.PLACE} {why}",
            f"Check its login_url, client_id and scope (toft vault show {name}), then give its "
            f"client secret again: toft vault edit {name} --secret -",
        )
