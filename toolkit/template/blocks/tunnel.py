"""The tunnel block: a TCP connection to host:443 through the HTTPS proxy the system names
(HTTPS_PROXY, minus NO_PROXY), as a TLS client needs it. The utilities that read a server's
certificate carry it (certexpiry, tlsinspect).

A carrier imports socket and urllib.request for it.
"""

from __future__ import annotations

import contextlib
import socket
import urllib.request
from urllib.parse import urlsplit

# --- tunnel block: begin (from template/blocks/tunnel.py; do not edit) ---


class ProxyRefused(OSError):
    """The proxy answered CONNECT with something other than 200."""


def proxy_for(host: str, port: int) -> tuple[str, int] | None:
    """The HTTPS proxy for host:443, or None: other ports and bypassed hosts go direct."""
    if port != 443:
        return None
    proxy = urllib.request.getproxies().get("https")
    if not proxy:
        return None
    with contextlib.suppress(Exception):
        if urllib.request.proxy_bypass(host):
            return None
    parts = urlsplit(proxy if "://" in proxy else f"http://{proxy}")
    return (parts.hostname, parts.port or 8080) if parts.hostname else None


def open_tcp(host: str, port: int, timeout: float, proxy: tuple[str, int] | None) -> socket.socket:
    """A connection to host:port, direct or through ``proxy`` with CONNECT."""
    if proxy is None:
        return socket.create_connection((host, port), timeout=timeout)
    sock = socket.create_connection(proxy, timeout=timeout)
    sock.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
    reply = b""
    while b"\r\n\r\n" not in reply and len(reply) < 65536:
        chunk = sock.recv(4096)
        if not chunk:
            break
        reply += chunk
    status = reply.split(b"\r\n", 1)[0].decode("latin-1")
    if " 200" not in status:
        sock.close()
        raise ProxyRefused(f"the proxy answered {status or 'nothing'}")
    return sock


# --- tunnel block: end ---
