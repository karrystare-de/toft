"""`toft tenant week`: when the owner is busy in one week, over all levels. A tenant's entry is a
time and a length there, and no word of it comes out."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from toft.cli.main import main
from toft.core.days import monday
from toft.core.tenant import TenantContext, toft_home
from toft.session import Session, TenantCommands

from .test_reads_only import contents

WORD = "zanzibar"
MONDAY = monday(datetime.now().astimezone().date()) + timedelta(weeks=1)  # of the week to come


def day(n: int) -> str:
    """The day of that week, from 0; what is after it, and before."""
    return (MONDAY + timedelta(days=n)).isoformat()


def enter(level: str, *entries: dict[str, Any]) -> None:
    with Session(level, opened_by="script") as s:
        for entry in entries:
            made = {"title": WORD, "description": WORD, "at": "10:00", "length": "1 h", **entry}
            given = {name: value for name, value in made.items() if value is not None}
            s.dispatch("schedule.create", **given).raise_for_error()


@pytest.fixture
def levels() -> Iterator[TenantCommands]:
    with TenantCommands() as commands:
        for name in ("acme", "globex"):
            commands.dispatch("tenant.create", name=name).raise_for_error()
        yield commands


def week(levels: TenantCommands, **params: Any) -> Any:
    return levels.read("tenant.week", **{"day": day(0), **params}).raise_for_error()


def lines(report: Any) -> list[str]:
    return [
        f"{one['level']} {one['day'][8:]} {one['at'] or 'all day'}-{one['until'] or ''}"
        for one in report["busy"]
    ]


def stored(level: str) -> str:
    return str(TenantContext.at(toft_home(), level).catalog_path("schedule"))


def test_each_level_s_entries_are_told_by_their_times_alone(levels):
    enter("acme", {"day": day(1)}, {"day": day(0), "at": "14:30", "length": "45 min"})
    enter("globex", {"day": day(1), "at": "10:30", "kind": "time_block"})
    enter("personal", {"day": day(4), "at": "08:00"})
    found = week(levels)
    assert found.warnings == () and found.report["unread"] == []
    assert (found.report["from"], found.report["to"]) == (day(0), day(6))
    assert lines(found.report) == [
        f"acme {day(0)[8:]} 14:30-15:15", f"acme {day(1)[8:]} 10:00-11:00",
        f"globex {day(1)[8:]} 10:30-11:30", f"personal {day(4)[8:]} 08:00-09:00",
    ]  # fmt: skip
    begins = datetime.fromisoformat(f"{day(0)}T14:30").astimezone()
    assert found.report["busy"][0] == {
        "level": "acme", "day": day(0), "at": "14:30", "until": "15:15", "last_day": day(0),
        "all_day": False, "minutes": 45, "start": begins.isoformat(timespec="minutes"),
        "end": (begins + timedelta(minutes=45)).isoformat(timespec="minutes"),
    }  # fmt: skip


def test_no_word_of_an_entry_comes_out(levels, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    enter("acme", {"day": day(0)}, {"day": day(2), "at": None, "all_day": True, "length": None})
    before = contents()
    result = week(levels)
    assert len(result.report["busy"]) == 2
    assert WORD not in (repr(result) + json.dumps(result.to_dict())).lower()
    for how in ([], ["--json"]):
        assert main(["tenant", "week", day(3), *how]) == 0
    shown = capsys.readouterr()
    assert "acme" in shown.out and WORD not in (shown.out + shown.err + caplog.text).lower()
    assert contents() == before  # and nothing was written for it


def test_whole_days_one_past_midnight_a_series_and_a_removed_one(levels):
    enter(
        "acme",
        {"day": day(5), "at": None, "all_day": True, "length": "4 days"},
        {"day": day(-1), "at": "23:00", "length": "2 h"},
        {"day": day(-7), "at": "09:00", "length": "15 min", "repeat": "FREQ=DAILY"},
        {"day": day(2), "at": "22:00", "length": "2 h"},
        {"day": day(3), "kind": "deadline", "length": None},  # takes no time
        {"day": day(7)},  # after the week
        {"day": day(3), "at": "12:00"},
    )
    with Session("acme", opened_by="script") as s:
        listed = s.dispatch("schedule.list", when=f"{day(3)}..{day(3)}").raise_for_error()
        gone = next(one["id"] for one in listed.report["entries"] if one["at"] == "12:00")
        s.dispatch("schedule.remove", entry=gone).raise_for_error()
    busy = week(levels).report["busy"]
    (whole,) = (one for one in busy if one["all_day"])
    assert (whole["day"], whole["last_day"], whole["at"], whole["until"]) == (
        day(5), day(8), None, None,
    )  # fmt: skip
    assert (whole["minutes"], whole["start"], whole["end"]) == (None, day(5), day(8))
    timed = [one for one in busy if not one["all_day"]]
    assert (timed[0]["day"], timed[0]["until"], timed[0]["last_day"]) == (day(-1), "01:00", day(0))
    assert [one["day"] for one in timed if one["at"] == "09:00"] == [day(n) for n in range(7)]
    (late,) = (one for one in timed if one["at"] == "22:00")
    assert (late["until"], late["last_day"]) == ("00:00", day(2))  # it ends with its day
    assert len(busy) == 1 + 1 + 7 + 1


def test_an_archived_tenant_is_not_in_the_week(levels):
    enter("acme", {"day": day(0)})
    levels.dispatch("tenant.archive", name="acme").raise_for_error()
    assert week(levels).report["busy"] == []


def test_the_week_is_the_one_a_day_is_in_and_this_one_when_none_is_named(levels):
    assert week(levels, day=day(6)).report["from"] == day(0)
    assert week(levels, day="next week").report["from"] == day(0)
    today = datetime.now().astimezone()
    this = levels.read("tenant.week").raise_for_error().report
    assert this["from"] in {str(monday(today.date())), day(0)}  # midnight may have passed
    assert date.fromisoformat(this["now"][:10]) >= today.date()
    (error,) = levels.read("tenant.week", day=WORD).errors
    assert error.code == "INVALID_PARAMS" and WORD not in error.message


def test_a_week_that_the_clock_of_a_computer_does_not_reach_is_refused(levels):
    """Windows reckons no local time before 1970: no level was counted, and each doctor was well."""
    for long_ago in ("1960-01-01", "1970-01-04"):
        (error,) = levels.read("tenant.week", day=long_ago).errors
        assert error.code == "INVALID_PARAMS" and "5 Jan 1970" in error.message
        command = str(error.hint).split(": toft ")[1].replace("NAME", "acme")
        assert long_ago in command and main(command.split()) == 0  # there it is told
    for told in ("1970-01-05", "2999-12-31"):
        found = levels.read("tenant.week", day=told).raise_for_error()
        assert found.report["busy"] == [] and found.report["unread"] == []


def test_the_whole_days_of_a_day_come_first(levels):
    enter("acme", {"day": day(1), "at": "00:00", "length": "1 h"}, {"day": day(0), "at": "08:00"})
    enter("globex", {"day": day(1), "at": None, "all_day": True, "length": None})
    found = week(levels).report["busy"]
    assert [(one["level"], one["day"], one["all_day"]) for one in found] == [
        ("acme", day(0), False), ("globex", day(1), True), ("acme", day(1), False),
    ]  # fmt: skip


def test_what_can_t_be_read_is_said_and_keeps_nothing_else_out(levels):
    enter("acme", {"day": day(0)}, {"day": day(1), "repeat": "FREQ=WEEKLY"})
    enter("globex", {"day": day(2)})
    enter("personal", {"day": day(3)})
    with closing(sqlite3.connect(stored("acme"))) as db, db:
        db.execute(f"UPDATE entries SET repeat = '{WORD}' WHERE repeat IS NOT NULL")
    with closing(sqlite3.connect(stored("globex"))) as db:
        db.execute("PRAGMA user_version = 999")
    found = week(levels)
    assert [one["level"] for one in found.report["busy"]] == ["acme", "personal"]
    assert found.report["unread"] == [
        {"level": "acme", "module": "schedule", "code": "ENTRIES_LEFT_OUT"},
        {"level": "globex", "module": "schedule", "code": "CATALOG_TOO_NEW"},
    ]
    assert [w.code for w in found.warnings] == ["LEVEL_NOT_COUNTED"] * 2
    assert "1 entry of acme" in found.warnings[0].message and WORD not in repr(found)
    assert "toft --tenant acme doctor" in str(found.warnings[0].hint)


def test_hours_are_in_the_trends_up_to_now(levels):
    """An entry of yesterday, whatever the time is now."""
    yesterday = (datetime.now().astimezone() - timedelta(days=1)).date().isoformat()
    long_ago = (datetime.now(UTC) - timedelta(weeks=20)).isoformat(timespec="seconds")
    with closing(sqlite3.connect(toft_home() / "tenants.sqlite")) as db, db:
        db.execute(f"UPDATE tenants SET created_at = '{long_ago}'")
    enter("acme", {"day": yesterday}, {"day": yesterday, "kind": "time_block", "length": "2 h"})
    enter("acme", {"day": day(0)})
    report = levels.read("tenant.overview", name="acme", by=["day"]).raise_for_error().report
    hours = [(one["meeting_seconds"], one["block_seconds"]) for one in report["trends"]]
    assert sum(meetings for meetings, _ in hours) == 3600 and (3600, 7200) in hours
    assert report["levels"][0]["entries"] == 3


def test_a_level_that_can_t_be_asked_at_all_is_said_and_not_free(levels):
    """Its folder is away: nobody knows when its owner is busy, and the others are still told."""
    enter("acme", {"day": day(1)})
    enter("globex", {"day": day(2)})
    folder = toft_home() / "tenants" / "globex"
    folder.rename(folder.with_name("moved-away"))
    done = week(levels)
    assert done.report["unread"] == [{"level": "globex", "module": None, "code": "LEVEL_MISSING"}]
    assert lines(done.report) == [f"acme {day(1)[8:]} 10:00-11:00"]
    assert [issue.code for issue in done.warnings] == ["LEVEL_NOT_COUNTED"]
