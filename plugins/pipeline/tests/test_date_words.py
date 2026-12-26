"""Date words in a pipeline: `@yesterday` as a value in the document and as one given for a run, and
`{date}` in the path of a file. Each is worked out once, from the one time of the run's plan,
whatever the clock says by the time a step runs: in main, in a job, over midnight."""

from __future__ import annotations

import dataclasses
import datetime as dt
from collections.abc import Callable
from typing import Any

import pytest

from toft.dispatch import planner as planner_module
from toft.session import operations
from toft_pipeline.document import PipelineDocument

from .conftest import ok
from .conftest import refused as refused_with
from .running import Look, chain, orders

LAKE = ("lake", {"table": "sales.orders"})  # ids 0 to 5, of 1 March 2026 and the days after it
OF_DAY = ("filter", {"expr": "day == :day"})
HERE = dt.timezone(dt.timedelta(hours=7))


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Sets this computer's clock, which goes on by `step` each time that toft looks at it."""

    def at(*when: int, step: dt.timedelta = dt.timedelta(), zone: dt.tzinfo = HERE) -> None:
        now = [dt.datetime(*when, tzinfo=zone) - step]

        def look() -> dt.datetime:
            now[0] += step
            return now[0]

        monkeypatch.setattr(planner_module, "_local_now", look)

    at(2026, 3, 3, 9)
    return at


def saved(s: Any, *steps: Any, vars: dict[str, Any] | None = None) -> None:
    ok(s.dispatch("pipeline.save", document=chain(*steps, vars=vars)))


def refused(result: Any) -> Any:
    return refused_with(result, result.errors[0].code)


def seen() -> list[int]:
    """The ids of the rows that the last step was given."""
    return sorted(row["id"] for row in Look.seen[-1].rows)


# -- where a word is one ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("word", "day", "found"),
    [
        ("@today", "2026-03-03", [2]),
        ("@yesterday", "2026-03-02", [1]),
        ("@today-2", "2026-03-01", [0]),
        ("@month", "2026-03-01", [0]),
        ("@last-month", "2026-02-01", []),
        (" @Today - 2 ", "2026-03-01", [0]),
    ],
)
def test_a_variable_s_default_may_be_a_date_word(lakes, clock, word, day, found):
    saved(lakes, LAKE, OF_DAY, ("look", {}), vars={"day": word})
    report = ok(lakes.dispatch("pipeline.run", name="p"))
    assert seen() == found
    said = {"name": "day", "word": word.lower().replace(" ", ""), "day": day}
    assert report["dates"] == [said]


@pytest.mark.parametrize("own", ["2026-03-06", "@today", None])
def test_a_word_is_given_for_a_date_and_for_what_each_run_gives(lakes, clock, own):
    saved(lakes, LAKE, OF_DAY, ("look", {}), vars={"day": own})
    report = ok(lakes.dispatch("pipeline.run", name="p", vars={"day": "@yesterday"}))
    assert seen() == [1]
    assert report["dates"] == [{"name": "day", "word": "@yesterday", "day": "2026-03-02"}]


def test_the_command_line_and_the_builder_take_one(lakes, clock):
    saved(lakes, LAKE, OF_DAY, ("look", {}), vars={"day": "2026-03-06"})
    ok(lakes.dispatch("pipeline.run", name="p", vars=["day=@yesterday"], from_cli=True))
    assert seen() == [1]
    lakes.pipeline.load("p").run(day="@today")
    assert seen() == [2]


def test_a_list_and_a_step_that_makes_a_variable_take_words(lakes, clock):
    last = {"op": "var", "args": {"name": "last", "value": "@today"}, "inputs": []}
    lake = {"op": "lake", "args": LAKE[1], "inputs": []}
    either = {"expr": "cast(day, 'varchar') in :days or cast(day, 'varchar') == :last"}
    days = {"days": ["@yesterday", "2026-03-06"]}
    saved(lakes, last, lake, ("filter", either), ("look", {}), vars=days)
    report = ok(lakes.dispatch("pipeline.run", name="p"))
    assert seen() == [1, 2, 5]
    assert [one["name"] for one in report["dates"]] == ["days", "last"]
    given = {"days": ["@month"], "last": "@yesterday"}
    ok(lakes.dispatch("pipeline.run", name="p", vars=given))
    assert seen() == [0, 1]


