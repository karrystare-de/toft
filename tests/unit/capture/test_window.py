"""What the window does, without a screen: nothing that is typed is lost, and it goes to the level
that shows."""

from __future__ import annotations

from datetime import datetime

import pytest

from toft.capture.thoughts import File, Kept, Line, Thought
from toft.capture.window import Window
from toft.testing import clock_at

from .conftest import (
    ACME,
    NORTHWIND,
    OLDCO,
    PERSONAL,
    Desk,
    FakeToft,
    Shown,
    refused,
)

PICTURE = File("2026-12-24 14.05.png", 2048, is_picture=True, data=b"png")


def saved(desk: Desk, text: str) -> None:
    desk.type(text)
    desk.window.save()
    desk.answer()


def until_captured(desk: Desk, many: int) -> None:
    """The window knows of so many, and the rest is on its way."""
    while len(desk.toft.captured) < many:
        assert desk.asked
        desk.answer(1)


# -- capture -------------------------------------------------------------------------------------


def test_what_is_typed_goes_to_the_level_that_shows_and_the_window_says_so(desk):
    desk.type("Call Anna")
    desk.window.save()
    assert (desk.screen.text, desk.view.saved.said) == ("", "Saving to acme…")
    desk.answer()
    assert [(level, one.text) for level, one in desk.toft.captured] == [("acme", "Call Anna")]
    saved = desk.view.saved
    assert (saved.said, saved.what, saved.ink) == (
        "Saved to acme’s Inbox",
        "Note: Call Anna",
        ACME.ink,
    )
    assert saved.can_undo and saved.is_done


def test_it_closes_itself_after_two_and_a_half_seconds(desk):
    desk.type("Call Anna")
    desk.window.save()
    desk.wait(2400)
    assert desk.screen.visible
    desk.wait(200)
    assert (desk.screen.visible, desk.screen.ended) == (False, True)


def test_kept_open_it_is_there_empty_for_the_next_one(desk):
    desk.window.toggle_stays_open()
    desk.type("Call Anna")
    desk.window.save()
    desk.wait(1400)
    assert desk.view.saved is not None
    desk.wait(5000)
    assert (desk.view.saved, desk.screen.text, desk.screen.visible) == (None, "", True)


def test_the_clock_stands_still_while_its_reader_is_at_undo(desk):
    desk.type("Call Anna")
    desk.window.save()
    desk.answer()
    desk.window.held(True)
    desk.wait(60_000)
    assert desk.screen.visible
    desk.window.held(False)
    desk.wait(2600)
    assert desk.screen.ended


def test_undo_takes_it_back_and_the_text_is_in_the_box_again(desk):
    desk.type("Call Anna")
    desk.window.save()
    desk.answer()
    assert desk.window.undo()
    desk.wait(10_000)
    assert ("undo", "acme") in desk.toft.did
    assert (desk.screen.text, desk.view.saved, desk.screen.visible) == ("Call Anna", None, True)
    assert desk.toft.texts("acme") == ["Call Anna"]  # it is a draft again
    desk.window.save()
    desk.answer()
    first, second = (one.once for _, one in desk.toft.captured)
    assert first != second


def test_its_text_is_a_draft_before_it_is_undone(desk):
    saved(desk, "Call Anna")
    desk.toft.did.clear()
    desk.window.undo()
    desk.answer(1)
    assert desk.toft.did == [("keep", "acme")] and desk.toft.texts("acme") == ["Call Anna"]
    assert desk.view.saved.soon == "It is being taken back…"
    desk.answer(1)
    assert desk.toft.did[-1] == ("undo", "acme")


@pytest.mark.parametrize("answered", [0, 1, 2, 3])
def test_esc_after_ctrl_z_loses_nothing_however_far_that_is(desk, answered):
    saved(desk, "Call Anna")
    desk.window.undo()
    desk.answer(answered)
    desk.window.close()
    assert not desk.screen.visible
    assert not desk.screen.ended  # until all of it is done
    desk.answer()
    assert desk.screen.ended and not desk.screen.visible
    assert ("undo", "acme") in desk.toft.did
    again = Desk(desk.toft)
    again.answer()
    assert again.screen.text == "Call Anna" and again.window.thought.undoes is None


