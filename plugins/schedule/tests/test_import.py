"""schedule.import: a calendar file's events become entries, or the answer says why not."""

from __future__ import annotations

import re
from contextlib import contextmanager
from time import perf_counter
from typing import Any

import pytest

from toft.core.repeats import Repeat
from toft.core.scoped_paths import OutsidePath
from toft.testing import act_before, inline_session
from toft_schedule.catalog import ScheduleCatalog
from toft_schedule.configs import ScheduleConfig
from toft_schedule.entries import Entries
from toft_schedule.file_clocks import FileClock
from toft_schedule.zones import WINDOWS

from .conftest import (
    MODULES,
    everything,
    listed,
    new,
    ok,
    refused,
    remove,
    rows,
    seen,
    show,
    undo,
    update,
)
from .files import CUSTOM, OSLO, calendar, event, saved

DAY = "DTSTART;TZID=Europe/Oslo:20261224T143000\nDTEND;TZID=Europe/Oslo:20261224T151500"


def one(bring, lines: str, **given: Any) -> dict[str, Any]:
    """The line of the only event, which is added."""
    report = bring(event(lines), **given)
    assert (report["left_out"], report["new"]) == ([], 1), report
    return report["added"][0]


def why(bring, lines: str, **given: Any) -> str:
    """Why the only event is left out."""
    report = bring(event(lines), **given)
    assert (report["added"], report["out"]) == ([], 1), report
    return report["left_out"][0]["why"]


# -- an event ------------------------------------------------------------------------------------


def test_an_invitation_becomes_an_entry(s, bring):
    text = f"""{DAY}
DESCRIPTION:Bring the list\\, please.\\nJoin: https://meet.example/abc?pwd=x1
LOCATION:Room 4
ORGANIZER;CN=Anna:mailto:anna@a.example
ATTENDEE;CN=Bo:mailto:bo@a.example
ATTENDEE;CN=Cam:mailto:cam@a.example
BEGIN:VALARM
TRIGGER:-PT15M
ACTION:DISPLAY
END:VALARM"""
    report = bring(event(text))
    line = report["added"][0]
    assert (line["title"], line["kind"], line["when"]) == (
        "Grants review", "meeting", "Thu 24 Dec 14:30-15:15",
    )  # fmt: skip
    assert report["not_kept"] == "1 alarm and 2 guests"
    assert seen(s) == ["2026-12-24 14:30-15:15 Grants review"]
    shown = show(s, line["id"])
    assert shown["description"] == (
        "Where: Room 4\n\nBring the list, please.\nJoin: https://meet.example/abc?pwd=x1"
    )
    assert shown["join"] == "https://meet.example/abc?pwd=x1" and shown["imported"]


def test_a_dry_run_says_what_it_would_add_and_adds_nothing(s, bring):
    dry = bring(event(DAY), dry_run=True)
    assert dry["dry_run"] and dry["added"][0]["when"] == "Thu 24 Dec 14:30-15:15"
    assert "undo" not in dry and dry["added"][0]["id"] is None
    assert listed(s) == [] and ok(s.dispatch("artifacts.find", status="all"))["artifacts"] == []
    real = bring(event(DAY))
    assert [{**line, "id": None} for line in real["added"]] == dry["added"]


def test_an_import_is_undone_whole(s, bring):
    new(s, "Its own")
    before = everything()
    report = bring(event(DAY), event(f"{DAY}\nRRULE:FREQ=WEEKLY", uid="two", title="Two"))
    assert len(listed(s)) == 3
    undo(s, report)
    assert everything() == before


@pytest.mark.parametrize(
    ("lines", "when", "kind"),
    [
        ("DTSTART;VALUE=DATE:20261224", "Thu 24 Dec, all day", "time_block"),
        ("DTSTART;VALUE=DATE:20261224\nDTEND;VALUE=DATE:20261224", "Thu 24 Dec, all day",
         "time_block"),
        ("DTSTART;VALUE=DATE:20261224\nDTEND;VALUE=DATE:20261227", "Thu 24 Dec to Sat 26 Dec",
         "time_block"),
        ("DTSTART;VALUE=DATE:20261224\nDURATION:P2D", "Thu 24 Dec to Fri 25 Dec", "time_block"),
        ("DTSTART:20261224T133000Z\nDTEND:20261224T140000Z", "Thu 24 Dec 14:30-15:00", "meeting"),
        ("DTSTART:20261224T133000Z", "Thu 24 Dec 14:30", "deadline"),
        ("DTSTART:20261224T133000Z\nDURATION:PT1H30M", "Thu 24 Dec 14:30-16:00", "meeting"),
        ("DTSTART:20261224T225900Z\nDTEND:20261224T225959Z", "Thu 24 Dec 23:59-00:00", "meeting"),
        # a flight: each end by the clock of its own place
        ("DTSTART;TZID=Europe/Oslo:20261224T100000\nDTEND;TZID=America/New_York:20261224T123000",
         "Thu 24 Dec 10:00-18:30", "meeting"),
        ("DTSTART;TZID=America/New_York:20261224T090000\nDURATION:PT1H", "Thu 24 Dec 15:00-16:00",
         "meeting"),
        # Outlook's names, and those of a program that puts its own before IANA's
        ('DTSTART;TZID="Eastern Standard Time":20261224T090000\nDURATION:PT1H',
         "Thu 24 Dec 15:00-16:00", "meeting"),
        ("DTSTART;TZID=/made.example/20210210_1/Asia/Tokyo:20261224T090000\nDURATION:PT1H",
         "Thu 24 Dec 01:00-02:00", "meeting"),
        # a clock only the file describes: New York's, by its rules
        ("DTSTART;TZID=Customized Time Zone:20261224T090000\nDURATION:PT1H",
         "Thu 24 Dec 15:00-16:00", "meeting"),
        ("DTSTART;TZID=Customized Time Zone:20270320T090000\nDURATION:PT1H",
         "Sat 20 Mar 2027 14:00-15:00", "meeting"),
        # Exchange's whole days
        ("DTSTART;TZID=Europe/Oslo:20261224T000000\nDTEND;TZID=Europe/Oslo:20261226T000000\n"
         "X-MICROSOFT-CDO-ALLDAYEVENT:TRUE", "Thu 24 Dec to Fri 25 Dec", "time_block"),
        ("DTSTART;TZID=Europe/Oslo:20261224T000000\nDTEND;TZID=Europe/Oslo:20261224T120000\n"
         "X-MICROSOFT-CDO-ALLDAYEVENT:TRUE", "Thu 24 Dec 00:00-12:00", "meeting"),
    ],
)  # fmt: skip
def test_when_an_event_is(bring, lines, when, kind):
    line = one(bring, lines)
    assert (line["when"], line["kind"], line["notes"]) == (when, kind, [])


