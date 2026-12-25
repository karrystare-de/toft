"""Projects over real sessions (ticket 50): a new project as its form sends it, what goes wrong in
one with its code and hint, and a secret that is approved, used by a test that prints it, and in no
answer of the console."""

from __future__ import annotations

import json
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from toft.console.levels import Worker
from toft.console.server import Limits
from toft.core import jupyter
from toft.core.ids import new_id
from toft.core.tenant import toft_home
from toft.session import Session
from toft.storage import projects
from toft.testing import MemorySecrets, add_profile, inline_session, make_tenants
from toft.vault.configs import VaultConfig

from ..storage.test_project_uv import FakeUv
from .conftest import START_S, Browser, over_own_sessions
from .test_commands import ACME, ended, until

MARKER = "S3CRET-CONSOLE-PROJECT-4b1d"
HOST = "db-9f31.example.invalid"
SPAWN = projects.spawn
SLOW = "import time; print('up', flush=True); time.sleep(120)"
type Do = Callable[..., dict[str, Any]]


@pytest.fixture
def fake(monkeypatch, tmp_path) -> FakeUv:
    uv = tmp_path / "uv.exe"
    uv.write_bytes(b"")
    monkeypatch.setattr(projects, "find_uv", lambda: str(uv))
    fake = FakeUv()
    monkeypatch.setattr(projects, "spawn", fake)
    return fake


@pytest.fixture
def browser(fake) -> Iterator[Browser]:
    make_tenants("acme")
    vault = VaultConfig(secret_store=MemorySecrets())

    def session(level: str, environment: str | None = None) -> Session:
        return inline_session(level, environment=environment, vault=vault)

    with session("acme") as s:
        add_profile(s, "erp", "oracle", secret=MARKER, settings={"host": HOST})
    with over_own_sessions(session, open_in=session) as opened:
        yield opened


@pytest.fixture
def do(browser) -> Do:
    def start(operation: str, **params: Any) -> dict[str, Any]:
        body = {"params": params, "once": new_id()}
        begun = browser.post(f"{ACME}commands/{operation}/start", body).json()
        assert begun.get("started"), begun
        return ended(browser, begun["started"])

    return start


def new(do: Do, scope: str, **config: Any) -> dict[str, Any]:
    """A new project as the page's form sends it: its config as JSON."""
    return do("storage.create", scope=scope, kind="project", project=json.dumps(config))


def codes(answer: dict[str, Any]) -> list[str]:
    assert all(issue["hint"] for issue in answer["errors"]), answer
    return [issue["code"] for issue in answer["errors"]]


def test_a_new_project_is_made_as_its_form_sends_it(browser, do):
    made = new(do, "work/fx", kind="script", python="3.13", dependencies=["httpx>=0.27"],
               tasks={"load": "python -m fx"}, env={"MODE": "x"}, secrets={"DWH": "erp"},
               purpose="Rates", classification="internal")  # fmt: skip
    assert made["status"] == "success", made
    page = browser.get(f"{ACME}projects/project/work%2Ffx").json()
    assert (page["kind"], page["python"]["pinned"], page["purpose"]) == ("script", "3.13", "Rates")
    assert [task["name"] for task in page["tasks"] if not task["default"]] == ["load"]
    assert page["secrets"] == [{"name": "DWH", "profile": "erp", "approved": False}]
    assert codes(new(do, "work/fx")) == ["SCOPE_EXISTS"]
    assert codes(new(do, "Bad Name")) == ["INVALID_NAME"]
    assert codes(new(do, "two", python="potato")) == ["INVALID_CONFIG"]