def test_esc_after_ctrl_z_says_first_what_no_draft_can_have(desk):
    desk.window.take([PICTURE])
    desk.window.save()
    desk.answer()
    desk.window.undo()
    desk.window.close()  # it is in this window alone, and not in its box yet
    assert desk.screen.visible and "the picture is not kept" in desk.view.wrong.message
    desk.answer()
    assert desk.view.file == PICTURE


def test_an_undo_that_is_refused_after_esc_comes_back_to_say_so(desk):
    saved(desk, "Call Anna")
    desk.toft.refuses["undo"] = refused("CHANGED_SINCE", "it was changed since")
    desk.window.undo()
    desk.window.close()
    desk.answer()
    assert (desk.screen.visible, desk.view.wrong.message) == (True, "it was changed since")
    assert desk.toft.texts("acme") == []  # it is captured still
    desk.window.close()
    desk.answer()
    assert desk.screen.ended


def test_ctrl_z_while_one_is_saved_is_about_that_one(desk):
    desk.window.toggle_stays_open()
    saved(desk, "One")
    desk.wait(2000)
    desk.type("Two")
    desk.window.save()
    assert desk.window.undo() and desk.window.undo()
    assert desk.view.saved.said == "Saving to acme…"
    assert desk.view.saved.soon == "It is taken back as soon as it is there."
    desk.answer()
    assert (desk.screen.text, desk.view.saved) == ("Two", None)
    assert desk.toft.undone == [("acme", "Two")]


def test_ctrl_z_is_never_about_one_that_does_not_show(desk):
    for text in ("One", "Two"):
        desk.type(text)
        desk.window.save()
    until_captured(desk, 1)
    assert (desk.view.saved.said, desk.view.can_undo) == ("Saving to acme…", False)
    desk.window.undo()
    desk.answer()
    assert desk.toft.undone == [("acme", "Two")]


def test_the_one_before_can_no_longer_be_taken_back_once_the_next_is_sent(desk):
    saved(desk, "One")
    assert desk.view.can_undo
    desk.toft.report = {"added": False}  # the Library has it
    desk.window.take([PICTURE])
    desk.window.save()
    assert not desk.view.can_undo
    desk.answer()
    desk.window.undo()  # nothing was captured, so there is nothing to take back
    desk.answer()
    assert desk.toft.undone == []


def test_one_that_is_refused_is_not_taken_back_when_it_is_captured_later(desk):
    desk.toft.refuses["capture"] = refused("TITLE_TAKEN")
    desk.type("One")
    desk.window.save()
    desk.window.undo()
    desk.answer()
    assert (desk.screen.text, desk.view.wrong.code) == ("One", "TITLE_TAKEN")
    del desk.toft.refuses["capture"]
    desk.window.save()
    desk.answer()
    assert desk.view.saved.said == "Saved to acme’s Inbox" and not desk.toft.undone


def test_one_that_was_captured_already_says_so_and_has_no_undo_here(desk):
    desk.toft.report = {"already": True, "added": False}
    saved(desk, "One")
    assert desk.view.saved.what == "Note: One. It was captured already, and is there once"
    assert not desk.view.saved.can_undo


def test_what_is_typed_while_one_is_taken_back_stays(desk):
    saved(desk, "One")
    desk.window.undo()
    desk.type("Two")
    assert desk.view.told == "The one before is being taken back."
    desk.answer()
    assert (desk.screen.text, desk.view.others) == ("Two", "Not captured: “One”")


def test_what_toft_says_of_one_is_said_when_the_next_is_on_its_way_already(desk):
    desk.toft.warnings = ("another has that title",)
    desk.type("One")
    desk.window.save()
    desk.type("Two")
    desk.window.save()
    until_captured(desk, 1)
    desk.toft.warnings = ()
    desk.wait(10_000)
    assert desk.screen.visible  # until it is read
    assert desk.view.saved.warnings == ("Note: One: another has that title",)