@pytest.mark.parametrize(
    ("lines", "head", "when", "note"),
    [
        ("DTSTART:20261224T100000", "", "Thu 24 Dec 10:00", "taken as this computer's"),
        ("DTSTART:20261224T100000", "X-WR-TIMEZONE:America/New_York", "Thu 24 Dec 16:00",
         "that of its calendar, America/New_York"),
        ("DTSTART:20261224T100000", "X-WR-TIMEZONE:Nowhere", "Thu 24 Dec 10:00", "this computer's"),
        # a day is until the same time, and 24 hours are not, where the clocks change
        ("DTSTART;TZID=Europe/Oslo:20270327T120000\nDURATION:P1D", "",
         "Sat 27 Mar 2027 12:00 to Sun 28 Mar 2027 12:00", "ends at 12:00"),
        ("DTSTART;TZID=Europe/Oslo:20270327T120000\nDURATION:PT24H", "",
         "Sat 27 Mar 2027 12:00 to Sun 28 Mar 2027 13:00", "ends at 13:00"),
        ("DTSTART;TZID=Europe/Oslo:20270328T023000\nDURATION:PT1H", "",
         "Sun 28 Mar 2027 03:30-04:30", "go forward"),
        ("DTSTART;TZID=Europe/Oslo:20271031T023000\nDURATION:PT15M", "",
         "Sun 31 Oct 2027 02:30-02:45", "comes twice"),
        # the same hour by UTC is the second of the two, for certain
        ("DTSTART:20271031T013000Z\nDURATION:PT15M", "", "Sun 31 Oct 2027 02:30-02:45", "second"),
        (f"{DAY}\nSTATUS:TENTATIVE", "", "Thu 24 Dec 14:30-15:15", "tentative"),
    ],
)  # fmt: skip
def test_what_there_is_to_say_of_it(bring, lines, head, when, note):
    line = one(bring, lines, head=head)
    assert line["when"] == when
    assert note in " ".join(line["notes"]), line["notes"]


def test_a_clock_that_the_file_turns_on_other_days_than_the_zone_is_told(s, tmp_path):
    """The name wins, as the place is what is meant; but nobody is left to guess."""
    odd = OSLO.replace("BYMONTH=3", "BYMONTH=4")
    text = calendar(odd, event("DTSTART;TZID=Europe/Oslo:20270401T100000"))
    line = s.dispatch("schedule.import", file=saved(tmp_path, text)).report["added"][0]
    assert line["when"] == "Thu 1 Apr 2027 10:00"
    assert "by that it is at 11:00: toft goes by Europe/Oslo" in line["notes"][0]


@pytest.mark.parametrize(
    ("lines", "says"),
    [
        ("LOCATION:Room 4", "no start time"),
        ("DTSTART:20261340T100000Z", "can't be read"),
        ("DTSTART;VALUE=DATE:20261340", "can't be read"),
        ("DTSTART:tomorrow", "can't be read"),
        ("DTSTART:20261224T100000Z\nDTEND:20261224T090000Z", "ends before it begins"),
        ("DTSTART:20261224T100000Z\nDURATION:-PT1H", "ends before it begins"),
        ("DTSTART:20261224T100000Z\nDTSTART:20261225T100000Z", "starts"),
        ("DTSTART:20261224T100000Z\nDURATION:1 hour", "length that can't be read"),
        ("DTSTART:20261224T100000Z\nDTEND;VALUE=DATE:20261225", "without one"),
        ("DTSTART;TZID=Moon Base:20261224T100000", "“Moon Base”"),
        ("DTSTART;TZID=Europe/Oslo 20261224T100000", "no start time"),
        (f"{DAY}\nRRULE FREQ=WEEKLY", "a line RRULE"),
        (
            f"{DAY}\nRDATE:20261231T133000Z",
            "is on more days, which the file names one by one; toft repeats only by a rule",
        ),
        (f"{DAY}\nEXRULE:FREQ=WEEKLY", "doesn't fall on"),
        (f"{DAY}\nRRULE:FREQ=DAILY\nRRULE:FREQ=WEEKLY", "several"),
        (f"{DAY}\nSTATUS:CANCELLED", "is cancelled in the file"),
        ("DTSTART:18261224T100000Z", "outside the years 1900 to 2999"),
        (f"{DAY}\nRRULE:FREQ=WEEKLY\nEXDATE:99991231T235959Z", "outside the years 1900 to 2999"),
        ("DTSTART;VALUE=DATE:20261224\nDTEND;VALUE=DATE:20290101", "longer than 366 days"),
    ],
)
def test_an_event_that_can_t_be_told_for_certain_is_left_out_with_the_reason(bring, lines, says):
    assert says in why(bring, lines)


@pytest.mark.parametrize(
    ("method", "says"),
    [("CANCEL", "cancelled"), ("REPLY", "a guest's answer"), ("COUNTER", "another time")],
)
def test_a_message_that_is_no_invitation_is_left_out(bring, method, says):
    assert says in why(bring, DAY, head=f"METHOD:{method}")


def test_what_is_no_event_is_named(bring):
    task = "BEGIN:VTODO\nUID:t\nSUMMARY:Write it\nDUE:20261224T120000Z\nEND:VTODO"
    report = bring(event(DAY), task)
    assert [(line["title"], line["why"]) for line in report["left_out"]] == [
        ("Write it", "is a task, and no event")
    ]


@pytest.mark.parametrize(
    ("title", "kept", "note"),
    [
        (None, "No title", None),
        ("", "No title", None),
        ("  Two \\n lines  ", "Two lines", None),
        ("personal:@Mine", "Mine", None),
        ("x" * 300, "x" * 199 + "…", "its title was cut"),
        ("password=Hunter22secret", "No title", "password"),
        ("\u202eevil\u200e da\u200ey\u2069", "evil day", None),
    ],
)
def test_a_title_is_made_one(s, bring, title, kept, note):
    line = bring(event(DAY, title=title))["added"][0]
    assert line["title"] == kept and (note or "") in "".join(line["notes"])


