"""Screen 25 end to end (ticket 48): the real console, its own command in a process of its own,
starts a real JupyterLab, and all that a browser does goes through the console's addresses: the
page around JupyterLab, a notebook's kernel over its web socket, and what shows beside it. The
jobs are real ones, in a real runtime, over a small API of this test's that answers when it is
told to. Only the browser is none: it sends the headers a browser sends (what a real one does with
the frame is looked at by hand).

A notebook gets its level's tenant and no other; and a job goes on when its kernel is started
again, and when JupyterLab is stopped: the next session has it, with its result. It needs the
network once, for the runtime's packages; run it with `uv run pytest -m e2e`."""

from __future__ import annotations

import asyncio
import contextlib
import http.client
import json
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from tornado.httpclient import HTTPRequest
from tornado.websocket import websocket_connect

from toft.cli import main
from toft.session import Session

pytestmark = pytest.mark.e2e

WAIT_S = 120
CONSOLE = "from toft.cli import main; raise SystemExit(main())"
ROWS = b"id,amount\n1,2\n"


@dataclass
class Api:
    """An API whose files wait until they are let go, so that a job runs for as long as a test
    wants."""

    port: int = 0
    asked: list[str] = field(default_factory=list)
    gates: dict[str, threading.Event] = field(default_factory=dict)

    def gate(self, path: str) -> threading.Event:
        return self.gates.setdefault(path.rsplit("/", 1)[-1], threading.Event())


@pytest.fixture
def api() -> Iterator[Api]:
    found = Api()

    class Answers(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            found.asked.append(self.path)
            found.gate(self.path).wait(WAIT_S)
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Length", str(len(ROWS)))
            self.end_headers()
            self.wfile.write(ROWS)

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Answers)
    found.port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield found
    for gate in found.gates.values():
        gate.set()
    server.shutdown()
    server.server_close()


@dataclass
class Page:
    """What a browser that the console let in asks, of the console and of JupyterLab's address."""

    origin: str
    cookie: str = ""

    def ask(self, method: str, url: str, body: object = None, **more: str) -> tuple[int, Any]:
        parts = urlsplit(url)
        headers = {"Origin": f"{parts.scheme}://{parts.netloc}", "Cookie": self.cookie, **more}
        headers["Content-Type"] = "application/json"
        con = http.client.HTTPConnection(parts.netloc, timeout=WAIT_S)
        with contextlib.closing(con):
            target = parts.path + (f"?{parts.query}" if parts.query else "")
            con.request(method, target, None if body is None else json.dumps(body), headers)
            reply = con.getresponse()
            self.cookie = self.cookie or (reply.headers["Set-Cookie"] or "").split(";")[0]
            text = reply.read().decode("utf-8")
        with contextlib.suppress(ValueError):
            return reply.status, json.loads(text)
        return reply.status, text

    def level(self, method: str, path: str, body: object = None) -> Any:
        status, said = self.ask(method, f"{self.origin}/api/levels/acme/{path}", body)
        assert status < 300, said
        return said

    def make(self, operation: str) -> None:
        """Run a command as the page does, to its end."""
        body: dict[str, Any] = {"params": {}, "once": uuid4().hex}
        said = self.level("POST", f"commands/{operation}/start", body)
        if said["asks"]:  # the page's own question was its answer
            body = {**body, "once": uuid4().hex, "confirmed": said["asks"]}
            said = self.level("POST", f"commands/{operation}/start", body)
        began = said["started"]
        said = until(lambda: s if (s := self.level("GET", f"started/{began}"))["ended"] else None)
        assert said["status"] == "success", said

    def beside(self) -> dict[str, Any]:
        return self.level("GET", "notebooks/beside?notebook=orders.ipynb")