def test_an_undo_that_fails_says_why_and_the_window_stays(desk):
    desk.type("Call Anna")
    desk.window.save()
    desk.answer()
    desk.toft.refuses["undo"] = refused("CHANGE_NOT_FOUND", "no change to undo")
    desk.window.undo()
    desk.wait(10_000)
    assert desk.view.saved.wrong.code == "CHANGE_NOT_FOUND"
    assert desk.screen.visible


def test_the_next_thought_can_be_typed_while_the_one_before_is_saved(desk):
    desk.type("One")
    desk.window.save()
    desk.type("T")
    assert desk.view.saved is None and "still being saved" in desk.view.told
    desk.answer()
    assert (desk.screen.text, desk.view.saved) == ("T", None)
    assert desk.view.told == "Saved to acme’s Inbox: Note: One" and desk.view.can_undo
    desk.wait(60_000)
    assert desk.screen.visible  # something is typed there
    desk.type("Two")
    desk.window.save()
    desk.answer()
    assert [one.text for _, one in desk.toft.captured] == ["One", "Two"]


def test_the_second_of_two_quick_presses_does_nothing(desk):
    desk.type("One")
    desk.window.save()
    desk.answer()
    desk.window.save()
    assert desk.view.wrong is None and desk.view.saved.said == "Saved to acme’s Inbox"
    desk.wait(500)
    desk.window.save()
    assert desk.view.wrong.code == "VALUE_REQUIRED"
    assert len(desk.toft.captured) == 1


def test_what_toft_refuses_is_in_the_box_again_with_why(desk):
    desk.toft.refuses["capture"] = refused("SECRET_IN_TEXT")
    desk.type("One")
    desk.window.save()
    desk.answer()
    assert (desk.screen.text, desk.view.saved, desk.view.wrong.code) == (
        "One",
        None,
        "SECRET_IN_TEXT",
    )
    del desk.toft.refuses["capture"]
    desk.window.save()
    desk.answer()
    assert [one.text for _, one in desk.toft.captured] == ["One"]


def test_one_that_is_refused_waits_below_what_is_typed_by_then(desk):
    desk.toft.refuses["capture"] = refused("TITLE_TAKEN", "it is taken")
    desk.type("One")
    desk.window.save()
    desk.type("Two")
    desk.answer()
    assert (desk.screen.text, desk.view.others) == ("Two", "Not captured: “One”: it is taken")
    desk.window.open_left()
    desk.answer()
    assert (desk.screen.text, desk.view.wrong.code) == ("One", "TITLE_TAKEN")
    assert desk.view.others == "Not captured: “Two”"
    assert sorted(desk.toft.texts("acme")) == ["One", "Two"]


def test_a_large_file_is_captured_once_its_reader_says_so(desk):
    desk.window.take([File("dump.zip", 9_000_000_000)])
    desk.window.save()
    desk.answer()
    assert desk.view.can_confirm and desk.view.file.name == "dump.zip"
    desk.window.save()  # that is no yes
    desk.answer()
    assert not desk.toft.captured
    desk.window.save(confirm=True)
    desk.answer()
    assert desk.toft.captured[0][1].file.name == "dump.zip"


def test_a_file_that_the_library_has_captures_nothing_and_its_text_stays(desk):
    desk.toft.report = {"added": False}
    desk.toft.warnings = ("it is in the library's trash", "another has its title")
    desk.window.take([PICTURE])
    desk.window.save()
    desk.answer()
    assert desk.view.saved.said == "Nothing was captured" and not desk.view.saved.can_undo
    assert desk.view.saved.warnings == ("it is in the library's trash. another has its title.",)
    desk.wait(60_000)
    assert desk.screen.visible  # until it is read
    desk.window.take([PICTURE])
    desk.type("The lock tree")
    desk.window.save()
    desk.answer()
    assert (desk.screen.text, desk.view.wrong.code, desk.view.file) == (
        "The lock tree",
        "LIBRARY_FILE_THERE",
        None,
    )


# -- the level -----------------------------------------------------------------------------------


