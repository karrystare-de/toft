"""Screen 25, Notebooks, as its page asks for it (ticket 48, criteria 1, 4, 5, 6 and 8): starting,
stopping and VS Code are recorded dispatches; whether JupyterLab runs, and what shows beside it, is
read and recorded as no run; and no answer holds JupyterLab's token."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from toft.core.errors import ErrorCategory
from toft.core.jupyter import Server
from toft.core.tenant import toft_home
from toft.session import Session

from .conftest import Browser, failed, result

ACME = "/api/levels/acme/"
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
    assert reply.json()["server"] == server.public() and TOKEN not in reply.text
    assert up.calls == [("read", "notebook.reach", {})]


def test_without_jupyterlab_it_says_what_to_install(start):
    hint = "Run: uv sync --extra main --extra notebook"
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
