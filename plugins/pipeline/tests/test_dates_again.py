"""A run with date words, made again another day: run history keeps the day it was, so a re-run has
that day, and a preset keeps the word, so each run of it has the day it runs on."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

import pytest

from toft.contracts import ExecutionResult
from toft.dispatch import planner as planner_module

from .conftest import ok, refused
from .running import Look, chain
from .test_run_values import MARKER, everywhere

LAKE = ("lake", {"table": "sales.orders"})  # ids 0 to 5, of 1 March 2026 and the days after it
OF_DAY = ("filter", {"expr": "day == :day"})


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch) -> Callable[[int], None]:
    """Makes it that day of March 2026."""

    def day(of_march: int) -> None:
        now = dt.datetime(2026, 3, of_march, 9, tzinfo=dt.UTC)
        monkeypatch.setattr(planner_module, "_local_now", lambda: now)

    day(3)
    return day


def saved(s: Any, *steps: Any, **vars: Any) -> None:
    ok(s.dispatch("pipeline.save", document=chain(*steps, vars=vars)))


def ran(s: Any, **params: Any) -> str:
    done = s.dispatch("pipeline.run", name="p", **params)
    ok(done)
    return done.run_id


def seen() -> list[int]:
    """The ids of the rows that the last step was given."""
    return sorted(row["id"] for row in Look.seen[-1].rows)


def kept(s: Any, run_id: str) -> dict[str, Any]:
    return ok(s.dispatch("runs.show", run_id=run_id))["params"]


def again(s: Any, run_id: str, **more: Any) -> ExecutionResult:
    return s.dispatch("runs.rerun", run_id=run_id, **({"params": more} if more else {}))


# -- a re-run --------------------------------------------------------------------------------------


@pytest.mark.parametrize("given", [{}, {"vars": {"day": "@yesterday"}}, {"today": "@today"}])
def test_a_run_that_is_made_again_has_the_day_it_had(lakes, on, given):
    saved(lakes, LAKE, OF_DAY, ("look", {}), day="@yesterday")
    first = ran(lakes, **given)
    assert seen() == [1]
    assert kept(lakes, first)["today"] == "2026-03-03"
    on(5)
    second = again(lakes, first)
    assert ok(second)["dates"] == [{"name": "day", "word": "@yesterday", "day": "2026-03-02"}]
    assert seen() == [1]
    on(6)
    ok(again(lakes, ok(second)["new_run"]))
    assert seen() == [1]
    ran(lakes, **given)
    assert seen() == [4]


def test_a_file_that_is_read_by_its_day_is_that_one_again(jobs, raw, on):
    for day in (3, 5):
        raw(f"orders_2026-03-0{day}.csv", f"day\n2026-03-0{day}\n")
    saved(jobs, ("file", {"scope": "raw", "path": "orders_{date}.csv"}), ("look", {}))
    first = ran(jobs)
    on(5)
    ok(again(jobs, first))
    assert [str(row["day"]) for row in Look.seen[-1].rows] == ["2026-03-03"]


def test_a_run_that_was_stopped_kept_its_day_too(lakes, on):
    """The daily run that has to be made again is the one that never ended."""
    saved(lakes, LAKE, OF_DAY, ("look", {}), day="@yesterday")

    def stop(_: Any) -> None:
        raise KeyboardInterrupt

    Look.act = stop
    with pytest.raises(KeyboardInterrupt):
        lakes.dispatch("pipeline.run", name="p")
    Look.act = None
    last = ok(lakes.dispatch("runs.list", limit=1))["runs"][0]
    assert last["status"] == "cancelled"
    on(5)
    ok(again(lakes, last["run_id"]))
    assert seen() == [1]


def test_a_run_made_again_may_be_given_another_day(lakes, on):
    saved(lakes, LAKE, OF_DAY, ("look", {}), day="2026-03-06")
    first = ran(lakes, vars={"day": "@yesterday"})
    ok(again(lakes, first, today="2026-03-06"))
    assert seen() == [4]
    ok(again(lakes, first, vars={"day": "@month"}))
    assert seen() == [0]


def test_history_keeps_a_word_and_none_of_the_other_values(lakes, on):
    """And who gives the others again has the word still, of the day it was."""
    both = ("filter", {"expr": "day == :day and :note != 'x'"})
    saved(lakes, LAKE, both, ("look", {}), day="2026-03-06", note="a")
    first = ran(lakes, vars={"day": "@yesterday", "note": MARKER})
    assert kept(lakes, first)["vars"] == {"day": "@yesterday", "...": "<1 value>"}
    assert everywhere(MARKER) == []
    on(5)
    error = refused(again(lakes, first), "MISSING_PARAMS")
    assert "`vars`" in error.message
    ok(again(lakes, first, vars={"note": "b"}))
    assert seen() == [1]
    ok(again(lakes, first, vars={"note": "b", "day": "2026-03-04"}))
    assert seen() == [3]
    assert everywhere(MARKER) == []


def test_a_word_stays_when_another_value_is_given_beside_it(lakes, on):
    """None is lost unsaid: a day that is the document's own again would be another."""
    both = ("filter", {"expr": "day == :day and :note != 'x'"})
    saved(lakes, LAKE, both, ("look", {}), day="2026-03-06", note="a")
    first = ran(lakes, vars={"day": "@yesterday"})
    ok(again(lakes, first, vars={"note": "b"}))
    assert seen() == [1]