def test_a_level_that_is_picked_is_the_one_it_saves_to_and_the_text_goes_along(desk):
    desk.type("Call Anna")
    desk.wait(1100)
    assert desk.toft.texts("acme") == ["Call Anna"]
    desk.window.pick_number(3)
    desk.answer()
    assert (desk.view.level, desk.screen.text) == (NORTHWIND, "Call Anna")
    assert (desk.toft.texts("acme"), desk.toft.texts("northwind")) == ([], ["Call Anna"])
    desk.window.save()
    desk.answer()
    assert [level for level, _ in desk.toft.captured] == ["northwind"]


def test_a_text_that_went_to_another_level_is_another_there(desk):
    """The console may have captured the draft of the first level meanwhile, by its word."""
    desk.type("Call Anna")
    desk.wait(1100)
    before = desk.window.thought.once
    desk.window.pick_number(3)
    desk.window.save()
    desk.answer()
    ((level, thought),) = desk.toft.captured
    assert level == "northwind" and thought.once != before


def test_the_draft_is_in_the_new_level_before_it_goes_from_the_one_before(desk):
    desk.type("Call Anna")
    desk.wait(1100)
    desk.toft.did.clear()
    desk.window.pick_number(3)
    desk.answer()
    assert [one for one in desk.toft.did if one[0] in ("keep", "drop")] == [
        ("keep", "northwind"),
        ("drop", "acme"),
    ]


def test_one_captured_while_its_draft_is_still_written_leaves_no_draft(desk):
    desk.type("Call Anna")
    desk.window.pick_number(1)
    desk.window.pick_number(2)  # before the draft in the first is written
    desk.window.save()
    desk.answer()
    desk.wait(1200)
    assert [level for level, _ in desk.toft.captured] == ["acme"]
    assert (desk.toft.texts("acme"), desk.toft.texts("personal")) == ([], [])


def test_an_archived_level_is_refused_and_the_level_stays_as_it_was(desk):
    desk.type("Call Anna")
    desk.window.pick_number(4)
    assert desk.view.level == ACME
    assert desk.view.refused.code == "TENANT_ARCHIVED"
    assert "goes to acme now" in desk.view.refused.hint
    desk.window.save()
    desk.answer()
    assert [level for level, _ in desk.toft.captured] == ["acme"]


def test_a_level_archived_meanwhile_is_refused_and_the_text_stays(desk):
    desk.toft.refuses["capture"] = refused("TENANT_ARCHIVED")
    desk.type("Call Anna")
    desk.window.save()
    desk.answer()
    assert (desk.view.level.archived, desk.screen.text) == (True, "Call Anna")
    del desk.toft.refuses["capture"]
    desk.window.save()  # it knows by now, and does not ask
    desk.answer()
    assert (desk.toft.captured, desk.view.wrong.code) == ([], "TENANT_ARCHIVED")
    desk.window.pick_number(1)
    desk.window.save()
    desk.answer()
    assert [level for level, _ in desk.toft.captured] == ["personal"]


def test_picking_a_level_while_one_is_sent_does_not_move_that_one(desk):
    desk.type("One")
    desk.window.save()
    desk.window.pick_number(3)
    desk.type("Two")
    desk.window.save()
    desk.answer()
    assert [(level, one.text) for level, one in desk.toft.captured] == [
        ("acme", "One"),
        ("northwind", "Two"),
    ]


def test_one_that_is_refused_shows_the_level_that_it_was_sent_to(desk):
    desk.toft.refuses["capture"] = refused("TITLE_TAKEN")
    desk.type("One")
    desk.window.save()
    desk.window.pick_number(3)
    desk.answer()
    assert (desk.view.level, desk.screen.text) == (ACME, "One")


def test_a_window_that_begins_in_an_archived_level_says_so_and_keeps_nothing_there():
    desk = Desk(FakeToft(), OLDCO)
    desk.answer()
    assert desk.view.refused.code == "TENANT_ARCHIVED"
    desk.type("One")
    desk.window.save()
    assert desk.view.wrong.code == "TENANT_ARCHIVED" and not desk.toft.captured


# -- what was typed is kept ----------------------------------------------------------------------


def test_what_is_typed_is_a_draft_within_two_seconds_while_one_types_on(desk):
    for n in range(1, 21):
        desk.type("x" * n)
        desk.wait(100)
    kept = desk.toft.texts("acme")
    assert kept and len(kept[0]) >= 10
    desk.wait(1100)
    assert desk.toft.texts("acme") == ["x" * 20]


