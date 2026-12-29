"""What the console asks of a tenant's JupyterLab: since when it runs, where it is and the token
that lets the console's server in (`notebook.reach`: in the value, never in the report); and that
two starts at once make one server, a stop is over once the server is gone, a server that refuses
the token is another one, on the port of one that is gone, and one that gives no answer for a while
is not gone: only its process tells that."""

from __future__ import annotations

import contextlib
import json
import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core import jupyter, locks
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.modules import MODULES
from toft.notebook import MODULE as NOTEBOOK
from toft.session import operations
from toft.storage import MODULE as STORAGE

from .conftest import err, ok


@pytest.fixture
def runtime(home) -> Path:
    """Where acme's servers keep their runtime files."""
    return home / "tenants/acme/temp/notebook"


def test_a_running_server_says_since_when_it_runs(d, lab, runtime):
    ok(d.dispatch("notebook.start"))
    os.utime(runtime / "jpserver-77.json", (1_800_000_000, 1_800_000_000))
    (server,) = ok(d.dispatch("notebook.list"))["servers"]
    assert server["since"] == "2027-01-15T08:00:00+00:00"


def test_reach_gives_the_token_in_its_value_and_nowhere_else(d, lab):
    ok(d.dispatch("notebook.start", port=8890))
    token = lab.starts[0]["config"]["IdentityProvider"]["token"]
    reached = d.read("notebook.reach")
    assert ok(reached)["server"] == ok(d.dispatch("notebook.list"))["servers"][0]
    assert (reached.value.port, reached.value.token) == (8890, token)
    assert token not in json.dumps(reached.to_dict(), default=str) and token not in repr(reached)


def test_reach_says_that_none_runs(d, lab):
    reached = d.read("notebook.reach")
    assert ok(reached) == {"server": None} and reached.value is None


def test_reach_says_what_to_install_when_none_can_run(d, lab, notebook_machine):
    notebook_machine.missing.add("jupyterlab")
    e = err(d.read("notebook.reach"), "NOT_INSTALLED")
    assert e.hint == "In toft's checkout, run: uv sync --all-packages --extra all"


def test_reach_is_no_command_and_in_no_facade():
    (reach,) = [h for m in MODULES for h in m.handlers if h.name == "notebook.reach"]
    assert reach.hidden and reach.reads_only
    assert [o.hidden for o in operations() if o.name == "notebook.reach"] in ([], [True])


@pytest.mark.parametrize("second", ["notebook.start", "notebook.open"])
def test_two_starts_at_once_make_one_server(home, lab, notebook_machine, monkeypatch, second):
    """Two tabs of the console, or the console and a terminal: the second waits for the first,
    and reports its server."""
    begun, go = threading.Event(), threading.Event()
    popen = lab.popen

    def slow(*args, **kwargs):
        begun.set()
        assert go.wait(30)
        return popen(*args, **kwargs)

    monkeypatch.setattr(lab, "popen", slow)
    reports = []

    def start(operation: str) -> None:
        with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as d:
            for spec in (STORAGE, ARTIFACTS, NOTEBOOK):
                d.register(spec)
            reports.append(ok(d.dispatch(operation)))

    threads = [threading.Thread(target=start, args=(o,)) for o in ("notebook.start", second)]
    threads[0].start()
    assert begun.wait(30)
    threads[1].start()
    threads[1].join(0.5)
    assert threads[1].is_alive() and reports == []  # it waits
    go.set()
    for thread in threads:
        thread.join(30)
    assert len(lab.starts) == 1 and reports[0]["pid"] == 77
    if second == "notebook.start":
        assert reports[1]["pid"] == 77 and "already running" in reports[1]["note"]
    else:
        assert reports[1]["started"] is False and len(notebook_machine.opened) == 1


def test_a_start_that_waits_too_long_for_another_says_so(d, lab, runtime, monkeypatch):
    monkeypatch.setattr(jupyter, "START_TIMEOUT", 0.0)
    runtime.mkdir(parents=True)
    lock = locks.try_lock(runtime / "start.lock")
    assert lock is not None
    try:
        e = err(d.dispatch("notebook.start"), "NOTEBOOK_SLOW")
    finally:
        locks.unlock(lock)
    assert "another start" in e.message and "toft --tenant acme notebook list" in e.hint
    assert lab.starts == []


