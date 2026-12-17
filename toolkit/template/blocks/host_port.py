"""The host port block: read a target typed as host, host:port, [v6]:port, a bare IPv6 address
or a URL (https://db01:8443/x) as a host and a port. A login in it (user:password@, a token as
the user, or user@ before a host) is dropped first, so it never reaches a connection, a
message or a report; a password may hold @ and /, so the login runs to the last @ a host
follows (kit_util's url_login). certexpiry, ntpcheck, portscan, snapshot, sshcheck, tcprelay
and tlsinspect carry it.

A carrier imports re and kit_util's bad_input and url_login for it.
"""

from __future__ import annotations

import re

from kit_util import bad_input, url_login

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


# --- host port block: end ---
