"""`toft.init()`: a session opens, becomes the current one, reaches the facades, records its
token, and closes at the end of a `with` block."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest
from IPython.core.formatters import DisplayFormatter

import toft
from toft.contracts import ErrorCategory
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.tenant import last_worked
from toft.sessions import catalog

from .conftest import RELEASE, SHUT_DOWN, STARTED, ProbeConfig


def records(home: Path, tenant: str = "acme") -> list[dict[str, Any]]:
    """The tenant's sessions catalog, read with sqlite3 itself."""
    path = home / "tenants" / tenant / "catalogs" / "sessions.sqlite"
    if not path.exists():
        return []
    with closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute("SELECT * FROM sessions ORDER BY opened_at")]


def refused(call, code: str) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        call()
    assert e.value.code == code, e.value
    assert e.value.hint  # every refusal says how to fix it
    return e.value


# -- opening, the current session and the facades --------------------------------------------


def test_init_opens_a_session_makes_it_current_and_returns_it(home):
    s = toft.init()
    assert s.context.name == "acme" and toft.current().token == s.token
    # toft.<group> and the session reach the same facades
    assert toft.sessions is s.sessions and toft.probe is s.probe
    assert toft.probe.look()["tenant"] == "acme"
    assert s.probe.look() == s.run("probe.look")
    listed = toft.sessions.list()
    assert [r["token"] for r in listed] == [s.token]


def test_a_group_before_init_is_no_session_with_the_hint_init():
    for get in (lambda: toft.sessions, lambda: toft.probe, lambda: toft.personal):
        e = refused(get, "NO_SESSION")
        assert "toft.init()" in e.hint and e.category is ErrorCategory.INVALID_INPUT
        assert isinstance(e, AttributeError)  # so hasattr and Tab completion stay quiet
    refused(toft.current, "NO_SESSION")
    refused(lambda: toft.use(environment="prod"), "NO_SESSION")
    assert not hasattr(toft, "probe")


def test_there_is_no_toft_session(home):
    assert not hasattr(toft, "session")
    with pytest.raises(AttributeError, match=r"toft\.init\(\)"):
        toft.session()  # noqa: B018 - the call is what is refused
    toft.init()
    assert not hasattr(toft, "session")


def test_an_unknown_attribute_is_an_attribute_error_with_the_groups(home):
    toft.init()
    with pytest.raises(AttributeError, match="sessions"):
        toft.sesions  # noqa: B018
    with pytest.raises(AttributeError) as e:
        toft.init().probe.lok  # noqa: B018
    assert "look" in str(e.value)


def test_a_facade_lists_its_operations_and_raises_a_failure_with_its_code_and_hint(home):
    s = toft.init()
    assert dir(s.probe) == ["change", "drop", "look", "note", "reach", "wait"]
    assert "look" in repr(s.probe) and "Report what this handler sees" in repr(s.probe)
    assert "probe" in dir(s) and "sessions" in dir(toft) and "session" not in dir(toft)
    assert "acme" in repr(s) and s.token in repr(s) and "sessions" in repr(s)
    assert "read-only" in repr(s.personal) and "probe" in dir(s.personal)
    e = refused(lambda: s.probe.look(nope=1), "INVALID_PARAMS")
    assert "nope" in e.message
    result = s.dispatch("probe.look", nope=1)  # dispatch gives the failure instead
    assert result.errors[0].code == "INVALID_PARAMS"


@pytest.mark.parametrize(
    ("group", "code"),
    # `toft use` is a command too, which no module may be named like in the first place
    [("current", "FACADE_NAME_CLASH"), ("use", "MODULE_NAME_RESERVED")],
)
def test_a_command_group_named_like_toft_or_a_session_s_own_is_refused(
    home, monkeypatch, group, code
):
    from toft import modules
    from toft.dispatch import Handler, ModuleSpec, Outcome

    class Clash(Handler):
        """Would hide toft.current, or toft.use."""

        name = f"{group}.it"
        module = group
        safety_tier = "S0"

        def on_handle(self, request):
            return Outcome()

    clash = ModuleSpec(group, ModuleConfig, (Clash,))
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, clash), raising=False)
    e = refused(toft.init, code)
    assert group in e.message
    assert code != "FACADE_NAME_CLASH" or f"Rename the `{group}.*` operations" in e.hint
    assert records(home) == []


