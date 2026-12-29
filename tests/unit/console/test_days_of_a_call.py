"""The date words of a pipeline's run in a form (ticket 128): the page says which day each is above
Run, and that day is the one the run has, or nothing starts. The clock is set for each test."""

from __future__ import annotations

import datetime as dt
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from typing import Any

import pyarrow as pa
import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.tenant import toft_home
from toft.dispatch import planner as planner_module
from toft.testing import add_profile, inline_session, ok

from .conftest import Browser, over_own_sessions
from .test_commands import ended

ACME = "/api/levels/acme/"
RUN = f"{ACME}commands/pipeline.run/start"
MARKER = "zq-marker-value-zq"
YESTERDAY = {"name": "day", "word": "@yesterday"}


def day(of_march: int) -> str:
    return f"2026-03-{of_march:02}"


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[int], None]:
    """Makes it that day of March 2026, in the console and in what it runs."""

    def on(of_march: int) -> None:
        now = dt.datetime(2026, 3, of_march, 9, tzinfo=dt.UTC)
        monkeypatch.setattr(planner_module, "_local_now", lambda: now)

    on(3)
    return on


def document(name: str = "daily", **vars: Any) -> dict[str, Any]:
    steps = [
        {"id": "s1", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []},
        {"id": "s2", "op": "filter", "args": {"expr": "day == :day"}, "inputs": ["s1"]},
        {"id": "s3", "op": "write", "args": {"table": "sales.kept", "mode": "overwrite"},
         "inputs": ["s2"]},
    ]  # fmt: skip
    if "note" in vars:
        steps[1]["args"]["expr"] += " and :note != 'x'"
    return {"schema_version": 2, "name": name, "vars": vars, "steps": steps}


@pytest.fixture
def page(clock) -> Iterator[Browser]:
    """A browser in a console over tenant acme, whose pipeline `daily` keeps the row of one day, by
    default yesterday, and whose `noted` takes a text besides."""
    with inline_session("acme") as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake", alias="sales"))
        rows = pa.table({"day": [day(n) for n in range(1, 10)]})
        ok(s.dispatch("dataset.write", rows, table="sales.orders"))
        ok(s.dispatch("pipeline.save", document=document(day="@yesterday")))
        ok(s.dispatch("pipeline.save", document=document("noted", day=day(9), note="a")))
    with over_own_sessions(inline_session, open_in=inline_session) as browser:
        yield browser


def says(page: Browser, at: str = RUN, **params: Any) -> dict[str, Any]:
    """What the page is told to say above Run."""
    said = page.post(f"{at}/days", {"params": params}).json()
    assert "error" not in said, said
    return {name: said[name] for name in ("today", "now", "dates")}


AS_THE_PAGE = object()  # it asks for the days, shows them and sends them


def press(page: Browser, at: str = RUN, seen: Any = AS_THE_PAGE, **params: Any) -> dict[str, Any]:
    more = {"days": says(page, at, **params) if seen is AS_THE_PAGE else seen}
    begun = page.post(at, {"params": params, "once": new_id(), **more}).json()
    assert "error" not in begun, begun
    return begun


