"""A profile's settings as a mailbox's connection needs them (light: no driver).

They are read while a call is planned, in main, so a profile that can't connect fails before a
runtime is chosen or built. A refusal names the setting, never its value.

On `owa` (Exchange Online):

- `mailbox`: the mailbox's address;
- `tenant_id` and `client_id`: the organisation's directory, and the app registered in it;
- `login`: `oauth_client` (the default: the app signs in for itself, with its client secret) or
  `oauth_device` (a person signed in once, and the secret is the refresh token that left);
- `login_url` and `graph_url`: Microsoft's own addresses, unless the organisation is in one of
  its other clouds.

On `ews` (Exchange on your own servers): `mailbox`, `server` (its host) and `user`
(`DOMAIN\\user`).

Ported from debox dc3289409f21 (`modules/transfer/types/owa.py`), whose `auth` and `authority` are
`login` and `login_url`: the vault keeps a name that begins like a login's for secrets.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft.dispatch.http import Site, parse_site
from toft.dispatch.profiles import known_settings, settings_invalid, text_setting
from toft_mail.configs import EWS, OWA

LOGIN_URL = "https://login.microsoftonline.com"
GRAPH_URL = "https://graph.microsoft.com/v1.0"
OWA_KEYS = ("mailbox", "tenant_id", "client_id", "login", "login_url", "graph_url")
EWS_KEYS = ("mailbox", "server", "user")
EWS_PATH = "/EWS/Exchange.asmx"
# Exchange Online's own hosts, which take no Exchange Web Services login of toft's
ONLINE = re.compile(r"(?:.*\.)?(?:office365|office|outlook)\.(?:com|us|cn|de)", re.I)
_ADDRESS = re.compile(r"[^\s@\"<>,;:\\/\x00-\x1f]{1,128}@[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252})")
_ID = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,253})")
_HOST = re.compile(r"([A-Za-z0-9](?:[A-Za-z0-9.-]{0,252}))(?::([0-9]{1,5}))?")
_ANY_TENANT = frozenset({"common", "organizations", "consumers"})


class LoginKind(StrEnum):
    """How toft signs in to Exchange Online: what a profile's `login` may say."""

    OAUTH_CLIENT = "oauth_client"
    OAUTH_DEVICE = "oauth_device"


@dataclass(frozen=True, kw_only=True)
class OwaSettings:
    mailbox: str
    tenant_id: str
    client_id: str
    login: LoginKind
    tokens: Site  # where a token is asked for: its path is the whole path
    graph: Site

    @property
    def scope(self) -> str:
        """What a token is asked for: what the app may already do in Graph, and no more."""
        return f"{self.graph.origin}/.default"

    @property
    def server(self) -> str:
        return self.graph.netloc


@dataclass(frozen=True, kw_only=True)
class EwsSettings:
    mailbox: str
    site: Site
    user: str

    @property
    def server(self) -> str:
        return self.site.netloc


def owa_settings(profile: str, settings: Mapping[str, Any]) -> OwaSettings:
    known_settings(profile, settings, OWA, OWA_KEYS)
    login = _login(profile, settings)
    tenant = _id(profile, settings, "tenant_id")
    if tenant.lower() in _ANY_TENANT:
        raise settings_invalid(
            profile,
            "its `tenant_id` names no one organisation",
            "--settings tenant_id=TENANT_ID (the directory's id, or its domain)",
        )
    tokens = _site(profile, settings, "login_url", LOGIN_URL)
    graph = _site(profile, settings, "graph_url", GRAPH_URL)
    path = f"{tokens.path}/{tenant}/oauth2/v2.0/token"
    return OwaSettings(
        mailbox=_mailbox(profile, settings),
        tenant_id=tenant,
        client_id=_id(profile, settings, "client_id"),
        login=login,
        tokens=Site(tokens.scheme, tokens.host, tokens.port, path),
        graph=graph,
    )


def ews_settings(profile: str, settings: Mapping[str, Any]) -> EwsSettings:
    known_settings(profile, settings, EWS, EWS_KEYS)
    fix = "--settings server=HOST"
    server = text_setting(profile, settings, "server", fix)
    found = _HOST.fullmatch(server)
    if found is None:
        raise settings_invalid(
            profile, "its `server` is more than a host's name (a scheme, a path or a user)", fix
        )
    if ONLINE.fullmatch(found[1]):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SETTINGS_INVALID",
            f"with profile {profile!r}, its `server` is Exchange Online's, where Microsoft is "
            "turning Exchange Web Services off; toft reads it on platform owa",
            "Make a profile on owa for it: toft vault add NAME --platform owa --settings "
            "mailbox=NAME@EXAMPLE.COM --settings tenant_id=TENANT_ID --settings "
            f"client_id=CLIENT_ID --secret -; then toft vault archive {word(profile)}",
        )
    port = int(found[2] or 443)
    if not 0 < port < 65536:
        raise settings_invalid(profile, "its `server` has a port that is not 1 to 65535", fix)
    return EwsSettings(
        mailbox=_mailbox(profile, settings),
        site=Site("https", found[1], port, EWS_PATH),
        user=text_setting(profile, settings, "user", "--settings 'user=DOMAIN\\USER'"),
    )


def _login(profile: str, settings: Mapping[str, Any]) -> LoginKind:
    said = settings.get("login")
    if said is None:
        return LoginKind.OAUTH_CLIENT
    if said not in list(LoginKind):
        what = f"its `login` setting is none of {', '.join(LoginKind)}"
        raise settings_invalid(profile, what, "--settings login=oauth_client")
    return LoginKind(said)


def _mailbox(profile: str, settings: Mapping[str, Any]) -> str:
    fix = "--settings mailbox=NAME@EXAMPLE.COM"
    address = text_setting(profile, settings, "mailbox", fix)
    if not _ADDRESS.fullmatch(address):
        raise settings_invalid(profile, "its `mailbox` is not a mailbox's address", fix)
    return address


def _id(profile: str, settings: Mapping[str, Any], key: str) -> str:
    fix = f"--settings {key}={key.upper()}"
    value = text_setting(profile, settings, key, fix)
    if not _ID.fullmatch(value) or ".." in value:
        what = f"its `{key}` is not an id as Entra ID shows it (letters, digits, - and .)"
        raise settings_invalid(profile, what, fix)
    return value


def _site(profile: str, settings: Mapping[str, Any], key: str, default: str) -> Site:
    fix = f"--settings {key}={default}"
    given = settings if settings.get(key) is not None else {key: default}
    site = parse_site(profile, given, key, fix)
    if site.scheme != "https" and not site.loopback:  # a token is as good as the secret
        raise settings_invalid(profile, f"its `{key}` is not https", fix)
    return site
