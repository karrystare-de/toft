"""schedule.list, show and names: what a person and the page see."""

from __future__ import annotations

import pytest

from .conftest import listed, new, ok, refused, remove, rows, runs, seen, show, update
from .files import calendar, event, saved


@pytest.mark.parametrize(
    ("when", "start", "end"),
    [
        ("week", "2026-12-21", "2026-12-27"),
        ("next-week", "2026-12-28", "2027-01-03"),
        ("Next Month", "2027-01-01", "2027-01-31"),
        ("month", "2026-12-01", "2026-12-31"),
        ("today", "2026-12-21", "2026-12-21"),
        ("fri", "2026-12-25", "2026-12-25"),
        ("2026-02-01..2026-02-28", "2026-02-01", "2026-02-28"),
        ("today .. fri", "2026-12-21", "2026-12-25"),
    ],
)
def test_the_days_a_list_is_of(s, when, start, end):
    report = ok(s.dispatch("schedule.list", when=when))
    assert (report["from"], report["to"], report["zone"]) == (start, end, "Europe/Oslo")


@pytest.mark.parametrize(
    "when", ["someday", "..", "fri..", "fri..22 Dec", "2020-01-01..2026-01-01"]
)
def test_days_that_are_none_are_refused(s, when):
    refused(s.dispatch("schedule.list", when=when), "INVALID_PARAMS")


def test_the_order_is_that_of_the_day(s):
    new(s, "Late", at="16:00")
    new(s, "Early", at="8:00")
    new(s, "Offsite", all_day=True, length="3 days")
    new(s, "Report", kind="deadline", at="8:00")
    assert seen(s) == [
        "2026-12-24 all day Offsite",
        "2026-12-24 08:00 Report",
        "2026-12-24 08:00-08:45 Early",
        "2026-12-24 16:00-16:45 Late",
    ]


def test_an_hour_that_comes_twice_is_in_order_too(s, tmp_path):
    """03:15 by the summer's clock is the hour's second time, 02:15; a file can say which."""
    new(s, "First", "2027-10-31", at="2:45", length="5 min")
    second = event("DTSTART:20271031T011500Z\nDURATION:PT5M", title="Second")
    s.dispatch("schedule.import", file=saved(tmp_path, calendar(second))).raise_for_error()
    assert [one["title"] for one in listed(s, "2027-10-31")] == ["First", "Second"]


def test_one_that_began_before_and_lasts_is_there_too(s):
    new(s, "Night watch", "24 Dec", at="22:00", length="10 h")
    new(s, "Trip", "20 Dec", all_day=True, length="9 days")
    assert seen(s, "25 Dec") == [
        "2026-12-20 all day Trip",
        "2026-12-24 22:00-08:00 Night watch",
    ]
    assert listed(s, "25 Dec")[1]["last_day"] == "2026-12-25"


def test_one_that_ends_at_midnight_is_not_on_the_next_day(s):
    new(s, "Party", "24 Dec", at="22:00", length="2 h")
    (one,) = listed(s, "24 Dec")
    assert (one["until"], one["last_day"]) == ("00:00", "2026-12-24")
    assert listed(s, "25 Dec") == []


def test_only_a_kind_or_the_words_of_a_title(s):
    new(s, "Grants review")
    new(s, "Grants report", kind="deadline")
    assert [one["title"] for one in listed(s, kind="deadline")] == ["Grants report"]
    assert [one["title"] for one in listed(s, title="REV gra")] == ["Grants review"]


def test_what_it_shows_of_one_that_repeats(s):
    id_ = new(s, "Review", "2026-12-03", repeat="FREQ=WEEKLY;BYDAY=TH;COUNT=6",
              description="https://meet.example/abc")  # fmt: skip
    update(s, id_, on="24 Dec", at="10:00", title="Early")
    remove(s, id_, on="31 Dec")
    shown = show(s, id_)
    assert (shown["repeats"], shown["last"]) == ("every Thu, 6 times", "2027-01-07")
    assert shown["coming"] == ["Thu 24 Dec 10:00-10:45", "Thu 7 Jan 2027 14:30-15:15"]
    assert shown["next"] == {"on": "2026-12-24T14:30", "day": "2026-12-24"}
    days = [(day["what"], day["when"], day["title"], day["in_series"]) for day in shown["days"]]
    assert days == [
        ("changed", "Thu 24 Dec 10:00-10:45", "Early", True),
        ("removed", "Thu 31 Dec 14:30-15:15", None, True),
    ]  # fmt: skip
    assert shown["join"] == "https://meet.example/abc"


def test_each_line_says_whether_its_entry_is_on_other_days_too(s):
    new(s, "Once")
    weekly = new(s, "Weekly", "2026-12-17", repeat="FREQ=WEEKLY;BYDAY=TH")
    update(s, weekly, on="24 Dec", at="10:00")
    assert [(one["title"], one["series"]) for one in listed(s)] == [
        ("Weekly", True), ("Once", False),
    ]  # fmt: skip
    # it repeats no more, and the day that was changed by itself is still there beside it
    update(s, weekly, on="17 Dec", every=True, repeat="none")
    lines = [one for one in listed(s, "month") if one["title"] == "Weekly"]
    assert [(one["day"], one["repeats"], one["series"]) for one in lines] == [
        ("2026-12-17", None, True), ("2026-12-24", None, True),
    ]  # fmt: skip
    assert show(s, weekly, on="24 Dec")["series"] is True
    remove(s, weekly, on="24 Dec")
    assert [one["series"] for one in listed(s, "month")] == [False, False]
    assert show(s, weekly)["series"] is False


def test_reading_records_no_run(s):
    id_ = new(s)
    before = runs()
    for operation, params in (("list", {}), ("show", {"entry": id_}), ("names", {})):
        ok(s.read(f"schedule.{operation}", **params))
    assert runs() == before


def test_the_titles_there_are(s, personal):
    new(personal, "Dentist")
    new(s, "Grants review")
    new(s, "Grants review", "2026-12-01")
    new(s, "Graduation", "2026-12-02")
    remove(s, new(s, "Gone"))

    def names(typed: str = "") -> list[str]:
        return [one["name"] for one in ok(s.read("schedule.names", typed=typed))["entries"]]

    assert names("gr") == ["Grants review", "Graduation"]  # what is over comes last
    assert names("dent") == ["personal:Dentist"]
    assert set(names()) == {"Grants review", "Graduation", "personal:Dentist"}


@pytest.mark.parametrize("repeat", [None, "yearly"])
def test_what_is_next_of_an_entry_is_found_however_far_ahead(s, repeat):
    id_ = new(s, "Passport", "2041-02-01", repeat=repeat)
    assert show(s, id_)["coming"][0] == "Fri 1 Feb 2041 14:30-15:15"


def test_an_entry_with_a_lost_title_or_a_damaged_rule_is_told(s):
    lost, damaged = new(s, "Lost"), new(s, "Damaged", repeat="weekly")
    rows("DELETE FROM artifacts WHERE id = ?", lost, module="artifacts")
    rows("UPDATE entries SET repeat = 'FREQ=SOMETIMES' WHERE id = ?", damaged)
    result = s.dispatch("schedule.list")
    assert result.report["entries"] == []
    assert {one.code for one in result.warnings} == {"ENTRY_UNREGISTERED", "ENTRY_DAMAGED"}
    assert all("toft schedule doctor" in one.hint for one in result.warnings)
    refused(s.dispatch("schedule.show", entry=damaged), "ENTRY_DAMAGED")