def kept(page: Browser, begun: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """The days in the table once the call that began has ended, and the run's params."""
    done = ended(page, begun["started"])
    assert done["status"] == "success", done
    with inline_session("acme") as s:
        table = s.dispatch("dataset.fetch_all", table="sales.kept").value
        params = ok(s.dispatch("runs.show", run_id=done["run_id"])).report["params"]
        return table.column("day").to_pylist(), params


def lose_the_day(run_id: str) -> None:
    """As an older toft kept a run, which knew no day of it."""
    (history,) = toft_home().glob("tenants/*/catalogs/runs.sqlite")
    with closing(sqlite3.connect(history)) as catalog, catalog:
        catalog.execute(
            "UPDATE runs SET params_json = json_set(params_json, '$.today', NULL) WHERE id = ?",
            (run_id,),
        )


def runs_of(operation: str = "pipeline.run") -> int:
    with inline_session("acme") as s:
        return len(s.read("runs.list", operation=operation, limit=50).report["runs"])


# -- a run -----------------------------------------------------------------------------------------


def test_the_day_that_is_said_above_run_is_the_one_it_has(page, clock):
    seen = says(page, name="daily")
    assert seen == {"today": day(3), "now": day(3), "dates": [{**YESTERDAY, "day": day(2)}]}
    began = press(page, seen=seen, name="daily")
    days, params = kept(page, began)
    assert days == [day(2)] and params["today"] == day(3)


def test_over_midnight_the_run_has_the_day_that_was_said_or_does_not_start(page, clock):
    """The page asks again and again; a press before it did starts nothing, and says the new day."""
    seen = says(page, name="daily")
    clock(4)
    begun = press(page, seen=seen, name="daily")
    assert begun["started"] is None and begun["problems"] == [] == begun["asks"]
    new = {"today": day(4), "now": day(4), "dates": [{**YESTERDAY, "day": day(3)}]}
    assert {name: begun["days"][name] for name in new} == new == says(page, name="daily")
    assert runs_of() == 0
    assert kept(page, press(page, seen=begun["days"], name="daily"))[0] == [day(3)]


def test_so_does_another_day_that_its_words_are_the_same_on(page, clock):
    """`@month` is 1 March on both. The run is of the day that was shown, or of none."""
    month = {"name": "daily", "vars": ["day=@month"]}
    seen = says(page, **month)
    clock(4)
    begun = press(page, seen=seen, **month)
    assert begun["started"] is None and begun["days"]["dates"] == seen["dates"]
    assert (seen["today"], begun["days"]["today"]) == (day(3), day(4))
    assert kept(page, press(page, seen=begun["days"], **month))[1]["today"] == day(4)


@pytest.mark.parametrize("seen", [None, {"today": None, "now": None, "dates": []}, "x", {}])
def test_a_press_before_the_page_showed_any_day_starts_nothing_and_shows_them(page, seen):
    """The page could not ask for them, or sent what was typed a moment ago."""
    begun = press(page, seen=seen, name="daily")
    assert begun["started"] is None and begun["days"] == says(page, name="daily")
    assert runs_of() == 0
    assert kept(page, press(page, seen=begun["days"], name="daily"))[0] == [day(2)]


@pytest.mark.parametrize("seen", [None, AS_THE_PAGE])
def test_a_call_whose_days_can_not_be_read_starts_nothing_and_says_why(page, monkeypatch, seen):
    """The run may read them all the same, a moment later: nobody has seen them."""
    before = says(page, name="daily") if seen is AS_THE_PAGE else None

    def busy(*_: Any) -> Any:
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "the catalog is busy")

    monkeypatch.setattr("toft_pipeline.handlers.Dates.on_handle", busy)
    sent = {"params": {"name": "daily"}, "once": "a", "days": before}
    said = page.post(RUN, sent).json()
    assert said["error"]["code"] == "CATALOG_BUSY" and runs_of() == 0
    said = page.post(f"{RUN}/days", {"params": {"name": "daily"}}).json()
    assert said["error"]["code"] == "CATALOG_BUSY"  # and no "it has no date word"


def later(monkeypatch: pytest.MonkeyPatch, clock: Callable[[int], None], of_march: int) -> None:
    """Each call that is started waits for its turn until that day."""
    from toft.console.starts import Starts

    start = Starts.start

    def late(self: Starts, *args: Any, **more: Any) -> Any:
        clock(of_march)
        return start(self, *args, **more)

    monkeypatch.setattr(Starts, "start", late)


def test_a_run_that_starts_after_midnight_has_the_day_it_was_pressed_on(page, clock, monkeypatch):
    """It may wait for its turn: the call is given its day, and asks no clock."""
    later(monkeypatch, clock, 4)
    assert kept(page, press(page, name="daily"))[0] == [day(2)]


