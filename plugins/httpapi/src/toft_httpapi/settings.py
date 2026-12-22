"""A profile's settings as a request is made with them (light: no request is sent).

They are read while a call is planned, in main, so a profile that can't connect fails before a
runtime is chosen, and again in the job. A refusal names the setting, never its value.

- `base_url`: `https://HOST[:PORT][/PATH]`, the part every call's `path` is added to. No login,
  query or fragment in it.
- `login`: how the profile's secret is sent, never in the address *(owner)*. `bearer`
  (Authorization: Bearer), `basic` (with `user`), `api_key_header` (in the header
  `login_header`, X-API-Key by default), `oauth_client` (the client secret of `client_id`, sent
  to `login_url` for a token; `scope` if it takes one), or `none` (the default). Each is a class
  in `toft_httpapi.logins`.
- `header_NAME`: one more header for each request, its `_` sent as `-` (`header_x_tenant=7`
  is `x-tenant: 7`). None is a secret: the vault refuses a setting named like one.

Ported from debox dc3289409f21 (`modules/transfer/types/http.py`), whose `headers` was one JSON
object and `token_url` a name the vault now keeps for secrets. `verify_tls` is not ported: a
certificate is always verified.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft.dispatch.profiles import known_settings, settings_invalid
from toft_httpapi.configs import HTTP
from toft_httpapi.logins import LOGINS, NOT_HEADERS, Login, LoginKind
from toft_httpapi.sites import Site, parse_site

HEADER = "header_"  # and the header's name: one setting for each
BASE_URL = "--settings base_url=https://HOST/PATH"
_LOGIN_KEYS = tuple(key for login in LOGINS.values() for key in login.uses)
_KEYS = ("base_url", "login", *_LOGIN_KEYS)
_HEADER_VALUE = re.compile(r"[\x20-\x7e]*")
_HEADER_FIX = "--settings header_accept_language=en"


@dataclass(frozen=True)
class HttpSettings:
    site: Site
    login: Login
    headers: tuple[tuple[str, str], ...]

    @property
    def logs_in(self) -> bool:
        """Whether a request carries the profile's secret."""
        return self.login.kind is not LoginKind.NONE

    @property
    def in_the_clear(self) -> str | None:
        """The setting whose address takes the secret, or its token, unencrypted across a
        network; None when none does."""
        if not self.logs_in:
            return None
        if self.login.token_site is not None and self.login.token_site.in_the_clear:
            return "login_url"
        return "base_url" if self.site.in_the_clear else None


def http_settings(profile: str, settings: Mapping[str, Any]) -> HttpSettings:
    """A profile's settings, each read and found usable: SETTINGS_INVALID otherwise."""
    own = {k: v for k, v in settings.items() if not k.startswith(HEADER)}
    known_settings(profile, own, HTTP, _KEYS)
    site = parse_site(profile, settings, "base_url", BASE_URL)
    said = settings.get("login")
    if said is not None and said not in LOGINS:
        what = f"its `login` setting is none of {', '.join(LOGINS)}"
        raise settings_invalid(profile, what, "--settings login=bearer")
    login = LOGINS[LoginKind.NONE if said is None else LoginKind(said)]
    for key in _LOGIN_KEYS:
        if settings.get(key) is not None and key not in login.uses:
            raise settings_invalid(
                profile,
                f"its `{key}` setting is not used with login {login.kind}",
                f"--settings {key}=null",
            )
    return HttpSettings(site, login.read(profile, settings, site), _headers(profile, settings))


def refuse_no_secret(profile: str, settings: HttpSettings, has_secret: bool) -> None:
    """NO_SECRET for a profile that logs in and has none."""
    if settings.logs_in and not has_secret:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NO_SECRET",
            f"profile {profile!r} logs in with {settings.login.kind} and has no secret",
            f"Give it one: toft vault edit {word(profile)} --secret -",
        )


def refuse_unused_secret(profile: str, settings: Mapping[str, Any], has_secret: bool) -> None:
    """SETTINGS_INVALID for a profile with a secret and no `login`: nothing says how the API
    takes it, and every call would go without it."""
    if has_secret and settings.get("login") is None:
        kinds = ", ".join(kind for kind in LOGINS if kind is not LoginKind.NONE)
        raise settings_invalid(
            profile,
            f"it has a secret, and no `login` setting says how the API takes it ({kinds}; "
            "none: do not send it)",
            "--settings login=bearer",
        )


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
        if name in NOT_HEADERS:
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
