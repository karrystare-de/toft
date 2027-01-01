"""toft.core.ages: toft's clock, and ages such as `2d` for gc, search and run-history filters."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from toft.core import ages
from toft.core.ages import own_stamp, parse_age, parse_moment, stamp
from toft.core.errors import ErrorCategory, HandlerError


@pytest.mark.parametrize(
    ("text", "age"),
    [
        ("1h", timedelta(hours=1)),
        ("2d", timedelta(days=2)),
        ("90d", timedelta(days=90)),
        ("12h", timedelta(hours=12)),
        ("30m", timedelta(minutes=30)),
        ("90s", timedelta(seconds=90)),  # rule freshness takes seconds
        ("99999d", timedelta(days=99999)),
    ],
)
def test_ages(text, age):
    assert parse_age(text, "since") == age


@pytest.mark.parametrize(
    "text", ["", "7", "d", "7w", "-1d", "123456s", "1.5h", "1 d", "2D", "2d\n", "\u0661d"]
)
def test_anything_else_is_refused_with_an_example(text):
    with pytest.raises(HandlerError) as e:
        parse_age(text, "since")
    assert e.value.code == "INVALID_PARAMS"
    assert e.value.category is ErrorCategory.INVALID_INPUT
    assert "`since`" in e.value.message
    assert "90s" in e.value.hint and "2d" in e.value.hint


def test_the_refusal_never_echoes_what_was_given():
    with pytest.raises(HandlerError) as e:
        parse_age("s3cret", "since")
    assert "s3cret" not in e.value.message + e.value.hint


# -- the one clock ----------------------------------------------------------------------------


def test_the_time_is_the_computers_in_utc():
    before = datetime.now(UTC)
    assert before <= ages.now() <= datetime.now(UTC)
    assert ages.now().tzinfo is UTC


def test_a_clock_takes_the_place_of_another_and_gives_it_back():
    nine, ten = (datetime(2026, 12, 23, hour, tzinfo=UTC) for hour in (9, 10))
    computers = ages.use_clock(lambda: nine)
    try:
        assert ages.now() == nine and parse_moment("2d", "since") == nine - timedelta(days=2)
        replaced = ages.use_clock(lambda: ten)
        assert replaced() == nine and ages.now() == ten
    finally:
        ages.use_clock(computers)
    assert ages.now() > ten


@pytest.mark.parametrize("zone", [timezone(timedelta(hours=7)), None], ids=["another", "none"])
def test_a_clock_of_another_zone_or_of_none_is_asked_in_utc_too(zone):
    nine = datetime(2026, 12, 23, 9, tzinfo=zone)  # with no zone: this computer's time
    computers = ages.use_clock(lambda: nine)
    try:
        assert ages.now() == nine.astimezone(UTC) and ages.now().tzinfo is UTC
    finally:
        ages.use_clock(computers)


# -- a moment: an age back from now, or a time ------------------------------------------------


def test_a_moment_is_an_age_back_from_now_or_an_iso_time():
    before = datetime.now(UTC)
    moment = parse_moment("2d", "since")
    assert before - timedelta(days=2, seconds=5) < moment <= datetime.now(UTC) - timedelta(days=2)
    assert parse_moment("2026-12-01T09:30+00:00", "before") == datetime(
        2026, 12, 1, 9, 30, tzinfo=UTC
    )
    local = parse_moment("2026-12-01", "since")  # no zone: local time
    assert local == datetime(2026, 12, 1).astimezone()
    assert moment.tzinfo is UTC and local.tzinfo is UTC


@pytest.mark.parametrize(
    "text",
    [
        *("", "  ", "yesterday", "2026-13-45", "s3cret", "1 d"),
        *("0001-01-01T00:00+01:00", "9999-12-31T23:00-05:00"),  # no UTC time: off the calendar
    ],
)
def test_anything_else_is_no_moment(text):
    with pytest.raises(HandlerError) as e:
        parse_moment(text, "before")
    assert e.value.code == "INVALID_PARAMS"
    assert "`before`" in e.value.message and "2d" in e.value.hint and "2026-12-01" in e.value.hint
    assert text.strip() == "" or text not in e.value.message + e.value.hint


def test_a_stamp_is_utc_to_the_millisecond_so_stamps_compare_as_text():
    east = datetime(2026, 12, 1, 10, 30, 0, 123456, tzinfo=UTC) + timedelta(hours=1)
    assert stamp(east.astimezone()) == "2026-12-01T11:30:00.123+00:00"
    times = [datetime(2026, 1, d, tzinfo=UTC) for d in (9, 10, 1)]
    assert sorted(stamp(t) for t in times) == [stamp(t) for t in sorted(times)]


def test_a_unix_names_its_zone_by_a_variable_or_by_its_link(monkeypatch, tmp_path):
    monkeypatch.setenv("TZ", ":Asia/Tokyo")
    file = tmp_path / "usr" / "share" / "zoneinfo" / "Europe" / "Oslo"
    file.parent.mkdir(parents=True)
    file.touch()
    monkeypatch.setattr(ages, "LOCALTIME", str(file))
    assert ages.zone_names() == ["Asia/Tokyo", "Europe/Oslo"]
    monkeypatch.delenv("TZ")
    assert ages.zone_names() == ["Europe/Oslo"]
    monkeypatch.setattr(ages, "LOCALTIME", str(tmp_path / "a copy of its file"))
    assert ages.zone_names() == []


def test_an_own_stamp_is_its_time_and_no_other_is_the_same():
    at = datetime(2026, 12, 1, 9, 30, 0, 123456, tzinfo=UTC)
    some = [own_stamp(at) for _ in range(50)]
    assert len(set(some)) > 45  # drawn by lot: two of 50 are the same once in 800 runs
    for text in some:
        assert stamp(datetime.fromisoformat(text)) == stamp(at)  # as any toft reads it
        later = stamp(at + timedelta(milliseconds=1))
        assert "2026-12-01T09:30:00+00:00" < stamp(at) < text < later  # as text, too