def test_a_pipeline_that_was_saved_again_meanwhile_starts_nothing_either(page):
    seen = says(page, name="daily")
    with inline_session("acme") as s:
        ok(s.dispatch("pipeline.save", document=document(day="@month")))
    begun = press(page, seen=seen, name="daily")
    assert begun["started"] is None
    assert begun["days"]["dates"] == [{"name": "day", "word": "@month", "day": day(1)}]


def test_a_day_that_is_given_is_the_run_s(page):
    seen = says(page, name="daily", today=day(6), vars=["day=@today"])
    assert (seen["today"], seen["now"]) == (day(6), day(3))
    assert seen["dates"] == [{"name": "day", "word": "@today", "day": day(6)}]
    begun = press(page, seen=seen, name="daily", today=day(6), vars=["day=@today"])
    assert kept(page, begun)[0] == [day(6)]


def test_a_word_that_is_misspelt_is_a_problem_of_the_form_and_no_run(page):
    assert says(page, name="daily", vars=["day=@yes"])["dates"] == []  # it is being typed
    (problem,) = press(page, name="daily", vars=["day=@yesterdy"])["problems"]
    assert (problem["field"], problem["key"]) == ("vars", "day")  # for a form with one for each
    assert "`day` is a date" in problem["message"]
    assert problem["hint"].startswith("The date words are @yesterday")
    (problem,) = press(page, name="daily", vars=["day=@last"])["problems"]
    assert "stands for a name" in problem["message"]
    assert runs_of() == 0


def test_each_value_that_can_not_be_read_is_a_problem_of_its_own_and_hides_no_other_day(page):
    typed = {"name": "noted", "vars": ["day=@yesterdy", "note=[1]"]}
    assert says(page, **typed)["dates"] == []
    problems = press(page, **typed)["problems"]
    assert [one["key"] for one in problems] == ["day"]  # the run itself says what else is wrong
    typed = {"name": "daily", "vars": ["day=@yesterdy"], "today": day(6)}
    assert says(page, **typed)["dates"] == []  # not the document's own, which this call has not


@pytest.mark.parametrize("today", ["2026-02-30", "tomorrow", MARKER])
def test_a_day_of_the_run_that_is_none_is_a_problem_of_its_own_field(page, today):
    begun = press(page, name="daily", today=today)
    (problem,) = begun["problems"]
    assert problem["field"] == "today" and "2026-12-24" in problem["hint"]
    assert MARKER not in str(begun) and runs_of() == 0
    assert says(page, name="daily", today=today)["dates"] == []


def test_a_call_without_a_word_is_as_it_was(page):
    none = {"today": day(3), "now": day(3), "dates": []}
    assert says(page, name="daily", vars=[f"day={day(5)}"]) == none
    days, params = kept(page, press(page, seen=none, name="daily", vars=[f"day={day(5)}"]))
    assert days == [day(5)] and params["today"] is None
    assert page.get(f"{ACME}commands/pipeline.run").json()["dated"] is True
    assert page.get(f"{ACME}commands/storage.list").json()["dated"] is False
    nothing = {"today": None, "now": None, "dates": []}
    assert says(page, f"{ACME}commands/storage.list/start") == nothing
    assert says(page, name="gone") == nothing  # the run itself refuses it
    gone = page.post(RUN, {"params": {"name": "gone"}, "once": "gone", "days": nothing}).json()
    assert gone["error"]["code"] == "PIPELINE_NOT_FOUND"


def test_a_word_is_one_as_the_run_box_sends_it_too(page):
    """It sends what is typed for a text as JSON, so that `12` stays one."""
    typed = {"name": "daily", "vars": ['day="@month"']}
    seen = says(page, **typed)
    assert seen["dates"] == [{"name": "day", "word": "@month", "day": day(1)}]
    assert kept(page, press(page, seen=seen, **typed))[0] == [day(1)]
    noted = {"name": "noted", "vars": ['note="@today"', f"day={day(4)}"]}
    assert says(page, **noted)["dates"] == []  # a text stays one


