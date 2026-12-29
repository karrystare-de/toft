"""Resuming after a kernel restart: `toft.init()` in a notebook finishes that notebook's open
session, whose process is gone, and carries its tenant and environment over to a new
session; `toft.init(token)` does the same for any open session, `toft.init("@last")` for the
tenant's most recent one. A session never changes tenant through a resume, an expired one is
never resumed, and a live one is never finished. The sessions catalog's clock (`catalog.now`)
is set by the tests: 12 hours pass without anyone waiting."""

from __future__ import annotations

import importlib
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import toft
from toft import modules
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.core.paths import while_held
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.session import Session, current_session
from toft.sessions import MODULE as SESSIONS
from toft.sessions import catalog
from toft.storage import MODULE as STORAGE

from .conftest import MANAGING, PROBE, on_windows
from .test_notebook_folder import kept_in
from .test_sweep import SCRATCH, scopes_in

T0 = datetime(2026, 12, 17, 9, 0, 0, tzinfo=UTC)


@dataclass
class Clock:
    at: datetime = T0

    def __call__(self) -> datetime:
        return self.at

    def passes(self, **delta: float) -> None:
        self.at += timedelta(**delta)


@pytest.fixture(autouse=True)
def scratch(monkeypatch, probe) -> None:
    """toft's modules, the probe and a module that makes temp scopes."""
    monkeypatch.setattr(modules, "MODULES", (*MANAGING, PROBE, SCRATCH), raising=False)


@pytest.fixture
def clock(monkeypatch) -> Clock:
    found = Clock()
    monkeypatch.setattr(catalog, "now", found)
    return found


@dataclass(frozen=True)
class Dead:
    """What a dead kernel left: its open session's token and its temp scope."""

    token: str
    scope: str


def dead_kernel(
    home: Path,
    tenant: str = "acme",
    *,
    notebook: str | None = None,
    environment: str | None = None,
    opened_by: str | None = None,
) -> Dead:
    """A notebook's session whose kernel died: it opened, made a temp scope, and its process
    went without closing it, so its record stays open, its temp scope stays, and the OS let
    its lock go (storage lets it go here as the Dispatcher closes, recording no close)."""
    context = TenantContext.at(home, tenant, environment)
    d = Dispatcher(context, {}, NullRunStore(), session_id=new_id())
    for spec in (SESSIONS, STORAGE, SCRATCH):
        d.register(spec)
    opened = d.session_call("sessions.open", notebook=notebook, opened_by=opened_by)
    opened.raise_for_error()
    scope = d.dispatch("scratch.make").raise_for_error().report["scope"]
    d.close()
    return Dead(str(d.session_id), str(scope))


def statuses(home: Path, tenant: str = "acme") -> dict[str, str]:
    path = home / "tenants" / tenant / "catalogs" / "sessions.sqlite"
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path)) as con:
        return dict(con.execute("SELECT token, status FROM sessions"))


def record(home: Path, token: str, tenant: str = "acme") -> dict[str, Any]:
    path = home / "tenants" / tenant / "catalogs" / "sessions.sqlite"
    with closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        return dict(con.execute("SELECT * FROM sessions WHERE token = ?", (token,)).fetchone())


def refused(call, code: str) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        call()
    assert e.value.code == code, e.value
    assert e.value.hint  # every refusal says how to fix it
    return e.value


@pytest.fixture
def no_opening_sweep(monkeypatch) -> None:
    """A session opens without its temp sweep (as when it is slow, or fails): what it holds
    from its start must not depend on it."""
    monkeypatch.setattr(importlib.import_module("toft.session"), "SWEEP", "storage.no_sweep")


@pytest.fixture
def notebook(monkeypatch) -> str:
    """The notebook this kernel runs, as JupyterLab names it."""
    monkeypatch.setenv("JPY_SESSION_NAME", "work/orders.ipynb")
    return "work/orders.ipynb"


# -- after a kernel restart --------------------------------------------------------------------


