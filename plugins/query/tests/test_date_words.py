"""A date word as a query's value (`--binds first=@last-month`): the day it is, as in a pipeline,
and what is said and kept of it."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, date, datetime, time

import pytest

from toft.contracts import Status
from toft.testing import add_profile

from .conftest import ok, refused, save

PAID = "SELECT id, day FROM paid WHERE day >= :first AND day < :next ORDER BY id"
NOVEMBER = {"first": "@last-month", "next": "@month"}


@pytest.fixture
def paid(s, tmp_path) -> str:
    """Profile `erp`, whose table has a payment on each of six days, and the query on it."""
    path = tmp_path / "data" / "erp.db"
    path.parent.mkdir(exist_ok=True)
    days = ["2026-10-31", "2026-11-01", "2026-11-30", "2026-12-01", "2026-12-28", "2026-12-29"]
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE paid (id INTEGER PRIMARY KEY, day TEXT, who TEXT)")
        conn.executemany("INSERT INTO paid (day, who) VALUES (?, '@bob')", [(day,) for day in days])
    conn.close()
    add_profile(s, "erp", "sqlite", settings={"path": str(path)})
    save(s, "paid", PAID)
    return "erp"


@pytest.fixture
def on(monkeypatch):
    """`on(day)`: calls are made on that day, at noon by this computer's clock."""

    def move(day: date) -> None:
        moment = datetime.combine(day, time(12)).astimezone(UTC).astimezone()
        monkeypatch.setattr("toft.dispatch.planner._local_now", lambda: moment)

    move(date(2026, 12, 29))
    return move


def run(s, **params):
    return s.dispatch("query.fetch_all", name="paid", profile="erp", **params)


def test_a_date_word_is_the_day_it_is_in_a_pipeline_and_the_run_says_which(s, paid, on):
    done = run(s, binds=NOVEMBER)
    report = ok(done)
    assert [row["id"] for row in done.value.to_pylist()] == [2, 3]
    assert report["dates"] == [
        {"name": "first", "word": "@last-month", "day": "2026-11-01"},
        {"name": "next", "word": "@month", "day": "2026-12-01"},
    ]
    kept = ok(s.dispatch("runs.show", run_id=done.run_id))
    assert kept["params"]["binds"] == NOVEMBER and kept["params"]["today"] == "2026-12-29"


def test_a_day_that_was_missed_is_given_as_today(s, paid, on):
    done = run(s, binds=NOVEMBER, today="2026-11-15")
    assert [row["id"] for row in done.value.to_pylist()] == [1]
    assert ok(done)["dates"][1]["day"] == "2026-11-01"


def test_another_value_beside_a_word_is_in_no_report_and_no_history(s, paid, on):
    done = run(s, binds={"first": "2026-11-17", "next": "@today-1"})
    assert [row["id"] for row in done.value.to_pylist()] == [3, 4]
    assert ok(done)["dates"] == [{"name": "next", "word": "@today-1", "day": "2026-12-28"}]
    kept = json.dumps(ok(s.dispatch("runs.show", run_id=done.run_id)))
    assert "2026-11-17" not in kept and "<1 value>" in kept and "@today-1" in kept


def test_a_run_made_again_has_the_day_it_had_and_a_preset_the_day_of_each_run(s, paid, on):
    first = run(s, binds=NOVEMBER)
    s.dispatch("runs.preset_save", name="month", operation="query.fetch_all",
               params={"name": "paid", "profile": "erp", "binds": NOVEMBER})  # fmt: skip
    on(date(2027, 1, 4))
    again = s.dispatch("runs.rerun", run_id=first.run_id)
    assert again.report["dates"][0]["day"] == "2026-11-01", again.errors
    preset = s.dispatch("runs.preset_run", name="month")
    assert preset.report["dates"][0]["day"] == "2026-12-01", preset.errors


@pytest.mark.parametrize("typed", ["@tody", "@last-moth", "@bob", " @x", "@last-run"])
def test_what_is_no_date_word_is_refused_with_the_near_ones_and_never_said(s, paid, on, typed):
    code = "WRONG_WORD" if typed == "@last-run" else "INVALID_PARAMS"
    issue = refused(run(s, binds={"first": typed, "next": "@month"}), code)
    assert "bind `first` takes a date word" in issue.message
    assert typed == "@last-run" or typed.strip() not in issue.message + (issue.hint or "")
    assert "@@name" in issue.hint and "@today-7" in issue.hint
    assert typed != "@last-moth" or issue.hint.index("@last-month") < issue.hint.index("@today")


def test_a_text_that_begins_with_an_at_is_written_with_two(s, paid, on):
    save(s, "whose", "SELECT count(*) AS n FROM paid WHERE who = :who")
    done = s.dispatch("query.fetch_one", name="whose", profile="erp", binds={"who": "@@bob"})
    assert done.value.to_pylist() == [{"n": 6}] and "dates" not in ok(done)


def test_a_day_that_changes_nothing_is_told_and_one_that_toft_gave_is_not(s, paid, on):
    typed = {"first": "2026-11-01", "next": "2026-12-01"}
    done = run(s, binds=typed)
    assert (
        ok(done) and s.dispatch("runs.show", run_id=done.run_id).report["params"]["today"] is None
    )
    done = run(s, binds=typed, today="2026-11-15")
    assert done.ok and [w.code for w in done.warnings] == ["DAY_NOT_USED"]


def codes(done) -> list[str]:
    assert done.ok, done.errors
    return [w.code for w in done.warnings]