def test_a_stop_is_over_once_the_server_answers_no_more(d, lab, monkeypatch):
    """It shuts its kernels down first, and answers meanwhile: a start right after the stop would
    report it as running."""
    ok(d.dispatch("notebook.start"))
    left = [True, True, False]
    alive = lab.alive
    monkeypatch.setattr(jupyter, "POLL", 0.0)
    monkeypatch.setattr(lab, "alive", lambda s: left.pop(0) if lab.stopped else alive(s))
    report = ok(d.dispatch("notebook.stop"))
    assert left == [] and report["stopped"][0]["pid"] == 77 and "note" not in report


def test_a_stop_that_takes_too_long_says_that_it_still_ends(d, lab, monkeypatch):
    ok(d.dispatch("notebook.start"))
    monkeypatch.setattr(jupyter, "STOP_TIMEOUT", 0.0)
    monkeypatch.setattr(lab, "alive", lambda server: True)
    report = ok(d.dispatch("notebook.stop"))
    assert report["stopped"][0]["pid"] == 77 and "still ending" in report["note"]


def test_a_start_waits_for_a_stopping_server_to_let_go_of_its_folder(d, lab, monkeypatch):
    refusals = [32, 32]
    rmtree = jupyter.shutil.rmtree

    def held(path, *args, **kwargs):
        if refusals:
            exc = PermissionError(13, "The process cannot access the file", str(path))
            exc.winerror = refusals.pop()  # a sharing violation
            raise exc
        return rmtree(path, *args, **kwargs)

    monkeypatch.setattr(jupyter.shutil, "rmtree", held)
    assert ok(d.dispatch("notebook.start"))["pid"] == 77 and refusals == []


# -- one that gives no answer --------------------------------------------------------------------


@pytest.fixture
def silent(d, lab) -> dict[str, object]:
    """A server that runs and gives no answer now: a busy computer, or one that wakes up."""
    report = ok(d.dispatch("notebook.start"))
    lab.silent.add(77)
    return report


def files(runtime: Path) -> list[str]:
    return sorted(f.name for f in runtime.glob("jpserver-*.json"))


def test_a_server_that_gives_no_answer_still_runs(d, lab, silent):
    (server,) = ok(d.dispatch("notebook.list"))["servers"]
    assert (server["pid"], server["answers"]) == (77, False)
    reached = d.read("notebook.reach")
    assert ok(reached)["server"] == server and reached.value.pid == 77
    lab.silent.clear()
    (server,) = ok(d.dispatch("notebook.list"))["servers"]
    assert (server["pid"], server["answers"]) == (77, True)


@pytest.mark.parametrize("operation", ["notebook.start", "notebook.open"])
def test_nothing_is_started_beside_it_and_it_is_not_forgotten(d, lab, silent, runtime, operation):
    e = err(d.dispatch(operation), "NOTEBOOK_SILENT")
    assert "process 77" in e.message and "does not answer" in e.message
    assert "toft --tenant acme notebook stop" in e.hint
    assert len(lab.starts) == 1 and files(runtime) == ["jpserver-77.json"]
    lab.silent.clear()
    assert ok(d.dispatch("notebook.start"))["pid"] == 77 and len(lab.starts) == 1


def test_a_stop_ends_it_by_its_process(d, lab, silent):
    report = ok(d.dispatch("notebook.stop"))
    assert [s["pid"] for s in report["stopped"]] == [77] and lab.ended == [77]
    assert ok(d.dispatch("notebook.list"))["servers"] == []
    assert ok(d.dispatch("notebook.start"))["pid"] == 78


def test_once_its_process_is_gone_it_is_forgotten(d, lab, silent, runtime):
    lab.crashed.add(77)
    assert ok(d.dispatch("notebook.list"))["servers"] == []
    assert ok(d.dispatch("notebook.stop"))["stopped"] == [] and files(runtime) == []


