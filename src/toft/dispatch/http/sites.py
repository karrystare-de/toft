"""The places a profile's requests go (light: no request is sent): a scheme, a host and a port,
read from a setting, and the path every request's own is added to.

A refusal names the setting, never its value.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, quote_plus, urlsplit

from toft.core.errors import HandlerError
from toft.dispatch.profiles import settings_invalid, text_setting

PORTS = {"http": 80, "https": 443}
URL_CHARS = "%/:@!$&'()*+,;=~"  # what an address's path keeps as it is, beside letters and -._
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,252})|\[[0-9A-Fa-f:.]{2,45}\]")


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

    @property
    def in_the_clear(self) -> bool:
        """Whether what is sent there crosses a network unencrypted."""
        return self.scheme == "http" and not self.loopback


def encoded_query(pairs: Sequence[tuple[str, str]]) -> str:
    """Names and values as a query, or as a form's body, carries them."""
    return "&".join(f"{quote_plus(name)}={quote_plus(value)}" for name, value in pairs)


def parse_site(
    profile: str,
    settings: Mapping[str, Any],
    key: str,
    fix: str,
    *,
    query: str = "only the host and a path go in it",
) -> Site:
    """The place a URL setting names, http or https. `query` tells who gave it a query what to do
    with that."""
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
        raise bad(f"holds a query or a fragment: {query}")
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
