"""schedule.notes: a day's meeting notes, made once and found again."""

from __future__ import annotations

from typing import Any

import pytest

from toft_schedule.catalog import ScheduleCatalog
from toft_schedule.written import Notes

from .conftest import listed, new, ok, refused, remove, rows, show, undo, update, warned


def notes(s, entry, **given):
    return ok(s.dispatch("schedule.notes", entry=entry, **given))


def titles(s):
    return [one["title"] for one in ok(s.dispatch("docs.list"))["documents"]]


def test_notes_are_titled_dated_and_linked_and_opened_when_they_are_there(full):
    id_ = new(full)
    made = notes(full, id_)
    assert (made["title"], made["made"]) == ("Grants review, 24 Dec 2026", True)
    document = ok(full.dispatch("docs.show", doc=made["document"]))
    assert document["kind"] == "meeting notes"
    assert [(one["direction"], one["type"], one["id"]) for one in show(full, id_)["links"]] == [
        ("<-", "related_to", made["document"])
    ]
    again = notes(full, id_)
    assert (again["document"], again["made"]) == (made["document"], False)
    assert listed(full)[0]["document"] == made["document"] == show(full, id_)["document"]


def test_each_day_of_a_series_has_its_own(full):
    id_ = new(full, repeat="weekly")
    assert "--on" in refused(full.dispatch("schedule.notes", entry=id_), "ENTRY_REPEATS").hint
    first, second = (notes(full, id_, on=day)["document"] for day in ("24 Dec", "31 Dec"))
    assert first != second
    assert titles(full) == ["Grants review, 31 Dec 2026", "Grants review, 24 Dec 2026"]
    assert [one["document"] for one in listed(full, "month")] == [first, second]


def test_they_go_with_the_day_when_the_series_is_moved_and_back_with_undo(full):
    id_ = new(full, repeat="weekly")
    made = notes(full, id_, on="31 Dec")["document"]
    done = update(full, id_, on="24 Dec", every=True, day="25 Dec")
    with_notes = [one["day"] for one in listed(full, "month") if one["document"] == made]
    assert with_notes == []  # it is in January now
    assert show(full, id_, on="1 Jan 2027")["document"] == made
    undo(full, done)
    assert [one["day"] for one in listed(full, "month") if one["document"]] == ["2026-12-31"]


def test_one_day_that_is_moved_keeps_its_notes(full):
    id_ = new(full, repeat="weekly")
    made = notes(full, id_, on="24 Dec")["document"]
    update(full, id_, on="24 Dec", day="23 Dec", title="Early review")
    assert [(one["day"], one["document"]) for one in listed(full)] == [("2026-12-23", made)]
    assert notes(full, id_, on="23 Dec")["made"] is False


def test_another_title_and_another_one_s_notes_make_no_difference(full):
    one, other = new(full), new(full, at="16:00")
    made = notes(full, one)["document"]
    ok(full.dispatch("docs.rename", doc=made, to="What we said"))
    second = notes(full, other)
    assert second["made"] and second["document"] != made
    third = notes(full, new(full, at="17:00"))
    assert third["title"] == "Grants review, 24 Dec 2026 (2)"
    assert notes(full, one) == notes(full, one) | {"document": made, "title": "What we said"}


def test_notes_that_a_stopped_call_left_or_the_owner_wrote_are_taken(full):
    left = ok(full.dispatch("docs.new", title="Grants review, 24 Dec 2026", kind="meeting notes"))
    done = notes(full, new(full))
    assert (done["document"], done["made"]) == (left["id"], False)
    assert titles(full) == ["Grants review, 24 Dec 2026"]


@pytest.mark.parametrize("step", ["document", "keep_notes", "link"])
def test_notes_of_a_call_that_was_killed_are_linked_by_the_next(full, monkeypatch, step):
    id_ = new(full)

    def killed(*_: Any) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(ScheduleCatalog if step == "keep_notes" else Notes, step, killed)
        with pytest.raises(KeyboardInterrupt):
            full.dispatch("schedule.notes", entry=id_)
    made = notes(full, id_)
    assert [one["id"] for one in show(full, id_)["links"]] == [made["document"]]
    assert titles(full) == ["Grants review, 24 Dec 2026"]


def test_a_note_of_another_kind_with_that_title_is_left_alone(full):
    note = ok(full.dispatch("docs.new", title="Grants review, 24 Dec 2026"))["id"]
    done = notes(full, new(full))
    assert done["made"] and done["document"] != note


def test_notes_in_the_trash_are_replaced_and_that_is_said(full):
    id_ = new(full)
    first = notes(full, id_)["document"]
    ok(full.dispatch("docs.delete", doc=first))
    assert listed(full)[0]["document"] is None
    second = warned(full.dispatch("schedule.notes", entry=id_), "NOTES_REPLACED")
    assert second["made"] and second["document"] != first
    assert notes(full, id_)["document"] == second["document"]


def test_archived_notes_are_that_day_s_still(full):
    id_ = new(full)
    first = notes(full, id_)["document"]
    ok(full.dispatch("docs.archive", doc=first))
    assert listed(full)[0]["document"] == first
    assert notes(full, id_)["document"] == first


def test_a_long_title_is_cut_and_its_day_never_is(full):
    made = notes(full, new(full, "x" * 200))
    assert len(made["title"]) == 200 and made["title"].endswith("…, 24 Dec 2026")


def test_a_removed_entry_and_a_day_that_is_none_have_no_notes(full):
    id_ = new(full, repeat="weekly")
    refused(full.dispatch("schedule.notes", entry=id_, on="25 Dec"), "NOT_ON_THAT_DAY")
    remove(full, id_, every=True)
    refused(full.dispatch("schedule.notes", entry=id_, on="24 Dec"), "ENTRY_REMOVED")
    assert titles(full) == []


def test_a_link_that_fails_is_a_warning_and_the_notes_are_there(full, monkeypatch):
    from toft.artifacts.linked import Relink
    from toft.core.errors import ErrorCategory, HandlerError

    def fails(*_):
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "busy", "Try again.")

    id_ = new(full)
    monkeypatch.setattr(Relink, "on_handle", fails)
    made = warned(full.dispatch("schedule.notes", entry=id_), "NOT_LINKED")
    assert notes(full, id_)["document"] == made["document"]


def test_no_run_has_the_title(full):
    notes(full, new(full))
    said = rows("SELECT * FROM runs", module="runs")
    assert said and "Grants review" not in str(said)
