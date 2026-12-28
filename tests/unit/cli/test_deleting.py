"""The question before a command that deletes for good, over an operation that is made up: which of
its calls are asked about, and what stands above the question (`toft.cli.deleting`). What holds of
toft's own ones is in `tests/unit/sweep/test_deleting.py`."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import pytest

from toft.cli import deleting
from toft.contracts import ExecutionResult, Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request

EMPTIED, SWAPPED = "What is in the box is gone.", "What was in the box is in the other one."


@dataclass(frozen=True, kw_only=True)
class BoxParams(Params):
    act: Literal["empty", "swap", "look"] = field(
        default="empty",
        metadata={
            "asks_first": {"empty": EMPTIED, "swap": SWAPPED},
            "deletes_for_good": ("empty",),
        },
    )
    dry_run: bool = False


class Box(Handler):
    """Do something with a box."""

    name = "box.act"
    module = "box"
    safety_tier = "S1"
    params_cls = BoxParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


class Person:
    def __init__(self) -> None:
        self.answers: list[str] = []
        self.goes: list[dict[str, Any]] = [{"things": ["pen"]}]

    def types(self, **given: Any) -> ExecutionResult | None:
        """What stands in place of the call; the dry runs give `goes`, the last one ever after."""
        with Dispatcher(None, {}, NullRunStore()) as d:
            d.register(ModuleSpec("box", ModuleConfig, (Box,)))
            info = d.operation("box.act")

        def call(**params: Any) -> ExecutionResult:
            assert params["dry_run"] is True
            report = self.goes.pop(0) if len(self.goes) > 1 else self.goes[0]
            return ExecutionResult(
                run_id="r", operation="box.act", status=Status.SUCCESS, report=report
            )

        return deleting.held_back(info, given, call)


@pytest.fixture
def person(monkeypatch) -> Person:
    one = Person()
    monkeypatch.setattr(deleting, "interactive", lambda: True)
    monkeypatch.setattr(deleting, "ask", lambda text: one.answers.pop(0))
    return one


@pytest.mark.parametrize("given", [{"act": "empty"}, {}])
def test_the_value_that_deletes_is_asked_about_also_when_it_is_the_default(person, given, capsys):
    person.answers = ["n"]
    refused = person.types(**given)
    assert refused is not None and refused.errors[0].code == "NOT_CONFIRMED"
    said = capsys.readouterr().err
    assert EMPTIED in said and SWAPPED not in said


@pytest.mark.parametrize("given", [{"act": "swap"}, {"act": "look"}, {"dry_run": True}])
def test_a_value_that_deletes_nothing_is_not_though_the_console_asks_of_one(person, given):
    assert person.types(**given) is None  # with no answer to give, a question fails the test


def test_a_long_list_is_cut_and_says_how_many_more_there_are(person, capsys):
    person.goes = [{"things": [f"pen {n}" for n in range(deleting.SHOWN + 3)], "size": "2 B"}]
    person.answers = ["y"]
    assert person.types() is None
    said = capsys.readouterr().err
    assert "pen 19" in said and "pen 20" not in said
    assert "and 3 more of things: --dry-run lists them all" in said and "size: 2 B" in said


def test_a_change_past_the_rows_that_are_shown_is_a_change_too(person, capsys):
    many = [f"pen {n}" for n in range(deleting.SHOWN + 3)]
    person.goes = [{"things": many}, {"things": [*many[:-1], "ink"]}]
    person.answers = ["y", "y"]
    assert person.types() is None and not person.answers
    assert capsys.readouterr().err.count("while the question stood") == 1


def test_an_age_that_ticks_is_no_change(person, capsys):
    things = [{"name": "pen", "age": age} for age in ("11s", "12s")]
    person.goes, person.answers = [{"things": [one]} for one in things], ["y"]
    assert person.types() is None
    assert "11s" in capsys.readouterr().err


def test_what_is_gone_by_the_answer_is_asked_about_no_more(person):
    person.goes, person.answers = [{"things": ["pen"]}, {"things": []}], ["y"]
    assert person.types() is None