def test_a_variable_that_is_a_day_is_said_to_be_one(page):
    shown = page.get(f"{ACME}pipelines/pipeline/noted").json()["variables"]
    assert {one["name"]: one["is_date"] for one in shown} == {"day": True, "note": False}
    (word,) = page.get(f"{ACME}pipelines/pipeline/daily").json()["variables"]
    assert (word["value"], word["is_date"], word["is_text"]) == ("@yesterday", True, True)
    texts = document("texts", day="@@today", days=["@today"])
    with inline_session("acme") as s:
        ok(s.dispatch("pipeline.save", document=texts))
    text, days = page.get(f"{ACME}pipelines/pipeline/texts").json()["variables"]
    assert (text["value"], text["is_date"], text["is_text"]) == ("@today", False, True)
    assert (days["value"], days["is_date"], days["is_text"]) == ('["@today"]', True, False)


def test_a_word_is_said_and_no_value_beside_it(page):
    note = f"note={MARKER}"
    reply = page.post(f"{RUN}/days", {"params": {"name": "noted", "vars": ["day=@today", note]}})
    assert MARKER not in reply.text and reply.json()["dates"][0]["day"] == day(3)


def test_a_draft_has_a_word_as_it_was_typed_and_a_task_s_day_says_at_its_field_that_it_takes_none(
    page,
):
    """The words are for a pipeline. What was typed stays there to be put right."""
    texts = {"title": "@yesterday", "due": "@today"}
    draft = {"base": 0, "writer": "page", "number": 1, "texts": texts, "was": {}}
    assert page.post(f"{ACME}drafts/work.create/draft", draft).json()["kept"] is True
    sent = {"params": texts, "once": "a task", "draft": {**draft, "number": 2}}
    begun = page.post(f"{ACME}commands/work.create/start", sent).json()
    (error,) = ended(page, begun["started"])["errors"]
    assert (error["code"], error["field"]) == ("WRONG_WORD", "due")
    assert page.get(f"{ACME}drafts/work.create/typed").json()["typed"]["texts"] == texts


# -- made again ------------------------------------------------------------------------------------


def first(page: Browser, name: str = "daily", **params: Any) -> str:
    begun = press(page, name=name, **params)
    return ended(page, begun["started"])["run_id"]


def test_a_re_run_says_and_has_the_day_that_the_run_had(page, clock):
    at = f"{ACME}runs/{first(page)}/rerun"
    clock(6)
    seen = says(page, at)
    assert seen == {"today": day(3), "now": day(6), "dates": [{**YESTERDAY, "day": day(2)}]}
    begun = press(page, at, seen=None)
    assert begun["started"] is None and begun["days"] == seen
    days, params = kept(page, press(page, at, seen=seen))
    assert days == [day(2)] and params["today"] == day(3)
    assert page.get(at).json()["values"]["today"] == day(3)
    today = {"today": None}  # its field was emptied: it is of this day then
    assert says(page, at, **today)["dates"] == [{**YESTERDAY, "day": day(5)}]
    assert kept(page, press(page, at, **today))[0] == [day(5)]


def test_a_run_whose_day_nobody_kept_is_made_again_once_its_day_is_given(page, clock):
    """What the words are on this day is a guess, so the page shows none until it has the day."""
    run = first(page, vars=["day=@yesterday"])
    lose_the_day(run)
    clock(6)
    at = f"{ACME}runs/{run}/rerun"
    form = page.get(at).json()
    (again,) = form["again"]
    assert again["field"] == "today" and "day" in again["badge"] and again["left"] is None
    assert "today" not in form["values"]
    assert says(page, at)["dates"] == [] == says(page, at, vars=["day=@month"])["dates"]
    (problem,) = press(page, at)["problems"]
    assert problem["field"] == "today" and "2026-12-24" in problem["hint"]
    assert runs_of() == 1
    seen = says(page, at, today=day(3))
    assert seen == {"today": day(3), "now": day(6), "dates": [{**YESTERDAY, "day": day(2)}]}
    days, params = kept(page, press(page, at, seen=seen, today=day(3)))
    assert days == [day(2)] and params["today"] == day(3)


