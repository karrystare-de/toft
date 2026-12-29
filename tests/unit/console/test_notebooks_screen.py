"""Screen 25, Notebooks, as its page asks for it (ticket 48, criteria 1, 4, 5, 6 and 8): starting,
stopping and VS Code are recorded dispatches; whether JupyterLab runs, and what shows beside it, is
read and recorded as no run; and no answer holds JupyterLab's token."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from toft.console.screens import notebooks
from toft.core import paths as paths_module
from toft.core.errors import ErrorCategory
from toft.core.ids import new_id
from toft.core.jupyter import Server
from toft.core.paths import same_name_key
from toft.core.tenant import toft_home
from toft.session import Session

from .conftest import START_S, Browser, failed, over_own_sessions, result

ACME = "/api/levels/acme/"
NO_RUNS: dict[str, Any] = {"runs": []}
TOKEN = "jupyters-own-token-0123456789abcdefghijklmno"


def session(token: str, **fields: Any) -> dict[str, Any]:
    said = {"token": token, "status": "open", "notebook": None, "opened_by": "script", "jobs": []}
    return said | fields


# -- what the page reads ---------------------------------------------------------------------------


def test_it_says_whether_jupyterlab_runs_and_never_its_token(start):
    server = Server(77, 8888, "http://127.0.0.1:8888/", "/n", TOKEN, "2026-12-25T08:12:00+00:00")
    up = start({"notebook.reach": result("notebook.reach", {"server": server.public()},
                                         value=server)})  # fmt: skip
    reply = up.browser.get(f"{ACME}notebooks")
    said = reply.json()
    assert (said["server"], said["stopped"]) == (server.public(), False)
    assert said["console"] == up.console.began
    assert TOKEN not in reply.text and up.calls == [("read", "notebook.reach", {})]


def test_one_that_hangs_holds_up_nothing_else_of_the_level(start):
    """JupyterLab is asked whether it answers, for seconds when it does not."""
    asked, go_on = threading.Event(), threading.Event()

    def hangs(session: Any) -> Any:
        asked.set()
        assert go_on.wait(START_S)
        return result("notebook.reach", {"server": None})

    answers = {"notebook.reach": hangs, "sessions.list": {"sessions": []}, "runs.list": NO_RUNS}
    up = start(answers)
    slow = threading.Thread(target=lambda: up.browser.get(f"{ACME}notebooks"))
    slow.start()
    try:
        assert asked.wait(START_S)
        assert up.browser.get(f"{ACME}notebooks/beside").status == 200
    finally:
        go_on.set()
        slow.join()


def test_without_jupyterlab_it_says_what_to_install(start):
    hint = "In toft's checkout, run: uv sync --all-packages --extra all"
    no = failed("notebook.reach", "NOT_INSTALLED", ErrorCategory.UNSUPPORTED, hint=hint)
    reply = start({"notebook.reach": no}).browser.get(f"{ACME}notebooks")
    assert reply.error["code"] == "NOT_INSTALLED" and reply.error["hint"] == hint


def test_with_no_notebook_open_every_open_session_but_a_consoles_is_another_one(start):
    listed = [session("A", opened_by="console"), session("C", status="finished")]
    listed += [session(f"B{n}") for n in range(22)]
    up = start({"sessions.list": {"sessions": listed}})
    said = up.browser.get(f"{ACME}notebooks/beside").json()
    assert (said["session"], said["jobs"], said["more"]) == (None, [], False)
    assert [s["token"] for s in said["others"]] == [f"B{n}" for n in range(20)]
    assert said["more_others"] == 2
    assert up.session("acme").calls == [("read", "sessions.list", {})]


def test_a_session_with_many_jobs_shows_the_newest_and_says_there_are_more(start, create):
    notebook = create("acme") / "tenants/acme/files/notebooks/a.ipynb"
    named = {"runs.named": lambda s, ids: {"runs": [{"run_id": i} for i in ids]}}
    held = {
        "sessions.jobs": lambda s, token, limit: {"runs": [f"{token}{n}" for n in range(limit)]}
    }
    listed = {"sessions.list": {"sessions": [session("S", notebook=str(notebook))]}}
    up = start({**named, **held, **listed})
    said = up.browser.get(f"{ACME}notebooks/beside?notebook=a.ipynb").json()
    assert [j["run_id"] for j in said["jobs"]] == [f"S{n}" for n in range(20)] and said["more"]


@pytest.mark.parametrize(
    ("listed", "shown"),
    [
        (["finished", "open", "open"], 1),  # open in VS Code too: the newest that is open
        (["finished", "expired"], 0),
    ],
)
def test_of_a_notebooks_sessions_it_is_the_newest_open_one(start, acme_and_beta, listed, shown):
    """And none of another level's notebook, which may have the same name."""
    tenants = toft_home() / "tenants"
    theirs, ours = (str(tenants / t / "files/notebooks/a.ipynb") for t in ("beta", "acme"))
    mine = [session(f"S{n}", status=s, notebook=ours) for n, s in enumerate(listed)]
    sessions = [session("B", notebook=theirs), *mine]
    up = start({"sessions.list": {"sessions": sessions}, "sessions.jobs": {"runs": []}})
    said = up.browser.get(f"{ACME}notebooks/beside?notebook=a.ipynb").json()
    assert said["session"]["token"] == f"S{shown}"


