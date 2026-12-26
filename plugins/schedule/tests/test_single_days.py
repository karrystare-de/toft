"""One day of a series that a file has by itself, as a mail does when a meeting is moved once."""

from __future__ import annotations

import shlex

import pytest

from .conftest import everything, listed, ok, remove, rows, show, update
from .files import event

CLOCK = "TZID=Europe/Oslo"
SERIES = f"""DTSTART;{CLOCK}:20261224T143000
DTEND;{CLOCK}:20261224T151500
RRULE:FREQ=WEEKLY;UNTIL=20270128T133000Z"""
MANY = "2026-12-21..2027-02-28"
CHANGED = f"RECURRENCE-ID;{CLOCK}:20270114T143000\nDTSTART;{CLOCK}:20270114T130000\nDURATION:PT45M"


def series(lines: str = SERIES, **given) -> str:
    return event(lines, **{"uid": "loans", "title": "Weekly loans", **given})


def one_day(lines: str = CHANGED, **given) -> str:
    return series(lines, **given)


def when(s) -> list[str]:
    return [f"{one['day'][5:]} {one['at']}" for one in listed(s, MANY)]


def call_in(s, why: str) -> None:
    """Make the call that `why` ends with."""
    words = shlex.split(why.split(": toft schedule ")[-1].removesuffix(" brings it back"))
    given, rest = {"entry": words[1]}, words[2:]
    while rest:
        name = rest.pop(0)
        if name in ("--all-day", "--no-all-day"):
            given["all_day"] = name == "--all-day"
        elif name in ("--free", "--no-free"):
            given["free"] = name == "--free"
        elif name.startswith("--"):
            given[name[2:].replace("-", "_")] = rest.pop(0)
        else:
            given["on"] = name
    ok(s.dispatch(f"schedule.{words[0].replace('-', '_')}", **given))


@pytest.fixture
def loans(bring) -> str:
    """The series on Thursdays, from 24 December to 28 January."""
    return bring(series())["added"][0]["id"]


def left_out(bring, *events: str, **given) -> str:
    report = bring(*events, **given)
    assert (report["added"], report["out"]) == ([], 1), report
    assert report["left_out"][0]["why"] in report["notes"]
    return report["left_out"][0]["why"]


def test_a_mailed_change_of_one_day_is_that_day_of_the_series_here(s, bring, loans):
    """It was added beside the series: the meeting stood at both hours."""
    before = everything()
    said = (
        "is one day of “Weekly loans”, which is here: Thu 14 Jan 2027 is 13:00-13:45 in the file "
        f"and 14:30-15:15 here: toft schedule update {loans} --on 2027-01-14T14:30 --at 13:00"
    )
    assert left_out(bring, one_day(), dry_run=True) == said == left_out(bring, one_day())
    assert everything() == before
    call_in(s, said)
    assert when(s) == [
        "12-24 14:30", "12-31 14:30", "01-07 14:30", "01-14 13:00", "01-21 14:30", "01-28 14:30",
    ]  # fmt: skip
    assert left_out(bring, one_day()) == (
        "is one day of “Weekly loans”, which is here, and has Thu 14 Jan 2027 so already"
    )