def test_init_after_a_restart_carries_the_tenant_and_environment_over(
    home, clock, notebook, no_opening_sweep
):
    dead = dead_kernel(home, notebook=notebook, environment="dev")
    assert scopes_in(home) == [dead.scope]
    clock.passes(minutes=10)
    s = toft.init()
    assert (s.context.name, s.context.environment) == ("acme", "dev")
    now = toft.current()
    assert now.token == s.token != dead.token
    assert now.expires_at == "2026-12-17T21:10:00+00:00"
    assert statuses(home) == {dead.token: "finished", s.token: "open"}
    assert scopes_in(home) == []  # the resume cleared the old session's temp scopes itself
    assert s.resumed == dead.token and f"resumed {dead.token}" in repr(s)
    mine = record(home, s.token)
    assert (mine["environment"], mine["notebook"]) == ("dev", notebook)
    assert s.probe.look()["environment"] == "dev"  # the new session works at once
    made = s.dispatch("scratch.make").raise_for_error().report["scope"]
    assert scopes_in(home) == [made]


def test_with_nothing_to_resume_init_opens_a_fresh_session(home, clock, notebook):
    other = dead_kernel(home, notebook="work/other.ipynb", environment="dev")
    s = toft.init()
    assert s.context.environment is None and s.resumed is None
    assert statuses(home) == {other.token: "open", s.token: "open"}  # not this notebook's


def test_a_script_resumes_nothing_by_itself(home, clock):
    dead = dead_kernel(home, environment="dev")  # a script's session: no notebook
    s = toft.init()
    assert s.context.environment is None and statuses(home)[dead.token] == "open"


def test_an_environment_named_in_init_wins_over_the_one_carried(home, clock, notebook):
    dead = dead_kernel(home, notebook=notebook, environment="dev")
    s = toft.init(environment="prod")
    assert s.context.environment == "prod" and statuses(home)[dead.token] == "finished"


def test_init_again_in_a_live_kernel_resumes_nothing(home, clock, notebook):
    first = toft.init(environment="dev")
    first.probe.look()
    second = toft.init()  # same kernel, same notebook: the first one is closed, not finished
    assert second.context.environment is None and second.resumed is None
    assert statuses(home) == {first.token: "closed", second.token: "open"}


# -- any open session by its token, or @last ----------------------------------------------------


def test_init_token_takes_another_notebooks_session_with_its_tenant(create, clock, notebook):
    home = create("acme", "beta")  # two tenants: nothing else would choose one
    theirs = dead_kernel(home, "beta", notebook="work/other.ipynb", environment="dev")
    s = toft.init(theirs.token)
    assert (s.context.name, s.context.environment) == ("beta", "dev")
    assert statuses(home, "beta") == {theirs.token: "finished", s.token: "open"}
    assert record(home, s.token, "beta")["notebook"] == notebook
    assert s.resumed == theirs.token


def test_the_token_may_be_given_by_name(home, clock):
    dead = dead_kernel(home, environment="dev")
    assert toft.init(token=dead.token).context.environment == "dev"


def test_init_last_takes_the_tenants_most_recent_session(home, clock, notebook):
    older = dead_kernel(home, notebook="a.ipynb", environment="dev")
    clock.passes(minutes=1)
    newer = dead_kernel(home, notebook="b.ipynb", environment="prod")
    s = toft.init("@last")
    assert s.context.environment == "prod" and s.resumed == newer.token
    assert statuses(home)[older.token] == "open"


def test_init_last_passes_over_a_console_that_ended(home, clock):
    """A console killed with a session open is no work to carry on from."""
    work = dead_kernel(home, notebook="a.ipynb", environment="dev")
    clock.passes(minutes=1)
    console = dead_kernel(home, environment="prod", opened_by="console")
    assert toft.init("@last").resumed == work.token
    assert statuses(home)[console.token] == "open"
    clock.passes(hours=13)
    Session("acme", opened_by="console").close()  # it expired: the next session finishes it
    assert statuses(home)[console.token] == "finished"


def test_the_consoles_session_is_no_notebooks_whatever_started_the_process(home, clock, notebook):
    """A console started from a kernel's process: the kernel's variables name a notebook."""
    dead = dead_kernel(home, notebook=notebook, environment="dev")
    with Session("acme", opened_by="console") as s:
        assert s.resumed is None and s.context.environment is None
        mine = record(home, str(s.token))
        assert (mine["opened_by"], mine["notebook"]) == ("console", None)
        assert statuses(home)[dead.token] == "open"  # still there for its notebook to resume


def test_a_session_records_what_opened_it(home, clock, monkeypatch):
    with Session("acme") as s:
        assert record(home, str(s.token))["opened_by"] == "script"
    monkeypatch.setenv("JPY_SESSION_NAME", str(home / "work" / "orders.ipynb"))
    with Session("acme") as s:
        assert record(home, str(s.token))["opened_by"] == "notebook"


