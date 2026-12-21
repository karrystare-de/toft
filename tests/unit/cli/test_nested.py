"""The params of the operation a `params_of` field names (`toft runtimes explain OPERATION
--flag value`): the words after OPERATION are that operation's own, parsed by its own parser
(`main._nested`) and typed as its own call types them (`main._typed`); what its own command
refuses is refused with the same message and hint. `--params` takes KEY=VALUE flags (merged,
before OPERATION or after it: `main._take_flag`) or one JSON object. Tab completes operation
names, then that operation's flags and values (`complete._for_operation`). The demo module's
operations run in main, so explaining one plans nothing: what is tested is the CLI."""

from __future__ import annotations

import io
import json
import re
import sys

import pytest

from toft.cli.render import flagify
from toft.core.params import MAX_NESTING, describe

from .conftest import MARKER, SayParams
from .test_prompts import answers

MAIN = "demo.say runs in main"


def explain(run, *words: str) -> tuple[int, dict, str]:
    code, out, err = run("--json", "runtimes", "explain", *words)
    return code, json.loads(out), err


def test_the_words_after_the_operation_are_its_own_typed_as_its_call_types_them(acme, run):
    # `--times 2` reaches the call as 2: explain parses the params as the call would
    code, got, err = explain(run, "demo.say", "hi", "--color", "red", "--times", "2")
    assert code == 0, err
    assert (got["report"]["operation"], got["report"]["runs_in"]) == ("demo.say", "main")
    code, out, err = run("runtimes", "explain", "demo.say", "hi", "--color", "red")
    assert code == 0 and MAIN in out, err  # plain words: no quotes in any shell


@pytest.mark.parametrize(
    "words",
    [
        ["hi", "--colr", "red"],  # a misspelled flag, and its value
        ["--text", "hi", "--color", "red"],  # a positional field given as a flag
        ["hi", "--color"],  # a flag with no value
        ["hi", "--color", "red", "--dry_run"],  # a flag it does not know: never turned into one
        ["hi", "--color", "red", "extra"],  # a word it does not take
        ["hi", "--color", f"--{MARKER}"],  # a value that looks like a flag: never shown
    ],
)
def test_what_its_own_command_refuses_is_refused_with_the_same_message_and_hint(acme, run, words):
    own_code, out, _ = run("--json", "demo", "say", *words)
    (own,) = json.loads(out)["errors"]
    code, got, _ = explain(run, "demo.say", *words)
    (e,) = got["errors"]
    assert (code, own_code) == (2, 2) and e["code"] == "INVALID_PARAMS"
    assert (e["message"], e["hint"]) == (own["message"], own["hint"])
    assert MARKER.lower() not in json.dumps(got).lower()


def test_a_value_its_call_refuses_is_refused_as_its_call_refuses_it(acme, run):
    _, out, _ = run("--json", "demo", "say", "hi", "--color", "red", "--times", "x")
    (own,) = json.loads(out)["errors"]
    code, got, _ = explain(run, "demo.say", "hi", "--color", "red", "--times", "x")
    (e,) = got["errors"]
    assert code == 2 and (e["code"], e["message"]) == ("INVALID_PARAMS", own["message"])
    assert e["message"].startswith("SayParams: `--times`: expected int")


def test_params_takes_repeated_key_value_flags_before_or_after_the_operation(acme, run):
    for words in (
        ["demo.say", "--params", "text=hi", "--params", "color=red", "--params", "times=2"],
        ["--params", "text=hi", "demo.say", "--params", "color=red", "--params=times=2"],
        ["demo.say", "--params", '{"text": "hi", "color": "red", "times": 2}'],
    ):
        code, got, err = explain(run, *words)
        assert code == 0 and got["report"]["runs_in"] == "main", (words, err)
    # what the hint for a bad one says to type is what works above
    code, got, _ = explain(run, "demo.say", "--params", "notjson")
    (e,) = got["errors"]
    assert code == 2 and "--params KEY=VALUE (repeat the flag)" in e["hint"]
    code, got, _ = explain(run, "demo.say", "--params", "text=hi", "--params", "color=green")
    (e,) = got["errors"]
    assert code == 2 and "`color`: expected one of red|blue" in e["message"]