def test_a_re_run_that_is_asked_for_the_other_values_has_its_word_still(page, clock):
    at = f"{ACME}runs/{first(page, 'noted', vars=['day=@yesterday', f'note={MARKER}'])}/rerun"
    clock(6)
    form = page.get(at)
    (again,) = form.json()["again"]
    assert again["field"] == "vars" and "@yesterday" in again["left"] and MARKER not in form.text
    assert says(page, at)["dates"] == says(page, at, vars=["note=b"])["dates"]
    assert says(page, at)["dates"] == [{**YESTERDAY, "day": day(2)}]
    assert kept(page, press(page, at, vars=["note=b"]))[0] == [day(2)]


def test_a_word_that_is_taken_out_of_a_form_is_said_to_stay(page):
    """The call would have it all the same: a form that shows none of it would not be true."""
    at = f"{ACME}runs/{first(page, 'noted', vars=['day=@yesterday'])}/rerun"
    assert page.get(at).json()["values"]["vars"] == ["day=@yesterday"]
    for vars in (["note=b"], None):
        (problem,) = press(page, at, vars=vars)["problems"]
        assert problem["field"] == "vars" and "`day`" in problem["message"]
    assert kept(page, press(page, at, vars=["day=@month"]))[0] == [day(1)]


def test_a_preset_says_and_has_the_day_it_runs_on(page, clock):
    run = first(page, "noted", vars=["day=@yesterday"])
    saved = page.post(f"{ACME}presets", {"run_id": run, "name": "morning"}).json()
    assert saved["asks_for"] == [] and saved["warnings"] == []
    at = f"{ACME}presets/morning/run"
    seen_at = page.get(at).json()["saved_at"]
    for of_march in (3, 6):
        clock(of_march)
        said = page.post(f"{at}/days", {"params": {}, "saved_at": seen_at}).json()
        assert said["dates"] == [{**YESTERDAY, "day": day(of_march - 1)}]
        clock(of_march + 1)
        sent = {"params": {}, "once": f"p{of_march}", "saved_at": seen_at, "days": said}
        begun = page.post(at, sent).json()
        assert begun["started"] is None and begun["days"]["today"] == day(of_march + 1)
        begun = page.post(at, sent | {"days": begun["days"]}).json()
        days, params = kept(page, begun)
        assert days == [day(of_march)] and params["today"] == day(of_march + 1)


@pytest.fixture
def morning(page) -> str:
    """The preset `morning`: the row of the day before, whichever day it runs on."""
    run = first(page, "noted", vars=["day=@yesterday"])
    page.post(f"{ACME}presets", {"run_id": run, "name": "morning"}).json()
    return f"{ACME}presets/morning/run"


def test_a_preset_that_starts_after_midnight_has_the_day_it_was_pressed_on(
    page, clock, morning, monkeypatch
):
    seen_at = page.get(morning).json()["saved_at"]
    said = page.post(f"{morning}/days", {"params": {}, "saved_at": seen_at}).json()
    later(monkeypatch, clock, 4)
    sent = {"params": {}, "once": "late", "saved_at": seen_at, "days": said}
    days, params = kept(page, page.post(morning, sent).json())
    assert days == [day(2)] and params["today"] == day(3)


def test_the_days_of_a_preset_that_was_saved_again_are_of_no_form_that_shows_the_old_one(
    page, morning
):
    seen_at = page.get(morning).json()["saved_at"]
    run = first(page, "noted", vars=["day=@month"])
    saved = page.post(f"{ACME}presets", {"run_id": run, "name": "morning", "replace": True})
    assert "error" not in saved.json()
    said = page.post(f"{morning}/days", {"params": {}, "saved_at": seen_at}).json()
    assert said["error"]["code"] == "PRESET_CHANGED"