@pytest.mark.parametrize(
    ("lines", "text", "note"),
    [
        ("URL:https://a.example/event/1", "https://a.example/event/1", None),
        ("X-GOOGLE-CONFERENCE:https://meet.example/a\nDESCRIPTION:See https://a.example",
         "https://meet.example/a\n\nSee https://a.example", None),
        ("DESCRIPTION:password=Hunter22secret at https://a.example/x", "https://a.example/x",
         "password"),
        ("DESCRIPTION:password=Hunter22secret", "", "password"),
        ("DESCRIPTION:First\nand a line that is none", "First", "can't be read"),
        ("DESCRIPTION:" + "x" * 100_001, "x" * 100_000, "cut"),
        # marks that no one sees, and that turn the text around; an ending and a word keep theirs
        ("DESCRIPTION:One\x07 \u202etwo\u2069\\n\tthree\u2028\u061cfour",
         "One two\n\tthree\nfour", None),
        ("DESCRIPTION:\ufeff\u0646\u200c\u0627\u200d", "\u0646\u200c\u0627\u200d", None),
        ("LOCATION:Room\u200f 4\u202e\x1b[31m\x85B", "Where: Room 4[31m B", None),
        ("DESCRIPTION:pass\u200eword=Hunter22secret", "", "password"),
    ],
)  # fmt: skip
def test_what_it_says_is_kept(s, bring, lines, text, note):
    line = one(bring, f"{DAY}\n{lines}")
    assert show(s, line["id"])["description"] == text
    assert (note or "") in "".join(line["notes"])
    assert "Hunter22" not in str(rows("SELECT * FROM entries"))


# -- a series ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rule", "says"),
    [
        ("FREQ=WEEKLY", "every Thu"),
        ("FREQ=WEEKLY;INTERVAL=1;WKST=SU;BYDAY=TH", "every Thu"),
        ("freq=weekly;byday=mo,th;count=5", "every Mon, Thu, 5 times"),
        ("FREQ=DAILY;BYDAY=MO,TU,WE,TH,FR", "every weekday"),
        ("FREQ=DAILY;BYHOUR=14;BYMINUTE=30;BYSECOND=0", "every day"),
        ("FREQ=MONTHLY", "every month on the 24th"),
        ("FREQ=MONTHLY;BYMONTHDAY=24", "every month on the 24th"),
        ("FREQ=YEARLY;BYMONTH=12", "every year on 24 Dec"),
        ("FREQ=YEARLY", "every year on 24 Dec"),
        ("FREQ=WEEKLY;UNTIL=20270107T133000Z", "every Thu until 7 Jan 2027"),
        ("FREQ=WEEKLY;UNTIL=20270107T132959Z", "every Thu until 6 Jan 2027"),
        ("FREQ=WEEKLY;UNTIL=20270106", "every Thu until 6 Jan 2027"),
        ("FREQ=WEEKLY;UNTIL=20270107T143000", "every Thu until 7 Jan 2027"),
        ("FREQ=WEEKLY;UNTIL=99991231T235959Z", "every Thu"),
        ("FREQ=WEEKLY;UNTIL=99991231", "every Thu"),
    ],
)
def test_a_rule_toft_has(bring, rule, says):
    line = one(bring, f"{DAY}\nRRULE:{rule}")
    assert (line["repeats"], line["notes"]) == (says, [])


@pytest.mark.parametrize(
    ("rule", "says"),
    [
        ("FREQ=WEEKLY;INTERVAL=2", "every second week"),
        ("FREQ=MONTHLY;BYDAY=4TH", "on the 4th Thu of the month; toft repeats a month by its date"),
        ("FREQ=MONTHLY;BYDAY=-1TH", "on the last Thu of the month"),
        ("FREQ=MONTHLY;BYDAY=-3TH", "on the 3rd last Thu of the month"),
        ("FREQ=MONTHLY;BYDAY=TH", "on weekdays of a month; toft repeats a month by its date"),
        (
            "FREQ=MONTHLY;BYDAY=TH;BYSETPOS=4",
            "on the 4th Thu of the month; toft repeats a month by",
        ),
        (
            "FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1",
            "on the last of Mon, Tue, Wed, Thu and Fri of the month; toft repeats a month by",
        ),
        ("FREQ=MONTHLY;BYDAY=TH;BYSETPOS=1,3", "on some of the days that its rule names"),
        ("FREQ=WEEKLY;BYDAY=MO,TH;BYSETPOS=2", "on some of the days that its rule names"),
        ("FREQ=MONTHLY;BYDAY=2MO,3TU;BYSETPOS=1", "on some of the days that its rule names"),
        ("FREQ=YEARLY;BYWEEKNO=20;BYDAY=MO", "in weeks known by their number"),
        ("FREQ=YEARLY;BYYEARDAY=359", "on days known by their number in the year"),
        ("FREQ=YEARLY;BYDAY=4TH;BYMONTH=12", "on the 4th Thu of the month; toft repeats a year by"),
        ("FREQ=YEARLY;BYDAY=21MO", "on the 21st Mon of the year"),
        ("FREQ=MONTHLY;BYMONTHDAY=1,24", "several days of a month"),
        ("FREQ=MONTHLY;BYMONTHDAY=-2", "end of the month"),
        ("FREQ=YEARLY;BYMONTH=6,12", "several months"),
        ("FREQ=YEARLY;BYMONTHDAY=24", "every year on a day of each month"),
        ("FREQ=YEARLY;BYDAY=20MO", "of the year"),
        ("FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=31", "falls on no day"),
        ("FREQ=WEEKLY;BYMONTH=12", "in some months only; toft repeats in every one"),
        ("FREQ=WEEKLY;BYDAY=TH;BYMONTH=12", "in some months only"),
        ("FREQ=MONTHLY;BYMONTH=12;BYMONTHDAY=24", "in some months only"),
        ("FREQ=DAILY;BYMONTHDAY=24", "on some days of the month only"),
        ("FREQ=HOURLY", "repeats by the hour"),
        ("FREQ=DAILY;BYHOUR=9,14", "several times of a day"),
        ("FREQ=DAILY;COUNT=2;UNTIL=20270101", "ends twice"),
        ("FREQ=DAILY;COUNT=0", "can't be read"),
        ("FREQ=DAILY;UNTIL=tomorrow", "can't be read"),
        ("FREQ=DAILY;INTERVAL=0", "can't be read"),
        ("FREQ=DAILY;FREQ=WEEKLY", "can't be read"),
        ("FREQ=DAILY;X-MADE-UP=1", "has a repeat rule with a part that toft doesn't know"),
        ("COUNT=3", "doesn't say how often"),
        ("FREQ=WEEKLY;UNTIL=20261201", "ends before it begins"),
        ("FREQ=WEEKLY;BYDAY=TU;COUNT=3", "begins on a day that its repeat rule doesn't fall on"),
    ],
)
def test_a_rule_toft_has_not_got_is_left_out_and_never_read_almost_right(bring, rule, says):
    reason = why(bring, f"{DAY}\nRRULE:{rule}")
    assert says in reason
    assert not re.search("BY[A-Z]|X-", reason)  # the file's words tell its owner nothing


