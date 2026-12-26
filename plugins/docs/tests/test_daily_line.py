"""A line for today's log (`docs.daily_line`, `toft log`): it goes to the end of the Log section
with the time in front, nobody's text is lost by it, and undo takes out that line and no other."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, time, timedelta

import pytest

from toft.testing import inline_session
from toft_docs import clock

from .conftest import FRIDAY, MODULES, MONDAY, daily, new, ok, refused, rows, show

LOG = "## Plan\n\n## Log\n\n## Open questions\n"


def say(s, text: str, **params):
    return ok(s.dispatch("docs.daily_line", text=text, **params))


def text_of(s) -> str:
    return show(s, daily(s)["id"])["text"]


def save(s, text: str) -> str:
    id_ = daily(s)["id"]
    ok(s.dispatch("docs.save", doc=id_, text=text))
    return id_


def test_it_goes_to_the_end_of_the_log_with_the_time_in_front(s, on):
    on(MONDAY, time(9, 5))
    first = say(s, "Restarted the slot")
    on(MONDAY, time(14, 32))
    second = say(s, "Called Anna")

    assert first["made"] is True and second["made"] is False
    assert (second["id"], second["day"], second["at"]) == (first["id"], "2026-12-14", "14:32")
    assert second["title"] == "Daily log 2026-12-14"
    assert text_of(s) == (
        "## Plan\n\n## Log\n\n- 09:05 Restarted the slot\n- 14:32 Called Anna\n\n"
        "## Open questions\n"
    )
    unsorted = s.dispatch("artifacts.find", unsorted=True, type="document")
    assert ok(unsorted)["artifacts"] == []


def test_several_lines_are_one_entry(s, on):
    say(s, "Load failed\nORA-01555\n\nagain at 13")
    assert "- 12:00 Load failed\n  ORA-01555\n\n  again at 13\n\n## Open" in text_of(s)


@pytest.mark.parametrize("text", ["", "  \n\t "])
def test_nothing_is_no_line(s, on, text):
    error = refused(s.dispatch("docs.daily_line", text=text), "INVALID_PARAMS")
    assert "toft log" in error.hint
    assert ok(s.dispatch("docs.daily_days"))["id"] is None  # no log is made for it


def test_it_is_the_day_and_the_time_of_one_moment(s, monkeypatch):
    """A line that is written as the day ends has the day its time is of."""
    late = clock.now().astimezone().replace(
        year=2026, month=12, day=14, hour=23, minute=59, second=59
    )  # fmt: skip
    moments = iter([late] + [late + timedelta(seconds=2)] * 50)
    monkeypatch.setattr(clock, "now", lambda: next(moments))
    said = say(s, "Last one")
    assert (said["day"], said["at"]) == ("2026-12-14", "23:59")


@pytest.mark.parametrize(
    ("was", "then"),
    [
        # renamed, or removed: one is begun at the end
        ("## Plan\n\n- [ ] a\n", "## Plan\n\n- [ ] a\n\n## Log\n\n- 12:00 Hello\n"),
        ("## Journal\n\ntext", "## Journal\n\ntext\n\n## Log\n\n- 12:00 Hello"),
        ("", "## Log\n\n- 12:00 Hello\n"),
        # in any case, at any level, and with what is under a heading in it
        ("# LOG:\n\nWords.\n\n## Later\n\nx\n", "# LOG:\n\nWords.\n\n## Later\n\nx\n\n- 12:00 Hello\n"),
        ("## Log\n- 09:00 a\n## Next\n", "## Log\n- 09:00 a\n- 12:00 Hello\n## Next\n"),
        ("## Log\r\n\r\n## Next\r\n", "## Log\r\n\r\n- 12:00 Hello\r\n\r\n## Next\r\n"),
        # code that nothing closes would swallow it
        ("## Log\n\n```\ncode\n", "## Log\n\n- 12:00 Hello\n\n## Log\n\n```\ncode\n"),
    ],
)  # fmt: skip
def test_where_it_goes_in_a_log_that_was_changed(s, on, was, then):
    save(s, was)
    say(s, "Hello")
    assert text_of(s) == then


def test_undo_takes_out_that_line_and_no_other(s, on):
    before = text_of(s)
    say(s, "one")
    two = say(s, "two")
    say(s, "three")
    done = ok(s.dispatch("docs.undo", run_id=two["undo"]))
    assert done["undone"] == "docs.daily_line" and done["removed"] == 1
    assert "- 12:00 one\n- 12:00 three\n" in text_of(s) and "two" not in text_of(s)
    refused(s.dispatch("docs.undo", run_id=two["undo"]), "CHANGE_NOT_FOUND")
    for left in ok(s.dispatch("docs.undoable"))["changes"]:
        assert left["operation"] == "docs.daily_line"
        ok(s.dispatch("docs.undo", run_id=left["run_id"]))
    assert text_of(s) == before


def test_undo_takes_a_section_it_began_only_when_nothing_else_is_in_it(s, on):
    save(s, "## Plan\n\nx\n")
    one = say(s, "one")
    two = say(s, "two")
    ok(s.dispatch("docs.undo", run_id=one["undo"]))
    assert text_of(s) == "## Plan\n\nx\n\n## Log\n\n- 12:00 two\n"
    ok(s.dispatch("docs.undo", run_id=two["undo"]))
    three = say(s, "three")
    ok(s.dispatch("docs.undo", run_id=three["undo"]))
    assert "three" not in text_of(s)


@pytest.mark.parametrize("change", ["- 12:00 two, or so", "- 12:00 two\n  - and more", "gone"])
def test_a_line_that_was_changed_since_stays(s, on, change):
    said = say(s, "two")
    text = text_of(s).replace("- 12:00 two", change)
    save(s, text)
    refused(s.dispatch("docs.undo", run_id=said["undo"]), "CHANGED_SINCE")
    assert text_of(s) == text


def test_an_hour_later_it_can_t_be_undone(s, on):
    said = say(s, "two")
    on(MONDAY, time(13, 1))
    refused(s.dispatch("docs.undo", run_id=said["undo"]), "CHANGE_NOT_FOUND")


def test_what_is_typed_in_an_open_editor_is_not_lost(s, on):
    """The editor read the log before the line came, and saves its own text after it."""
    id_ = daily(s)["id"]
    read = show(s, id_)
    ok(s.dispatch("docs.draft", id=id_, text=LOG + "\nTyped", base=read["edit"], writer="w",
                  number=1))  # fmt: skip
    said = say(s, "From a terminal")
    assert "Typed" in text_of(s) and "- 12:00 From a terminal" in text_of(s)
    more = LOG + "\nTyped, and more"
    kept = ok(s.dispatch("docs.draft", id=id_, text=more, base=read["edit"], writer="w", number=2))
    assert kept["kept"] is True
    assert "Typed, and more" in text_of(s) and text_of(s).count("From a terminal") == 1
    ok(s.dispatch("docs.undo", run_id=said["undo"]))
    assert "Typed, and more" in text_of(s) and "terminal" not in text_of(s)
    # and a text from before the line does not bring it back
    last = LOG + "\nTyped, and more, still"
    ok(s.dispatch("docs.draft", id=id_, text=last, base=read["edit"], writer="w", number=3))
    assert text_of(s) == last


def test_two_lines_at_the_same_moment_are_both_there(s, on):
    daily(s)

    def one(n: int) -> str:
        with inline_session(modules=MODULES) as other:
            return say(other, f"line {n}")["id"]

    with ThreadPoolExecutor(4) as pool:
        ids = set(pool.map(one, range(8)))
    assert len(ids) == 1
    assert sorted(line for line in text_of(s).splitlines() if "line" in line) == [
        f"- 12:00 line {n}" for n in range(8)
    ]


def test_carrying_over_and_a_line_do_not_get_in_each_other_s_way(s, on):
    on(FRIDAY)
    save(s, "## Plan\n\n- [ ] Ask Bo\n\n## Log\n")
    on(MONDAY)
    daily(s)
    carried = ok(s.dispatch("docs.daily_carry"))
    said = say(s, "Asked")
    ok(s.dispatch("docs.undo", run_id=carried["undo"]))
    assert "Ask Bo" not in text_of(s) and "- 12:00 Asked" in text_of(s)
    ok(s.dispatch("docs.undo", run_id=said["undo"]))
    assert "Asked" not in text_of(s)


def test_the_log_in_the_trash_gets_no_line(s, on):
    id_ = daily(s)["id"]
    ok(s.dispatch("docs.delete", doc=id_))
    said = say(s, "Hello")
    assert said["made"] is True and said["id"] != id_


def test_it_is_the_level_s_own(s, personal, on):
    said = say(s, "Of the tenant")
    refused(personal.dispatch("docs.show", doc=said["id"]), "DOCUMENT_NOT_FOUND")
    assert ok(personal.dispatch("docs.daily_days"))["id"] is None


def test_no_run_says_what_the_line_says(s, on):
    say(s, "Bo has the flu")
    kept = str(rows("SELECT * FROM runs", module="runs"))
    assert "docs.daily_line" in kept and "flu" not in kept
    assert new(s, "Other")  # the day's log is one document among others
    assert date.fromisoformat(show(s, daily(s)["id"])["title"][-10:]) == MONDAY