def test_a_value_that_a_slice_makes_may_be_given_as_a_word(lakes, clock):
    cut = {"op": "slice", "inputs": ["s1"], "args": {"name": "day", "columns": ["day"]}}
    of_day = {"op": "filter", "inputs": ["s1"], "args": {"expr": "cast(day, 'varchar') in :day"}}
    saved(lakes, LAKE, cut, of_day, ("look", {}))
    ok(lakes.dispatch("pipeline.run", name="p", vars={"day": ["@yesterday"]}))
    assert seen() == [1]


@pytest.mark.parametrize("own", ["north", "", "@bob", "2026"])
@pytest.mark.parametrize("given", ["@today", "@yesterdy", "@bob", "@last"])
def test_in_a_text_variable_a_text_with_an_at_stays_a_text(lakes, clock, own, given):
    saved(lakes, LAKE, ("map", {"columns": {"id": "id", "said": ":said"}}), ("look", {}),
          vars={"said": own})  # fmt: skip
    report = ok(lakes.dispatch("pipeline.run", name="p", vars={"said": given}))
    assert {row["said"] for row in Look.seen[-1].rows} == {given}
    assert "dates" not in report


def test_a_default_that_only_begins_with_an_at_stays_a_text(lakes, clock):
    saved(lakes, LAKE, ("map", {"columns": {"said": ":said"}}), ("look", {}), vars={"said": "@bob"})
    ok(lakes.dispatch("pipeline.run", name="p"))
    assert Look.seen[-1].rows[0] == {"said": "@bob"}


# -- what is refused -------------------------------------------------------------------------------


@pytest.mark.parametrize("own", ["2026-03-06", "@today", None])
@pytest.mark.parametrize(
    ("given", "first"),
    [("@yesterdy", "@yesterday"), ("@MONTHS", "@month"), ("@today+1", "@today"), ("@bob", "@")],
)
def test_a_misspelt_word_is_refused_with_the_ones_there_are(lakes, clock, own, given, first):
    saved(lakes, LAKE, OF_DAY, ("look", {}), vars={"day": own})
    error = refused(lakes.dispatch("pipeline.run", name="p", vars={"day": given}))
    assert error.code == "INVALID_VARIABLE" and "`day`" in error.message
    assert given.lower() not in f"{error.message} {error.hint}".lower().replace("@month (", "")
    assert error.hint.startswith(f"The date words are {first}")
    assert all(w in error.hint for w in ("@today", "@yesterday", "@today-7", "@last-month"))
    assert Look.seen == []


@pytest.mark.parametrize("word", ["@last", "@last-run"])
def test_a_word_for_a_name_is_told_from_a_date_word(lakes, clock, word):
    saved(lakes, LAKE, OF_DAY, ("look", {}), vars={"day": "2026-03-06"})
    error = refused(lakes.dispatch("pipeline.run", name="p", vars={"day": word}))
    assert error.code == "WRONG_WORD"
    assert error.message == f"{word} stands for a name, and the variable `day` is a date"
    assert "@yesterday" in error.hint


def test_a_date_word_for_a_name_is_told_from_the_words_for_one(lakes, clock):
    error = refused(lakes.dispatch("runs.show", run_id="@yesterday"))
    assert error.code == "WRONG_WORD"
    assert error.message == "a date word stands for a day, and `run_id` takes the name of a run"
    assert "@last-run" in error.hint and "'day=@yesterday'" in error.hint


def test_a_moment_takes_no_word_and_a_word_may_not_go_back_before_1900(lakes, clock):
    saved(lakes, LAKE, ("filter", {"expr": "day >= :since"}), ("look", {}),
          vars={"since": "2026-03-01 06:00"})  # fmt: skip
    error = refused(lakes.dispatch("pipeline.run", name="p", vars={"since": "@today"}))
    assert error.code == "WRONG_WORD"
    assert error.message.endswith("the variable `since` is a moment in the document")
    assert "06:00" in error.hint
    saved(lakes, LAKE, OF_DAY, ("look", {}), vars={"day": "@today-99999"})
    assert "before 1900" in refused(lakes.dispatch("pipeline.run", name="p")).message