def test_a_rule_that_ends_on_a_day_and_gives_no_time_is_told(s, bring):
    """Some programs mean that day too, and others the midnight it begins with."""
    line = one(bring, f"{DAY}\nRRULE:FREQ=WEEKLY;UNTIL=20270107")
    assert "ends on Thu 7 Jan 2027 and gives no time" in line["notes"][0]
    assert [one["day"][5:] for one in listed(s, "2026-12-21..2027-02-01")] == [
        "12-24", "12-31", "01-07",
    ]  # fmt: skip


def test_the_first_day_of_a_series_that_is_none_of_its_rule_s_is_told(s, bring):
    line = one(bring, f"{DAY}\nRRULE:FREQ=WEEKLY;BYDAY=TU")
    assert "none of its rule's" in line["notes"][0]
    assert [one["day"][5:] for one in listed(s, "2026-12-21..2027-01-10")] == [
        "12-24", "12-29", "01-05",
    ]  # fmt: skip


def test_a_series_goes_by_its_own_clock(s, bring):
    text = "DTSTART;TZID=America/New_York:20270301T100000\nDURATION:PT1H\nRRULE:FREQ=WEEKLY"
    line = one(bring, text)
    assert (line["clock"], line["clock_at"]) == ("America/New_York", "10:00")
    assert [one["at"] for one in listed(s, "2027-03-08..2027-04-04")] == [
        "16:00", "15:00", "15:00", "16:00",
    ]  # fmt: skip


def test_a_series_by_utc_moves_here_when_the_clocks_change_and_says_so(s, bring):
    line = one(bring, "DTSTART:20270322T090000Z\nDURATION:PT1H\nRRULE:FREQ=WEEKLY")
    assert "by UTC" in line["notes"][0] and line["clock"] == "UTC"
    assert [one["at"] for one in listed(s, "2027-03-22..2027-03-30")] == ["10:00", "11:00"]


def test_a_series_by_utc_says_nothing_of_the_clocks_where_they_never_change(bring, clock):
    clock.travel("Asia/Bangkok")
    line = one(bring, "DTSTART:20270322T090000Z\nDURATION:PT1H\nRRULE:FREQ=WEEKLY")
    assert (line["at"], line["clock"], line["notes"]) == ("16:00", "UTC", [])


def test_a_series_by_a_clock_only_the_file_describes(s, bring, tmp_path):
    text = "DTSTART;TZID=Customized Time Zone:20270301T100000\nDURATION:PT1H\nRRULE:FREQ=WEEKLY"
    line = one(bring, text)
    assert line["clock_at"] == "10:00" and "Customized Time Zone" in line["notes"][0]
    assert [one["at"] for one in listed(s, "2027-03-08..2027-04-04")] == [
        "16:00", "15:00", "15:00", "16:00",
    ]  # fmt: skip
    # one that no place on earth has
    odd = CUSTOM.replace("BYDAY=2SU;BYMONTH=3", "BYDAY=2SU;BYMONTH=5")
    file = saved(tmp_path, calendar(odd, event(text, uid="odd")))
    (left,) = s.dispatch("schedule.import", file=file).report["left_out"]
    assert "no time zone this computer knows has the same time" in left["why"]


def its_own_clock(name: str, turned: str) -> tuple[str, str]:
    """A clock that only the file has, and a series by it."""
    lines = f"DTSTART;TZID={name}:20261224T143000\nDURATION:PT45M\nRRULE:FREQ=WEEKLY"
    return f"BEGIN:VTIMEZONE\nTZID:{name}\n{turned}\nEND:VTIMEZONE", event(lines, uid=name)


def test_many_clocks_of_a_file_s_own_are_not_each_held_against_every_zone(bring, monkeypatch):
    """2,000 of them, half a megabyte, took 37 seconds."""
    calls = []
    was = FileClock.like
    monkeypatch.setattr(FileClock, "like", lambda *of: calls.append(of) or was(*of))
    turned = (
        "BEGIN:STANDARD\nDTSTART:19700101T000000\nTZOFFSETFROM:+01{0:02}\nTZOFFSETTO:+01{0:02}\n"
        "END:STANDARD"
    )
    parts = [its_own_clock(f"M{at}", turned.format(at)) for at in range(1, 41)]
    report = bring(*(clock for clock, _ in parts), *(series for _, series in parts))
    assert (report["new"], report["out"]) == (0, 40)
    assert "no time zone this computer knows has the same time" in report["left_out"][0]["why"]
    assert len(calls) <= 80


FROM_1601 = """BEGIN:STANDARD
DTSTART:16010101T020000
TZOFFSETFROM:-0400
TZOFFSETTO:-0500
RRULE:FREQ=YEARLY;BYDAY=1SU;BYMONTH=11
END:STANDARD"""


def test_a_file_that_turns_its_clocks_more_often_than_any_calendar_is_told_why(bring):
    """1,000 lines of 600 years each, a tenth of a megabyte, took 23 seconds."""
    mad, by_it = its_own_clock("Mad", "\n".join([FROM_1601] * 1000))
    report = bring(mad, by_it, event(DAY, uid="other"))
    assert report["left_out"][0]["why"] == (
        "has its start by the clock “Mad”, which isn't read: the file turns its clocks more than "
        "200,000 times, and no calendar does"
    )
    assert report["new"] == 1
    dated = FROM_1601.replace("RRULE:FREQ=YEARLY;BYDAY=1SU;BYMONTH=11", "RDATE:" + ",".join(
        ["19700101T020000"] * 200_001))  # fmt: skip
    assert "isn't read" in bring(*its_own_clock("Mad", dated))["left_out"][0]["why"]


