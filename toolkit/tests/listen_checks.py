"""Shared cases for the servers that carry the listen block (template/blocks/listen.py):
fileshare, listener, mockapi, tcprelay and webhookcatch.

Each utility's tests name the codes they try, so the kit contract sees them:

    @pytest.mark.parametrize("code", ["PORT_DENIED", "BAD_ADDRESS", "BIND_FAILED"])
    def test_refused_binds(code, monkeypatch, capsys):
        port, exit_code = refuse_bind(module, code, monkeypatch)
        ...
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from ports import closed_port

# What the system says when it will not bind, and the port each case asks for.
BIND_FAILURES = {
    "PORT_DENIED": (PermissionError(13, "Permission denied"), 80, 3),
    "BAD_ADDRESS": (OSError(99, "Cannot assign requested address"), 8000, 2),
    "BIND_FAILED": (OSError(22, "Invalid argument"), 8000, 1),
}


def refuse_bind(module: Any, code: str, monkeypatch: Any, seam: str = "http_server") -> tuple:
    """Make ``module``'s server fail to bind as the system does for ``code``. Returns the port
    to ask for and the exit code to expect."""
    error, port, exit_code = BIND_FAILURES[code]

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(module, seam, refuse)
    return port, exit_code


def run_on_a_taken_port(
    main: Callable[..., int], argv: list[str], capsys: Any
) -> tuple[int, dict[str, Any]]:
    """Run a server's ``main`` with ``{port}`` in ``argv`` standing for a port another socket
    holds (PORT_IN_USE). Returns the exit code and the JSON report, its last line."""
    with closed_port() as port:
        code = main([item.replace("{port}", str(port)) for item in argv], {})
    return code, json.loads(capsys.readouterr().out.splitlines()[-1])