def test_a_command_that_is_copied_has_the_words_and_the_day_of_its_run(page, clock):
    run = first(page, "noted", vars=["day=@yesterday", f"note={MARKER}"])
    clock(6)
    said = page.get(f"{ACME}runs/{run}/command").json()
    assert said["lacks"] == ["vars"]
    words = f"pipeline run --var 'day=@yesterday' --today {day(3)} noted --var <vars>"
    assert said["command"].endswith(words)
    lose_the_day(run)
    said = page.get(f"{ACME}runs/{run}/command").json()
    assert said["lacks"] == ["vars", "today"] and "--today <today>" in said["command"]
    form = {"params": {"name": "noted", "vars": ["day=@yesterday"]}}
    said = page.post(f"{ACME}commands/pipeline.run/command", form).json()
    assert said["command"].endswith("pipeline run --var 'day=@yesterday' noted")
    form["params"]["today"] = day(3)  # typed there, for a day that was missed
    said = page.post(f"{ACME}commands/pipeline.run/command", form).json()
    assert said["command"].endswith(f"pipeline run --var 'day=@yesterday' --today {day(3)} noted")


# -- the page of a run -----------------------------------------------------------------------------


def test_a_runs_page_says_which_day_a_date_word_of_its_binds_was(page, clock, tmp_path):
    """Its report says it in a terminal and beside the rows, but history keeps no list of it."""
    path = tmp_path / "erp.db"
    sqlite3.connect(path).close()
    with inline_session("acme") as s:
        add_profile(s, "erp", "sqlite", settings={"path": str(path)})
        call = {"profile": "erp", "sql": "SELECT :d AS d, :who AS who"}
        done = s.dispatch("db.fetch_many", **call, binds={"d": "@yesterday", "who": MARKER})
        ok(done)
        plain = s.dispatch("db.fetch_all", **call, binds={"d": day(1), "who": MARKER})
    clock(6)
    said = page.get(f"{ACME}runs/{done.run_id}")
    assert said.json()["dates"] == [{"name": "d", "word": "@yesterday", "day": day(2)}]
    assert MARKER not in said.text
    assert page.get(f"{ACME}runs/{plain.run_id}").json()["dates"] == []
    lose_the_day(done.run_id)  # as an older toft kept it: no day is better than another
    assert page.get(f"{ACME}runs/{done.run_id}").json()["dates"] == []


def test_a_runs_page_says_the_day_that_its_file_is_named_by(page, clock, tmp_path):
    """Made again another day, it makes that day's file: so its page says whose it is."""
    path = tmp_path / "erp.db"
    sqlite3.connect(path).close()
    with inline_session("acme") as s:
        add_profile(s, "erp", "sqlite", settings={"path": str(path)})
        ok(s.dispatch("storage.create", scope="raw"))
        into = {"to_scope": "raw", "to_name": "o_{date}.csv", "format": "csv"}
        done = ok(s.dispatch("db.download", profile="erp", sql="SELECT 1 AS n", **into))
    clock(6)
    said = page.get(f"{ACME}runs/{done.run_id}").json()
    assert said["dates"] == [{"name": "to_name", "word": "{date}", "day": day(3)}]
    begun = page.post(f"{ACME}runs/{done.run_id}/rerun", {"once": new_id(), "params": {}})
    again = ended(page, begun.json()["started"])
    assert page.get(f"{ACME}runs/{again['run_id']}").json()["dates"] == said["dates"]


def test_a_pipelines_run_says_the_day_of_a_word_it_was_given(page, clock):
    run = first(page, vars=["day=@yesterday"])
    clock(6)
    said = page.get(f"{ACME}runs/{run}").json()
    assert said["dates"] == [{**YESTERDAY, "day": day(2)}]