def test_the_turns_of_all_the_calendars_of_a_file_count_together(s, tmp_path):
    text = "".join(calendar(*its_own_clock(f"C{at}", "\n".join([FROM_1601] * 200)))
                   for at in range(3))  # fmt: skip
    report = s.dispatch("schedule.import", file=saved(tmp_path, text), dry_run=True).report
    assert (report["new"], report["out"]) == (1, 2)


def test_a_clock_the_file_describes_is_this_computer_s_where_it_keeps_its_time(clock, bring):
    """Half of Europe has the same time: its owner knows the one the computer is set to."""
    clock.travel("Europe/Copenhagen")
    lines = "DTSTART;TZID=Ours:20261224T143000\nDURATION:PT45M\nRRULE:FREQ=WEEKLY"
    report = bring(OSLO.replace("Europe/Oslo", "Ours"), event(lines))
    assert "keeps the time of Europe/Copenhagen" in report["added"][0]["notes"][0]


@pytest.mark.parametrize("turned", ["BYMONTH=4;BYDAY=1SU", "BYMONTH=3;BYDAY=4SU"])
def test_a_clock_turned_a_week_beside_every_zone_s_is_none_of_theirs(bring, turned):
    """It has their time in the middle of each month, and not in the week between."""
    ours = OSLO.replace("Europe/Oslo", "Ours").replace("BYMONTH=3;BYDAY=-1SU", turned)
    assert turned in ours
    lines = "DTSTART;TZID=Ours:20261224T143000\nDURATION:PT45M\nRRULE:FREQ=WEEKLY"
    assert "no time zone this computer knows" in bring(ours, event(lines))["left_out"][0]["why"]


@pytest.mark.parametrize("day", ["-5SU", "5SU", "-7SU"])
def test_a_clock_turned_on_a_fifth_sunday_of_a_month_with_four_is_not_read(bring, day):
    """It was turned on the first one then."""
    odd = CUSTOM.replace("BYDAY=2SU;BYMONTH=3", f"BYDAY={day};BYMONTH=2")
    line = "DTSTART;TZID=Customized Time Zone:20270301T100000\nDURATION:PT1H"
    assert "the file doesn't describe" in bring(odd, event(line))["left_out"][0]["why"]


def test_a_clock_that_is_turned_before_there_are_years_is_not_read(bring):
    odd = CUSTOM.replace("DTSTART:16010101T020000", "DTSTART:00010101T000000")
    odd = re.sub(r"TZOFFSETFROM:-0[45]00", "TZOFFSETFROM:+0500", odd)
    line = "DTSTART;TZID=Customized Time Zone:20270301T100000\nDURATION:PT1H"
    assert "the file doesn't describe" in bring(odd, event(line))["left_out"][0]["why"]


def test_a_clock_for_every_zone_that_windows_has_is_read(bring):
    """As Exchange writes them: from 1601 on, with summer time."""
    parts = [CUSTOM.replace("Customized Time Zone", f"Zone {at}") for at in range(len(WINDOWS))]
    line = "DTSTART;TZID=Zone {}:20270301T100000\nDURATION:PT1H\nRRULE:FREQ=WEEKLY"
    asked = [event(line.format(at), uid=str(at)) for at in (0, len(WINDOWS) - 1)]
    report = bring(*parts, *asked, dry_run=True)
    assert (report["new"], report["out"]) == (2, 0)


def test_what_a_file_brings_is_worked_out_before_the_catalog_is_held(s, bring, monkeypatch):
    """1,000 series that end after 9,999 times held it for 16 seconds: every other change of the
    level waited, or failed."""
    held: list[bool] = []
    transaction, last = ScheduleCatalog.transaction, Repeat.last

    @contextmanager
    def watched(self, *of: Any, **given: Any):
        with transaction(self, *of, **given) as it:
            held.append(True)
            try:
                yield it
            finally:
                held.clear()

    def of_a_rule(self, first):
        assert not held, "a rule's last day is worked out while the catalog is held"
        return last(self, first)

    monkeypatch.setattr(ScheduleCatalog, "transaction", watched)
    monkeypatch.setattr(Repeat, "last", of_a_rule)
    one(bring, f"{DAY}\nRRULE:FREQ=DAILY;COUNT=9999")
    assert rows("SELECT last FROM entries") == [("2054-05-09",)]


BUSY = "X-MICROSOFT-CDO-BUSYSTATUS"


@pytest.mark.parametrize(
    ("lines", "free"),
    [
        ("", False),
        ("TRANSP:OPAQUE", False),
        ("TRANSP:TRANSPARENT", True),  # Google's whole days
        ("transp:transparent", True),
        (f"TRANSP:TRANSPARENT\n{BUSY}:FREE", True),  # Outlook's
        (f"{BUSY}:FREE", True),
        (f"TRANSP:TRANSPARENT\n{BUSY}:WORKINGELSEWHERE", True),  # one works there
        (f"TRANSP:OPAQUE\n{BUSY}:OOF", False),
        (f"TRANSP:TRANSPARENT\n{BUSY}:BUSY", False),  # Outlook goes by its own word
        (f"TRANSP:TRANSPARENT\n{BUSY}:SOMETHING", True),
    ],
)
def test_what_the_file_marks_as_free_takes_no_time(s, bring, lines, free):
    line = one(bring, f"DTSTART;VALUE=DATE:20261224\n{lines}")
    assert (line["free"], show(s, line["id"])["free"]) == (free, free)
    days = ok(s.dispatch("schedule.free", when="24 Dec"))
    assert bool(days["free"]) == free


def test_how_many_take_no_time_is_told_in_one_line(bring):
    """A line each would hide what there is to say of the others."""
    birthday = "DTSTART;VALUE=DATE:20261224\nTRANSP:TRANSPARENT"
    report = bring(
        event(birthday),
        event(birthday, uid="two"),
        event(DAY, uid="three"),
        event("DTSTART:20261224T090000Z\nTRANSP:TRANSPARENT", uid="four"),
        dry_run=True,
    )
    assert report["notes"] == (
        "2 of them take no time, as the file marks them as free: the free hours pass over them"
    )
    assert [line["free"] for line in report["added"]] == [True, True, False, False]
    assert (
        "1 of them takes no time, as the file marks it as free" in bring(event(birthday))["notes"]
    )


