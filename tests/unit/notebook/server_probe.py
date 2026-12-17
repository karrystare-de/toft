"""Build JupyterLab's server from a config file as `python -m jupyterlab --config=FILE` does,
without listening anywhere, and print what it ended up with as one JSON line: its settings,
and which handler would answer each request named on the command line (`POST /api/terminals`).
`test_server_settings.py` runs it in a process of its own, as the server sets up signal
handlers and an event loop for the process that builds it.

    python server_probe.py CONFIG "POST /api/terminals" ...
"""

from __future__ import annotations

import json
import sys

from jupyter_server.serverapp import ServerApp
from tornado.httputil import HTTPHeaders, HTTPServerRequest, RequestStartLine


def main(config: str, requests: list[str]) -> None:
    app = ServerApp()
    app.initialize(argv=[f"--config={config}"], find_extensions=True, new_httpserver=False)
    points = app.extension_manager.extensions["jupyterlab"].extension_points.values()
    lab = next(point.app for point in points if point.app is not None)
    routes = {}
    for request in requests:
        method, uri = request.split(" ", 1)
        found = HTTPServerRequest(
            start_line=RequestStartLine(method, uri, "HTTP/1.1"),
            headers=HTTPHeaders({"Host": "127.0.0.1:8888"}),
        )
        routes[request] = app.web_app.find_handler(found).handler_class.__name__
    print(
        json.dumps(
            {
                "ip": app.ip,
                "allow_remote_access": app.allow_remote_access,
                "allow_root": app.allow_root,
                "terminals_enabled": app.terminals_enabled,
                "token": app.identity_provider.token,
                "token_generated": app.identity_provider.token_generated,
                "root_dir": app.root_dir,
                "extension_manager": lab.extension_manager,
                "extensions": sorted(app.extension_manager.extensions),
                "routes": routes,
            }
        )
    )


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
