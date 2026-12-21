"""The CLI and an operation that needs its value (`Handler.value_required`): the CLI never
has one, so it refuses such an operation itself, before it prompts for a missing param or
opens a session, with the operation's own hint."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import pytest

from toft import modules
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request

HINT = "Pass the rows as the value from Python: s.sink.take('a', value=table)."
RAN: list[str] = []


@dataclass(frozen=True, kw_only=True)
class TakeParams(Params):
    name: str = field(metadata={"help": "Where the rows go.", "positional": True})


class Take(Handler):
    """Take rows."""

    name = "sink.take"
    module = "sink"
    params_cls = TakeParams
    safety_tier = "S1"
    value_required = HINT

    def on_handle(self, request: Request) -> Outcome:
        RAN.append(request.params.name)
        return Outcome()


@pytest.fixture(autouse=True)
def sink(monkeypatch, demo) -> None:
    RAN.clear()
    spec = ModuleSpec("sink", ModuleConfig, (Take,))
    monkeypatch.setattr(modules, "MODULES", (*modules.MODULES, spec), raising=False)


def test_the_cli_refuses_an_operation_that_needs_a_value_with_its_hint(acme, run):
    code, out, _ = run("--json", "--tenant", "acme", "sink", "take", "a")
    (problem,) = json.loads(out)["errors"]
    assert code != 0 and (problem["code"], problem["hint"]) == ("VALUE_REQUIRED", HINT)
    assert problem["message"] == "sink.take needs a value, and none was given"
    code, out, err = run("--tenant", "acme", "sink", "take", "a")
    assert code != 0 and "VALUE_REQUIRED" in out + err and HINT in out + err
    assert RAN == []


def test_it_is_refused_before_a_prompt_for_a_missing_param(acme, run, tty, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("it prompted"))
    code, out, err = run("--tenant", "acme", "sink", "take")
    assert code != 0 and "VALUE_REQUIRED" in out + err and RAN == []