def test_one_day_of_a_series_takes_no_time_in_the_file(s, bring):
    series = f"{DAY}\nRRULE:FREQ=WEEKLY"
    of_day = "RECURRENCE-ID;TZID=Europe/Oslo:20261231T143000\n{}\nTRANSP:{}"
    late = DAY.replace("20261224", "20261231")
    file = event(series), event(of_day.format(late, "TRANSPARENT"))
    bring(*file)
    assert rows("SELECT day, free, start FROM days") == [("2026-12-31", 1, None)]
    assert bring(*file)["here"][0]["file"] is None
    bring(
        event(f"{series}\nTRANSP:TRANSPARENT", uid="two"),
        event(of_day.format(late, "OPAQUE"), uid="two"),
    )
    assert [one["free"] for one in listed(s, "2026-12-24..2026-12-31", title="Grants")] == [
        False, True, True, False,
    ]  # fmt: skip


def test_the_days_of_a_series_that_are_not_as_the_others(s, bring):
    series = f"{DAY}\nRRULE:FREQ=WEEKLY\nEXDATE;TZID=Europe/Oslo:20261231T143000,20270107T143000"
    early = """RECURRENCE-ID;TZID=Europe/Oslo:20270114T143000
DTSTART;TZID=Europe/Oslo:20270113T100000
DTEND;TZID=Europe/Oslo:20270113T110000"""
    off = "RECURRENCE-ID:20270121T133000Z\nDTSTART:20270121T133000Z\nSTATUS:CANCELLED"
    name = "RECURRENCE-ID;VALUE=DATE:20270128\nDTSTART:20270128T133000Z\nDTEND:20270128T141500Z"
    line = bring(event(series), event(early, title="Early"), event(off), event(name, title="Other"))
    (line,) = line["added"]
    assert line["changed_days"] == 5
    assert seen(s, "2026-12-21..2027-02-05") == [
        "2026-12-24 14:30-15:15 Grants review",
        "2027-01-13 10:00-11:00 Early",
        "2027-01-28 14:30-15:15 Other",
        "2027-02-04 14:30-15:15 Grants review",
    ]
    kept = rows("SELECT day, gone, title, start FROM days ORDER BY day")
    assert kept[-1] == ("2027-01-28", 0, "Other", None)  # its time is still that of the series


def test_what_there_is_to_say_of_one_day_names_it(bring):
    of_day = "RECURRENCE-ID:20270107T133000Z\nDTSTART:20270107T100000\nDURATION:PT1H"
    series = event(f"{DAY}\nRRULE:FREQ=WEEKLY")
    (note,) = bring(series, event(of_day))["added"][0]["notes"]
    assert note.startswith("Thu 7 Jan 2027: the file names no time zone for it")


def test_a_day_of_a_series_by_another_clock_is_the_series_own_day(s, bring):
    """Mondays at eight in the evening in New York; the file names a day by UTC, a Tuesday."""
    text = """DTSTART;TZID=America/New_York:20261221T200000
DURATION:PT1H
RRULE:FREQ=WEEKLY;BYDAY=MO
EXDATE:20261229T010000Z"""
    one(bring, text)
    assert [one["day"][5:] for one in listed(s, "2026-12-21..2027-01-06")] == ["12-22", "01-05"]


def test_whole_days_that_repeat(s, bring):
    text = """DTSTART;VALUE=DATE:20261224
RRULE:FREQ=YEARLY
EXDATE;VALUE=DATE:20271224"""
    one(bring, text)
    assert [len(listed(s, f"{year}-12-24")) for year in (2026, 2027, 2028)] == [1, 0, 1]


def test_a_day_the_file_takes_out_by_another_time_is_told(bring):
    line = one(bring, f"{DAY}\nRRULE:FREQ=WEEKLY\nEXDATE:20261231T080000Z")
    assert "Thu 31 Dec" in line["notes"][0] and line["changed_days"] == 1


@pytest.mark.parametrize(
    ("lines", "of_day", "says"),
    [
        ("RRULE:FREQ=WEEKLY", "RECURRENCE-ID;RANGE=THISANDFUTURE:20261231T133000Z\n" + DAY,
         "from one of its days on"),
        ("RRULE:FREQ=WEEKLY", "RECURRENCE-ID:20261231T133000Z\nLOCATION:x", "Thu 31 Dec"),
        ("RRULE:FREQ=WEEKLY;INTERVAL=2", "RECURRENCE-ID:20261231T133000Z\n" + DAY,
         "(1 of its days were changed by themselves)"),
        ("LOCATION:x", "RECURRENCE-ID:20261231T133000Z\n" + DAY, "doesn't repeat"),
    ],
)  # fmt: skip
def test_a_series_with_a_day_that_can_t_be_read_is_left_out_whole(bring, lines, of_day, says):
    report = bring(event(f"{DAY}\n{lines}"), event(of_day))
    assert report["added"] == [] and says in report["left_out"][0]["why"]


def test_a_series_with_no_day_left_is_left_out(bring):
    text = f"{DAY}\nRRULE:FREQ=WEEKLY;COUNT=2\nEXDATE:20261224T133000Z,20261231T133000Z"
    assert "every one of its days" in why(bring, text)


def test_one_day_of_a_series_that_the_file_has_not_got(s, bring):
    of_day = "RECURRENCE-ID:20261224T133000Z\nDTSTART:20261225T080000Z\nDTEND:20261225T090000Z"
    other = "RECURRENCE-ID:20261231T133000Z\nDTSTART:20261226T080000Z\nDTEND:20261226T090000Z"
    report = bring(event(of_day), event(other))
    assert report["new"] == 2 and "only this day" in report["added"][0]["notes"][0]
    assert seen(s) == [
        "2026-12-25 09:00-10:00 Grants review",
        "2026-12-26 09:00-10:00 Grants review",
    ]
    assert bring(event(of_day), event(other))["already"] == 2


def test_a_very_long_text_is_cut_before_it_is_looked_through(s, bring):
    """An invitation of 100 KB took 27 seconds, and each list after it 13."""
    began = perf_counter()
    lines = f"\nDESCRIPTION:https://a.example/{')' * 3_000_000}"
    line = one(bring, f"{DAY}{lines}\nLOCATION:{'x ' * 1_000_000}")
    assert line["join"] == "https://a.example/" and "its text was cut" in line["notes"]
    assert len(show(s, line["id"])["description"]) == 100_000
    assert perf_counter() - began < 20


# -- what is here already ------------------------------------------------------------------------


