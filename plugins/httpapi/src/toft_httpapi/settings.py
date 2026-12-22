"""A profile's settings as a request is made with them (light: no request is sent).

They are read while a call is planned, in main, so a profile that can't connect fails before a
runtime is chosen, and again in the job. A refusal names the setting, never its value.

- `base_url`: `https://HOST[:PORT][/PATH]`, the part every call's `path` is added to. No login,
  query or fragment in it.
- `login`: how the profile's secret is sent. `bearer` (Authorization: Bearer), `basic` (with
  `user`), `api_key_header` (in the header `login_header`, X-API-Key by default),
  `api_key_query` (in the address, as the parameter `login_param`, api_key by default),
  `oauth_client` (the client secret of `client_id`, sent to `login_url` for a token; `scope`
  if it takes one), or `none` (the default).
- `header_NAME`: one more header for each request, its `_` sent as `-` (`header_x_tenant=7`
  is `x-tenant: 7`). None is a secret: the vault refuses a setting named like one.

Ported from debox dc3289409f21 (`modules/transfer/types/http.py`), whose `headers` was one JSON
object and `token_url` a name the vault now keeps for secrets. `verify_tls` is not ported: a
certificate is always verified.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft.dispatch.profiles import known_settings, settings_invalid, text_setting
from toft_httpapi.configs import HTTP

LOGINS = ("none", "bearer", "basic", "api_key_header", "api_key_query", "oauth_client")
PORTS = {"http": 80, "https": 443}
_KEYS = (
    "base_url",
    "login",
    "user",
    "login_header",
    "login_param",
    "login_url",
    "client_id",
    "scope",
)
HEADER = "header_"  # and the header's name: one setting for each
# the settings each way of logging in uses, beside base_url, login and the headers
_USED = {
    "none": (),
    "bearer": (),
    "basic": ("user",),
    "api_key_header": ("login_header",),
    "api_key_query": ("login_param",),
    "oauth_client": ("login_url", "client_id", "scope"),
}
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,252})|\[[0-9A-Fa-f:.]{2,45}\]")
_HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]{1,100}")
_HEADER_VALUE = re.compile(r"[\x20-\x7e]*")
# what a profile's own header may not be: a login, and what the connection itself writes
_NOT_HEADERS = frozenset(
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
URL_CHARS = "%/:@!$&'()*+,;=~"  # what an address's path keeps as it is, beside letters and -._
_HEADER_FIX = "--settings header_accept_language=en"
BASE_URL = "--settings base_url=https://HOST/PATH"


@dataclass(frozen=True)
class Site:
    """The one place a profile's requests go: scheme, host and port, and the path before
    every call's."""

    scheme: str
    host: str  # an IPv6 address in its brackets
    port: int
    path: str = ""  # starts with / and ends without one, or is empty

    @property
    def netloc(self) -> str:
        """The host, with its port when it is not the scheme's own."""
        return self.host if self.port == PORTS[self.scheme] else f"{self.host}:{self.port}"

    @property
    def origin(self) -> str:
        return f"{self.scheme}://{self.netloc}"

    @property
    def loopback(self) -> bool:
        """Whether it is this machine, which plain http reaches without crossing a network."""
        if self.host.lower() == "localhost":
            return True
        try:
            return ipaddress.ip_address(self.host.strip("[]")).is_loopback
        except ValueError:  # a name, whatever it starts with
            return False


@dataclass(frozen=True)
class HttpSettings:
    site: Site
    login: str
    headers: tuple[tuple[str, str], ...]
    user: str | None = None
    login_header: str = "X-API-Key"
    login_param: str = "api_key"
    login_site: Site | None = None  # oauth_client's login_url; its path is the whole path
    client_id: str | None = None
    scope: str | None = None

    @property
    def logs_in(self) -> bool:
        """Whether a request carries the profile's secret."""
        return self.login != "none"

    @property
    def in_the_clear(self) -> str | None:
        """The setting whose address takes the secret, or its token, unencrypted across a
        network; None when none does."""
        if self.logs_in:
            for setting, site in (("login_url", self.login_site), ("base_url", self.site)):
                if site is not None and site.scheme == "http" and not site.loopback:
                    return setting
        return None


