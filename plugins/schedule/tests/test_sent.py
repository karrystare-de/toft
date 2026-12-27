"""schedule.import_sent: a file the console's page sends, read as `schedule.import` reads one."""

from __future__ import annotations

from io import BytesIO

import pytest

from .conftest import listed, ok, refused, rows
from .files import calendar, event

DAY = "DTSTART:20261224T133000Z\nDURATION:PT45M"
DATA = calendar(event(DAY)).replace("\n", "\r\n").encode()


@pytest.fixture
def send(s):
    def send(data: bytes = DATA, size: int | None = None, **given):
        given = {"name": "invite.ics", "bytes": len(data) if size is None else size} | given
        return s.dispatch("schedule.import_sent", BytesIO(data), **given)

    return send


def test_it_is_read_as_a_file_at_a_path_is(s, send):
    said = ok(send(dry_run=True))
    assert (said["new"], said["dry_run"], listed(s)) == (1, True, [])
    assert ok(send(seen=said["seen"]))["added"][0]["when"] == "Thu 24 Dec 14:30-15:15"
    assert [one["title"] for one in listed(s)] == ["Grants review"]
    refused(send(DATA.replace(b"T1330", b"T1430"), seen=said["seen"]), "FILE_CHANGED")


def test_one_that_did_not_all_come_adds_nothing(s, send):
    refused(send(DATA[:-40], size=len(DATA)), "FILE_NOT_WHOLE")
    assert listed(s) == []


def test_one_that_is_too_large_is_refused_before_it_is_read(s, send):
    refused(send(size=50_000_001), "FILE_TOO_LARGE")


def test_a_call_without_a_file_is_refused(s):
    refused(s.dispatch("schedule.import_sent", name="invite.ics"), "VALUE_REQUIRED")


def test_the_run_has_no_word_of_it(send):
    ok(send())
    assert "Grants" not in str(rows("SELECT * FROM runs", module="runs"))
