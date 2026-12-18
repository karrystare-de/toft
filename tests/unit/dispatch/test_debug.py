"""Where a bug happened, on stderr with TOFT_DEBUG=1 (or a worker's --debug): file and line
only, never the exception's message."""

from __future__ import annotations

import threading

import pytest

from toft.core.config import ModuleConfig
from toft.dispatch import Dispatcher, Handler, HandlerContext, ModuleSpec, NullRunStore, Outcome
from toft.dispatch import debug as debug_module

SECRET = "password=hunter2-marker"


class Go(Handler):
    """Fail with a bug whose message holds a secret."""

    name = "boom.go"
    module = "boom"
    safety_tier = "S0"
    needs_tenant = False

    def on_handle(self, request) -> Outcome:
        raise RuntimeError(SECRET)


class Start(Handler):
    """Fail to start, with a bug whose message holds a secret."""

    name = "boom.start"
    module = "boom"
    safety_tier = "S0"
    needs_tenant = False

    def on_init(self, context: HandlerContext) -> None:
        raise RuntimeError(SECRET)

    def on_handle(self, request) -> Outcome:  # pragma: no cover - never reached
        return Outcome()


BOOM = ModuleSpec("boom", ModuleConfig, (Go, Start))


@pytest.fixture(autouse=True)
def _debug_off(monkeypatch):
    """Each test starts with debugging off; `debug_on()` sets a fresh flag."""
    monkeypatch.delenv("TOFT_DEBUG", raising=False)
    monkeypatch.setattr(debug_module, "_DEBUG", threading.Event())


def run(operation: str):
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(BOOM)
        return d.dispatch(operation)


def test_without_debug_a_bug_prints_nothing(capsys):
    (error,) = run("boom.go").errors
    assert error.code == "UNEXPECTED_ERROR" and SECRET not in error.message
    assert capsys.readouterr().err == ""


def test_toft_debug_prints_where_a_bug_happened_and_never_its_message(monkeypatch, capsys):
    monkeypatch.setenv("TOFT_DEBUG", "1")
    result = run("boom.go")
    err = capsys.readouterr().err
    assert f"toft: RuntimeError in boom.go (run {result.run_id})" in err
    assert f"{__file__}:" in err and "in on_handle" in err  # file, line and function
    assert SECRET not in err and "hunter2" not in err


def test_debug_on_prints_a_failed_start_too(capsys):
    debug_module.debug_on()  # what the worker's --debug does
    (error,) = run("boom.start").errors
    assert error.code == "HANDLER_INIT_FAILED"
    err = capsys.readouterr().err
    assert "toft: RuntimeError in boom.start" in err and "in on_init" in err
    assert SECRET not in err
