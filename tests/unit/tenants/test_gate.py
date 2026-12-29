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
GOOD = {
    "held": {"documents": 3}, "daily": {"created": [1, None]}, "first": None, "last_active": None,
    "unread": None,
}  # fmt: skip


def told(
    report: dict[str, Any], *errors: Issue, tallied: Tallied = MODULE, module: str = "docs"
) -> Told:
    if errors:
        result = ExecutionResult.failed("01", "docs.tally", *errors)
    else:
        result = ExecutionResult(
            run_id="01", operation="docs.tally", status=Status.SUCCESS, report=report
        )
    return Told(module, tallied, result)


def passed(*answers: Told, sizes: bool = False) -> gate.Passed:
    return gate.passed(answers, 2, sizes=sizes)


def test_numbers_and_moments_pass():
    at = "2026-12-26T10:00:00+00:00"
    out = passed(told({**GOOD, "last_active": at}))
    assert out.held["documents"] == 3 and out.daily["created"] == [1, None]
    assert out.last_active == "2026-12-26T10:00:00.000+00:00" and out.unread == {}


def test_what_a_module_could_not_read_is_not_known_with_the_code_that_says_why():
    out = passed(told({**GOOD, "held": {"documents": None}, "unread": "FOLDER_UNREADABLE"}))
    assert out.held["documents"] is None and out.daily["created"] == [1, None]
    assert out.unread == {"docs": "FOLDER_UNREADABLE"}
    out = passed(told({**GOOD, "held": {"documents": None}, "unread": "FOLDER_CLOSED"}))
    assert out.unread == {"docs": "FOLDER_CLOSED"}
    for unread in (WORD.upper(), None):  # a code nobody knows, and no word of why at all
        out = passed(told({**GOOD, "held": {"documents": None}, "unread": unread}))
        assert out.unread == {"docs": gate.NOT_COUNTED}


def test_a_level_was_last_active_when_the_last_of_its_modules_was():
    early, late = "2026-12-01T10:00:00.000+00:00", "2026-12-02T09:00:00.000+00:00"
    other = Tallied("work.tally", (Held.TASKS,), ())
    of = {**GOOD, "held": {"tasks": 1}, "daily": {}}
    for first, second in ((early, late), (late, early), (None, late), (late, None)):
        out = passed(
            told({**GOOD, "last_active": first}),
            told({**of, "last_active": second}, tallied=other, module="work"),
        )
        assert out.last_active == late and out.held["tasks"] == 1
        out = passed(
            told({**GOOD, "first": first}), told({**of, "first": second}, tallied=other, module="w")
        )
        assert out.first == (early if early in (first, second) else late)


def test_a_number_that_no_level_has_is_no_answer():
    """A module may write a word as a number: the more of them a number can hold, the longer."""
    grew = Tallied("dataset.tally", (), (Daily.LAKE_GROWTH, Daily.RUNS))
    of = {**GOOD, "held": {}}
    out = passed(
        told({**of, "daily": {"lake_growth": [-(2**53), 0], "runs": [2**53, 0]}}, tallied=grew),
        sizes=True,
    )
    assert out.daily["lake_growth"][0] == -(2**53) and not out.unread  # it may have shrunk
    for bad in (
        {"lake_growth": [0, 0], "runs": [-1, 0]},
        {"lake_growth": [-(2**53) - 1, 0], "runs": [0, 0]},
    ):
        assert passed(told({**of, "daily": bad}, tallied=grew), sizes=True).unread == {
            "docs": "NOT_COUNTED"
        }
    word = int.from_bytes(WORD[:7].encode())
    assert passed(told({**GOOD, "held": {"documents": word}})).held["documents"] is None


@pytest.mark.parametrize("year", ["0001", "1969", "3000", "9999"])
def test_a_moment_that_no_calendar_here_has_is_no_answer(year):
    """One of the year 1 can't be told by this computer's clock, and cost every level its week."""
    when, day = f"{year}-06-26T10:00:00+00:00", f"{year}-06-26"
    for field in ("first", "last_active"):
        assert passed(told({**GOOD, field: when})).unread == {"docs": "NOT_COUNTED"}
    for one in ({"times": [[when, when]]}, {"days": [[day, day]]}):
        out = gate.busy([told({"times": [], "days": [], "left_out": 0, **one})])
        assert out.unread == {"docs": "NOT_COUNTED"} and not out.times and not out.days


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
        {"unread": [WORD]},
        {"unread": 7},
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
    answer = {**GOOD, "held": {"bytes": 5}, "daily": {"lake_size": [1, 2]}}
    assert passed(told(answer, tallied=lakes), sizes=True).held["bytes"] == 5
    out = passed(told({**GOOD, "held": {}, "daily": {}}, tallied=lakes))
    assert "bytes" not in out.held and "lake_size" not in out.daily and not out.unread
    # and one that was not asked for them, and tells them, says more than it may
    assert passed(told(answer, tallied=lakes)).unread == {"docs": "NOT_COUNTED"}


HOUR = ["2026-12-24T13:30:00.000+00:00", "2026-12-24T14:15:00.000+00:00"]
BUSY = {"times": [HOUR], "days": [["2026-12-24", "2026-12-26"]], "left_out": 0}


def test_from_when_until_when_a_level_is_busy_passes():
    busy = gate.busy([told(BUSY)])
    (one,), (whole,) = busy.times, busy.days
    assert [f"{at:%H:%M}" for at in one] == ["13:30", "14:15"]
    assert [str(day) for day in whole] == ["2026-12-24", "2026-12-26"]
    assert busy.left_out == {} and busy.unread == {}
    assert gate.busy([told({**BUSY, "left_out": 2})]).left_out == {"docs": 2}
    assert gate.busy([]).times == []


def test_a_time_passes_to_the_minute():
    """Nothing is told in the part of it that no one reads."""
    odd = [at.replace(":00.000", ":59.123") for at in HOUR]
    assert gate.busy([told({**BUSY, "times": [odd]})]).times == gate.busy([told(BUSY)]).times


@pytest.mark.parametrize(
    "bad",
    [
        {"times": [[*HOUR, WORD]]},
        {"times": [[HOUR[0], WORD]]},
        {"times": [[HOUR[0], None]]},
        {"times": [HOUR[::-1]]},
        {"times": [{"from": HOUR[0], "title": WORD}]},
        {"times": {WORD: HOUR}},
        {"times": [HOUR[0]]},
        {"days": [["2026-12-24", WORD]]},
        {"days": [["2026-12-24", "2026-12-32"]]},
        {"days": [["2026-12-24", "2026-12-23"]]},
        {"days": [HOUR]},
        {"days": ["2026-12-24"]},
        {"left_out": WORD},
        {"left_out": -1},
        {"left_out": True},
        {"title": WORD},
    ],
)
def test_a_time_with_anything_else_is_no_answer(bad):
    out = gate.busy([told({**BUSY, **bad})])
    assert (out.times, out.days, out.left_out) == ([], [], {})
    assert out.unread == {"docs": "NOT_COUNTED"} and WORD not in str(out)


def test_of_a_module_that_fails_no_time_is_known():
    out = gate.busy([told({}, Issue("CATALOG_CORRUPT", WORD, WORD))])
    assert out.unread == {"docs": "CATALOG_CORRUPT"} and WORD not in str(out)
    assert gate.not_told("LEVEL_MISSING").unread == {None: "LEVEL_MISSING"}
    assert gate.not_told(WORD).unread == {None: "NOT_COUNTED"}
