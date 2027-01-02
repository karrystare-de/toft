"""What only the console may ask (`refuse_unless_console`): a call that its page makes, in a session
that the console opened. Nobody else's: not a notebook's, a script's, a command's or a module's, and
not one that a module makes in the console's own session."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest

from toft import modules
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request, refuse_unless_console
from toft.runs import MODULE as RUNS
from toft.session import JUPYTERLAB_NOTEBOOK, Session, TenantCommands
from toft.testing import failed, ok

from .conftest import MANAGING, PROBE

HINT = "Open the page in the console: toft console start"


class Tells(Handler):
    """Say what only a page of the console shows."""

    name = "probe.tells"
    module = "probe"
    safety_tier = "S0"
    reads_only = True
    needs_tenant = False

    def on_handle(self, request: Request) -> Outcome:
        refuse_unless_console(request, self.name, HINT)
        return Outcome(report={"told": True})


@dataclass(frozen=True, kw_only=True)
class HowParams(Params):
    how: str = field(default="child", metadata={"help": "How to ask."})


class Asks(Handler):
    """Another module that would like to know, whoever opened the session that it runs in."""

    name = "other.asks"
    module = "other"
    safety_tier = "S0"
    params_cls = HowParams

    def on_handle(self, request: Request[HowParams]) -> Outcome:
        ask: dict[str, Callable[..., object]] = {
            "child": self.context.dispatch,
            "read": self.context.read,
            "as from outside": self.context.dispatcher.dispatch,
        }
        result = ask[request.params.how](Tells.name)
        result.raise_for_error()
        return Outcome(report=dict(result.report))


class Reaches(Handler):
    """Ask it at personal, from a tenant."""

    name = "tenant.reaches"
    module = "tenant"
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        with self.context.at_level("personal") as there:
            return Outcome(report=dict(there.dispatch(Tells.name).report))


@pytest.fixture(autouse=True)
def specs(monkeypatch) -> None:
    own = next(m for m in MANAGING if m.name == "tenant")
    found = (
        *(m for m in MANAGING if m.name != "tenant"),
        replace(own, handlers=(*own.handlers, Reaches)),
        replace(PROBE, handlers=(*PROBE.handlers, Tells)),
        ModuleSpec("other", ModuleConfig, (Asks,)),
        RUNS,
    )
    monkeypatch.setattr(modules, "MODULES", found, raising=False)


def test_the_console_s_own_call_is_answered_at_each_of_its_levels(home: Path) -> None:
    with Session("acme", opened_by="console") as s:
        assert ok(s.dispatch(Tells.name)).report == {"told": True}
        assert s.read(Tells.name).ok and s.personal.dispatch(Tells.name).ok
    with Session("acme", opened_by="console", record=False, runs=False) as reads:
        assert reads.read(Tells.name).ok  # the one that the pages are read with
    with TenantCommands(opened_by="console") as commands:
        assert commands.dispatch(Tells.name).ok


@pytest.mark.parametrize("opened", [{}, {"opened_by": "script"}, {"record": False}])
def test_no_session_but_the_console_s_is_answered(home: Path, opened: dict[str, object]) -> None:
    with Session("acme", **opened) as s:
        error = failed(s.dispatch(Tells.name), "CONSOLE_ONLY")
        assert error.message == "probe.tells is asked by a page of the console alone"
        assert error.hint == HINT
        failed(s.read(Tells.name), "CONSOLE_ONLY")


def test_a_notebook_is_not_answered(home: Path, monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv(JUPYTERLAB_NOTEBOOK, str(tmp_path / "orders.ipynb"))
    with Session("acme") as s:
        failed(s.dispatch(Tells.name), "CONSOLE_ONLY")


@pytest.mark.parametrize("how", ["child", "read", "as from outside"])
def test_a_module_is_not_answered_in_the_console_s_own_session_either(home: Path, how: str) -> None:
    with Session("acme", opened_by="console") as s:
        failed(s.dispatch(Asks.name, how=how), "CONSOLE_ONLY")


def test_a_module_that_reaches_another_level_is_not_answered_there(home: Path) -> None:
    with Session("acme", opened_by="console") as s:
        failed(s.dispatch(Reaches.name), "CONSOLE_ONLY")