def test_a_resume_that_is_refused_opens_nothing(home, clock):
    before = statuses(home)
    refused(lambda: toft.init(new_id()), "SESSION_NOT_FOUND")
    refused(lambda: toft.init("@last"), "SESSION_NOT_FOUND")
    refused(lambda: toft.init("not-a-token"), "NOT_A_TOKEN")
    assert current_session() is None and statuses(home) == before  # nothing was recorded
    toft.init(tenant="acme")  # and the process's tenant is not fixed by it


def test_a_tenant_where_the_token_goes_is_refused_with_the_keyword(home, clock):
    """The old positional form, toft.init("acme"): the first argument is a token now."""
    e = refused(lambda: toft.init("acme"), "NOT_A_TOKEN")
    assert "'acme' is a tenant" in e.message and 'toft.init(tenant="acme")' in e.hint
    assert current_session() is None


@pytest.mark.parametrize("text", ["gamma", "sk-live-123", "x y", "01ARZ3NDEKTSV4RRFFQ69G5FA"])
def test_what_is_no_token_is_refused_without_repeating_it(home, clock, text):
    e = refused(lambda: toft.init(text), "NOT_A_TOKEN")
    assert text not in e.message + e.hint  # it may be anything: a secret pasted by mistake
    assert 'toft.init(tenant="NAME")' in e.hint and "toft sessions list" in e.hint


def test_a_tenant_whose_sessions_cant_be_read_is_named_not_skipped(create, clock):
    home = create("acme", "beta")
    catalogs = home / "tenants" / "beta" / "catalogs"
    catalogs.mkdir(parents=True, exist_ok=True)
    (catalogs / "sessions.sqlite").write_bytes(b"no database here " * 256)
    e = refused(lambda: toft.init(new_id()), "SESSIONS_UNREADABLE")
    assert "'beta'" in e.message and "tenant=" in e.hint
    theirs = dead_kernel(home, "acme", environment="dev")  # found elsewhere: no matter
    assert toft.init(theirs.token).context.environment == "dev"


# -- a session never changes tenant --------------------------------------------------------------


def test_a_token_of_another_tenant_than_the_named_one_is_tenant_mismatch(create, clock):
    home = create("acme", "beta")
    theirs = dead_kernel(home, "beta")
    e = refused(lambda: toft.init(theirs.token, tenant="acme"), "TENANT_MISMATCH")
    assert "beta" in e.message and "acme" in e.message
    assert statuses(home, "beta") == {theirs.token: "open"}


@pytest.mark.parametrize("named", [None, "acme"])
@pytest.mark.parametrize("locked", [None, "acme"])
def test_a_token_of_another_tenant_than_the_notebooks_folder_is_tenant_mismatch(
    create, clock, monkeypatch, named, locked
):
    """A kernel as a real one runs: JupyterLab names its notebook, kept in acme's notebooks
    folder, and notebook.start may set TOFT_TENANT to acme. beta's session can't be carried
    on from there, and leaving the tenant out would not help, so the hint never says to."""
    home = create("acme", "beta")
    theirs = dead_kernel(home, "beta", notebook=str(kept_in(home, "beta")))
    monkeypatch.setenv("JPY_SESSION_NAME", str(kept_in(home, "acme")))
    if locked:
        monkeypatch.setenv("TOFT_TENANT", locked)
    e = refused(lambda: toft.init(theirs.token, tenant=named), "TENANT_MISMATCH")
    assert theirs.token in e.message and "acme" in e.message and "beta" in e.message
    assert "leave the tenant out" not in e.hint.lower()
    assert "toft.init()" in e.hint and "toft --tenant beta notebook start" in e.hint
    assert current_session() is None and statuses(home, "beta") == {theirs.token: "open"}
    assert (home / "tenants" / "beta" / "temp" / "scopes" / theirs.scope).is_dir()
    assert toft.init().context.name == "acme"  # a fresh session here, as the hint says


def test_a_resumed_environment_wins_over_toft_environment(home, clock, notebook, monkeypatch):
    """TOFT_ENVIRONMENT is the default for a session that names none; one carried on from
    keeps its own, and only an environment named in toft.init() wins over it."""
    monkeypatch.setenv("TOFT_ENVIRONMENT", "prod")
    dead = dead_kernel(home, notebook=notebook, environment="dev")
    s = toft.init()
    assert s.resumed == dead.token and s.context.environment == "dev"
    again = dead_kernel(home, environment="dev")
    s = toft.init(again.token, environment="test")
    assert s.resumed == again.token and s.context.environment == "test"
    assert toft.init(tenant="acme").context.environment == "prod"  # nothing to carry on