def test_esc_closes_at_once_and_the_text_is_there_the_next_time(desk):
    desk.type("Call Anna\nabout the lock")
    desk.window.close()
    assert not desk.screen.visible and not desk.screen.ended  # until it is kept
    desk.answer()
    assert desk.screen.ended
    again = Desk(desk.toft)
    again.answer()
    assert again.screen.text == "Call Anna\nabout the lock"


def test_a_text_that_was_left_says_from_when_and_can_be_emptied(toft):
    typed_at = datetime(2026, 12, 23, 17, 52)
    toft.drafts["acme"] = {"a": Thought(id="a", text="Compare", number=3, typed_at=typed_at)}
    desk = Desk(toft)
    desk.answer()
    assert desk.view.still_here == "Still here from yesterday 17:52: it was not captured."
    desk.window.empty()
    desk.wait(1100)
    assert (desk.toft.texts("acme"), desk.view.still_here) == ([], None)
    assert desk.screen.before == "Compare"


def test_which_day_it_is_toft_s_clock_says_in_the_owner_s_own_time(toft):
    typed_at = datetime(2031, 5, 5, 23, 50)
    toft.drafts["acme"] = {"a": Thought(id="a", text="Compare", number=3, typed_at=typed_at)}
    screen = Shown()
    with clock_at(datetime(2031, 5, 6, 0, 5)):  # with no zone: the computer's own
        screen.window = Window(
            screen, lambda work, then, _: then(work()), toft, ACME, toft.levels()
        )
        screen.window.begin()
    assert screen.view.still_here == "Still here from yesterday 23:50: it was not captured."


def test_what_is_typed_before_toft_is_ready_stays_and_the_other_waits_below(toft):
    toft.drafts["acme"] = {"a": Thought(id="a", text="Compare", number=3)}
    desk = Desk(toft)
    desk.type("Call Anna")
    desk.answer()
    assert (desk.screen.text, desk.view.others) == ("Call Anna", "Not captured: “Compare”")
    desk.window.open_left()
    desk.wait(1100)
    assert (desk.screen.text, desk.view.others) == ("Compare", "Not captured: “Call Anna”")
    assert sorted(desk.toft.texts("acme")) == ["Call Anna", "Compare"]


def test_one_left_in_another_level_is_named_with_it_and_opens_there(toft):
    toft.drafts["northwind"] = {"a": Thought(id="a", text="Compare", number=3)}
    desk = Desk(toft)
    desk.answer()
    assert desk.screen.text == "" and desk.view.level == ACME
    assert desk.view.others == "Not captured in northwind: “Compare”"
    desk.window.open_left()
    assert (desk.view.level, desk.screen.text) == (NORTHWIND, "Compare")


def test_a_draft_that_cant_be_written_is_said_and_esc_asks_once(desk):
    desk.toft.refuses["keep"] = refused("DISK_FULL", "the disk is full")
    desk.type("Call Anna")
    desk.wait(1100)
    assert "the disk is full" in desk.view.note
    desk.window.close()
    assert desk.screen.visible and desk.view.wrong.code == "DISK_FULL"
    desk.window.close()
    desk.answer()
    assert desk.screen.ended


def test_a_window_that_closed_before_it_knew_comes_back_with_the_text(desk):
    desk.toft.refuses["keep"] = refused("DISK_FULL")
    desk.type("Call Anna")
    desk.window.close()
    assert not desk.screen.visible
    desk.answer()
    assert (desk.screen.visible, desk.screen.ended) == (True, False)
    assert (desk.screen.text, desk.view.wrong.code) == ("Call Anna", "DISK_FULL")
    desk.window.close()
    desk.answer()
    assert desk.screen.ended


def test_esc_again_while_it_finishes_out_of_sight_lets_nothing_go(desk):
    """Two quick ones: the second is not the answer to what the window had no time to say."""
    desk.toft.refuses["keep"] = refused("DISK_FULL")
    desk.type("Call Anna")
    desk.window.close()
    desk.window.close()
    desk.answer()
    assert (desk.screen.visible, desk.screen.ended) == (True, False)
    assert desk.view.wrong.code == "DISK_FULL"


