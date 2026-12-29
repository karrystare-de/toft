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
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, ClassVar, Self

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft.dispatch.http import Access, Key, NoToken, Site, TokenAccess, parse_site
from toft.dispatch.profiles import settings_invalid, text_setting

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


class LoginKind(StrEnum):
    """What a profile's `login` setting may say."""

    NONE = "none"
    BEARER = "bearer"
    BASIC = "basic"
    API_KEY_HEADER = "api_key_header"
    OAUTH_CLIENT = "oauth_client"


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
        form = [
            ("grant_type", "client_credentials"),
            ("client_id", self.client_id),
            ("client_secret", key.secret),
            *([("scope", self.scope)] if self.scope else []),
        ]
        return TokenAccess(self.login_url, form, key, _token_refused(key.profile))


LOGINS: dict[LoginKind, type[Login]] = {
    login.kind: login for login in (NoLogin, Bearer, Basic, ApiKeyHeader, OAuthClient)
}


def _token_refused(profile: str) -> Callable[[NoToken], HandlerError]:
    def refused(answer: NoToken) -> HandlerError:
        name = word(profile)
        return HandlerError(
            ErrorCategory.PERMISSION,
            "TOKEN_REFUSED",
            f"with profile {profile!r}, {TokenAccess.PLACE} {answer.why}",
            f"Check its login_url, client_id and scope (toft vault show {name}), then give its "
            f"client secret again: toft vault edit {name} --secret -",
        )

    return refused