def test_an_event_that_is_here_stays_as_it_is_and_the_answer_says_what_the_file_has(s, bring):
    bring(event(DAY), event(f"{DAY}\nRRULE:FREQ=WEEKLY", uid="two", title="Two"))
    same = bring(event(DAY), event(f"{DAY}\nRRULE:FREQ=WEEKLY", uid="two", title="Two"))
    assert (same["new"], same["already"]) == (0, 2) and "undo" not in same
    assert [line["file"] for line in same["here"]] == [None, None]
    before = everything()
    moved = DAY.replace("20261224", "20261225")
    cut = f"{DAY}\nRRULE:FREQ=WEEKLY\nEXDATE:20261231T133000Z"
    result = bring(event(moved), event(cut, uid="two", title="Second"))
    assert [line["file"] for line in result["here"]] == [
        "the file says Fri 25 Dec 14:30-15:15",
        "the file has Thu 31 Dec otherwise; the file calls it “Second”",
    ]
    assert everything() == before


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Bring the forms. https://meet.example/j/1", "the file has another text"),
        ("https://meet.example/j/2", "the file has another address to join it at"),
        ("https://meet.example/j/1", None),
        (None, "the file has another text"),
    ],
)
def test_an_event_with_another_text_or_address_says_so(s, bring, text, said):
    """Who gets a call's new address in a new invitation would wait at the old one."""
    with_text = f"{DAY}\nDESCRIPTION:{{}}"
    bring(event(with_text.format("https://meet.example/j/1")))
    result = bring(event(DAY if text is None else with_text.format(text)))
    assert [line["file"] for line in result["here"]] == [said]


EXCHANGE = """DTSTART;TZID={0}:20261224T000000
DTEND;TZID={0}:20261225T000000
X-MICROSOFT-CDO-ALLDAYEVENT:TRUE"""
WHOLE_DAY = "DTSTART;VALUE=DATE:20261224"


@pytest.mark.parametrize(
    ("lines", "until", "last", "noted"),
    [
        # Exchange ends a series of whole days at the midnight of its last one, by UTC
        (EXCHANGE.format("W. Europe Standard Time"), "20270113T230000Z", "14 Jan", False),
        (EXCHANGE.format("Customized Time Zone"), "20270114T050000Z", "14 Jan", False),
        (EXCHANGE.format("Customized Time Zone"), "20270114T045900Z", "13 Jan", False),
        (EXCHANGE.format("Nowhere Time"), "20270113T230000Z", "13 Jan", True),
        # a date's own day, and what may be the midnight here
        (WHOLE_DAY, "20270114", "14 Jan", False),
        (WHOLE_DAY, "20270114T000000Z", "14 Jan", False),
        (WHOLE_DAY, "20270114T235959Z", "14 Jan", False),
        (WHOLE_DAY, "20270113T230000Z", "14 Jan", True),
        (WHOLE_DAY, "20270113T225959Z", "13 Jan", False),
    ],
)
def test_a_series_of_whole_days_that_ends_at_a_time_keeps_its_last_day(
    bring, lines, until, last, noted
):
    line = one(bring, f"{lines}\nRRULE:FREQ=DAILY;UNTIL={until}")
    assert line["repeats"] == f"every day until {last} 2027"
    says = [note for note in line["notes"] if "by UTC, and its days have none" in note]
    assert len(says) == noted and all(
        f"{last} 2027 is taken as its last one" in one for one in says
    )


def test_an_event_that_takes_no_time_in_the_file_and_does_here_is_told(s, bring):
    (line,) = bring(event(DAY))["added"]
    free = event(f"{DAY}\nTRANSP:TRANSPARENT")
    assert bring(free)["here"][0]["file"] == "it takes no time in the file"
    update(s, line["id"], free=True)
    assert bring(free)["here"][0]["file"] is None
    assert bring(event(DAY))["here"][0]["file"] == "it takes its time in the file"


def test_an_event_that_is_called_off_and_still_here_is_told(s, bring, tmp_path):
    bring(event(DAY))
    file = saved(tmp_path, calendar(event(DAY), head="METHOD:CANCEL"))
    result = s.dispatch("schedule.import", file=file)
    (line,) = result.report["here"]
    assert line["file"].startswith(
        "it is cancelled in the file, and still here: toft schedule remove"
    )
    assert [warning.code for warning in result.warnings] == ["EVENTS_DIFFER"]


def test_an_event_that_was_removed_here_stays_away_and_says_so(s, bring):
    id_ = bring(event(DAY))["added"][0]["id"]
    remove(s, id_)
    (line,) = bring(event(DAY))["here"]
    assert line["removed"] and f"toft artifacts set-status {id_} active" in line["file"]
    assert listed(s) == []


def test_an_entry_that_was_moved_here_stays_where_it_was_put(s, bring):
    id_ = bring(event(DAY))["added"][0]["id"]
    update(s, id_, at="16:00")
    (line,) = bring(event(DAY))["here"]
    assert line["when"] == "Thu 24 Dec 16:00-16:45"
    assert line["file"] == "the file says Thu 24 Dec 14:30-15:15"


def test_events_without_a_name_of_their_own_are_known_again(bring):
    first = bring(event(DAY, uid=None), event(DAY, uid=None, title="Other"))
    assert first["new"] == 2
    assert bring(event(DAY, uid=None), event(DAY, uid=None, title="Other"))["already"] == 2


def test_the_last_version_of_an_event_counts_and_the_others_are_named(s, bring):
    later = DAY.replace("20261224", "20261225")
    report = bring(event(f"{later}\nSEQUENCE:2"), event(f"{DAY}\nSEQUENCE:1"))
    assert seen(s) == ["2026-12-25 14:30-15:15 Grants review"]
    (left,) = report["left_out"]
    assert left["when"] == "Thu 24 Dec 14:30-15:15" and "same UID" in left["why"]


# -- the call ------------------------------------------------------------------------------------


def test_only_the_events_that_are_wanted(s, bring):
    both = (event(DAY), event(DAY, uid="two", title="Two"))
    dry = bring(*both, dry_run=True)
    keys = {line["title"]: line["key"] for line in dry["added"]}
    report = bring(*both, leave_out=[keys["Two"]], seen=dry["seen"])
    assert [line["title"] for line in report["added"]] == ["Grants review"]
    assert bring(*both)["added"][0]["title"] == "Two"


