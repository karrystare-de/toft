"""The tcp probe block: whether a TCP port answers, told apart the way a firewall request
needs (open, refused, filtered, unresolved). The utilities that probe ports carry it
(firewallmatrix, portscan, snapshot).

A carrier imports socket for it.
"""

from __future__ import annotations

import socket
import time

# --- tcp probe block: begin (from template/blocks/tcp_probe.py; do not edit) ---


def tcp_connect(address: tuple[str, int], timeout: float) -> socket.socket:
    """Open a TCP connection; a test stands in for this module's copy, never for socket's."""
    return socket.create_connection(address, timeout=timeout)


def tcp_probe(host: str, port: int, timeout: float) -> tuple[str, int]:
    """How ``host:port`` answers and how long it took in ms: open, refused (the host said no),
    filtered (nothing answered in time, or no route) or unresolved (no such name)."""
    started = time.monotonic()
    try:
        socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        status = "unresolved"
    else:
        try:
            tcp_connect((host, port), timeout).close()
            status = "open"
        except ConnectionRefusedError:
            status = "refused"
        except OSError:  # timeout, host or network unreachable: nothing answered
            status = "filtered"
    return status, int((time.monotonic() - started) * 1000)


# --- tcp probe block: end ---
