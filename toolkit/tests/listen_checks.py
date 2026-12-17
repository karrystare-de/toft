"""Shared cases for the servers that carry the listen block (template/blocks/listen.py):
fileshare, listener, mockapi, tcprelay and webhookcatch.

Each utility's tests name the codes they try, so the kit contract sees them:

    @pytest.mark.parametrize("code", ["PORT_DENIED", "BAD_ADDRESS", "BIND_FAILED"])
    def test_refused_binds(code, monkeypatch, capsys):
        port, exit_code = refuse_bind(module, code, monkeypatch)
        ...
"""

from __future__ import annotations

from typing import Any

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