def test_what_was_let_go_stays_so_however_often_esc_is_pressed(desk):
    desk.toft.refuses["keep"] = refused("DISK_FULL")
    desk.type("Call Anna")
    desk.wait(1100)
    desk.window.close()
    desk.answer()
    assert (desk.screen.visible, desk.view.wrong.code) == (True, "DISK_FULL")
    desk.window.close()  # that lets it go, and is tried once more all the same
    desk.window.close()
    desk.answer()
    assert (desk.screen.visible, desk.screen.ended) == (False, True)


def test_what_is_typed_while_its_draft_is_written_is_written_too(desk):
    desk.type("Call Anna")
    desk.wait(1100, answers=False)  # it is asked for, and the answer takes its time
    desk.type("Call Anna and Bo")
    desk.wait(1100, answers=False)
    desk.answer()
    desk.wait(1100)
    assert desk.toft.texts("acme") == ["Call Anna and Bo"]


def test_what_is_sent_at_once_is_a_draft_before_it_is_captured(desk):
    desk.toft.did.clear()
    saved(desk, "Call Anna")
    assert [name for name, _ in desk.toft.did] == ["keep", "capture"]


def test_a_draft_is_tried_again_by_itself(desk):
    desk.toft.refuses["keep"] = refused("CATALOG_BUSY")
    desk.type("Call Anna")
    desk.wait(1100)
    del desk.toft.refuses["keep"]
    desk.wait(5100)
    assert desk.toft.texts("acme") == ["Call Anna"] and desk.view.note is None


@pytest.mark.parametrize("wait", [0, 500])
def test_esc_before_the_draft_is_written_says_what_it_will_leave_out(desk, wait):
    desk.type(f"Call Anna\npassword={'Hunter2' * 3}\nabout the lock")
    desk.wait(wait)
    desk.window.close()
    assert desk.screen.visible and desk.view.wrong.code == "SECRET_IN_TEXT"
    desk.window.close()
    desk.answer()
    assert desk.screen.ended


@pytest.mark.parametrize("why", ["password", "picture"])
def test_esc_says_first_what_is_not_kept(desk, why):
    if why == "password":
        desk.toft.kept = Kept(whole=False)
        desk.type("Call Anna\npassword=x")
    else:
        desk.window.take([PICTURE])
        desk.type("The lock tree")
    desk.wait(1100)
    desk.window.close()
    assert desk.screen.visible and "not kept when this closes" in desk.view.wrong.message
    desk.window.close()
    desk.answer()
    assert desk.screen.ended


def test_a_letter_after_that_and_it_asks_again(desk):
    desk.window.take([PICTURE])
    desk.window.close()
    desk.type("more")
    desk.window.close()
    assert desk.screen.visible


def test_a_draft_that_somebody_else_took_is_written_as_one_of_its_own(desk):
    desk.type("Call Anna")
    before = desk.window.thought.id
    desk.toft.kept = Kept(ours=False)
    desk.wait(1100)
    desk.toft.kept = Kept()
    assert desk.window.thought.id != before
    assert "This is a new one" in desk.view.note
    desk.wait(1100)
    assert list(desk.toft.drafts["acme"]) == [desk.window.thought.id]  # and that one's is gone


def test_one_taken_elsewhere_as_it_is_sent_is_captured_with_what_was_typed_since(desk):
    desk.type("Call Anna")
    desk.wait(1100)
    taken = desk.window.thought.once  # the console captures it
    desk.toft.kept = Kept(ours=False)
    desk.type("Call Anna and Bo")
    desk.window.save()
    desk.answer(1)
    desk.toft.kept = Kept()
    desk.answer()
    ((_, captured),) = desk.toft.captured
    assert captured.text == "Call Anna and Bo" and captured.once != taken
    assert desk.toft.texts("acme") == []