def test_a_token_of_another_tenant_than_toft_tenant_is_tenant_locked(create, clock, monkeypatch):
    home = create("acme", "beta")
    theirs = dead_kernel(home, "beta")
    monkeypatch.setenv("TOFT_TENANT", "acme")
    e = refused(lambda: toft.init(theirs.token), "TENANT_LOCKED")
    assert "TOFT_TENANT" in e.message and "beta" in e.message
    assert statuses(home, "beta") == {theirs.token: "open"} and scopes_in(home) == []
    assert (home / "tenants" / "beta" / "temp" / "scopes" / theirs.scope).is_dir()


def test_a_token_of_another_tenant_than_the_kernels_is_tenant_locked(create, clock):
    home = create("acme", "beta")
    theirs = dead_kernel(home, "beta")
    toft.init(tenant="acme").probe.look()  # this kernel read acme's data
    refused(lambda: toft.init(theirs.token), "TENANT_LOCKED")
    assert statuses(home, "beta") == {theirs.token: "open"}


def test_a_tenant_switch_after_the_resumed_sessions_first_call_is_tenant_locked(create, clock):
    home = create("acme", "beta")
    theirs = dead_kernel(home, "beta")
    s = toft.init(theirs.token)
    s.probe.look()
    refused(lambda: toft.use(tenant="acme"), "TENANT_LOCKED")
    assert s.context.name == "beta"


# -- expiry --------------------------------------------------------------------------------------


def test_an_expired_session_is_refused_and_the_next_init_finishes_it(
    home, clock, notebook, no_opening_sweep
):
    dead = dead_kernel(home, notebook=notebook, environment="dev")
    clock.passes(hours=12, seconds=1)
    for token in (dead.token, "@last"):
        e = refused(lambda t=token: toft.init(t), "SESSION_EXPIRED")
        assert "toft.init()" in e.hint
    assert statuses(home) == {dead.token: "open"}
    s = toft.init()  # this notebook's, but expired: finished, never resumed
    assert s.context.environment is None and s.resumed is None
    assert statuses(home) == {dead.token: "finished", s.token: "open"}
    assert scopes_in(home) == []


def test_any_next_init_finishes_every_expired_session_whose_process_is_gone(home, clock):
    dead = [dead_kernel(home, notebook=f"{n}.ipynb") for n in "ab"]
    clock.passes(hours=13)
    s = toft.init()  # a script's: it resumes nothing, and finishes them all
    assert statuses(home) == {dead[0].token: "finished", dead[1].token: "finished", s.token: "open"}


@on_windows
def test_what_the_dead_kernels_left_open_holds_up_no_start(home, clock, notebook, opened, no_time):
    dead = [dead_kernel(home, notebook=n) for n in (notebook, "a.ipynb", "b.ipynb")]
    for one in dead:
        opened(one.scope)
    clock.passes(hours=11)  # the notebook's own is carried on from
    s = toft.init()
    assert s.resumed == dead[0].token and len(scopes_in(home)) == 3
    clock.passes(hours=13)
    toft.init()  # finishes them all
    assert "open" not in [statuses(home)[one.token] for one in dead]
    assert no_time.waited == 0


# -- a CLI command's session ---------------------------------------------------------------------


def test_a_cli_commands_session_is_never_listed_or_resumed(home, clock, capsys):
    from toft.cli import main

    assert main(["sessions", "list"]) == 0
    with Session("acme", record=False) as cli:
        assert cli.token is None
    assert statuses(home) == {}
    refused(lambda: toft.init("@last"), "SESSION_NOT_FOUND")


# -- a live session is never finished -----------------------------------------------------------


def test_a_session_holds_its_lock_from_before_it_is_recorded(home, clock, no_opening_sweep):
    with Session("acme") as live:  # recorded, open, and no sweep took its lock
        assert statuses(home)[live.token] == "open"
        refused(lambda: toft.init("@last"), "SESSION_NOT_FOUND")  # passed over: it is live
        e = refused(lambda: toft.init(str(live.token)), "SESSION_LIVE")
        assert "this process" in e.message
        assert statuses(home)[live.token] == "open"