def test_params_nested_too_deep_are_refused_with_one_message_never_a_crash(acme, run):
    """JSON Python reads (1500 deep) but no walk of a value could (its secrets, run history),
    and JSON too deep for Python to read (5000 deep, a RecursionError, no ValueError), are
    both refused as the Dispatcher refuses the same value from Python: one message, one hint."""
    said = []
    for levels in (1500, 5000):
        text = '{"text": ' + "[" * levels + "]" * levels + ', "color": "red"}'
        code, got, err = explain(run, "demo.say", "--params", text)
        (e,) = got["errors"]
        assert code == 2 and e["code"] == "INVALID_PARAMS", err
        said.append((e["message"], e["hint"]))
    message = f"ExplainParams: `--params`: lists or mappings nested deeper than {MAX_NESTING}"
    assert said[0] == said[1] and said[0][0] == message


def test_params_and_the_operations_own_flags_are_one_way_or_the_other(acme, run):
    code, got, _ = explain(run, "demo.say", "hi", "--color", "red", "--params", "times=2")
    (e,) = got["errors"]
    assert code == 2 and e["code"] == "INVALID_ARGS" and "one way" in e["hint"]


def test_params_given_as_dash_is_read_from_a_pipe_never_shown(acme, run, no_tty, monkeypatch):
    params = json.dumps({"text": MARKER, "color": "red"})
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{params}\n"))
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    code, got, err = explain(run, "demo.say", "--params", "-")
    assert code == 0 and got["report"]["runs_in"] == "main", err
    assert MARKER not in json.dumps(got) + err


def test_a_missing_operation_then_its_missing_params_are_asked_for(acme, run, tty, monkeypatch):
    asked = answers(monkeypatch, "demo.say", "hi", "2")
    code, out, err = run("runtimes", "explain")
    assert code == 0 and MAIN in out, err
    assert [p.split(" ")[0] for _, p in asked] == ["operation", "text", "color"]
    # an operation is asked by name: a numbered list of every operation helps nobody
    assert "1) red" in out and not re.search(r"\d\) demo\.", out)


def test_off_a_terminal_a_missing_param_of_the_operation_names_its_own_flag(acme, run, no_tty):
    code, got, _ = explain(run, "demo.say", "hi")
    (e,) = got["errors"]
    assert code == 2 and e["message"] == "SayParams: missing required parameter `--color`"


def test_the_operations_own_help_follows_it(capsys, run):
    with pytest.raises(SystemExit) as raised:
        run("runtimes", "explain", "demo.say", "--help")
    assert raised.value.code == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "--color {red,blue}" in out and "Echo text back." in out


@pytest.fixture
def complete(run):
    def offered(*words: str) -> list[str]:
        code, out, err = run("_complete", *words)
        assert code == 0 and err == ""
        return out.split()

    return offered


def test_tab_completes_operation_names_then_their_own_flags_and_values(acme, complete):
    assert complete("runtimes", "explain", "demo.s") == ["demo.say", "demo.seal", "demo.set"]
    assert complete("runtimes", "explain", "demo.say", "--co") == ["--color"]
    assert complete("runtimes", "explain", "demo.say", "hi", "--color", "") == ["red", "blue"]
    # before the operation: explain's own flags
    assert complete("runtimes", "explain", "--par") == ["--params"]


def test_flagify_spells_only_the_fields_it_is_given_as_flags():
    fields = describe(SayParams)
    said = "`display_name`: expected str; unknown flag `--dry_run`; see --display_name"
    assert flagify(said, fields) == (
        "`--display-name`: expected str; unknown flag `--dry_run`; see --display-name"
    )
