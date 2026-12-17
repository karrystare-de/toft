"""The listen block: a server's port, bound the same way in every utility that listens. The
port is this program's alone (on Windows SO_REUSEADDR would share it with another program),
a bind that fails gets one set of codes, and an allow list of addresses reads one way. The
servers carry it (fileshare, listener, mockapi, tcprelay, webhookcatch).

A carrier imports ipaddress and socket for it.
"""

from __future__ import annotations

import ipaddress
import os
import socket
import threading
from collections.abc import Sequence
from typing import Any

from kit_util import (
    EXIT_FAILED,
    EXIT_INPUT,
    EXIT_REFUSED,
    SCRIPT_NAME,
    Ctx,
    UtilError,
    need,
)

# --- listen block: begin (from template/blocks/listen.py; do not edit) ---
# The settings that hold the port and the address, named in the hints: <NAME>_PORT and
# <NAME>_HOST unless the carrier passes its own.
LISTEN_KEYS = (f"{SCRIPT_NAME.upper()}_PORT", f"{SCRIPT_NAME.upper()}_HOST")


def listen_errors(keys: tuple[str, str] = LISTEN_KEYS) -> tuple[tuple[str, int, str, str], ...]:
    """The block's rows for the carrier's ERRORS table, naming its port and address settings:
    ERRORS = (..., *listen_errors(("LISTEN_TCP", "LISTEN_HOST")))."""
    port, host = keys
    both = port if port == host else f"{host} and {port}"
    return (
        ("PORT_IN_USE", EXIT_FAILED, "Another program listens on that port.",
         f"Use another port ({port}), or stop the program that holds it."),
        ("PORT_DENIED", EXIT_REFUSED, "The system refused the port: ports below 1024 need "
         "administrator or root rights.", f"Use a port above 1024 ({port}), or run as admin."),
        ("BAD_ADDRESS", EXIT_INPUT, "The address is not one of this machine's.",
         f"Set {host} to one of its addresses, or leave it empty for all of them."),
        ("BIND_FAILED", EXIT_FAILED, "The system would not listen there.",
         f"Check {both}; the message says why."),
    )  # fmt: skip


LISTEN_ERRORS = listen_errors()


def bind_error(
    exc: OSError, port: int, proto: str = "tcp", keys: tuple[str, str] = LISTEN_KEYS
) -> UtilError:
    """What a failed bind means: taken, refused, not this machine's address, or other."""
    rows = {code: (exit_code, hint) for code, exit_code, _, hint in listen_errors(keys)}
    text = f"{type(exc).__name__}: {exc}"
    where = f"{port}/{proto}"
    if isinstance(exc, PermissionError) or "WinError 10013" in text:
        # Windows says "access denied" for a port another program holds exclusively.
        if os.name == "nt" and port >= 1024:
            code, message = "PORT_IN_USE", f"Port {where} is in use or reserved by Windows."
        else:
            code, message = "PORT_DENIED", f"The system refused port {where}."
    elif "in use" in text.lower() or "WinError 10048" in text or exc.errno == 98:
        code, message = "PORT_IN_USE", f"Port {where} is already in use by another program."
    elif "assign requested address" in text.lower() or "WinError 10049" in text:
        code, message = "BAD_ADDRESS", "The address to listen on is not one of this machine's."
    else:
        code, message = "BIND_FAILED", f"Cannot listen on {where}: {text}"
    exit_code, hint = rows[code]
    return UtilError(code, exit_code, message, hint)


def claim_port(sock: socket.socket) -> None:
    """Hold the port alone: SO_REUSEADDR on Windows lets two programs share it, elsewhere it
    only allows a quick restart while old connections sit in TIME_WAIT."""
    if os.name == "nt":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)


def listen_socket(
    family: int, kind: int, host: str, port: int, keys: tuple[str, str] = LISTEN_KEYS
) -> socket.socket:
    """A bound socket (listening, for TCP) that wakes every half second to look for a stop."""
    sock = socket.socket(family, kind)
    claim_port(sock)
    bind_host = host or ("::" if family == socket.AF_INET6 else "0.0.0.0")
    try:
        sock.bind((bind_host, port))
        if kind == socket.SOCK_STREAM:
            sock.listen(128)
    except OSError as exc:
        sock.close()
        proto = "tcp" if kind == socket.SOCK_STREAM else "udp"
        raise bind_error(exc, port, proto, keys) from None
    sock.settimeout(0.5)
    return sock


def peer_allowed(address: str, networks: Sequence[Any]) -> bool:
    """Whether a peer is in the allow list (an empty list allows everyone); an IPv4 peer on an
    IPv6 socket comes as ::ffff:a.b.c.d."""
    if not networks:
        return True
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in net for net in networks)


def http_server(address: tuple[str, int], handler: type) -> Any:
    """A threading HTTP server on ``address`` that holds its port alone."""

    class Server(need("http.server").ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = False  # claim_port sets the options; both would clash on Windows

        def server_bind(self) -> None:
            claim_port(self.socket)
            super().server_bind()

    return Server(address, handler)


def serve_http(
    ctx: Ctx, host: str, port: int, handler: type, keys: tuple[str, str] = LISTEN_KEYS
) -> Any:
    """Serve HTTP in a thread until the run ends: the server stops and closes with ctx.stack."""
    try:
        server = http_server((host, port), handler)
    except OSError as exc:
        raise bind_error(exc, port, "tcp", keys) from None
    ctx.stack.callback(server.server_close)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2},
                              daemon=True)  # fmt: skip
    thread.start()
    ctx.stack.callback(server.shutdown)
    return server


# --- listen block: end ---