def test_a_session_that_takes_another_environment_keeps_its_lock(home, clock, no_opening_sweep):
    dead = dead_kernel(home, environment="dev")
    with Session("acme", resume=dead.token) as live:  # rebuilt for dev, the same token
        assert live.context.environment == "dev" and live.resumed == dead.token
        refused(lambda: toft.init(str(live.token)), "SESSION_LIVE")
        live.use(environment="prod")  # a switch keeps it too
        refused(lambda: toft.init(str(live.token)), "SESSION_LIVE")
        assert statuses(home)[live.token] == "open"


# -- a session open in another process -----------------------------------------------------------

KERNEL = """
import os, sys
from pathlib import Path
import toft
from toft import modules
from toft.core.config import ModuleConfig
from toft.dispatch import Handler, ModuleSpec, Outcome


class Scratch(Handler):
    name = "scratch.make"
    module = "scratch"
    safety_tier = "S0"

    def on_handle(self, request):
        session = self.context.dispatcher.session_id
        made = self.context.dispatch("storage.temp_create", purpose="p", session=session)
        (made.value / "part.arrow").write_bytes(b"ARROW1")
        return Outcome(report=made.report)


modules.MODULES = (*(m for m in modules.MANAGING if m.name != "runs"),
                   ModuleSpec("scratch", ModuleConfig, (Scratch,)))
s = toft.init(environment="dev")
scope = s.scratch.make()["scope"]
ready = Path(sys.argv[1])
staged = ready.with_name(ready.name + ".part")
staged.write_text(f"{s.token} {scope}", encoding="utf-8")
os.replace(staged, ready)
if sys.argv[2] == "die":
    os._exit(9)  # the kernel is killed: nothing is closed or recorded
sys.stdin.read()  # alive until the test lets it go
os._exit(0)  # then it ends without closing its session
"""


def kernel(home: Path, tmp_path: Path, how: str) -> tuple[subprocess.Popen[str], str, str]:
    """A notebook's kernel in a process of its own that opened a session in acme with the
    environment dev and made a temp scope; it dies at once (`die`) or stays alive (`live`)
    until its stdin closes. Its process, token and temp scope."""
    ready = tmp_path / f"ready-{how}"
    env = {**os.environ, "TOFT_HOME": str(home), "JPY_SESSION_NAME": "work/orders.ipynb"}
    proc = subprocess.Popen(
        [sys.executable, "-c", KERNEL, str(ready), how],
        env=env,
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 60
    while not ready.exists():
        if how == "live":
            assert proc.poll() is None, proc.stderr.read() if proc.stderr else ""
        assert time.monotonic() < deadline, "the kernel did not start"
        time.sleep(0.05)
    # who moved it into place holds it a moment longer, and Windows refuses a read till then
    token, scope = while_held(lambda: ready.read_text(encoding="utf-8")).split()
    return proc, token, scope


def test_a_restarted_kernel_resumes_the_session_its_dead_process_left(home, tmp_path, notebook):
    proc, token, scope = kernel(home, tmp_path, "die")
    proc.wait(timeout=60)
    assert proc.returncode == 9 and scopes_in(home) == [scope]
    s = toft.init()
    assert (s.context.name, s.context.environment, s.resumed) == ("acme", "dev", token)
    assert statuses(home)[token] == "finished" and scopes_in(home) == []


def test_a_session_live_in_another_process_is_never_finished(home, tmp_path, notebook):
    proc, token, scope = kernel(home, tmp_path, "live")
    try:
        e = refused(lambda: toft.init(token), "SESSION_LIVE")
        assert "another process" in e.message
        refused(lambda: toft.init("@last"), "SESSION_NOT_FOUND")  # passed over
        s = toft.init()  # the same notebook, open in a live kernel: a fresh session
        assert s.resumed is None and s.context.environment is None
        finish = s.dispatch("sessions.finish", token=token)
        assert finish.errors[0].code == "SESSION_LIVE"
        assert statuses(home)[token] == "open" and scope in scopes_in(home)
    finally:
        proc.communicate(timeout=60)  # its stdin closes: it ends without closing
    assert proc.returncode == 0
    finished = s.dispatch("sessions.finish", token=token).raise_for_error()
    assert finished.report["temp_discarded"] == [scope] and statuses(home)[token] == "finished"