@pytest.mark.parametrize("own", ["@yesterdy", "@today+1", ["2026-03-01", "@mont"]])
def test_a_default_that_is_a_slip_of_a_word_is_refused_as_it_is_saved(lakes, own):
    error = refused(lakes.dispatch("pipeline.save", document=chain(LAKE, vars={"day": own})))
    assert error.code == "INVALID_PIPELINE" and "`day`" in error.message
    assert "@yesterday" in error.hint


def test_a_bind_that_is_a_slip_of_a_word_is_refused_as_it_is_saved(lakes):
    args = {"profile": "local", "query": "select :day", "binds": {"day": "@yesterdy"}}
    error = refused(lakes.dispatch("pipeline.save", document=chain(("source", args))))
    assert error.code == "INVALID_PIPELINE" and "`day`" in error.message


# -- one day ---------------------------------------------------------------------------------------

ONE_DAY = dt.timedelta(days=1)


def before(day: str, days: int = 1) -> str:
    return (dt.date.fromisoformat(day) - dt.timedelta(days=days)).isoformat()


@pytest.mark.parametrize("source", ["numbers", "far"])
@pytest.mark.parametrize("dry_run", [False, True])
def test_over_midnight_a_run_has_the_one_day_it_was_made_on(jobs, clock, tickets, source, dry_run):
    """The clock passes midnight between any two looks at it."""
    from .running import Numbers

    Numbers.held = (orders(20),)
    saved(jobs, (source, {"n": 1}), ("filter", {"expr": "day >= :day and day <= :last"}),
          ("look", {}), vars={"day": "@yesterday", "last": "@today"})  # fmt: skip
    clock(2026, 3, 3, 23, 59, step=ONE_DAY)
    done = jobs.dispatch("pipeline.run", name="p", dry_run=dry_run)
    report = ok(done)
    today = ok(jobs.dispatch("runs.show", run_id=done.run_id))["params"]["today"]
    assert len(tickets) == (source == "far")
    if not dry_run:
        assert [str(row["day"]) for row in Look.seen[-1].rows] == [before(today), today]
    else:
        values = {one["name"]: one["value"] for one in report["variable_values"]}
        assert values == {"day": before(today), "last": today}
    assert [one["day"] for one in report["dates"]] == [before(today), today]


@pytest.mark.parametrize("hours", [-11, 14])
def test_the_day_is_this_computer_s_and_not_utc_s(jobs, clock, hours):
    clock(2026, 3, 3, 12 if hours == 14 else 23, zone=dt.timezone(dt.timedelta(hours=hours)))
    saved(jobs, LAKE, OF_DAY, ("look", {}), vars={"day": "@today"})
    ok(jobs.dispatch("pipeline.run", name="p"))
    assert seen() == [2]


def test_a_run_may_be_given_its_day(lakes, clock):
    saved(lakes, LAKE, OF_DAY, ("look", {}), vars={"day": "@yesterday"})
    ok(lakes.dispatch("pipeline.run", name="p", today="2026-03-06"))
    assert seen() == [4]
    ok(lakes.dispatch("pipeline.run", name="p", today="@today"))
    assert seen() == [1]


@pytest.mark.parametrize(
    "today", ["", "yesterday", "@yesterday", "2026-02-30", "0026-03-01", "3 Mar"]
)
def test_the_day_of_a_run_is_a_day(lakes, today):
    error = refused(lakes.dispatch("pipeline.run", name="p", today=today))
    assert error.code == "INVALID_PARAMS" and "`today`" in error.message


def test_a_word_that_is_another_day_by_now_makes_no_pipeline_one_that_is_behind(lakes, clock):
    """What it reads was not written since: that is what `behind` says, and nothing of the day."""
    keep = ("write", {"table": "sales.kept", "mode": "overwrite"})
    saved(lakes, LAKE, OF_DAY, keep, vars={"day": "@yesterday"})
    ok(lakes.dispatch("pipeline.run", name="p"))
    clock(2026, 3, 6, 9)
    (line,) = ok(lakes.read("pipeline.list"))["pipelines"]
    assert line["inputs"] == "No input is newer"