def test_what_goes_wrong_in_a_project_has_its_code_and_hint(browser, do, fake, monkeypatch):
    new(do, "fx")
    fake.exits["run"] = 1
    assert codes(do("storage.test", scope="fx")) == ["TASK_FAILED"]
    assert codes(do("storage.run", scope="fx", task="laod")) == ["TASK_NOT_FOUND"]
    assert codes(do("storage.uv", scope="fx", args=["run", "x"])) == ["UV_COMMAND_REFUSED"]
    monkeypatch.setattr(jupyter, "find_code", lambda: None)
    assert codes(do("storage.open", scope="fx")) == ["NOT_INSTALLED"]
    fake.exits["run"] = 0  # and everything else goes on
    assert do("storage.lint", scope="fx")["status"] == "success"
    runs = browser.get(f"{ACME}runs/about?module=storage&name=fx").json()["runs"]
    assert [run["operation"] for run in runs[:2]] == ["storage.lint", "storage.open"]


@pytest.fixture
def slow(fake) -> Callable[..., int]:
    """`projects.spawn` whose tests are a real program that goes on."""

    def spawn(argv: list[str], **options: Any) -> int:
        goes_on = [sys.executable, "-c", SLOW]
        return SPAWN(goes_on, **options) if argv[1] == "run" else fake(argv, **options)

    return spawn


def test_a_look_is_no_run_whoever_makes_it(fake):
    make_tenants("acme")
    with inline_session("acme") as s:
        s.dispatch("storage.create", scope="fx", kind="project")
        runs = s.dispatch("runs.list").report["runs"]
        for look in ("projects", "projects_git", "project_look", "project_files"):
            of = {"scope": "fx"} if look.startswith("project_") else {}
            assert s.dispatch(f"storage.{look}", **of).status == "success"
        assert s.dispatch("runs.list").report["runs"] == runs


def test_a_console_that_stops_leaves_no_program_of_a_project_running(fake, slow, monkeypatch):
    make_tenants("acme")
    with inline_session("acme") as s:
        s.dispatch("storage.create", scope="fx", kind="project")
    monkeypatch.setattr(projects, "spawn", slow)
    with over_own_sessions(limits=Limits(close_s=0.2)) as browser:
        body = {"params": {"scope": "fx"}, "once": new_id()}
        started = browser.post(f"{ACME}commands/storage.test/start", body).json()["started"]
        now = lambda: browser.get(f"{ACME}started/{started}").json()  # noqa: E731
        run_id = until(lambda: now()["run_id"] if now()["can_cancel"] else None)
    with inline_session("acme") as s:
        assert s.dispatch("runs.show", run_id=run_id).report["status"] == "cancelled"