def test_the_clash_hint_lists_only_names_a_command_group_could_take(home, monkeypatch):
    """The reserved names come from toft's own (`toft._OWN`), which holds `__version__`: no
    group can be named that, so the hint must not offer it as one to avoid."""
    from toft import modules
    from toft.dispatch import Handler, ModuleSpec, Outcome

    class Clash(Handler):
        """Would hide toft.core."""

        name = "core.it"
        module = "core"
        safety_tier = "S0"

        def on_handle(self, request):
            return Outcome()

    clash = ModuleSpec("core", ModuleConfig, (Clash,))
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, clash), raising=False)
    e = refused(toft.init, "FACADE_NAME_CLASH")
    reserved = e.hint.partition("these names are toft's own: ")[2].rstrip(".").split(", ")
    assert {"core", "init", "personal", "session", "use"} <= set(reserved)
    assert not [name for name in reserved if name.startswith("_")]


def test_a_session_opened_on_its_own_is_not_the_current_one(home):
    from toft.session import Session

    with Session() as kept_apart:
        assert kept_apart.probe.look()["tenant"] == "acme"
        refused(lambda: toft.sessions, "NO_SESSION")
    s = toft.init()
    with Session() as other:
        assert toft.current().token == s.token != other.token


def test_toft_s_own_modules_import_with_a_session_open_or_not(home):
    """`toft.sessions` is the sessions facade while a session is open: importing a module
    under it still gives the module."""
    import importlib

    for _ in ("no session", "a session"):
        import toft.sessions.catalog as by_import

        assert by_import is sys.modules["toft.sessions.catalog"]
        assert importlib.import_module("toft.sessions") is sys.modules["toft.sessions"]
        toft.init()
    assert toft.sessions is not sys.modules["toft.sessions"]  # the facade
    assert "catalog" not in dir(toft.sessions)


# -- calls running while the session changes ----------------------------------------------------


def run_in_thread(call) -> tuple[threading.Thread, list]:
    said: list = []
    thread = threading.Thread(target=lambda: said.append(call()))
    thread.start()
    assert STARTED.wait(timeout=10)
    return thread, said


@pytest.mark.parametrize("change", ["environment", "close"])
def test_a_call_running_keeps_its_handlers_until_it_ends(home, change):
    s = toft.init()
    thread, said = run_in_thread(lambda: s.dispatch("probe.wait"))
    if change == "close":
        s.close()
    else:
        s.use(environment="prod")
    assert "probe.wait" not in SHUT_DOWN  # not shut down under the running call
    RELEASE.set()
    thread.join(timeout=10)
    (result,) = said
    assert result.ok and "probe.wait" not in result.report["shut_down_meanwhile"]
    assert SHUT_DOWN.count("probe.wait") == 1  # shut down once the call ended
    if change == "close":
        assert s.dispatch("probe.look").errors[0].code == "SESSION_CLOSED"


# -- the with block ---------------------------------------------------------------------------


def test_with_init_closes_the_session_at_the_end_of_the_block(home):
    with toft.init() as s:
        s.probe.look()
        token = s.token
    assert SHUT_DOWN == ["probe.look"]  # the Dispatcher's handlers were shut down
    (row,) = records(home)
    assert (row["token"], row["status"]) == (token, "closed") and row["closed_at"]
    refused(lambda: toft.probe, "NO_SESSION")  # it is no longer current
    (e,) = s.dispatch("probe.look").errors
    assert (e.code, e.hint) == ("SESSION_CLOSED", "Open a new session: toft.init()")