def test_a_name_that_is_none_is_counted_with_the_values(lakes, on):
    saved(lakes, LAKE, ("look", {}), day="@today")
    done = lakes.dispatch("pipeline.run", name="p", vars={f"{MARKER}!": "@today"})
    refused(done, "UNKNOWN_VARIABLE")
    assert kept(lakes, done.run_id)["vars"] == "<1 not recorded>"
    assert everywhere(MARKER) == []


def test_a_run_without_a_date_word_keeps_no_day(lakes, on):
    saved(lakes, LAKE, OF_DAY, ("look", {}), day="2026-03-06")
    params = kept(lakes, ran(lakes, vars={"day": "2026-03-05"}))
    assert params["today"] is None and params["vars"] == "<1 not recorded>"


def test_to_explain_a_run_keeps_no_day(lakes, on):
    saved(lakes, LAKE, OF_DAY, ("look", {}), day="@today")
    call = {"operation": "pipeline.run", "params": {"name": "p"}}
    done = lakes.dispatch("runtimes.explain", **call)
    assert done.ok
    for run in ok(lakes.dispatch("runs.list", limit=5))["runs"]:
        assert "2026-03-03" not in str(kept(lakes, run["run_id"]))


# -- a preset --------------------------------------------------------------------------------------


def save(s: Any, name: str = "daily", **params: Any) -> ExecutionResult:
    params = {"name": "p", **params}
    return s.dispatch("runs.preset_save", name=name, operation="pipeline.run", params=params)


def test_a_preset_keeps_the_word_and_works_it_out_each_time(lakes, on):
    saved(lakes, LAKE, OF_DAY, ("look", {}), day="2026-03-06")
    assert ok(save(lakes, vars={"day": " @YESTERDAY "}))["asks_for"] == []
    shown = ok(lakes.dispatch("runs.preset_show", name="daily"))["params"]
    assert shown["vars"] == {"day": "@yesterday"}
    for day, found in ((3, [1]), (5, [3])):
        on(day)
        done = lakes.dispatch("runs.preset_run", name="daily")
        ok(done)
        assert seen() == found
    on(6)
    ok(again(lakes, ok(done)["new_run"]))  # its run has its day, as any
    assert seen() == [3]


def test_a_preset_keeps_no_other_value_beside_a_word(lakes, on):
    both = ("filter", {"expr": "day == :day and :note != 'x'"})
    saved(lakes, LAKE, both, ("look", {}), day="2026-03-06", note="a")
    done = save(lakes, vars={"day": "@yesterday", "note": MARKER})
    assert done.report["asks_for"] == ["vars"]
    assert everywhere(MARKER) == []
    refused(lakes.dispatch("runs.preset_run", name="daily"), "MISSING_PARAMS")
    ok(lakes.dispatch("runs.preset_run", name="daily", params={"vars": {"note": "b"}}))
    assert seen() == [1]


def test_a_preset_keeps_no_day_of_a_run(lakes, on):
    saved(lakes, LAKE, OF_DAY, ("look", {}), day="@yesterday")
    done = save(lakes, today="2026-03-03")
    assert [issue.code for issue in done.warnings] == ["PRESET_DAY"]
    assert "2026-03-03" not in str(ok(lakes.dispatch("runs.preset_show", name="daily")))
    on(5)
    ok(lakes.dispatch("runs.preset_run", name="daily"))
    assert seen() == [3]
    ok(lakes.dispatch("runs.preset_run", name="daily", params={"today": "2026-03-06"}))
    assert seen() == [4]


def test_a_preset_of_a_run_is_of_the_day_it_runs_on(lakes, on):
    """What the console saves is what `runs.kept` gives of the run."""
    saved(lakes, LAKE, OF_DAY, ("look", {}), day="2026-03-06")
    first = ran(lakes, vars={"day": "@yesterday"})
    of_run = ok(lakes.dispatch("runs.kept", run_id=first, to="save"))
    assert of_run["params"]["today"] == "@today"
    call = {"operation": "pipeline.run", "params": of_run["params"]}
    done = lakes.dispatch("runs.preset_save", name="daily", **call)
    assert done.errors == () and done.warnings == ()
    on(5)
    ok(lakes.dispatch("runs.preset_run", name="daily"))
    assert seen() == [3]


def test_a_preset_with_a_word_is_none_of_an_older_toft_s(lakes, on):
    """It takes `@yesterday` for a text, which no row has: `today`, a param that it does not know,
    has it refuse the preset (PARAMS_CHANGED). One without a word is as it was."""
    saved(lakes, LAKE, OF_DAY, ("look", {}), day="2026-03-06")
    ok(save(lakes, vars={"day": "@yesterday"}))
    assert ok(lakes.dispatch("runs.preset_show", name="daily"))["params"]["today"] == "@today"
    ok(save(lakes, name="plain"))
    assert ok(lakes.dispatch("runs.preset_show", name="plain"))["params"]["today"] is None