@pytest.mark.parametrize(
    ("lines", "says", "flags", "then"),
    [
        (f"DTSTART;{CLOCK}:20270115T143000\nDURATION:PT45M",
         "Thu 14 Jan 2027 is Fri 15 Jan 2027 14:30-15:15 in the file and 14:30-15:15 here",
         "--day 2027-01-15", "Fri 15 Jan 2027 14:30-15:15"),
        (f"DTSTART;{CLOCK}:20270114T143000\nDURATION:PT1H30M", "14:30-16:00 in the file",
         '--length "1 h 30"', "Thu 14 Jan 2027 14:30-16:00"),
        ("DTSTART;TZID=America/New_York:20270113T200000\nDURATION:PT45M", "02:00-02:45 in the file",
         "--at 02:00", "Thu 14 Jan 2027 02:00-02:45"),
        (f"DTSTART;{CLOCK}:20270114T220000\nDURATION:PT9H", "22:00 to Fri 15 Jan 2027 07:00 in",
         '--at 22:00 --length "9 h"', "Thu 14 Jan 2027 22:00 to Fri 15 Jan 2027 07:00"),
        ("DTSTART;VALUE=DATE:20270115\nDTEND;VALUE=DATE:20270117",
         "Fri 15 Jan 2027 to Sat 16 Jan 2027 in the file",
         '--day 2027-01-15 --all-day --length "2 days"', "Fri 15 Jan 2027 to Sat 16 Jan 2027"),
        (f"DTSTART;{CLOCK}:20270114T170000", "17:00 in the file", "--kind deadline --at 17:00",
         "Thu 14 Jan 2027 17:00"),
    ],
)  # fmt: skip
def test_the_call_makes_that_day_what_the_file_has(s, bring, loans, lines, says, flags, then):
    of_day = one_day(f"RECURRENCE-ID:20270114T133000Z\n{lines}")
    why = left_out(bring, of_day)
    assert says in why and why.endswith(f"--on 2027-01-14T14:30 {flags}"), why
    call_in(s, why)
    (day,) = show(s, loans)["days"]
    assert day["when"] == then
    assert "so already" in left_out(bring, of_day)


def test_a_day_that_takes_no_time_in_the_file_is_told_with_the_call(s, bring, loans):
    same = f"RECURRENCE-ID;{CLOCK}:20270114T143000\nDTSTART;{CLOCK}:20270114T143000\nDURATION:PT45M"
    free = one_day(f"{same}\nTRANSP:TRANSPARENT")
    why = left_out(bring, free)
    assert why == (
        "is one day of “Weekly loans”, which is here: Thu 14 Jan 2027 takes no time in the file, "
        f"and does here: toft schedule update {loans} --on 2027-01-14T14:30 --free"
    )
    call_in(s, why)
    assert show(s, loans, on="2027-01-14T14:30")["free"] and "so already" in left_out(bring, free)
    why = left_out(bring, one_day(same))
    assert "takes its time in the file, and none here: " in why and why.endswith("--no-free")
    call_in(s, why)
    assert "so already" in left_out(bring, one_day(same))
    moved = left_out(bring, one_day(f"{CHANGED}\nTRANSP:TRANSPARENT"))
    assert moved.endswith("--at 13:00 --free")


NEAR_MIDNIGHT = pytest.mark.parametrize(
    ("zone", "at", "by_utc", "here"),
    [
        ("Asia/Bangkok", "003000", "20270113T173000Z", "2027-01-13 18:30"),
        ("America/New_York", "233000", "20270115T043000Z", "2027-01-15 05:30"),
    ],
)


def near_midnight(zone: str, at: str) -> str:
    """A series of each day, on whose 14 January UTC has another date than its own zone."""
    begins = f"DTSTART;TZID={zone}:20270111T{at}\nDURATION:PT15M"
    return series(f"{begins}\nRRULE:FREQ=DAILY;COUNT=7")


@NEAR_MIDNIGHT
def test_a_day_near_midnight_is_the_one_by_the_clock_of_its_series(
    s, bring, zone, at, by_utc, here
):
    """By UTC's date it was the day before or after, which the series has too."""
    id_ = bring(near_midnight(zone, at))["added"][0]["id"]
    was = [f"{one['day']} {one['at']}" for one in listed(s, MANY)]
    assert here in was and len(was) == 7
    of_day = one_day(f"RECURRENCE-ID:{by_utc}\nDTSTART:20270114T120000Z\nDURATION:PT15M")
    why = left_out(bring, of_day)
    assert f"--on 2027-01-14T{at[:2]}:{at[2:4]} " in why, why
    call_in(s, why)
    now = [f"{one['day']} {one['at']}" for one in listed(s, MANY)]
    assert sorted(now) == sorted({*was, "2027-01-14 13:00"} - {here})
    assert [one["on"] for one in show(s, id_)["days"]] == [f"2027-01-14T{at[:2]}:{at[2:4]}"]