@pytest.mark.parametrize("change", ["", " and Bo"])
def test_one_from_an_earlier_window_is_the_same_until_it_is_changed(toft, change):
    left = Thought(id="a", text="Call Anna", number=3)
    toft.drafts["acme"] = {"a": left}
    desk = Desk(toft)
    desk.answer()
    desk.type(f"Call Anna{change}")
    desk.window.save()
    desk.answer()
    ((_, captured),) = toft.captured
    assert (captured.once == left.once) is not change
    assert toft.texts("acme") == []


def test_one_that_was_refused_is_another_once_it_is_changed(desk):
    desk.toft.refuses["capture"] = refused("CATALOG_BUSY")  # it may be captured all the same
    desk.type("Call Anna")
    desk.window.save()
    desk.answer()
    first = desk.window.thought.once
    desk.window.save()
    desk.answer()
    assert desk.window.thought.once == first
    del desk.toft.refuses["capture"]
    desk.type("Call Bo")
    desk.window.save()
    desk.answer()
    assert desk.toft.captured[-1][1].once != first and desk.toft.texts("acme") == []


def test_the_window_waits_for_what_is_sent_and_comes_back_when_it_is_refused(desk):
    desk.toft.refuses["capture"] = refused("TITLE_TAKEN")
    desk.type("One")
    desk.window.save()
    desk.window.close()
    assert not desk.screen.visible and not desk.screen.ended
    desk.answer()
    assert (desk.screen.visible, desk.screen.text, desk.screen.ended) == (True, "One", False)


# -- its key again -------------------------------------------------------------------------------


def test_a_second_press_brings_it_to_the_front_with_its_text_and_its_level(desk):
    desk.type("Call Anna")
    desk.window.pressed_again(NORTHWIND, desk.toft.levels())
    assert (desk.screen.appeared, desk.screen.text, desk.view.level) == (1, "Call Anna", ACME)


def test_with_nothing_in_it_it_begins_where_a_new_one_would(desk):
    desk.window.pressed_again(NORTHWIND, desk.toft.levels())
    assert desk.view.level == NORTHWIND


def test_the_level_that_a_second_start_names_is_where_it_goes(desk):
    desk.window.pressed_again(NORTHWIND, desk.toft.levels(), is_asked=True)
    assert (desk.view.level, desk.view.asked) == (NORTHWIND, None)
    desk.type("Call Anna")
    desk.window.save()
    desk.window.pressed_again(ACME, desk.toft.levels(), is_asked=True)  # while that is saved
    assert desk.view.level == ACME
    desk.answer()
    assert [level for level, _ in desk.toft.captured] == ["northwind"]
    assert (desk.view.level, desk.view.saved) == (ACME, None)
    assert desk.view.told == "Saved to northwind’s Inbox: Note: Call Anna" and desk.view.can_undo
    desk.wait(60_000)
    assert desk.screen.visible  # its reader pressed the key to type the next one
    saved(desk, "Call Bo")
    assert desk.view.saved.said == "Saved to acme’s Inbox"


def test_a_text_that_is_typed_stays_where_it_is_and_the_window_says_so(desk):
    desk.type("Call Anna")
    desk.window.pressed_again(NORTHWIND, desk.toft.levels(), is_asked=True)
    said = "This still goes to acme. You asked for northwind since."
    assert (desk.view.level, desk.view.asked) == (ACME, (said, NORTHWIND))
    desk.type("Call Anna on Monday")
    assert desk.view.asked is not None
    desk.window.pick_number(3)
    assert (desk.view.level, desk.view.asked) == (NORTHWIND, None)
    desk.window.save()
    desk.answer()
    assert [level for level, _ in desk.toft.captured] == ["northwind"]


@pytest.mark.parametrize("does", ["captured", "its own level is picked", "asked for again"])
def test_that_is_said_until_it_is_settled(desk, does):
    desk.type("Call Anna")
    desk.window.pressed_again(NORTHWIND, desk.toft.levels(), is_asked=True)
    if does == "captured":
        desk.window.save()
        desk.type("The next one")
    elif does == "its own level is picked":
        desk.window.pick_number(2)
    else:
        desk.window.pressed_again(ACME, desk.toft.levels(), is_asked=True)
    assert (desk.view.level, desk.view.asked) == (ACME, None)