def test_a_notebook_is_found_as_its_system_reads_names(start, create):
    folder = create("acme") / "tenants/acme/files/notebooks"
    names = [str(folder / "Load.ipynb"), str(folder / "other.ipynb")]
    listed = [session("bad", notebook="x\0/load.ipynb")]  # a name that no system takes
    listed += [session(name, notebook=name) for name in names]
    up = start({"sessions.list": {"sessions": listed}, "sessions.jobs": {"runs": []}})
    for asked in ("Load.ipynb", "load.ipynb"):
        found = up.browser.get(f"{ACME}notebooks/beside?notebook={asked}").json()["session"]
        same = same_name_key(asked) == same_name_key("Load.ipynb")
        assert (found and found["token"]) == (names[0] if same else None)


def test_only_a_session_that_may_be_the_notebooks_is_looked_up(start, create, monkeypatch):
    """Where a path lies costs milliseconds, and a level may have hundreds of sessions."""
    folder = create("acme") / "tenants/acme/files/notebooks"
    paths = [folder / "a.ipynb", *(folder / f"{n}/a.ipynb" for n in range(3))]
    paths += [folder / f"b{n}.ipynb" for n in range(90)]
    listed = [session(f"{p}{n}", notebook=str(p), status="finished") for p in paths for n in (1, 2)]
    looked: list[str] = []

    def locate(home: Path, command: str, path: Path) -> Any:
        looked.append(str(path))
        return paths_module.locate(home, command, path)

    monkeypatch.setattr(notebooks, "locate", locate)
    up = start({"sessions.list": {"sessions": listed}, "sessions.jobs": {"runs": []}})
    said = up.browser.get(f"{ACME}notebooks/beside?notebook=a.ipynb").json()
    assert said["session"]["token"] == f"{paths[0]}1"  # the newest
    assert sorted(looked) == sorted(str(p) for p in paths[:4])


# -- over toft's own sessions ----------------------------------------------------------------------


@pytest.fixture
def home(acme_and_beta) -> Path:
    return toft_home()


@pytest.fixture
def opens(monkeypatch, home) -> Callable[..., Session]:
    """`opens("a.ipynb")`: the session of a kernel of acme's notebook."""

    def opened(notebook: str, level: str = "acme") -> Session:
        folder = home / "tenants" / level / "files/notebooks"
        with monkeypatch.context() as patched:
            patched.setenv("JPY_SESSION_NAME", str(folder / notebook))
            return Session(level)

    return opened


def beside(browser: Browser, notebook: str) -> dict[str, Any]:
    reply = browser.get(f"{ACME}notebooks/beside?notebook={notebook}")
    assert reply.status == 200, reply.text
    return reply.json()