@NEAR_MIDNIGHT
def test_a_series_after_its_day_near_midnight_is_without_that_day(s, bring, zone, at, by_utc, here):
    bring(one_day(f"RECURRENCE-ID:{by_utc}\nDTSTART:20270114T120000Z\nDURATION:PT15M"))
    bring(near_midnight(zone, at))
    now = [f"{one['day']} {one['at']}" for one in listed(s, MANY)]
    assert len(now) == 7 and "2027-01-14 13:00" in now and here not in now


def test_whole_days_of_a_series_become_a_time(s, bring):
    whole = "DTSTART;VALUE=DATE:20261224\nRRULE:FREQ=WEEKLY"
    id_ = bring(series(whole))["added"][0]["id"]
    of_day = "RECURRENCE-ID;VALUE=DATE:20261231\nDTSTART:20261231T090000Z\nDURATION:PT1H"
    why = left_out(bring, one_day(of_day))
    assert why.endswith(f'{id_} --on 2026-12-31 --no-all-day --at 10:00 --length "1 h"')
    call_in(s, why)
    assert "so already" in left_out(bring, one_day(of_day))


def test_what_else_the_file_has_of_that_day_is_said_without_its_words_in_a_call(bring, loans):
    text = "DESCRIPTION:https://meet.example/other"
    title = 'Loans"; echo $HOME'
    why = left_out(bring, one_day(f"{CHANGED}\n{text}", title=title))
    call, others = why.split(" --at 13:00")
    assert others == (f"; the file calls it “{title}”; the file has another address to join it at")
    assert "echo" not in call


def test_a_day_that_was_cancelled_is_told_with_the_call_that_removes_it(s, bring, loans):
    """`Canceled` was left out as cancelled, and the meeting stood here as before."""
    off = f"RECURRENCE-ID:20270121T133000Z\nDTSTART;{CLOCK}:20270121T143000\nSTATUS:CANCELLED"
    by_mail = off.replace("\nSTATUS:CANCELLED", "")
    for given in ({"lines": off}, {"lines": by_mail, "head": "METHOD:CANCEL"}):
        head = given.get("head", "")
        why = left_out(bring, one_day(given["lines"], title="Canceled: Weekly loans"), head=head)
        assert why == (
            "is one day of “Weekly loans”, which is here: Thu 21 Jan 2027 is cancelled in the "
            f"file, and still here: toft schedule remove {loans} --on 2027-01-21T14:30"
        )
    call_in(s, why)
    assert "01-21 14:30" not in when(s) and len(when(s)) == 5
    assert left_out(bring, one_day(off)).endswith(
        "Thu 21 Jan 2027 is cancelled in the file, and was removed here too"
    )


def test_a_day_that_was_removed_here_is_told_with_the_call_that_brings_it_back(s, bring, loans):
    remove(s, loans, on="2027-01-14")
    why = left_out(bring, one_day())
    assert why.endswith(
        "Thu 14 Jan 2027 is 13:00-13:45 in the file, and was removed here: toft schedule "
        f"put-back {loans} 2027-01-14T14:30 brings it back"
    )
    call_in(s, why)
    assert "14:30-15:15 here" in left_out(bring, one_day())


def test_a_day_that_was_changed_here_is_told_as_it_is_now(s, bring, loans):
    update(s, loans, on="2027-01-14", day="2027-01-13", at="10:00")
    why = left_out(bring, one_day())
    assert (
        "Thu 14 Jan 2027 is 13:00-13:45 in the file and Wed 13 Jan 2027 10:00-10:45 here"
    ) in why
    call_in(s, why)
    assert "01-14 13:00" in when(s) and "01-13 10:00" not in when(s)


def test_a_series_that_is_not_on_that_day_says_so(s, bring, loans):
    update(s, loans, on="2026-12-24", every=True, day="fri")
    why = left_out(bring, one_day())
    assert why.startswith("is one day of “Weekly loans”, which is here, and not on Thu 14 Jan 2027")
    assert why.endswith('toft schedule create TITLE --day 2027-01-14 --at 13:00 --length "45 min"')
    off = one_day(f"{CHANGED}\nSTATUS:CANCELLED")
    assert left_out(bring, off).endswith("which is here, and not on Thu 14 Jan 2027")