# -- what is said before a run ---------------------------------------------------------------------


def said(s: Any, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("pipeline.dates", **{"name": "p", **params}))


def test_the_days_that_are_said_beforehand_are_those_of_the_run(lakes, clock):
    """Whatever in the document has a word, and whatever is given."""
    query = {"profile": "p", "query": "select :d", "binds": {"d": "@month"}}
    steps = (("source", query), ("file", {"scope": "raw", "path": "a_{date}.csv"}), ("stack", {}))
    document = chain(*steps, vars={"day": "@yesterday", "note": "@bob", "days": ["2026-03-01"]})
    document["steps"][1]["inputs"], document["steps"][2]["inputs"] = [], ["s1", "s2"]
    ok(lakes.dispatch("pipeline.save", document=document))
    given = {"days": ["@last-month", "2026-03-01"], "note": "@today"}
    told = said(lakes, vars=given)
    assert (told["today"], told["now"]) == ("2026-03-03", "2026-03-03")
    assert {(one["name"], one["word"], one["day"]) for one in told["dates"]} == {
        ("day", "@yesterday", "2026-03-02"),
        ("days", "@last-month", "2026-02-01"),
        ("d", "@month", "2026-03-01"),
        ("s2", "{date}", "2026-03-03"),
    }
    told = said(lakes, today="2026-03-06", vars={"day": "2026-03-01"})
    assert (told["today"], told["now"]) == ("2026-03-06", "2026-03-03")
    assert {one["day"] for one in told["dates"]} == {"2026-03-01", "2026-03-06"}
    ran = lakes.dispatch("pipeline.run", document=document, dry_run=True, vars=given)
    assert ran.errors[0].code == "PROFILE_NOT_FOUND"  # the plan had its days by then


def test_what_is_said_beforehand_judges_the_words_alone(lakes, clock):
    """The rest is not typed yet, or the run refuses it."""
    saved(lakes, LAKE, OF_DAY, vars={"day": None, "top": 5})
    assert said(lakes)["dates"] == []
    assert said(lakes, vars={"gone": "@today"})["dates"] == []
    assert len(said(lakes, vars={"gone": "x", "day": "@today"})["dates"]) == 1
    told = said(lakes, vars={"day": "@yesterdy", "top": "@today"})
    assert told["dates"] == [] and [one["name"] for one in told["wrong"]] == ["day", "top"]
    assert told["wrong"][0]["param"] == "vars" and "@yesterdy" not in str(told)
    run = lakes.dispatch("pipeline.run", name="p", vars={"day": "@yesterdy"})
    error = refused(run)
    assert (error.code, error.param) == ("INVALID_VARIABLE", "vars")
    assert error.message == told["wrong"][0]["message"]  # as the run says it
    assert refused(lakes.dispatch("pipeline.dates", name="p", today="3 Mar")).param == "today"
    ran = ok(lakes.dispatch("runs.list", limit=20))["runs"]
    assert {one["operation"] for one in ran} >= {"pipeline.run", "pipeline.save"}
    assert "pipeline.dates" not in {one["operation"] for one in ran}


def test_what_says_the_days_of_a_call_is_a_hidden_read_of_its_module():
    ops = {info.name: info for info in operations()}
    declared = [info for info in ops.values() if info.handler.days_by is not None]
    assert [info.name for info in declared] == ["pipeline.run"]
    says = ops["pipeline.dates"]
    assert says.hidden and says.handler.reads_only and says.handler.module == "pipeline"
    assert set(names_of(says)) <= set(names_of(ops["pipeline.run"]))


def names_of(info: Any) -> list[str]:
    return [f.name for f in dataclasses.fields(info.params_cls)]


# -- what sources are asked ------------------------------------------------------------------------