def test_only_what_is_still_to_come(s, bring):
    def of(uid: str, day: str, more: str = "") -> str:
        lines = f"DTSTART;TZID=Europe/Oslo:{day}T220000\nDURATION:PT4H\n{more}"
        return event(lines, uid=uid, title=uid)

    moved = f"RECURRENCE-ID:20260601T200000Z\n{DAY}"
    report = bring(
        of("Past", "20261219"),
        of("Over midnight", "20261220"),  # it ends at two on the day itself
        of("Ended", "20260601", "RRULE:FREQ=WEEKLY;COUNT=3"),
        of("Goes on", "20200601", "RRULE:FREQ=WEEKLY"),
        of("Its last day", "20261214", "RRULE:FREQ=WEEKLY;COUNT=2"),
        of("Moved", "20260601", "RRULE:FREQ=WEEKLY;COUNT=2"), event(moved, uid="Moved"),
        since="today",
    )  # fmt: skip
    assert [line["title"] for line in report["added"]] == [
        "Over midnight", "Goes on", "Its last day", "Moved",
    ]  # fmt: skip
    assert (report["events"], report["new"], report["earlier"]) == (6, 4, 2)


def test_a_file_that_was_changed_since_it_was_looked_at_adds_nothing(s, bring, tmp_path):
    dry = bring(event(DAY), dry_run=True)
    file = saved(tmp_path, calendar(event(DAY), event(DAY, uid="two")))
    refused(s.dispatch("schedule.import", file=file, seen=dry["seen"]), "FILE_CHANGED")
    refused(s.dispatch("schedule.import", file=file, leave_out=["0123456789"]), "INVALID_PARAMS")
    assert listed(s) == []


@pytest.mark.parametrize(
    ("data", "says"),
    [
        (b"", "empty"),
        (b"<html>Sign in</html>", "no calendar"),
        (calendar(event(DAY))[:-30].encode(), "cut short"),
        (calendar(event(DAY)).encode() + b"SUMMARY:x\r\n", "goes on"),
        (calendar(event(DAY)).replace("END:VEVENT", "END:VTODO").encode(), "broken"),
        (calendar(event(DAY, title="M\xf8te")).encode("latin-1"), "UTF-8"),
        (calendar(event(DAY)).encode("utf-16"), "UTF-8"),
        (b"PK\x03\x04" + b"\x00" * 50, "no calendar"),
    ],
)
def test_a_file_that_is_not_whole_is_refused(s, tmp_path, data, says):
    file = saved(tmp_path, data)
    error = refused(s.dispatch("schedule.import", file=file), "NOT_A_CALENDAR")
    assert says in error.message and "calendar.ics" not in error.message
    assert listed(s) == []


def test_a_file_that_is_none_or_too_large(s, tmp_path):
    refused(s.dispatch("schedule.import", file=str(tmp_path / "gone.ics")), "FILE_NOT_FOUND")
    folder = tmp_path / "folder"
    folder.mkdir()
    refused(s.dispatch("schedule.import", file=str(folder)), "FILE_NOT_FOUND")
    whole = calendar(event(DAY)).replace("\n", "\r\n").encode()
    file = saved(tmp_path, whole)
    for most, code in ((len(whole), None), (len(whole) - 1, "FILE_TOO_LARGE")):
        with inline_session(modules=MODULES, schedule=ScheduleConfig(max_file_bytes=most)) as small:
            result = small.dispatch("schedule.import", file=file)
            assert [error.code for error in result.errors] == ([code] if code else [])


def test_a_file_that_can_t_be_read_is_not_named_in_the_answer_or_the_run(s, tmp_path, monkeypatch):
    """Where it is may be nobody else's business, and the system's own words say it."""
    file = saved(tmp_path, calendar(event(DAY)), "Distinctive.ics")

    def refuse(*_: Any, **__: Any) -> None:
        raise PermissionError(13, "Permission denied", file)

    monkeypatch.setattr(OutsidePath, "open", refuse)
    error = refused(s.dispatch("schedule.import", file=file), "FILE_NOT_READ")
    assert "PermissionError" in error.message
    assert "Distinctive" not in f"{error}{rows('SELECT * FROM runs', module='runs')}"


def test_one_file_in_two_windows_at_once_comes_once(s, bring, tmp_path, monkeypatch):
    file = saved(tmp_path, calendar(event(DAY), event(DAY, uid="two")))

    def meanwhile() -> None:
        with inline_session(modules=MODULES) as other:
            assert ok(other.dispatch("schedule.import", file=file))["new"] == 2

    act_before(monkeypatch, Entries, "marks", meanwhile)
    refused(s.dispatch("schedule.import", file=file), "ENTRY_BUSY")
    assert len(listed(s)) == 2 == len(ok(s.dispatch("artifacts.find"))["artifacts"])


def test_a_calendar_without_events_adds_nothing(s, bring):
    assert (bring()["events"], bring()["new"]) == (0, 0)


def test_a_line_is_folded_anywhere_also_in_a_letter(s, tmp_path):
    text = calendar(event(DAY, title="Møte")).replace("\n", "\r\n").encode()
    at = text.index("ø".encode()) + 1
    file = saved(tmp_path, text[:at] + b"\r\n " + text[at:])
    assert s.dispatch("schedule.import", file=file).report["added"][0]["title"] == "Møte"


def test_a_terminal_shows_every_reason_whole(cli, tmp_path):
    """A table cuts a long cell."""
    text = calendar(
        OSLO, event(f"{DAY}\nRRULE:FREQ=MONTHLY;BYDAY=4TH", title="Board"),
        event("DTSTART:20261224T100000", uid="two", title="Call"),
    )  # fmt: skip
    code, out, _ = cli("--tenant", "acme", "schedule", "import", saved(tmp_path, text), "--dry-run")
    assert code == 0
    assert "Board (Thu 24 Dec 14:30-15:15) is left out: it repeats on the 4th Thu of the month; " \
           "toft repeats a month by its date" in out  # fmt: skip
    assert "Call (Thu 24 Dec 10:00): the file names no time zone for it: its time is taken as " \
           "this computer's" in out  # fmt: skip


def test_nothing_of_the_file_is_in_the_run_history(s, bring, tmp_path):
    text = f"{DAY}\nDESCRIPTION:Distinctive text\nLOCATION:Distinctive room"
    bring(event(text, title="Distinctive title"))
    kept = str(rows("SELECT * FROM runs", module="runs"))
    assert "Distinctive" not in kept and "calendar.ics" not in kept
