"""toft_schedule.zones: this computer's time zone, and what a calendar file calls one."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, available_timezones

import pytest

from toft.core.errors import HandlerError
from toft_schedule import zones

SUMMER, WINTER = (datetime(2027, month, 1, tzinfo=UTC) for month in (7, 1))


@pytest.fixture
def says(monkeypatch):
    """`says(name, fixed=None, clock="Europe/Oslo")`: what the computer calls its zone, and the
    zone its clock really keeps."""

    search = zones._like_the_clock

    def set_(name: str | None, fixed: timedelta | None = None, clock: str = "Europe/Oslo") -> None:
        real = ZoneInfo(clock)

        def as_the_clock(zone: ZoneInfo, year: int) -> bool:
            at = zones._moments(year)
            return all(a.astimezone(zone).utcoffset() == a.astimezone(real).utcoffset() for a in at)

        search.cache_clear()
        monkeypatch.setattr(zones, "_said", lambda: (name, fixed))
        monkeypatch.setattr(zones, "_as_the_clock", as_the_clock)

    yield set_
    search.cache_clear()


def test_every_name_of_windows_is_a_zone_there_is():
    assert set(zones.WINDOWS.values()) <= available_timezones()
    assert len(zones.WINDOWS) > 130


def test_this_computer_is_in_a_zone_whose_time_its_clock_has():
    now = datetime.now(UTC)
    assert now.astimezone(zones.this_zone()).utcoffset() == now.astimezone().utcoffset()


def test_the_zone_the_computer_names_is_taken(says):
    says("Europe/Oslo")
    assert zones.this_zone().key == "Europe/Oslo"


@pytest.mark.parametrize("name", [None, "Europe/Atlantis"])
def test_a_computer_that_names_no_zone_has_one_like_its_clock(says, name):
    says(name, clock="Asia/Ho_Chi_Minh")
    zone = zones.this_zone()
    assert {at.astimezone(zone).utcoffset() for at in (SUMMER, WINTER)} == {timedelta(hours=7)}


def test_a_name_that_is_not_what_the_clock_keeps_is_not_believed(says, monkeypatch):
    # a container is told TZ=UTC by its image, and its clock is Oslo's
    monkeypatch.setattr(sys, "platform", "linux")
    says("UTC", clock="Europe/Oslo")
    zone = zones.this_zone()
    assert SUMMER.astimezone(zone).utcoffset() == timedelta(hours=2)
    assert WINTER.astimezone(zone).utcoffset() == timedelta(hours=1)


def test_a_clock_whose_summer_time_is_switched_off_has_one_offset_all_year(says):
    says(None, timedelta(hours=1))
    zone = zones.this_zone()
    assert {at.astimezone(zone).utcoffset() for at in (SUMMER, WINTER)} == {timedelta(hours=1)}
    says(None, timedelta(hours=5, minutes=45))
    assert SUMMER.astimezone(zones.this_zone()).utcoffset() == timedelta(hours=5, minutes=45)


def test_a_computer_in_no_zone_toft_knows_is_told_so_and_never_guessed(says, monkeypatch):
    says(None)
    monkeypatch.setattr(zones, "_like_the_clock", lambda year: None)
    with pytest.raises(HandlerError) as e:
        zones.this_zone()
    assert e.value.code == "ZONE_UNKNOWN" and "TZ=" in e.value.hint


def test_two_zones_of_one_time_are_alike_whatever_they_are_called():
    oslo, berlin, london = (ZoneInfo(f"Europe/{city}") for city in ("Oslo", "Berlin", "London"))
    assert zones.alike(oslo, berlin, 2027) and not zones.alike(oslo, london, 2027)
    # New York's clock is Oslo's six hours later for most of a year, and Lagos' is Oslo's in winter
    assert not zones.alike(oslo, ZoneInfo("Africa/Lagos"), 2027)


@pytest.mark.parametrize(
    ("name", "zone"),
    [
        ("Europe/Oslo", "Europe/Oslo"),
        ("europe/oslo", "Europe/Oslo"),
        ('"Europe/Oslo"', "Europe/Oslo"),
        ("UTC", "UTC"),
        ("W. Europe Standard Time", "Europe/Berlin"),
        ("Eastern Standard Time", "America/New_York"),
        ("/citadel.org/20210210_1/Europe/Oslo", "Europe/Oslo"),
        ("/freeassociation.sourceforge.net/America/Argentina/Salta", "America/Argentina/Salta"),
        ("/softwarestudio.org/Tzfile/UTC", "UTC"),
        ("(UTC+01:00) Amsterdam, Berlin", None),
        ("Office/Oslo", None),
        ("", None),
    ],
)
def test_what_a_calendar_file_calls_a_zone(name, zone):
    found = zones.of_file(name)
    assert (None if found is None else found.key) == zone