class Stopping:
    """A console that stops while the tests of `fx` run, a program that is made up: how long the
    call's own worker is waited for, and whether it is over then."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, fake: FakeUv) -> None:
        self.waits = [threading.Event(), threading.Event()]  # for it to end by itself; ended
        self.over: list[bool] = []
        self.ends_by_itself = True
        self._thread: threading.Thread | None = None
        self._stopped = threading.Event()
        begun = iter(self.waits)
        wait, closed = Worker.wait, Worker.closed

        def waits(worker: Worker, by: float) -> None:
            if worker._thread is self._thread:
                next(begun).set()
            wait(worker, by)

        def closes(worker: Worker, by: float) -> None:
            closed(worker, by)
            if worker._thread is self._thread:
                self.over.append(not worker._thread.is_alive())

        def spawn(argv: list[str], **options: Any) -> int:
            return self._tests(**options) if argv[1] == "run" else fake(argv, **options)

        monkeypatch.setattr(Worker, "wait", waits)
        monkeypatch.setattr(Worker, "closed", closes)
        monkeypatch.setattr(projects, "spawn", spawn)

    def _tests(self, *, waits_for: Any, **_: Any) -> int:
        with waits_for(self._stopped.set):
            self._thread = threading.current_thread()
            if self.ends_by_itself:
                assert self.waits[0].wait(START_S)
            else:
                assert self._stopped.wait(START_S)
                assert self.waits[1].wait(START_S)  # what a call still does once it was stopped
        return 0

    def status(self) -> str:
        """How the run of the tests ended, once the console has stopped."""
        with over_own_sessions(limits=Limits(close_s=0.2)) as browser:
            body = {"params": {"scope": "fx"}, "once": new_id()}
            started = browser.post(f"{ACME}commands/storage.test/start", body).json()["started"]
            until(lambda: self._thread)
            run_id = until(lambda: browser.get(f"{ACME}started/{started}").json()["run_id"])
        with inline_session("acme") as s:
            return s.dispatch("runs.show", run_id=run_id).report["status"]


@pytest.mark.parametrize("by_itself", [True, False])
def test_a_program_may_end_by_itself_as_the_console_stops_and_its_call_has_time_to_end(
    fake, monkeypatch, by_itself
):
    make_tenants("acme")
    with inline_session("acme") as s:
        s.dispatch("storage.create", scope="fx", kind="project")
    stopping = Stopping(monkeypatch, fake)
    stopping.ends_by_itself = by_itself
    assert stopping.status() == ("success" if by_itself else "cancelled")
    assert stopping.over == [True]


def test_a_test_that_goes_on_is_followed_and_cancelled_and_the_next_call_runs(
    browser, do, fake, slow, monkeypatch
):
    new(do, "fx")
    monkeypatch.setattr(projects, "spawn", slow)
    body = {"params": {"scope": "fx"}, "once": new_id()}
    started = browser.post(f"{ACME}commands/storage.test/start", body).json()["started"]
    now = lambda: browser.get(f"{ACME}started/{started}").json()  # noqa: E731
    run_id = until(lambda: now()["run_id"] if now()["can_cancel"] else None)
    # the page that was left finds it, and its log as it is written
    (run, *_) = browser.get(f"{ACME}runs/about?module=storage&name=fx").json()["runs"]
    assert (run["run_id"], run["status"]) == (run_id, "running")
    until(lambda: browser.get(f"{ACME}runs/{run_id}/log").json()["log"] or None)
    assert browser.post(f"{ACME}runs/{run_id}/cancel").status == 200
    said = ended(browser, started)
    assert (said["status"], codes(said)) == ("cancelled", ["CALL_CANCELLED"])
    assert not said["can_cancel"]
    monkeypatch.setattr(projects, "spawn", fake)
    assert do("storage.test", scope="fx")["status"] == "success"


def test_a_secret_is_approved_as_it_was_shown_and_is_in_no_answer(browser, do, fake):
    new(do, "fx", secrets={"DWH": "erp"})
    page = f"{ACME}projects/project/fx"
    assert codes(do("storage.test", scope="fx")) == ["SECRET_NOT_APPROVED"]
    shown = {s["name"]: s["profile"] for s in browser.get(page).json()["secrets"]}
    changed = do("storage.approve_secrets", scope="fx", confirm=True, seen=["DWH=other"])
    assert codes(changed) == ["SECRETS_CHANGED"]
    assert not browser.get(page).json()["secrets"][0]["approved"]
    seen = [f"{name}={profile}" for name, profile in shown.items()]
    approved = do("storage.approve_secrets", scope="fx", confirm=True, seen=seen)
    assert approved["status"] == "success", approved

    fake.says["run"] = [f"the secret is {MARKER}"]
    went = do("storage.test", scope="fx")
    assert went["status"] == "success"
    (run,) = [call for call in fake.calls if call.argv[1] == "run"]
    assert MARKER in run.env.values()  # its test did get it
    answers = [browser.get(at).body.decode() for at in (
        f"{ACME}projects", f"{ACME}projects/git", page, f"{page}/files",
        f"{ACME}runs/about?module=storage&name=fx", f"{ACME}runs/{went['run_id']}",
        f"{ACME}runs/{went['run_id']}/log",
    )]  # fmt: skip
    assert "the secret is" in answers[-1]  # and its log is there, without it
    for said in [*answers, json.dumps([approved, went])]:
        assert MARKER not in said and HOST not in said
    # a lock is held while its session is open, and holds nothing
    kept = [p for p in Path(toft_home()).rglob("*") if p.is_file() and p.suffix != ".lock"]
    assert not [path for path in kept if MARKER.encode() in path.read_bytes()]