def http_settings(profile: str, settings: Mapping[str, Any]) -> HttpSettings:
    """A profile's settings, each read and found usable: SETTINGS_INVALID otherwise."""
    own = {k: v for k, v in settings.items() if not k.startswith(HEADER)}
    known_settings(profile, own, HTTP, _KEYS)
    site = parse_site(profile, settings, "base_url", BASE_URL)
    login = settings.get("login")
    login = "none" if login is None else login
    if login not in LOGINS:
        listed = ", ".join(LOGINS)
        raise settings_invalid(profile, f"its `login` setting is none of {listed}", "--settings "
                               "login=bearer")  # fmt: skip
    for key in ("user", "login_header", "login_param", "login_url", "client_id", "scope"):
        if settings.get(key) is not None and key not in _USED[login]:
            raise settings_invalid(
                profile,
                f"its `{key}` setting is not used with login {login}",
                f"--settings {key}=null",
            )
    more: dict[str, Any] = {}
    if login == "basic":
        more["user"] = text_setting(profile, settings, "user", "--settings user=USER")
        if ":" in more["user"]:
            raise settings_invalid(
                profile, "its `user` holds a colon, which a basic login has no way to send",
                "--settings user=USER",
            )  # fmt: skip
    if login == "api_key_header" and settings.get("login_header") is not None:
        name = text_setting(profile, settings, "login_header", "--settings login_header=X-API-Key")
        if not _HEADER_NAME.fullmatch(name) or name.lower() in _NOT_HEADERS - {"authorization"}:
            raise settings_invalid(
                profile, "its `login_header` is no header's name a key goes in",
                "--settings login_header=X-API-Key",
            )  # fmt: skip
        more["login_header"] = name
    if login == "api_key_query" and settings.get("login_param") is not None:
        fix = "--settings login_param=api_key"
        more["login_param"] = text_setting(profile, settings, "login_param", fix)
    if login == "oauth_client":
        fix = "--settings login_url=https://HOST/oauth/token"
        more["login_site"] = parse_site(profile, settings, "login_url", fix)
        if more["login_site"].scheme != "https" and site.scheme == "https":
            raise settings_invalid(profile, "its `login_url` is not https, and base_url is", fix)
        client = "--settings client_id=CLIENT_ID"
        more["client_id"] = text_setting(profile, settings, "client_id", client)
        if settings.get("scope") is not None:
            more["scope"] = text_setting(profile, settings, "scope", "--settings scope=SCOPE")
    return HttpSettings(site, login, _headers(profile, settings), **more)


def refuse_no_secret(profile: str, settings: HttpSettings, has_secret: bool) -> None:
    """NO_SECRET for a profile that logs in and has none; and a secret nothing says how to
    send is refused too, for every call would go without it."""
    if settings.logs_in and not has_secret:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NO_SECRET",
            f"profile {profile!r} logs in with {settings.login} and has no secret",
            f"Give it one: toft vault edit {word(profile)} --secret -",
        )


def refuse_unused_secret(profile: str, settings: Mapping[str, Any], has_secret: bool) -> None:
    if has_secret and settings.get("login") is None:
        raise settings_invalid(
            profile,
            "it has a secret, and no `login` setting says how the API takes it (bearer, basic, "
            "api_key_header, api_key_query, oauth_client; none: do not send it)",
            "--settings login=bearer",
        )


def parse_site(profile: str, settings: Mapping[str, Any], key: str, fix: str) -> Site:
    """The place a URL setting names."""
    text = text_setting(profile, settings, key, fix)

    def bad(what: str) -> HandlerError:
        return settings_invalid(profile, f"its `{key}` {what}", fix)

    if not text.isascii() or re.search(r"[\x00-\x20\x7f\\]", text):
        raise bad("holds a space, a backslash or a character no address has (write a host in "
                  "another script as xn--...)")  # fmt: skip
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        raise bad("is not an address") from None
    if parts.scheme not in PORTS:
        raise bad("does not start with https:// (or http://)")
    if "?" in text or "#" in text:
        raise bad("holds a query or a fragment: parameters go in each call's params")
    host = parts.netloc.rpartition(":")[0] if port is not None else parts.netloc.rstrip(":")
    if not _HOST.fullmatch(host):
        raise bad("names no host")
    if port == 0:
        raise bad("has a port that is not 1 to 65535")
    path = parts.path.rstrip("/")
    if any(s in (".", "..") for s in path.split("/")) or "//" in path:
        raise bad("has a path with an empty, `.` or `..` part")
    path = quote(path, safe=URL_CHARS)
    return Site(parts.scheme, host, port or PORTS[parts.scheme], path)


def _headers(profile: str, settings: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    """The profile's own headers: none a login, none the connection's, none with a line
    break (which would end the header and start another)."""
    out: dict[str, str] = {}
    for key, value in settings.items():
        if not key.startswith(HEADER) or value is None:
            continue
        name = key.removeprefix(HEADER).replace("_", "-").lower()
        if not name.strip("-"):
            raise settings_invalid(profile, f"its `{key}` setting names no header", _HEADER_FIX)
        if name in _NOT_HEADERS:
            raise settings_invalid(
                profile,
                f"its `{key}` setting is a header the login or the connection writes itself",
                f"--settings {key}=null",
            )
        text = str(value).lower() if isinstance(value, bool) else str(value)
        if not _HEADER_VALUE.fullmatch(text):
            raise settings_invalid(
                profile, f"its `{key}` setting is not text on one line of plain letters",
                _HEADER_FIX,
            )  # fmt: skip
        out[name] = text
    return tuple(out.items())
