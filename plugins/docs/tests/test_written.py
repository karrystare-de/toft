"""What was written on some days (`docs.written`), for the weekly review: a document that was not
touched must not be there, and one that was must not be missing."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date, datetime, time, timedelta

import pytest

from toft.core.ages import stamp

from .conftest import MONDAY, catalog_file, daily, new, ok, refused, show

SUNDAY = date(2026, 12, 20)
WEEK = {"first": "2026-12-14", "last": "2026-12-20"}


def written(s, **params):
    return ok(s.dispatch("docs.written", **(WEEK | params)))


def titles(s, **params) -> list[str]:
    return [one["title"] for one in written(s, **params)["documents"]]


def save(s, doc: str, text: str) -> None:
    ok(s.dispatch("docs.save", doc=doc, text=text))


def test_what_was_made_and_what_was_changed_on_those_days_is_told_apart(s, on):
    on(MONDAY - timedelta(days=1), time(23, 59))
    old, other = new(s, "Old"), new(s, "Not touched")
    on(MONDAY, time(0, 0))
    made = new(s, "Made", kind="decision")
    on(SUNDAY, time(23, 59))
    save(s, old, "Another word\n")
    save(s, old, "And another\n")
    on(SUNDAY + timedelta(days=1), time(0, 0))
    save(s, other, "Changed after it\n")
    new(s, "Made after it")
    report = written(s)
    assert [
        (one["title"], one["kind"], one["new"], one["versions"], one["draft"], one["id"])
        for one in report["documents"]
    ] == [("Old", "note", False, 2, False, old), ("Made", "decision", True, 1, False, made)]
    assert report["total"] == 2 and report["logs"] == []
    assert report["documents"][0]["written"] == stamp(datetime.combine(SUNDAY, time(23, 59)))


def test_a_text_that_is_no_version_yet_is_written_too(s, on):
    on(MONDAY - timedelta(days=9))
    id_ = new(s, "Old")
    on(MONDAY)
    ok(s.dispatch("docs.draft", id=id_, text="Half a thought\n", base=1, writer="w", number=1))
    (one,) = written(s)["documents"]
    assert (one["title"], one["new"], one["versions"], one["draft"]) == ("Old", False, 0, True)


def test_a_document_whose_links_toft_renamed_was_not_written(s, on):
    on(MONDAY - timedelta(days=9))
    plan, note = new(s, "Plan"), new(s, "Note", text="See [[Plan]] and `[[Plan]]`.\n")
    on(MONDAY)
    ok(s.dispatch("docs.rename", doc=plan, to="The plan"))
    assert "[[The plan]]" in show(s, note)["text"]
    assert titles(s) == []
    save(s, note, "See [[The plan]] and more.\n")
    assert titles(s) == ["Note"]


def test_a_text_that_was_changed_and_changed_back_was_not_written(s, on):
    on(MONDAY - timedelta(days=9))
    id_ = new(s, "Note", text="One\n")
    on(MONDAY)
    save(s, id_, "Two\n")
    save(s, id_, "One\n")
    assert titles(s) == []


def test_a_document_in_the_trash_is_left_out_and_an_archived_one_is_not(s, on):
    away, gone = new(s, "Archived"), new(s, "Gone")
    ok(s.dispatch("docs.archive", doc=away))
    ok(s.dispatch("docs.delete", doc=gone))
    assert titles(s) == ["Archived"]
    ok(s.dispatch("docs.restore", doc=gone))
    assert sorted(titles(s)) == ["Archived", "Gone"]


def test_a_daily_log_is_told_by_its_day_whenever_it_was_changed(s, on):
    on(MONDAY - timedelta(days=3))
    friday = daily(s)["id"]
    on(MONDAY)
    save(s, friday, "## Log\n\n- 09:00 Late\n")
    monday = daily(s)["id"]
    report = written(s)
    assert report["logs"] == [{"day": "2026-12-14", "id": monday}]
    assert (report["documents"], report["total"]) == ([], 0)


def test_each_level_tells_its_own(s, personal, on):
    new(s, "The tenant's")
    new(personal, "Personal's")
    assert titles(s) == ["The tenant's"] and titles(personal) == ["Personal's"]


def test_a_level_without_documents_has_written_nothing_and_no_catalog_is_made(s, on):
    assert written(s) == {"documents": [], "total": 0, "logs": []}
    assert not catalog_file("t", "docs").exists() and not catalog_file("t", "runs").exists()


def test_one_that_artifacts_lost_is_told_and_comes_back_with_the_repair(s, on):
    lost = new(s, "What I found")
    new(s, "Kept")
    with closing(sqlite3.connect(catalog_file(module="artifacts"))) as con, con:
        con.execute("DELETE FROM artifacts WHERE id = ?", (lost,))
    result = s.dispatch("docs.written", **WEEK)
    assert result.ok and [one["title"] for one in result.report["documents"]] == ["Kept"]
    (said,) = result.warnings
    assert said.code == "DOCUMENT_UNREGISTERED" and "1 document(s) are left out" in said.message
    assert "toft docs doctor --repair" in said.hint
    ok(s.dispatch("docs.doctor", repair=True))
    assert s.dispatch("docs.written", **WEEK).warnings == () and len(titles(s)) == 2


def test_there_are_more_than_it_lists(s, on):
    for title in "abc":
        new(s, title)
    report = written(s, limit=2)
    assert (len(report["documents"]), report["total"]) == (2, 3)


def test_those_that_are_left_out_are_not_counted_either(s, on):
    on(MONDAY, time(9, 0))
    review = new(s, "A review")
    new(s, "Kept")
    report = written(s, but=[review])
    assert [one["title"] for one in report["documents"]] == ["Kept"] and report["total"] == 1


@pytest.mark.parametrize(
    "params", [{"first": "soon"}, {"last": "2026-12-13"}, {"limit": 0}, {"last": "x"}]
)
def test_days_that_hold_none_are_refused(s, on, params):
    refused(s.dispatch("docs.written", **(WEEK | params)), "INVALID_PARAMS")