def test_with_init_closes_the_session_when_the_block_raises(home):
    with pytest.raises(ZeroDivisionError), toft.init() as s:
        s.probe.look()
        1 / 0  # noqa: B018
    assert SHUT_DOWN == ["probe.look"]
    assert records(home)[0]["status"] == "closed"
    s.close()  # closing again does nothing
    assert len(records(home)) == 1


def test_init_again_closes_the_current_session_and_opens_a_new_one(home):
    first = toft.init()
    first.probe.look()
    second = toft.init()
    assert toft.current().token == second.token != first.token
    assert [r["status"] for r in records(home)] == ["closed", "open"]
    assert SHUT_DOWN == ["probe.look"]


# -- module configs ---------------------------------------------------------------------------


def test_init_takes_a_typed_config_per_module(home):
    s = toft.init(probe=ProbeConfig(greeting="hi"))
    assert s.probe.look()["greeting"] == "hi"
    assert toft.init().probe.look()["greeting"] == "hello"  # the default


def test_a_config_of_the_wrong_class_is_invalid_config(home):
    e = refused(lambda: toft.init(probe=ModuleConfig()), "INVALID_CONFIG")
    assert "ProbeConfig" in e.hint and "probe" in e.hint
    refused(lambda: toft.init(probe={"greeting": "hi"}), "INVALID_CONFIG")
    assert records(home) == []  # nothing was opened


def test_a_config_for_a_module_that_is_not_registered_is_invalid_config_with_the_close_name(home):
    e = refused(lambda: toft.init(prbe=ProbeConfig()), "INVALID_CONFIG")
    assert "prbe" in e.message
    assert "Did you mean `probe`?" in e.hint and "sessions" in e.hint
    assert records(home) == []


# -- the token and its record -----------------------------------------------------------------


def test_every_session_gets_a_token_recorded_with_its_tenant_environment_and_process(home):
    s = toft.init(environment="dev")
    token = s.token
    assert len(token) == 26 and token == token.upper()  # a ULID
    (row,) = records(home)
    assert row["token"] == token and row["tenant"] == "acme" and row["environment"] == "dev"
    assert row["pid"] == os.getpid() and row["notebook"] is None  # a script: no notebook
    opened = datetime.fromisoformat(row["opened_at"])
    assert abs(datetime.now(UTC) - opened) < timedelta(minutes=1)
    assert row["last_call_at"] is None and row["status"] == "open"
    assert datetime.fromisoformat(row["expires_at"]) - opened == timedelta(hours=12)
    assert toft.init().token != token  # each session its own


def test_each_call_records_the_last_call_and_moves_the_expiry(home, monkeypatch):
    clock = iter(datetime(2026, 12, 17, 9, 0, s, tzinfo=UTC) for s in range(60))
    monkeypatch.setattr(catalog, "now", lambda: next(clock))
    s = toft.init()  # opened at 9:00:00
    s.probe.look()  # 9:00:01
    s.dispatch("probe.look")  # 9:00:02
    s.personal.probe.look()  # 9:00:03: a read of personal is a call of this session too
    (row,) = records(home)
    assert row["last_call_at"] == "2026-12-17T09:00:03+00:00"
    assert row["expires_at"] == "2026-12-17T21:00:03+00:00"
    assert toft.current().expires_at == row["expires_at"]


def test_the_notebook_is_recorded_when_jupyterlab_names_it(home, monkeypatch):
    monkeypatch.setenv("JPY_SESSION_NAME", "work/orders.ipynb")
    toft.init()
    assert records(home)[0]["notebook"] == "work/orders.ipynb"


def test_the_notebook_is_recorded_when_vs_code_names_it(home, monkeypatch):
    shell = SimpleNamespace(user_ns={"__vsc_ipynb_file__": "C:/work/orders.ipynb"})
    monkeypatch.setitem(sys.modules, "IPython", SimpleNamespace(get_ipython=lambda: shell))
    monkeypatch.setenv("JPY_SESSION_NAME", "elsewhere.ipynb")  # the kernel's own namespace wins
    toft.init()
    assert records(home)[0]["notebook"] == "C:/work/orders.ipynb"