def test_a_series_that_was_removed_here_keeps_its_days_away(s, bring, loans):
    remove(s, loans, every=True)
    assert left_out(bring, one_day()) == (
        "is one day of “Weekly loans”, which you removed here: toft artifacts set-status "
        f"{loans} active brings it back"
    )


def test_a_day_that_can_t_be_kept_says_of_which_series_it_is(bring, loans):
    why = left_out(bring, one_day("RECURRENCE-ID:20270114T133000Z\nLOCATION:x"))
    assert why == "is one day of “Weekly loans”, which is here, and has no start time"
    ahead = CHANGED.replace("RECURRENCE-ID;", "RECURRENCE-ID;RANGE=THISANDFUTURE;")
    assert "from one of its days on, and not that day alone" in left_out(bring, one_day(ahead))


@pytest.mark.parametrize("uid", ["loans", "0" * 230])
@pytest.mark.parametrize(
    "by", ["RECURRENCE-ID:20270114T133000Z", f"RECURRENCE-ID;{CLOCK}:20270114T143000"]
)
def test_the_whole_calendar_after_one_day_of_it_has_that_day_once(s, bring, uid, by):
    """It stood there twice, at the same hour or at both."""
    lines = CHANGED.replace(CHANGED.split("\n")[0], by)
    (alone,) = bring(one_day(lines, uid=uid))["added"]
    assert "the file has only this day" in alone["notes"][0]
    report = bring(series(uid=uid), one_day(uid=uid), dry_run=True)
    (line,) = bring(series(uid=uid), one_day(uid=uid))["added"]
    assert (
        report["added"][0]["notes"]
        == line["notes"]
        == ["Thu 14 Jan 2027 is here by itself, so the series is without that day"]
    )
    assert when(s).count("01-14 13:00") == 1 and len(when(s)) == 6
    again = bring(series(uid=uid), one_day(uid=uid))
    assert (again["new"], [one["differs"] for one in again["here"]]) == (0, [False])


@pytest.mark.parametrize(
    ("more", "said"),
    [
        ("", ", and the file has it Thu 14 Jan 2027 14:30-15:15"),
        ("EXDATE:20270114T133000Z", ", and it is cancelled in the file: toft schedule remove {} "
         "takes it away"),
    ],
)  # fmt: skip
def test_what_the_calendar_has_of_a_day_that_is_here_by_itself_is_told(s, bring, more, said):
    id_ = bring(one_day())["added"][0]["id"]
    (line,) = bring(series(f"{SERIES}\n{more}".strip()))["added"]
    assert line["notes"] == [
        "Thu 14 Jan 2027 is here by itself, so the series is without that day" + said.format(id_)
    ]
    assert "01-14 13:00" in when(s) and "01-14 14:30" not in when(s)


def test_a_day_that_was_removed_here_by_itself_stays_away_from_its_series(s, bring):
    remove(s, bring(one_day())["added"][0]["id"])
    (line,) = bring(series())["added"]
    assert line["notes"] == ["you removed Thu 14 Jan 2027 here, so the series is without that day"]
    assert len(when(s)) == 5


def test_a_series_that_has_no_other_day_is_left_out(bring):
    bring(one_day())
    once = SERIES.replace("20261224", "20270114").replace("UNTIL=20270128T133000Z", "COUNT=1")
    assert "has no day but Thu 14 Jan 2027, which is here by itself" in left_out(
        bring, series(once)
    )


def test_the_name_of_one_day_is_the_same_however_the_file_writes_it(bring):
    bring(one_day())
    by_utc = CHANGED.replace(
        f"RECURRENCE-ID;{CLOCK}:20270114T143000", "RECURRENCE-ID:20270114T133000Z"
    )
    assert bring(one_day(by_utc))["already"] == 1
    assert rows("SELECT count(*) FROM entries") == [(1,)]
