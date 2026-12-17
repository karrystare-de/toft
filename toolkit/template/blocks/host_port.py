"""The host port block: read a target typed as host, host:port, [v6]:port, a bare IPv6 address
or a URL (https://db01:8443/x) as a host and a port. A login in it (user:password@, a token as
the user, or user@ before a host) is dropped first, so it never reaches a connection, a
message or a report; a password may hold @ and /, so the login runs to the last @ a host
follows (kit_util's url_login). certexpiry, ntpcheck, portscan, snapshot, sshcheck, tcprelay
and tlsinspect carry it.

A target shown whole (netpath and proxycheck show what they were given) goes through
shown_target: its login, each path segment that looks like a credential and its fragment show
as ***. A segment looks like a credential by toft's rule for an index URL's path: a token known
by its shape, or a piece of 16 or more letters and digits, mixed. /health stays.

A carrier imports re, unquote (urllib.parse) and kit_util's TOKEN_SHAPE, bad_input and
url_login for it.
"""

from __future__ import annotations

import re
from urllib.parse import unquote

from kit_util import TOKEN_SHAPE, bad_input, url_login

# --- host port block: begin (from template/blocks/host_port.py; do not edit) ---

_HOST_PORT = re.compile(r"\[([^\]]+)\](?::(\d+))?|([^:\s\[\]@/]+)(?::(\d+))?|([0-9a-fA-F:]+)")


def bare_target(item: str) -> str:
    """``item`` without its scheme, login and path: https://hu:pw@db01:8443/x reads db01:8443."""
    item = item.strip()
    scheme, sep, rest = item.partition("://")
    if not sep:
        rest = item
    rest = url_login(f"x://{rest}")[1].partition("://")[2]
    if "@" in rest.split("/", 1)[0]:  # user@host with a login url_login cannot place
        rest = rest.rpartition("@")[2]
    return re.split(r"[/?#]", rest, maxsplit=1)[0]


def split_target(item: str, code: str = "BAD_TARGET") -> tuple[str, int | None]:
    """The host and port ``item`` names, the port None when it names none. Refuses with
    ``code`` when it is not host[:port] or the port is not 1 to 65535."""
    target = bare_target(item)
    match = _HOST_PORT.fullmatch(target)
    if not match:
        raise bad_input(code, f"Cannot read {target[:60]!r} as host or host:port.")
    host = match.group(1) or match.group(3) or match.group(5)
    text = match.group(2) or match.group(4)
    if text is None:
        return host, None
    port = int(text)
    if not 0 < port < 65536:
        raise bad_input(code, f"{target[:60]}: the port must be from 1 to 65535.")
    return host, port


def host_port(item: str, default_port: int | None, code: str = "BAD_TARGET") -> tuple[str, int]:
    """The host and port ``item`` names; ``default_port`` when it names none. With no default
    the port must be given."""
    host, port = split_target(item, code)
    port = port or default_port
    if port is None:
        raise bad_input(code, f"{bare_target(item)[:60]!r} names no port; write host:port.")
    return host, port


# A piece of a path segment (between - _ . ~) that no word or id of a path is: 16 or more
# letters and digits, mixed (a hex or base62 token; a UUID's pieces are shorter).
_RANDOM_PIECE = re.compile(r"(?=[A-Za-z0-9]*[A-Za-z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{16,}")
_TOKEN_IN_SEGMENT = re.compile(rf"\b(?:{TOKEN_SHAPE})")


def credential_segment(segment: str) -> bool:
    """Whether a URL's path segment looks like a credential: a token known by its shape (a
    Slack or GitHub token, a JWT), or a piece of 16 or more letters and digits, mixed."""
    text = unquote(segment)
    if _TOKEN_IN_SEGMENT.search(text):
        return True
    return any(_RANDOM_PIECE.fullmatch(piece) for piece in re.split(r"[-_.~]", text))


def target_secrets(item: str) -> list[str]:
    """The path segments of ``item`` that look like credentials, as typed and decoded, for the
    report to scrub wherever a library's message repeats them."""
    path = re.split(r"[?#]", bare_path(item), maxsplit=1)[0]
    found = [s for s in path.split("/") if s and credential_segment(s)]
    return list(dict.fromkeys(found + [unquote(s) for s in found]))


def bare_path(item: str) -> str:
    """What follows ``item``'s host: its path, query and fragment ('' when it has none)."""
    rest = item.strip().partition("://")[2] if "://" in item else item.strip()
    return re.match(r"[^/?#]*(.*)", rest, re.DOTALL).group(1)  # type: ignore[union-attr]


def shown_target(item: str) -> str:
    """``item`` as a report or a message may show it: its login, each path segment that looks
    like a credential, and its fragment as ***. https://kit:pw@h/x/T0kEnT0kEnT0kEn99/health#a
    shows as https://***@h/x/***/health#***."""
    item = item.strip()
    scheme, sep, rest = item.partition("://")
    if not sep:
        scheme, rest = "", item
    login, bare = url_login(f"x://{rest}")
    rest = bare.partition("://")[2]
    authority = re.match(r"[^/?#]*", rest).group(0)  # type: ignore[union-attr]
    after = rest[len(authority) :]
    if login or "@" in authority:
        authority = "***@" + authority.rpartition("@")[2]
    path, hashmark, fragment = after.partition("#")
    path, qmark, query = path.partition("?")
    path = "/".join("***" if s and credential_segment(s) else s for s in path.split("/"))
    shown = f"{scheme}{sep}{authority}{path}{qmark}{query}"
    return shown + ("#***" if fragment else hashmark)


# --- host port block: end ---
