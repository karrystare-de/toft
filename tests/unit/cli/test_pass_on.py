"""Words passed on to a tool (a `rest` field): everything after `--` goes to the tool, options
too, and toft's own flags work anywhere before it (`toft relay go p --json -- -k name`).
The `relay` module here has one: `relay.go SCOPE [TASK] -- WORDS`. Its tasks complete and are
listed from `relay.tasks`, which needs the scope already given (`NameSource.given`)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import pytest

from toft import modules
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, NameSource, Outcome, Request

from .conftest import DEMO, MANAGING
from .test_prompts import answers

TASKS = {"p": ["build", "check"], "q": ["deploy"]}


@dataclass(frozen=True, kw_only=True)
class GoParams(Params):
    scope: str = field(metadata={"help": "A scope.", "positional": True, "complete": "relay_scope"})
    task: str | None = field(
        default=None,
        metadata={"help": "Its task.", "positional": True, "complete": "relay_task", "ask": True},
    )
    args: tuple[str, ...] = field(
        default=(),
        metadata={"help": "Words passed on.", "positional": True, "rest": True},
    )
    loud: bool = field(default=False, metadata={"help": "Say more."})


@dataclass(frozen=True, kw_only=True)
class ScopeParams(Params):
    scope: str = field(metadata={"help": "A scope.", "positional": True})


class _Relay(Handler):
    module = "relay"
    safety_tier = "S0"


class Go(_Relay):
    """Pass words on to a tool."""

    name = "relay.go"
    params_cls = GoParams

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        report = {"scope": p.scope, "task": p.task, "args": list(p.args), "loud": p.loud}
        return Outcome(report={**report, "tenant": self.context.tenant.name})


class Scopes(_Relay):
    """List the scopes."""

    name = "relay.scopes"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"scopes": [{"name": s} for s in TASKS]})


class Tasks(_Relay):
    """List a scope's tasks: they need the scope."""

    name = "relay.tasks"
    params_cls = ScopeParams

    def on_handle(self, request: Request) -> Outcome:
        tasks = TASKS.get(request.params.scope, [])
        return Outcome(report={"tasks": [{"name": t} for t in tasks]})


RELAY = ModuleSpec(
    "relay",
    ModuleConfig,
    (Go, Scopes, Tasks),
    names={
        "relay_scope": NameSource("relay.scopes", key="scopes"),
        "relay_task": NameSource("relay.tasks", key="tasks", given=("scope",)),
    },
)


@pytest.fixture(autouse=True)
def relay(monkeypatch) -> ModuleSpec:
    monkeypatch.setattr(modules, "MODULES", (*MANAGING, DEMO, RELAY), raising=False)
    return RELAY


def report(run, *argv: str) -> dict:
    code, out, err = run("--json", *argv)
    assert code == 0, (out, err)
    return json.loads(out)["report"]


# -- the CLI's argument split -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("argv", "args", "loud"),
    [
        (("relay", "go", "p", "t", "--", "-k", "name"), ["-k", "name"], False),
        (("relay", "go", "p", "t", "--loud", "--", "-x"), ["-x"], True),
        (("relay", "go", "--loud", "p", "t", "--", "a", "--loud"), ["a", "--loud"], True),
        (("relay", "go", "p", "t", "a", "b"), ["a", "b"], False),  # plain words need no `--`
        (("relay", "go", "p", "t", "a", "--", "-b"), ["a", "-b"], False),
        (("relay", "go", "p", "t", "--"), [], False),
        (("relay", "go", "p", "t", "--", "--"), ["--"], False),  # only the first `--` splits
    ],
)
def test_words_after_the_separator_go_to_the_tool_and_toft_s_flags_before_it(
    acme, run, argv, args, loud
):
    got = report(run, *argv)
    assert (got["scope"], got["task"], got["args"], got["loud"]) == ("p", "t", args, loud)


def test_json_works_anywhere_before_the_separator_and_never_after_it(acme, run):
    code, out, err = run("relay", "go", "p", "t", "--json", "--", "-k", "name")
    assert code == 0, err
    assert json.loads(out)["report"]["args"] == ["-k", "name"]
    code, out, err = run("relay", "go", "p", "t", "--", "--json", "--tenant", "nope")
    assert code == 0, err
    assert "--json" in out and "acme" in out  # passed on: toft printed text, in acme
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)


def test_an_option_before_the_separator_is_toft_s_and_the_hint_names_the_separator(acme, run):
    code, out, err = run("--json", "relay", "go", "p", "t", "-k", "s3cret-word")
    assert code != 0
    error = json.loads(out)["errors"][0]
    assert error["code"] == "INVALID_ARGS"
    assert "`--`" in error["hint"] and "toft relay go SCOPE TASK -- " in error["hint"]
    assert "s3cret-word" not in out + err


def test_a_command_with_nothing_to_pass_on_reads_the_separator_as_before(acme, run):
    code, out, err = run("--json", "demo", "say", "--color", "red", "--", "-dash-text")
    assert code == 0, (out, err)
    assert json.loads(out)["report"]["text"] == "-dash-text"


def test_the_help_text_of_a_rest_field(capsys, acme, run):
    with pytest.raises(SystemExit):
        run("relay", "go", "--help")
    shown = " ".join(capsys.readouterr().out.split())
    assert "Words passed on. (after `--`, options too; toft's own flags go before `--`)" in shown


# -- completion ---------------------------------------------------------------------------------


@pytest.fixture
def complete(run):
    def offered(*words: str) -> list[str]:
        code, out, err = run("_complete", *words)
        assert code == 0 and err == ""
        return out.split()

    return offered


def test_a_name_list_gets_the_values_already_given(acme, complete):
    assert complete("relay", "go", "") == ["p", "q"]
    assert complete("relay", "go", "p", "") == ["build", "check"]  # NameSource.given
    assert complete("relay", "go", "q", "") == ["deploy"]
    assert complete("relay", "go", "--loud", "p", "c") == ["check"]


def test_the_words_to_pass_on_complete_nothing_and_a_dash_before_the_separator_is_toft_s(
    acme, complete
):
    assert complete("relay", "go", "p", "build", "") == []  # a word passed on
    assert complete("relay", "go", "p", "build", "a", "") == []
    assert "--loud" in complete("relay", "go", "p", "build", "-")  # toft's flag
    assert "--loud" in complete("relay", "go", "p", "build", "a", "--l")
    assert complete("relay", "go", "p", "build", "--", "") == []  # after it: the tool's
    assert complete("relay", "go", "p", "build", "--", "-") == []
    assert complete("relay", "go", "p", "--", "-") == []


# -- prompts ------------------------------------------------------------------------------------


def test_a_prompt_lists_the_names_the_values_given_already_pick(acme, run, tty, monkeypatch):
    asked = answers(monkeypatch, "2")
    code, out, err = run("relay", "go", "p", "--", "-x")
    assert code == 0, err
    assert "1) build" in out and "2) check" in out and "deploy" not in out
    assert [p.split(" ")[0] for _, p in asked] == ["task"]
    assert "task: check" in out and "-x" in out
