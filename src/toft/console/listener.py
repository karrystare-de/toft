"""What each address of the console listens with: its own (`toft.console.server`), and one for each
level's JupyterLab (`toft.console.labs`)."""

from __future__ import annotations

import socket
import sys
from typing import Any

from tornado.httpserver import HTTPServer

from toft.console.guard import HERE


def listen(port: int = 0) -> socket.socket:
    """A socket on this machine's own address only, on `port`, or on one the system picks (0). An
    OSError when it can't be had: another program listens there, or the system keeps it back."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":  # else another program could listen on the same port
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:  # the last connections of a console that just stopped keep its port for a minute
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.setblocking(False)
        listener.bind((HERE, port))
        listener.listen(128)
    except BaseException:
        listener.close()
        raise
    return listener


class Listener(HTTPServer):
    """Tornado's server, with only `most` connections at once."""

    def initialize(self, *args: Any, most: int, **kwargs: Any) -> None:
        super().initialize(*args, **kwargs)
        self._most, self._now = most, 0

    def handle_stream(self, stream: Any, address: Any) -> None:
        if self._now >= self._most:
            stream.close()
            return
        self._now += 1
        super().handle_stream(stream, address)

    def on_close(self, server_conn: object) -> None:
        self._now -= 1
        super().on_close(server_conn)