def test_a_fetched_table_shows_as_html_in_a_notebook(home, monkeypatch):
    shell = SimpleNamespace(user_ns={}, display_formatter=DisplayFormatter())
    monkeypatch.setitem(sys.modules, "IPython", SimpleNamespace(get_ipython=lambda: shell))
    table = pa.table([[1, 2], ["<b>", None]], names=["id", "id"])  # a join may name two alike
    shows = shell.display_formatter.formatters["text/html"]
    assert shows(table) is None
    toft.init()
    assert "<tr><th>id</th><th>id</th></tr>\n<tr><td>1</td><td>&lt;b&gt;</td></tr>" in shows(table)
    assert "… 10 more rows" in shows(pa.table({"n": range(60)}))
    shows.for_type(pa.Table, lambda table: "mine")
    toft.init()
    assert shows(table) == "mine"


def test_a_notebook_is_worked_in_and_a_script_is_not(home, monkeypatch):
    toft.init()
    assert last_worked(home) == ()  # it may run by itself
    monkeypatch.setenv("JPY_SESSION_NAME", "work/orders.ipynb")
    level = toft.init().context.name
    assert last_worked(home) == (level,)
    toft.use(tenant="personal")
    assert last_worked(home)[0] == "personal"


def test_toft_s_version_is_among_its_names_before_it_was_read():
    code = "import toft; print('__version__' in dir(toft), '__version__' in vars(toft))"
    ran = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=True
    )
    assert ran.stdout.split() == ["True", "False"]


def test_ipython_outside_a_notebook_names_none(home, monkeypatch):
    monkeypatch.setitem(sys.modules, "IPython", SimpleNamespace(get_ipython=lambda: None))
    toft.init()
    assert records(home)[0]["notebook"] is None


def test_a_call_whose_record_fails_still_runs_and_says_so(home):
    s = toft.init()
    path = home / "tenants" / "acme" / "catalogs" / "sessions.sqlite"
    with closing(sqlite3.connect(path)) as con:
        con.execute("DELETE FROM sessions")  # finished elsewhere, say
        con.commit()
    result = s.dispatch("probe.look")
    assert result.ok
    (warning,) = result.warnings
    assert warning.code == "SESSION_NOT_RECORDED" and "SESSION_NOT_OPEN" in warning.message
    assert "toft.init()" in warning.hint


# -- current and list -------------------------------------------------------------------------


def test_current_gives_the_tenant_environment_token_expiry_and_running_jobs(home):
    s = toft.init(environment="dev")
    now = toft.current()
    assert (now.tenant, now.environment, now.token) == ("acme", "dev", s.token)
    assert now.expires_at == records(home)[0]["expires_at"]
    assert now.jobs == ()  # none until jobs run (ticket 30)
    assert now == s.current()
    html = now._repr_html_()
    assert "acme" in html and s.token in html and "<table" in html


def test_sessions_list_shows_each_open_session_with_its_notebook_tenant_environment_and_expiry(
    home, monkeypatch
):
    from toft.session import Session

    monkeypatch.setenv("JPY_SESSION_NAME", "a.ipynb")
    other = Session(environment="dev")  # another notebook's session: opened, not current
    monkeypatch.setenv("JPY_SESSION_NAME", "b.ipynb")
    s = toft.init()
    listed = {r["token"]: r for r in s.sessions.list()}
    assert set(listed) == {other.token, s.token}
    mine, theirs = listed[s.token], listed[other.token]
    assert (theirs["notebook"], theirs["tenant"]) == ("a.ipynb", "acme")
    assert theirs["environment"] == "dev"
    assert mine["notebook"] == "b.ipynb" and mine["expires_at"] and mine["current"] is True
    other.close()
    assert [r["token"] for r in s.sessions.list()] == [s.token]
