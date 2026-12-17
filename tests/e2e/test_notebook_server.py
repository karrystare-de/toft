"""A real JupyterLab, started and stopped by toft: it answers only with its token, its
terminal is refused, a link out of the notebooks folder is refused and not listed, it runs
the server extensions toft names and toft's kernel spec, its temporary folders stay in its
runtime folder, and its token is in no report and not in its log. It listens on 127.0.0.1
for the test's length; run it with `uv run pytest -m e2e`."""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from toft.cli import main
from toft.core import jupyter
from toft.notebook.handlers import names
from toft.session import Session

pytestmark = pytest.mark.e2e

NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
NOTEBOOK = {"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}


def call(url: str, token: str | None = None, method: str = "GET", body: object = None):
    """The status and the JSON answer (None if there is none) of one request."""
    headers = {"Authorization": f"token {token}"} if token else {}
    data = None if body is None else json.dumps(body).encode()
    if method == "POST" and data is None:
        data = b""
    request = urllib.request.Request(url, method=method, headers=headers, data=data)
    try:
        with NO_PROXY.open(request, timeout=10) as response:
            text = response.read().decode("utf-8")
            return response.status, json.loads(text) if text else None
    except urllib.error.HTTPError as e:
        return e.code, None


def link(path: Path, target: Path) -> None:
    """A link at `path` to the folder `target`: a junction on Windows, which needs no right
    to make it."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target, target_is_directory=True)


def test_a_real_jupyterlab_keeps_to_its_token_and_its_folder(tmp_path):
    assert main(["tenant", "create", "acme"]) == 0
    theirs = tmp_path / "theirs"
    theirs.mkdir()
    (theirs / "x.ipynb").write_text(json.dumps(NOTEBOOK), encoding="utf-8")
    with Session("acme") as s:
        started = s.dispatch("notebook.start")
        assert started.ok, started.errors
        report = started.report
        try:
            servers = jupyter.Servers(s.context, names("acme"))
            (server,) = servers.running()
            base = server.url.rstrip("/")
            token = server.token
            assert base.startswith("http://127.0.0.1:") and report["url"] == f"{base}/lab"
            assert call(f"{base}/api/status")[0] == 403  # no token, no answer
            assert call(f"{base}/api/status", token)[0] == 200
            assert call(f"{base}/api/terminals", token, "POST")[0] == 404
            spec = call(f"{base}/api/kernelspecs", token)[1]["kernelspecs"]["python3"]["spec"]
            temp = str(Path(s.context.temp).resolve())
            assert spec["env"] == {"TEMP": temp, "TMP": temp, "TMPDIR": temp}

            root = Path(report["folder"])
            (root / "mine.ipynb").write_text(json.dumps(NOTEBOOK), encoding="utf-8")
            link(root / "elsewhere", theirs)
            contents = f"{base}/api/contents"
            assert call(f"{contents}/mine.ipynb", token)[0] == 200
            listed = call(contents, token)[1]
            assert [entry["name"] for entry in listed["content"]] == ["mine.ipynb"]
            text = {"type": "file", "format": "text", "content": "mine"}
            assert call(f"{contents}/elsewhere/x.ipynb", token)[0] == 403
            assert call(f"{contents}/elsewhere/new.txt", token, "PUT", text)[0] == 403
            assert call(f"{contents}/elsewhere/x.ipynb", token, "DELETE")[0] == 403
            assert sorted(p.name for p in theirs.iterdir()) == ["x.ipynb"]
            assert token not in json.dumps(started.to_dict(), default=str)
            log = report["log"]
        finally:
            stopped = s.dispatch("notebook.stop")
        assert stopped.ok and stopped.report["stopped"][0]["pid"] == server.pid
        deadline = time.monotonic() + 30
        while servers.running() and time.monotonic() < deadline:
            time.sleep(0.5)
        assert servers.running() == []
        temp = Path(s.context.temp)
        left = [p.parent for p in temp.rglob("jupyter-clean-cfg-*")]
        assert left == [temp / "notebook" / "tmp"]  # emptied as the next server starts
    with open(log, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    assert token not in text
    for name in ("jupyterlab", "jupyter_lsp", "notebook_shim"):
        assert f"{name} | extension was successfully loaded" in text
    assert "jupyter_server_terminals" not in text
