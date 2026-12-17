"""A real JupyterLab, started and stopped by toft: it answers only with its token, its
terminal is refused, and its token is in no report and not in its log. It listens on
127.0.0.1 for the test's length; run it with `uv run pytest -m e2e`."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

import pytest

from toft.cli import main
from toft.core import jupyter
from toft.session import Session

pytestmark = pytest.mark.e2e

NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def status(url: str, token: str | None = None, method: str = "GET") -> int:
    headers = {"Authorization": f"token {token}"} if token else {}
    request = urllib.request.Request(
        url, method=method, headers=headers, data=b"" if method == "POST" else None
    )
    try:
        with NO_PROXY.open(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as e:
        return e.code


def test_a_real_jupyterlab_answers_only_with_its_token_and_has_no_terminal():
    assert main(["tenant", "create", "acme"]) == 0
    with Session("acme") as s:
        started = s.dispatch("notebook.start")
        assert started.ok, started.errors
        report = started.report
        try:
            (server,) = jupyter.Servers(s.context).running()
            base = server.url.rstrip("/")
            assert base.startswith("http://127.0.0.1:") and report["url"] == f"{base}/lab"
            assert status(f"{base}/api/status") == 403  # no token, no answer
            assert status(f"{base}/api/status", server.token) == 200
            assert status(f"{base}/api/terminals", server.token, "POST") == 404
            assert server.token not in json.dumps(started.to_dict(), default=str)
            log = report["log"]
        finally:
            stopped = s.dispatch("notebook.stop")
        assert stopped.ok and stopped.report["stopped"][0]["pid"] == server.pid
        deadline = time.monotonic() + 30
        while jupyter.Servers(s.context).running() and time.monotonic() < deadline:
            time.sleep(0.5)
        assert jupyter.Servers(s.context).running() == []
    with open(log, encoding="utf-8", errors="replace") as fh:
        assert server.token not in fh.read()
