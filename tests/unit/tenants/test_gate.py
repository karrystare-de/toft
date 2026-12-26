"""The gate for what a level tells the global view: numbers and moments, under the names that are
known, and of a failure a code. Whatever else a module gives stays where it is."""

from __future__ import annotations

from typing import Any

import pytest

from toft.contracts import ExecutionResult, Issue, Status
from toft.dispatch import Daily, Held, Tallied
from toft.dispatch.tally import Told
from toft.tenants import gate

WORD = "zanzibar"
MODULE = Tallied("docs.tally", (Held.DOCUMENTS,), (Daily.CREATED,))
GOOD = {"held": {"documents": 3}, "daily": {"created": [1, None]}, "last_active": None}


def told(report: dict[str, Any], *errors: Issue, tallied: Tallied = MODULE) -> Told:
    if errors:
        result = ExecutionResult.failed("01", "docs.tally", *errors)
    else:
        result = ExecutionResult(
            run_id="01", operation="docs.tally", status=Status.SUCCESS, report=report
        )
    return Told("docs", tallied, result)


def passed(*answers: Told, sizes: bool = False) -> gate.Passed:
    return gate.passed(answers, 2, sizes=sizes)


def test_numbers_and_moments_pass():
    at = "2026-12-26T10:00:00+00:00"
    out = passed(told({**GOOD, "last_active": at}))
    assert out.held["documents"] == 3 and out.daily["created"] == [1, None]
    assert out.last_active == "2026-12-26T10:00:00.000+00:00" and out.unread == {}


def test_what_no_module_tells_is_not_known():
    out = passed(told(GOOD))
    assert out.held["tasks"] is None and out.daily["runs"] == [None, None]


@pytest.mark.parametrize(
    "bad",
    [
        {"held": {"documents": WORD}},
        {"held": {"documents": True}},
        {"held": {"documents": 1.5}},
        {"held": {"documents": -1}},
        {"held": {"documents": 2**64}},
        {"held": {"documents": [WORD]}},
        {"held": {"documents": 1, WORD: 1}},
        {"held": {WORD: 1}},
        {"held": {"tasks": 1}},  # a name that is known, and that it does not tell
        {"held": {}},
        {"held": [WORD]},
        {"daily": {"created": [1, WORD]}},
        {"daily": {"created": [1, 2, 3]}},
        {"daily": {"created": {WORD: 1}}},
        {"daily": {WORD: [1, 2]}},
        {"last_active": WORD},
        {"last_active": f"2026-12-26T10:00:00+00:00 {WORD}"},
        {"last_active": "2026-13-26T10:00:00+00:00"},
        {"last_active": 20261226},
        {WORD: 1},
    ],
)
def test_an_answer_with_anything_else_is_no_answer(bad):
    out = passed(told({**GOOD, **bad}))
    assert out.held["documents"] is None and out.daily["created"] == [None, None]
    assert out.last_active is None and out.unread == {"docs": "NOT_COUNTED"}
    assert WORD not in str(out)


def test_a_failure_says_its_code_and_nothing_more():
    issue = Issue("CATALOG_CORRUPT", f"{WORD}.sqlite is damaged", f"Restore {WORD}")
    out = passed(told({}, issue))
    assert out.unread == {"docs": "CATALOG_CORRUPT"} and out.held["documents"] is None
    assert WORD not in str(out)


def test_a_code_that_nobody_knows_may_be_made_of_a_name():
    out = passed(told({}, Issue(WORD.upper(), "x")))
    assert out.unread == {"docs": "NOT_COUNTED"}
    assert gate.closed(WORD.upper(), 2, sizes=False).unread == {None: "NOT_COUNTED"}


def test_of_a_level_that_can_t_be_read_nothing_is_known():
    out = gate.closed("LEVEL_BEING_RESTORED", 2, sizes=True)
    assert set(out.held.values()) == {None} and set(map(str, out.daily.values())) == {
        "[None, None]"
    }
    assert out.unread == {None: "LEVEL_BEING_RESTORED"}


def test_what_takes_long_is_there_only_when_it_was_asked_for():
    lakes = Tallied("docs.tally", (Held.BYTES,), (Daily.LAKE_SIZE,))
    answer = {"held": {"bytes": 5}, "daily": {"lake_size": [1, 2]}, "last_active": None}
    assert passed(told(answer, tallied=lakes), sizes=True).held["bytes"] == 5
    out = passed(told({"held": {}, "daily": {}, "last_active": None}, tallied=lakes))
    assert "bytes" not in out.held and "lake_size" not in out.daily and not out.unread
    # and one that was not asked for them, and tells them, says more than it may
    assert passed(told(answer, tallied=lakes)).unread == {"docs": "NOT_COUNTED"}