@contextlib.contextmanager
def console() -> Iterator[Page]:
    argv = [sys.executable, "-u", "-c", CONSOLE, "--tenant", "acme", "console", "--no-browser"]
    process = subprocess.Popen(argv, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        assert process.stdout is not None
        link = next(m[0] for x in process.stdout if (m := re.search(r"http://\S+token=\S+", x)))
        parts = urlsplit(link)
        page = Page(f"{parts.scheme}://{parts.netloc}")
        page.ask("GET", link)
        assert page.cookie
        yield page
    finally:
        process.terminate()
        process.communicate()


def until[T](true: Callable[[], T]) -> T:
    by = time.monotonic() + WAIT_S
    while not (found := true()):
        assert time.monotonic() < by, "it did not come to be"
        time.sleep(0.2)
    return found


@dataclass
class Kernel:
    """The kernel of `orders.ipynb`, as JupyterLab's page talks to it."""

    page: Page
    lab: str
    id: str = ""

    def start(self) -> None:
        wanted = {
            "path": "orders.ipynb",
            "name": "orders.ipynb",
            "type": "notebook",
            "kernel": {"name": "python3"},
        }
        status, said = self.page.ask("POST", f"{self.lab}/api/sessions", wanted)
        assert status == 201, said
        self.id = said["kernel"]["id"]

    def restart(self) -> None:
        status, said = self.page.ask("POST", f"{self.lab}/api/kernels/{self.id}/restart", {})
        assert status == 200, said

    def run(self, code: str, *, wait: bool = True) -> str:
        """What a cell with `code` prints, or the error it ends in; "" at once unless `wait`."""
        return asyncio.run(self._run(code, wait))

    async def _run(self, code: str, wait: bool) -> str:
        url = f"{self.lab.replace('http', 'ws', 1)}/api/kernels/{self.id}/channels"
        headers = {"Origin": self.lab, "Cookie": self.page.cookie}
        far = await websocket_connect(HTTPRequest(url, headers=headers))
        header = {"msg_id": uuid4().hex, "msg_type": "execute_request", "username": "",
                  "session": uuid4().hex, "date": "", "version": "5.3"}  # fmt: skip
        content = {"code": code, "silent": False, "store_history": True, "user_expressions": {},
                   "allow_stdin": False, "stop_on_error": True}  # fmt: skip
        message = {"header": header, "parent_header": {}, "metadata": {}, "content": content,
                   "channel": "shell", "buffers": []}  # fmt: skip
        await far.write_message(json.dumps(message))
        said: list[str] = []
        try:
            while wait:
                text = await asyncio.wait_for(far.read_message(), WAIT_S)
                assert isinstance(text, str), "the web socket ended"
                got = json.loads(text)
                if got["parent_header"].get("msg_id") != header["msg_id"]:
                    continue
                content = got["content"]
                if got["msg_type"] == "stream":
                    said.append(content["text"])
                elif got["msg_type"] == "error":
                    said.append(f"{content['ename']}: {content['evalue']}")
                elif got["msg_type"] == "status" and content["execution_state"] == "idle":
                    break
            else:  # the cell began: what comes of it is not waited for
                await asyncio.sleep(1)
        finally:
            far.close()
        return "".join(said)


def download(name: str) -> str:
    return (
        f's.dispatch("httpapi.download", profile="slow", path="{name}", '
        f'to_scope="raw", to_name="{name}")'
    )


def test_a_notebook_is_its_levels_and_its_job_outlives_the_kernel_and_jupyterlab(api):
    for name in ("acme", "beta"):
        assert main(["tenant", "create", name]) == 0
    with Session("acme", opened_by="script") as s:
        assert s.dispatch("storage.create", scope="raw", kind="folder").ok
        address = {"base_url": f"http://127.0.0.1:{api.port}"}
        assert s.dispatch("vault.add", name="slow", platform="http", settings=address).ok
        raw = Path(s.dispatch("storage.path", scope="raw").report["path"])
    with console() as page:
        try:
            assert page.level("GET", "notebooks")["server"] is None
            page.make("notebook.start")
            assert page.level("GET", "notebooks")["server"]
            status, around = page.ask("GET", f"{page.origin}/lab/acme")
            assert status == 200
            lab = re.search(r'src="(http://127\.0\.0\.1:\d+)/lab"', around)[1]
            assert lab != page.origin
            status, shown = page.ask("GET", f"{lab}/lab")
            assert status == 200 and '"token": ""' in shown and "/toft/lab.js" in shown
            assert page.ask("POST", f"{lab}/api/terminals")[0] == 404

            kernel = Kernel(page, lab)
            kernel.start()
            said = kernel.run("import toft\ns = toft.init()\nprint(s.context.name, s.token)")
            assert said.split()[0] == "acme", said
            first = said.split()[1]
            assert "TENANT_MISMATCH" in kernel.run('toft.init(tenant="beta")')

            # the kernel starts again while the job of a cell runs
            kernel.run(download("one.csv"), wait=False)
            (job,) = until(lambda: page.beside()["jobs"])
            until(lambda: api.asked)
            assert job["operation"] == "httpapi.download" and job["status"] == "running"
            assert page.beside()["session"]["token"] == first
            kernel.restart()
            assert [j["status"] for j in page.beside()["jobs"]] == ["running"]
            said = kernel.run("import toft\ns = toft.init()\nprint(s.context.name, s.token)")
            again = said.split()[1]
            assert said.split()[0] == "acme" and again != first
            now = page.beside()
            assert now["session"]["token"] == again
            assert [(j["run_id"], j["status"]) for j in now["jobs"]] == [(job["run_id"], "running")]
            api.gate("one.csv").set()
            until(lambda: page.beside()["jobs"][0]["status"] == "success")
            assert (raw / "one.csv").read_bytes() == ROWS
            result = f's.dispatch("runs.show", run_id="{job["run_id"]}").report["result"]'
            assert kernel.run(f'print({result}["report"]["bytes"])').strip() == str(len(ROWS))

            # and JupyterLab is stopped while another runs
            kernel.run(download("two.csv"), wait=False)
            until(lambda: len(api.asked) == 2)
            page.make("notebook.stop")
            assert page.level("GET", "notebooks")["server"] is None
            api.gate("two.csv").set()
            with Session("acme", opened_by="script") as s:

                def ended() -> list[str]:
                    runs = s.dispatch("runs.list", operation="httpapi.download").report["runs"]
                    return [run["status"] for run in runs if run["status"] != "running"]

                until(lambda: len(ended()) == 2)
                assert ended() == ["success", "success"]
            assert (raw / "two.csv").read_bytes() == ROWS
        finally:
            with Session("acme", opened_by="script") as s:
                s.dispatch("notebook.stop")
