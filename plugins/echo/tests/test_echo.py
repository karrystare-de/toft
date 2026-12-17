"""The echo test plugin: an internal plugin whose `echo.say` runs in a runtime."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

import toft_echo
from toft.contracts import Status
from toft.core.config import ModuleConfig
from toft.core.params import describe
from toft.dispatch import Dispatcher, HandlerContext, ModuleSpec, NullRunStore, Outcome, RuntimeCall

PLUGIN = Path(__file__).parents[1]  # plugins/echo/


@dataclass(frozen=True)
class Acme:
    name: str = "acme"
    environment: str | None = None
    archived: bool = False
    read_only: bool = False


class InProcess:
    """Runs a runtime call's handler here, as a runtime would (a test stand-in)."""

    def __init__(self, context: HandlerContext) -> None:
        self.context = context

    def execute(self, call: RuntimeCall) -> Outcome:
        handler = call.handler()
        handler.init(self.context)
        try:
            return handler.handle(call.request)
        finally:
            handler.shutdown()

    def close(self) -> None:
        pass


def test_echo_registers_and_say_runs_in_a_runtime():
    d = Dispatcher(None, {}, NullRunStore())
    d.register(toft_echo.MODULE)
    (spec,) = d.modules()
    assert spec.name == "echo" and spec is toft_echo.MODULE
    say = {h.name: h for h in spec.handlers}["echo.say"]
    assert (say.module, say.runs_in, say.safety_tier) == ("echo", "runtime", "S0")
    (text,) = describe(say.params_cls)
    assert (text.name, text.type, text.required, text.positional) == ("text", str, True, True)
    assert say.__doc__.splitlines()[0].endswith(".")  # a whole sentence of help


def test_echo_say_says_the_text_back():
    d = Dispatcher(Acme(), {}, NullRunStore())
    d.register(toft_echo.MODULE)
    d.register(ModuleSpec("runner", ModuleConfig, (), executor=InProcess))
    res = d.dispatch("echo.say", text="hi")
    assert res.status is Status.SUCCESS, res.errors
    assert dict(res.report) == {"text": "hi"}
    assert d.dispatch("echo.say").errors[0].code == "INVALID_PARAMS"
    d.close()


def test_echo_is_the_internal_package_toft_echo_with_an_empty_run_extra():
    meta = tomllib.loads((PLUGIN / "pyproject.toml").read_text(encoding="utf-8"))
    assert meta["project"]["name"] == "toft-echo"
    assert meta["project"]["optional-dependencies"]["run"] == []
    assert meta["tool"]["toft"]["internal"] is True
    assert meta["tool"]["toft"]["module"] == "echo"