def test_another_process_with_its_id_is_not_it(d, lab, silent, runtime, monkeypatch):
    """The system gives an id again once its process is gone: a program that has it now is neither
    waited for nor ended."""
    monkeypatch.setattr(lab, "started", lambda pid: "later")
    assert ok(d.dispatch("notebook.list"))["servers"] == []
    assert ok(d.dispatch("notebook.stop"))["stopped"] == [] and lab.ended == []


def test_one_whose_process_can_not_be_told_is_left_to_the_reader(d, lab, silent, runtime):
    """Started by an older toft, say: it may be this one, or any program that got its id."""
    (runtime / "toft-running.json").unlink()
    assert ok(d.dispatch("notebook.list"))["servers"][0]["answers"] is False
    for operation in ("notebook.stop", "notebook.start"):
        e = err(d.dispatch(operation), "NOTEBOOK_SILENT")
        assert "process 77" in e.message and str(runtime / "jpserver-77.json") in e.hint
    assert lab.ended == [] and files(runtime) == ["jpserver-77.json"] and len(lab.starts) == 1


def test_a_start_that_finds_one_keeps_what_tells_its_process(d, lab, runtime):
    """The start that made it was stopped before it could, as the console was."""
    ok(d.dispatch("notebook.start"))
    (runtime / "toft-running.json").unlink()
    ok(d.dispatch("notebook.start"))
    lab.silent.add(77)
    assert [s["pid"] for s in ok(d.dispatch("notebook.stop"))["stopped"]] == [77]


def test_a_file_that_is_still_written_is_not_removed_while_its_process_runs(d, lab, runtime):
    ok(d.dispatch("notebook.start"))
    (runtime / "jpserver-77.json").write_text("{", encoding="utf-8")
    ok(d.dispatch("notebook.stop"))
    assert files(runtime) == ["jpserver-77.json"]
    lab.crashed.add(77)
    ok(d.dispatch("notebook.stop"))
    assert files(runtime) == []


# -- who answers on the port -----------------------------------------------------------------------


@contextlib.contextmanager
def answering(status: int, said: str = "") -> Iterator[jupyter.Server]:
    """A server on this machine that answers every request with `status`, and `said` to one for its
    sessions that has its token."""

    class Answers(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked = (self.path, self.headers["Authorization"])
            answer = said.encode() if asked == ("/api/sessions", "token token") else b""
            self.send_response(status)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Answers)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        yield jupyter.Server(1, port, f"http://127.0.0.1:{port}/", "folder", "token")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(30)


@pytest.mark.parametrize(("status", "runs"), [(200, True), (500, True), (401, False), (403, False)])
def test_a_server_that_refuses_the_token_is_another_one(status, runs):
    """One that was killed leaves its runtime file, and another tenant's JupyterLab may get its
    port: that one answers, and it is not this tenant's."""
    with answering(status) as server:
        assert jupyter.alive(server) is runs


def test_jupyterlab_says_in_how_many_pages_a_notebook_is_open():
    """As JupyterLab 4.7 does: one connection for each page, and none of a page that was closed."""
    sessions = [
        {"path": "a.ipynb", "type": "notebook", "kernel": {"id": "1", "connections": 2}},
        {"path": "q3/b.ipynb", "type": "notebook", "kernel": {"id": "2", "connections": 0}},
        {"path": "a.ipynb", "type": "console", "kernel": {"id": "3", "connections": 1}},
        {"path": "ends.ipynb", "type": "notebook", "kernel": None},
    ]
    with answering(200, json.dumps(sessions)) as server:
        assert jupyter.LOCAL.opened(server) == {"a.ipynb": 3, "q3/b.ipynb": 0, "ends.ipynb": 0}
    with answering(500) as server, pytest.raises(OSError):
        jupyter.LOCAL.opened(server)
    with answering(200, "<html>") as server, pytest.raises(ValueError, match="value"):
        jupyter.LOCAL.opened(server)
