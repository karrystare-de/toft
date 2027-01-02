"""A session keeps one tenant for its whole life, chosen as `resolve_tenant` chooses it, and
switched only before its first call; its environment changes at any time."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

import toft
from toft.core.errors import HandlerError
from toft.core.names import TENANT_NAME_RULE
from toft.session import current_session

from ..pressing import pressed, pressed_at_each_step
from .conftest import SHUT_DOWN


def statuses(home: Path, tenant: str) -> dict[str, str]:
    path = home / "tenants" / tenant / "catalogs" / "sessions.sqlite"
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path)) as con:
        return dict(con.execute("SELECT token, status FROM sessions"))


def refused(call, code: str) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        call()
    assert e.value.code == code, e.value
    assert e.value.hint
    return e.value


def test_the_tenant_is_the_only_employer_tenant_or_the_one_named(create):
    home = create("acme")
    assert toft.init().context.name == "acme"
    create("beta")
    e = refused(toft.init, "TENANT_REQUIRED")
    assert "acme" in e.hint and "beta" in e.hint
    assert toft.init(tenant="beta").context.name == "beta"
    assert toft.init(tenant="personal").context.name == "personal"
    refused(lambda: toft.init(tenant="gamma"), "TENANT_NOT_FOUND")
    refused(lambda: toft.init(tenant="Not A Name"), "INVALID_NAME")
    assert statuses(home, "acme")  # the first session was recorded in acme


def test_use_switches_the_tenant_before_the_first_call(create):
    home = create("acme", "beta")
    s = toft.init(tenant="acme", environment="dev")
    first = s.token
    assert toft.use(tenant="beta") is s
    now = toft.current()
    assert (now.tenant, now.environment) == ("beta", "dev")  # the environment carries over
    assert now.token != first  # a new token in the new tenant: nothing links the two
    assert statuses(home, "acme") == {first: "closed"}
    assert statuses(home, "beta") == {now.token: "open"}
    assert s.probe.look()["tenant"] == "beta"


def test_after_the_first_call_the_tenant_is_locked_with_the_hint_to_restart(create):
    home = create("acme", "beta")
    s = toft.init(tenant="acme")
    s.probe.look()
    e = refused(lambda: toft.use(tenant="beta"), "TENANT_LOCKED")
    assert "acme" in e.message and "restart the kernel" in e.hint.lower()
    assert toft.use(tenant="acme") is s  # its own tenant is no switch
    assert toft.current().tenant == "acme" and statuses(home, "acme") == {s.token: "open"}


def test_init_in_another_tenant_after_a_call_is_locked_too(create):
    create("acme", "beta")
    s = toft.init(tenant="acme")
    s.probe.look()  # the kernel now holds acme's data
    refused(lambda: toft.init(tenant="beta"), "TENANT_LOCKED")
    assert toft.current().token == s.token  # still the current session
    assert toft.init(tenant="acme").context.name == "acme"  # the same tenant reopens


@pytest.mark.parametrize(
    "leave",
    [
        lambda: toft.init(tenant="acme"),  # a new session, before its first call
        lambda: current_session().close(),  # closed: no session is current
    ],
    ids=["reopened", "closed"],
)
def test_the_tenant_stays_locked_for_the_process_after_a_call(create, leave):
    """What was read from acme stays in the kernel's memory: no new session, closed or not,
    moves the process to another tenant."""
    create("acme", "beta")
    toft.init(tenant="acme").probe.look()
    leave()
    e = refused(lambda: toft.init(tenant="beta"), "TENANT_LOCKED")
    assert "acme" in e.message and "restart the kernel" in e.hint.lower()
    s = toft.init(tenant="acme")
    refused(lambda: toft.use(tenant="beta"), "TENANT_LOCKED")  # before its own first call
    assert s.probe.look()["tenant"] == "acme"


def test_a_session_kept_apart_honours_the_process_s_tenant_too(create):
    from toft.session import Session

    create("acme", "beta")
    toft.init(tenant="acme").probe.look()
    e = refused(lambda: Session("beta"), "TENANT_LOCKED")
    assert "acme" in e.message
    with Session("acme") as console:
        refused(lambda: console.use(tenant="beta"), "TENANT_LOCKED")  # before its first call
        assert console.probe.look()["tenant"] == "acme"


def test_a_session_kept_apart_does_not_lock_the_process(create):
    from toft.session import Session

    create("acme", "beta")
    with Session("acme") as console:  # the console's sessions are never current
        console.probe.look()
    assert toft.init(tenant="beta").probe.look()["tenant"] == "beta"


def test_a_read_of_personal_is_a_first_call_too(create):
    create("acme", "beta")
    s = toft.init(tenant="acme")
    s.personal.probe.look()
    refused(lambda: s.use(tenant="beta"), "TENANT_LOCKED")


def test_while_toft_tenant_is_set_any_other_tenant_is_locked(create, monkeypatch):
    create("acme", "beta")
    monkeypatch.setenv("TOFT_TENANT", "acme")
    s = toft.init()
    assert s.context.name == "acme"
    refused(lambda: toft.use(tenant="beta"), "TENANT_LOCKED")  # before any call
    refused(lambda: toft.use(tenant="personal"), "TENANT_LOCKED")
    refused(lambda: toft.init(tenant="beta"), "TENANT_LOCKED")
    assert toft.current().tenant == "acme"


def test_a_tenant_name_that_breaks_the_rule_is_invalid_name(home):
    toft.init()
    e = refused(lambda: toft.use(tenant="../beta"), "INVALID_NAME")
    assert TENANT_NAME_RULE in e.hint


def test_use_changes_the_environment_at_any_time(home):
    s = toft.init()
    assert s.probe.look()["environment"] is None
    toft.use(environment="prod")  # after a call too
    assert toft.current().environment == "prod"
    assert s.probe.look()["environment"] == "prod"  # its handlers see the new one
    assert SHUT_DOWN == ["probe.look"]  # the old environment's handlers were shut down
    listed = s.sessions.list()
    assert [(r["token"], r["environment"]) for r in listed] == [(s.token, "prod")]
    assert s.personal.probe.look()["environment"] == "prod"


@pytest.mark.parametrize("again", [False, True])
@pytest.mark.parametrize(
    "step",
    [lambda s: s.next_batch("C"), lambda s: s.close_cursor("C"), lambda s: s.close_released()],
    ids=["next_batch", "close_cursor", "close_released"],
)
def test_a_press_at_any_step_of_a_cursor_keeps_no_handler_of_an_environment_it_left(
    home, step, again
):
    """The step is over, though a press stopped it: what it used closes as the session leaves it."""
    s = toft.init()
    for got in pressed_at_each_step(pressed(lambda: step(s)), again=again):
        s.probe.look()
        s.personal.probe.look()
        SHUT_DOWN.clear()
        s.use(environment="two" if s.context.environment == "one" else "one")
        assert SHUT_DOWN == ["probe.look"] * 2, got.pressed[:3]


@pytest.mark.parametrize("bad", ["Prod", "prod env", "con", "", "a" * 101, "pr.od"])
def test_an_environment_name_that_breaks_the_tenant_name_rule_is_invalid_name(home, bad):
    s = toft.init(environment="dev")
    e = refused(lambda: toft.use(environment=bad), "INVALID_NAME")
    assert TENANT_NAME_RULE in e.hint and (bad not in e.message or bad == "")
    assert toft.current().environment == "dev"
    refused(lambda: toft.init(environment=bad), "INVALID_NAME")
    assert toft.current().token == s.token


def test_a_closed_session_cannot_be_used(home):
    with toft.init() as s:
        pass
    refused(lambda: s.use(environment="prod"), "SESSION_CLOSED")