def test_a_day_given_to_a_preset_that_nothing_uses_is_told_once(s, paid, on):
    """As the plain call tells it. The day of a run that is made again nobody gives now."""
    save(s, "whole", "SELECT id FROM paid")
    call, plain = {"operation": "query.fetch_all"}, {"name": "whole", "profile": "erp"}
    month = {"name": "paid", "profile": "erp", "binds": NOVEMBER}
    s.dispatch("runs.preset_save", name="plain", params=plain, **call)
    s.dispatch("runs.preset_save", name="month", params=month, **call)
    assert codes(s.dispatch("runs.preset_run", name="plain")) == []
    day = {"params": {"today": "2026-12-01"}}
    ran = s.dispatch("runs.preset_run", name="plain", **day)
    assert codes(ran) == ["DAY_NOT_USED"]
    assert codes(s.dispatch("runs.preset_run", name="month", **day)) == []
    kept = ok(s.dispatch("runs.show", run_id=ran.report["new_run"]))["params"]
    assert kept["today"] == "2026-12-01"
    assert codes(s.dispatch("runs.rerun", run_id=ran.report["new_run"])) == []
    again = s.dispatch("runs.rerun", run_id=ran.report["new_run"], **day)
    assert codes(again) == ["DAY_NOT_USED"]


@pytest.mark.parametrize("verb", ["db.fetch_one", "db.fetch_all", "db.download", "query.fetch_all"])
def test_a_call_that_failed_yesterday_and_ran_well_today_is_the_same_call(
    s, paid, on, tmp_path, verb
):
    """No value of it is a date word, so nothing in it counts from the day it was made on."""
    call = {"profile": "erp", "sql": "SELECT id FROM later"}
    if verb == "db.download":
        s.dispatch("storage.create", scope="raw")
        call |= {"to_scope": "raw", "to_name": "later.csv", "format": "csv"}
        call |= {"if_exists": "overwrite"}
    elif verb == "query.fetch_all":
        save(s, "later", call.pop("sql"))
        call |= {"name": "later"}
    on(date(2026, 12, 28))
    failed = s.dispatch(verb, **call)
    assert failed.status is Status.FAILED
    with sqlite3.connect(tmp_path / "data" / "erp.db") as conn:
        conn.execute("CREATE TABLE later (id INTEGER)")
        conn.execute("INSERT INTO later VALUES (1)")
    conn.close()
    on(date(2026, 12, 29))
    well = s.dispatch(verb, **call)
    assert ok(well) and [w.code for w in well.warnings] == []
    said = ok(s.read("runs.failures", since="2020-01-01T00:00:00+00:00"))["failures"]
    assert [one["ran_well"]["run_id"] for one in said] == [well.run_id]
    told = s.dispatch(verb, **call, today="2026-02-02")
    assert codes(told) == ["DAY_NOT_USED"]  # once, also of one that a runtime runs


@pytest.mark.parametrize("call", [{"name": "paid"}, {"sql": PAID}])
def test_the_first_rows_say_the_days_while_there_are_more(s, paid, on, call):
    verb = "query.fetch_many" if "name" in call else "db.fetch_many"
    first = s.dispatch(verb, profile="erp", binds=NOVEMBER, size=1, **call)
    assert ok(first)["done"] is False and first.value.num_rows == 1
    assert [one["day"] for one in first.report["dates"]] == ["2026-11-01", "2026-12-01"]
    assert s.close_cursor(first.report["cursor"]).report["dates"] == first.report["dates"]


def test_every_way_to_read_rows_takes_one(s, paid, on):
    many = s.dispatch("query.fetch_many", name="paid", profile="erp", binds=NOVEMBER, size=9)
    assert ok(many)["dates"][0]["day"] == "2026-11-01" and many.value.num_rows == 2
    whole = s.dispatch("db.fetch_all", profile="erp", sql=PAID, binds=NOVEMBER)
    assert ok(whole)["dates"][0]["day"] == "2026-11-01" and whole.value.num_rows == 2
    into = {"to_scope": "raw", "to_name": "paid.csv", "format": "csv"}
    s.dispatch("storage.create", scope="raw")
    file = s.dispatch("db.download", profile="erp", sql=PAID, binds=NOVEMBER, **into)
    assert ok(file)["dates"][1]["day"] == "2026-12-01" and file.report["rows"] == 2


def test_a_terminal_says_which_day_each_word_became(cli, s, paid, on):
    settings = s.dispatch("vault.show", name="erp").report["settings"]["path"]
    cli("vault", "add", "erp", "--platform", "sqlite", "--settings", f"path={settings}")
    cli("query", "save", "paid", PAID, "--engine", "sqlite")
    code, out, err = cli("query", "fetch-all", "paid", "erp", "--binds", "first=@last-month",
                         "--binds", "next=@month", tty=True)  # fmt: skip
    assert code == 0, err
    assert "2026-11-30" in out and "@last-month" not in out  # the table alone, for a file
    assert "first: @last-month is 2026-11-01" in err and "next: @month is 2026-12-01" in err


def test_help_names_the_words(cli, capsys):
    with pytest.raises(SystemExit):
        cli("query", "fetch-all", "--help")
    out = capsys.readouterr().out
    said = " ".join(out.split())
    assert "@last-month (the first of last month)" in said and "@@" in said and "--today" in said


def test_a_word_before_the_first_day_is_refused(s, paid, on):
    done = run(s, binds={"first": "@today-999999", "next": "@month"})
    assert done.status is Status.FAILED and "1900" in done.errors[0].message