def test_the_open_notebooks_session_shows_with_its_jobs_and_the_others_below(
    real, opens, start_job, stored_runs
):
    with opens("q3/orders.ipynb") as mine, opens("load.ipynb") as other, opens("b.ipynb", "beta"):
        job = start_job(mine)
        start_job(other)
        before = len(stored_runs.in_tenant("acme")())
        said = beside(real, "q3/orders.ipynb")
        assert said["session"]["token"] == mine.token and not said["more"]
        ((run_id, operation, status),) = [
            (j["run_id"], j["operation"], j["status"]) for j in said["jobs"]
        ]
        assert (run_id, operation, status) == (job.run_id, job.operation, "running")
        assert said["jobs"][0]["started_at"] and said["jobs"][0]["finished_at"] is None
        assert [s["token"] for s in said["others"]] == [other.token]  # none of beta's
        assert beside(real, "orders.ipynb")["session"] is None  # one in another folder
        assert len(stored_runs.in_tenant("acme")()) == before  # keeping it current records nothing


def test_one_that_was_stopped_since_the_console_began_is_said_to_be(
    real, notebook_machine, monkeypatch, home
):
    """The page starts none by itself then, however often it is opened; one that was never there,
    or ended by itself, it starts."""

    def stopped() -> bool:
        reply = real.get(f"{ACME}notebooks").json()
        assert reply["server"] is None
        return reply["stopped"]

    assert stopped() is False
    with Session("acme") as terminal:
        for ends in ("notebook.stop", None):
            assert terminal.dispatch("notebook.start").ok
            assert real.get(f"{ACME}notebooks").json()["stopped"] is False
            if ends is None:
                notebook_machine.jupyter.crashed.add(notebook_machine.jupyter.next_pid - 1)
            else:
                assert terminal.dispatch(ends).ok
            assert stopped() is (ends is not None)
        assert terminal.dispatch("notebook.stop").ok
    assert stopped() is True and real.get("/api/levels/beta/notebooks").json()["stopped"] is False
    with over_own_sessions() as another:  # a console that was started since
        assert another.get(f"{ACME}notebooks").json()["stopped"] is False


def test_it_is_stopped_though_the_clock_was_put_back_since_it_started(
    real, notebook_machine, monkeypatch, home
):
    with Session("acme") as terminal:
        with monkeypatch.context() as patched:  # a run's id has the time in front
            patched.setattr("toft.dispatch.dispatcher.new_id", lambda: "7" + new_id()[1:])
            assert terminal.dispatch("notebook.start").ok
        assert terminal.dispatch("notebook.stop").ok
    assert real.get(f"{ACME}notebooks").json()["stopped"] is True


def test_a_job_that_ended_stays_with_how_it_ended(real, opens, start_job):
    with opens("a.ipynb") as mine:
        job = start_job(mine)
        assert real.post(f"{ACME}runs/{job.run_id}/cancel").status == 200
        (line,) = beside(real, "a.ipynb")["jobs"]
        assert (line["run_id"], line["status"]) == (job.run_id, "cancelled")
        assert line["finished_at"] and mine.token


def test_after_a_kernel_restart_a_running_job_is_the_resumed_sessions(
    real, opens, start_job, gone_session, home
):
    """The kernel is gone, and its job goes on. The next `toft.init()` finishes the old session and
    takes the job over: it shows under the new one, also once it has ended."""
    notebook = str(home / "tenants/acme/files/notebooks/a.ipynb")
    gone = gone_session("acme", notebook)
    job = start_job(SimpleNamespace(token=gone, context=SimpleNamespace(name="acme")))
    before = beside(real, "a.ipynb")
    assert (before["session"]["token"], before["jobs"][0]["run_id"]) == (gone, job.run_id)
    with opens("a.ipynb") as again:
        assert again.resumed == gone
        said = beside(real, "a.ipynb")
        assert said["session"]["token"] == again.token and said["others"] == []
        assert [(j["run_id"], j["status"]) for j in said["jobs"]] == [(job.run_id, "running")]
        assert again.dispatch("runs.cancel", run_id=job.run_id).ok
        assert [j["status"] for j in beside(real, "a.ipynb")["jobs"]] == ["cancelled"]