@pytest.mark.parametrize("text", ["", "Call Anna"])
def test_an_archived_level_that_a_second_start_names_is_refused(desk, text):
    desk.type(text)
    desk.window.pressed_again(OLDCO, desk.toft.levels(), is_asked=True)
    assert desk.view.refused.code == "TENANT_ARCHIVED"
    assert desk.view.level == (ACME if text else OLDCO)  # as a window that begins there


def test_what_was_typed_and_emptied_leaves_no_draft_where_it_was(desk):
    desk.type("Call Anna")
    desk.wait(1100)
    desk.type("")
    desk.window.pressed_again(NORTHWIND, desk.toft.levels())
    desk.wait(1100)
    assert (desk.view.level, desk.toft.texts("acme")) == (NORTHWIND, [])


def test_a_press_while_it_finishes_out_of_sight_shows_it_again(desk):
    desk.type("Call Anna")
    desk.window.close()
    desk.window.pressed_again(PERSONAL, desk.toft.levels())
    desk.answer()
    assert (desk.screen.visible, desk.screen.ended, desk.screen.text) == (True, False, "Call Anna")


# -- what a text is taken for --------------------------------------------------------------------


def test_what_the_line_says_shows_as_chips_and_one_press_puts_it_back(desk):
    fri = {"what": "day", "words": "fri", "value": "2026-12-25"}
    desk.toft.line = Line("Call Anna", [fri], read_on="2026-12-24")
    desk.window.pick_kind("task")
    desk.type("Call Anna fri")
    desk.wait(130)
    assert desk.view.read == (("Due tomorrow", "fri"),)
    assert desk.view.title == ("Title:", "Call Anna")
    desk.window.put_back("fri")
    assert (desk.view.read, desk.window.thought.keep) == ((), ("fri",))
    desk.type("Call Anna friday")
    assert desk.window.thought.keep == ()


def test_an_answer_that_comes_late_says_nothing_of_what_was_typed_since(desk):
    desk.toft.line = Line("Old", [{"what": "tag", "words": "#a", "value": "a"}])
    desk.window.pick_kind("task")
    desk.type("One #a")
    desk.wait(130, answers=False)
    desk.type("One two")
    desk.answer(1)
    assert desk.view.read == ()


def test_a_web_address_alone_is_a_link_until_its_reader_says_otherwise(desk):
    desk.type("https://docs.python.org")
    assert (desk.view.kind, "so it is a link" in desk.view.took) == ("link", True)
    desk.window.pick_kind("note")
    assert (desk.view.kind, desk.view.took) == ("note", None)


def test_a_paste_of_lines_is_one_thing(desk):
    desk.type("One\ntwo\nthree", pasted=True)
    assert desk.view.took == "3 lines, so it stays one note: the first line is its title."


def test_a_line_for_the_log_names_the_log(desk):
    desk.window.pick_kind("log")
    desk.type("Restarted it")
    assert (desk.view.to, desk.view.title) == (
        "to today’s log of",
        ("The line:", "14:05 Restarted it"),
    )


def test_a_picture_is_a_file_and_ctrl_z_takes_it_out(desk):
    desk.window.take([PICTURE])
    assert (desk.view.kind, desk.view.took) == (
        "file",
        "A picture, so it is a file now, named by its time.",
    )
    assert desk.window.undo() and desk.view.file is None
    assert not desk.window.undo()  # now it is the text's own


@pytest.mark.parametrize(
    ("files", "folders", "code"),
    [([PICTURE, PICTURE], 0, "ONE_FILE"), ([], 1, "NOT_A_FILE")],
)
def test_more_than_one_file_or_a_folder_is_refused(desk, files, folders, code):
    desk.window.take(files, folders)
    assert (desk.view.wrong.code, desk.view.file) == (code, None)


def test_a_second_file_does_not_take_the_place_of_the_first(desk):
    desk.window.take([PICTURE])
    desk.window.take([File("b.csv", 1)])
    assert (desk.view.wrong.code, desk.view.file) == ("ONE_FILE", PICTURE)


def test_the_key_of_a_file_chooses_one_the_second_time(desk):
    desk.window.pick_kind("file")
    assert desk.screen.chooses == 0
    desk.window.pick_kind("file")
    assert desk.screen.chooses == 1