def test_a_bind_of_a_source_takes_words_in_the_document_and_in_a_run(jobs, local, clock):
    query = "select cast(:day as varchar) as d, cast(:other as varchar) as o"
    args = {"profile": local, "query": query, "binds": {"day": "@yesterday", "other": None}}
    saved(jobs, ("source", args), ("look", {}))
    report = ok(jobs.dispatch("pipeline.run", name="p", vars={"other": "@month"}))
    assert Look.seen[-1].rows == [{"d": "2026-03-02", "o": "2026-03-01"}]
    assert [(one["name"], one["day"]) for one in report["dates"]] == [
        ("day", "2026-03-02"),
        ("other", "2026-03-01"),
    ]


def test_the_path_of_a_file_takes_the_day_of_the_run(jobs, raw, clock):
    """The same day as the words beside it, over midnight too; and in its folder, and a pattern."""
    for day in range(2, 29):
        raw(f"in/2026-03-{day:02}/orders_2026-03-{day:02}.csv", f"day\n2026-03-{day:02}\n")
    for path in ("in/{date}/orders_{date}.csv", "in/{date}/orders_*.csv"):
        saved(jobs, ("file", {"scope": "raw", "path": path}),
              ("map", {"columns": {"read": "cast(day, 'varchar')", "last": ":last"}}), ("look", {}),
              vars={"last": "@yesterday"})  # fmt: skip
        clock(2026, 3, 3, 23, 59, step=ONE_DAY)
        done = jobs.dispatch("pipeline.run", name="p")
        today = ok(jobs.dispatch("runs.show", run_id=done.run_id))["params"]["today"]
        assert Look.seen[-1].rows == [{"read": today, "last": before(today)}]
        assert ok(done)["dates"] == [
            {"name": "last", "word": "@yesterday", "day": before(today)},
            {"name": "s1", "word": "{date}", "day": today},
        ]
    ok(jobs.dispatch("pipeline.run", name="p", today="2026-03-04"))
    assert Look.seen[-1].rows == [{"read": "2026-03-04", "last": "2026-03-03"}]


@pytest.mark.parametrize("path", ["in/orders_{time}.csv", "{run_id}/orders.csv"])
def test_a_path_takes_no_name_of_a_file_that_is_written(jobs, path):
    file = ("file", {"scope": "raw", "path": path})
    error = refused(jobs.dispatch("pipeline.save", document=chain(file)))
    assert error.code == "INVALID_PIPELINE" and "{date}" in error.message


# -- the document ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "document",
    [
        chain(LAKE, vars={"day": "@yesterday"}),
        chain(LAKE, vars={"days": ["2026-03-01", "@today"]}),
        chain(("var", {"name": "day", "value": "@today"})),
        chain(("source", {"profile": "x", "query": "select :d", "binds": {"d": "@month"}})),
        chain(("file", {"scope": "raw", "path": "in/orders_{date}.csv"})),
    ],
)
def test_a_document_with_a_date_as_a_word_is_one_that_an_older_toft_refuses(document):
    made = PipelineDocument.from_dict(document)
    assert made.to_dict()["schema_version"] == 2
    assert PipelineDocument.from_dict(made.to_dict()) == made


def test_a_document_that_an_older_toft_saved_with_such_a_text_is_no_damaged_one(lakes, clock):
    """It wrote version 1, with `@today` for a text. It loads, as this toft writes it, and is a
    date from now on. Saved again it is a new revision."""
    with pytest.MonkeyPatch.context() as older:
        older.setattr("toft_pipeline.document.has_dates", lambda document: False)
        saved(lakes, LAKE, OF_DAY, ("look", {}), vars={"day": "@today"})
    loaded = ok(lakes.dispatch("pipeline.load", name="p"))
    assert loaded["rev"] == 1 and loaded["document"]["schema_version"] == 2
    ran = ok(lakes.dispatch("pipeline.run", name="p"))
    assert seen() == [2] and ran["dates"][0]["day"] == "2026-03-03"
    saved(lakes, LAKE, OF_DAY, ("look", {}), vars={"day": "@today"})
    assert ok(lakes.dispatch("pipeline.load", name="p"))["rev"] == 2


def test_any_other_document_stays_the_one_it_was():
    made = PipelineDocument.from_dict(chain(LAKE, vars={"day": "2026-03-01", "who": "@bob"}))
    assert made.to_dict()["schema_version"] == 1
