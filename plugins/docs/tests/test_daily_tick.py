"""Ticking a line of a daily log from outside its editor (`docs.daily_tick`): that line and no
other, with an undo, and nobody's text is lost by it."""

from __future__ import annotations

from datetime import time

import pytest

from .conftest import FRIDAY, MONDAY, daily, new, ok, refused, rows, show
from .test_daily_lines import lines, said, save

PLAN = "## Plan\n\n- [ ] Ask Bo\n  - [ ] and Anna\n- [ ] Ask Bo\n- [ ] Load\n\n## Log\n"


def text_of(s) -> str:
    return show(s, daily(s)["id"])["text"]


def tick(s, line: int, **params):
    return ok(s.dispatch("docs.daily_tick", line=line, **params))


def key(s, line: int) -> str:
    return next(one["key"] for one in lines(s)["plan"] if one["line"] == line)


def test_that_line_is_ticked_and_nothing_else_changes(s, on):
    id_ = save(s, PLAN)
    done = tick(s, 5, key=key(s, 5))
    assert text_of(s) == PLAN.replace("- [ ] Ask Bo\n- [ ] Load", "- [x] Ask Bo\n- [ ] Load")
    assert (done["id"], done["line"], done["already"], done["day"]) == (id_, 5, False, "2026-12-14")
    assert done["undo"] and done["edit"] == lines(s)["edit"]


def test_undo_takes_off_that_tick(s, on):
    save(s, PLAN)
    one, two = tick(s, 3), tick(s, 6)
    undone = ok(s.dispatch("docs.undo", run_id=one["undo"]))
    assert undone["undone"] == "docs.daily_tick"
    assert text_of(s) == PLAN.replace("[ ] Load", "[x] Load")
    refused(s.dispatch("docs.undo", run_id=one["undo"]), "CHANGE_NOT_FOUND")
    (left,) = ok(s.dispatch("docs.undoable"))["changes"]
    assert (left["run_id"], left["operation"]) == (two["undo"], "docs.daily_tick")
    ok(s.dispatch("docs.undo", run_id=two["undo"]))
    assert text_of(s) == PLAN


def test_a_line_that_came_before_it_since_moves_it_and_no_more(s, on):
    """The page listed it as the sixth."""
    save(s, PLAN)
    was = key(s, 6)
    save(s, PLAN.replace("## Plan\n\n", "## Plan\n\n- [ ] New\n"))
    done = tick(s, 6, key=was)
    assert done["line"] == 7 and "- [x] Load" in text_of(s) and text_of(s).count("[x]") == 1


@pytest.mark.parametrize("now", ["- [ ] Load the orders", "- Load", "", "- [ ] Load\n  - [ ] x"])
def test_a_line_that_was_changed_since_it_was_listed_is_not_ticked(s, on, now):
    save(s, PLAN)
    was = key(s, 6)
    save(s, PLAN.replace("- [ ] Load", now))
    before = text_of(s)
    refused(s.dispatch("docs.daily_tick", line=6, key=was), "LINE_CHANGED")
    assert text_of(s) == before


def test_of_two_that_say_the_same_only_the_one_that_stands_there_is_meant(s, on):
    text = "## Plan\n\n- [ ] Ask Bo\n- [ ] Ask Bo\n"
    save(s, text)
    was = key(s, 4)
    assert was == key(s, 3)
    tick(s, 4, key=was)
    assert text_of(s) == "## Plan\n\n- [ ] Ask Bo\n- [x] Ask Bo\n"
    save(s, "## Plan\n\n- [ ] first\n\n- [ ] Ask Bo\n- [ ] Ask Bo\n")  # neither is the fourth now
    refused(s.dispatch("docs.daily_tick", line=4, key=was), "LINE_CHANGED")


NESTED = "## Plan\n\n- [ ] Mail\n  - [ ] Bo\n  - [ ] Ana\n    - [ ] twice\n- [ ] Load\n"


@pytest.mark.parametrize("order", [(3, 4, 5, 6, 7), (7, 6, 5, 4, 3), (4, 5, 3, 6, 7)])
def test_the_lines_of_one_list_are_ticked_one_after_the_other(s, on, order):
    """Each by the key it was listed with, before any of them was ticked: neither a tick under a
    line nor one beside it makes it another line."""
    save(s, NESTED)
    listed = {line: key(s, line) for line in order}
    for n, line in enumerate(order, 1):
        assert tick(s, line, key=listed[line])["line"] == line
        assert text_of(s).count("[x]") == n
    assert {line: key(s, line) for line in order} == listed


def test_two_of_one_list_that_say_the_same_are_ticked_one_after_the_other(s, on):
    save(s, "- [ ] Mail\n  - [ ] Bo\n  - [ ] Bo\n")
    listed = key(s, 3)
    assert listed == key(s, 2)
    assert [tick(s, line, key=listed)["line"] for line in (2, 3)] == [2, 3]
    assert text_of(s).count("- [x] Bo") == 2


def test_a_line_that_moved_is_found_also_after_a_tick_beside_it(s, on):
    save(s, NESTED)
    was = key(s, 5)
    tick(s, 4)
    save(s, text_of(s).replace("- [ ] Mail", "- [ ] First\n- [ ] Mail"))
    assert tick(s, 5, key=was)["line"] == 6
    assert "- [x] Ana" in text_of(s) and text_of(s).count("[x]") == 2


@pytest.mark.parametrize("line", ["- [ ] Mail", "  - [ ] Ana", "    - [ ] twice"])
def test_a_line_that_was_reworded_is_refused_also_after_a_tick_beside_it(s, on, line):
    save(s, NESTED)
    n = NESTED.splitlines().index(line) + 1
    was = key(s, n)
    tick(s, 4, key=key(s, 4))
    save(s, text_of(s).replace(line, f"{line} and Eva"))
    before = text_of(s)
    refused(s.dispatch("docs.daily_tick", line=n, key=was), "LINE_CHANGED")
    assert text_of(s) == before


def test_one_that_is_ticked_stays_so_and_makes_no_version(s, on):
    save(s, PLAN)
    tick(s, 6)
    before = lines(s)["edit"]
    again = tick(s, 6)
    assert again["already"] is True and "undo" not in again and lines(s)["edit"] == before


@pytest.mark.parametrize("line", [0, 1, 7, 99])
def test_a_number_that_is_no_checklist_line_is_refused(s, on, line):
    save(s, PLAN)
    error = refused(s.dispatch("docs.daily_tick", line=line), "LINE_NOT_FOUND")
    assert "toft today" in error.hint


def test_without_a_log_there_is_nothing_to_tick(s, on):
    refused(s.dispatch("docs.daily_tick", line=3), "DAILY_LOG_NOT_FOUND")
    id_ = save(s, PLAN)
    ok(s.dispatch("docs.delete", doc=id_))
    refused(s.dispatch("docs.daily_tick", line=3), "DOCUMENT_TRASHED")


def test_after_midnight_the_tick_goes_to_the_log_that_the_page_shows(s, on):
    on(FRIDAY, time(23, 59))
    id_ = save(s, PLAN)
    was = key(s, 6)
    on(MONDAY, time(0, 1))
    other = save(s, PLAN)
    done = tick(s, 6, key=was, day="2026-12-11")
    assert done["id"] == id_ and "- [x] Load" in show(s, id_)["text"]
    assert "[x]" not in show(s, other)["text"]


def test_what_is_typed_in_an_open_editor_is_not_lost_and_gets_the_tick(s, on):
    id_ = save(s, PLAN)
    base = show(s, id_)["edit"]
    done = tick(s, 6)
    typed = PLAN.replace("## Log\n", "## Log\n\nTyped\n")
    kept = ok(s.dispatch("docs.draft", id=id_, text=typed, base=base, writer="w", number=1))
    assert kept["kept"] is True and "- [x] Load" in kept["text"]
    assert text_of(s) == typed.replace("- [ ] Load", "- [x] Load")
    ok(s.dispatch("docs.undo", run_id=done["undo"]))
    assert text_of(s) == typed
    last = typed.replace("Typed", "Typed more")
    ok(s.dispatch("docs.draft", id=id_, text=last, base=base, writer="w", number=2))
    assert text_of(s) == last


def test_a_line_that_was_typed_over_meanwhile_is_left_as_it_was_typed(s, on):
    id_ = save(s, PLAN)
    base = show(s, id_)["edit"]
    tick(s, 6)
    typed = PLAN.replace("- [ ] Load", "- [ ] Load the orders")
    ok(s.dispatch("docs.draft", id=id_, text=typed, base=base, writer="w", number=1))
    assert text_of(s) == typed


def test_it_can_t_be_undone_once_the_line_was_changed(s, on):
    save(s, PLAN)
    done = tick(s, 6)
    for now in ("- [x] Load the orders", "- [ ] Load"):
        save(s, PLAN.replace("- [ ] Load", now))
        error = refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGED_SINCE")
        assert "the lines were changed since, or are gone" in error.message


THREE = "## Plan\n\n- [ ] Ask Bo\n- [ ] Ask Bo\n- [ ] Ask Bo\n\n## Log\n"


def three(*ticked: int) -> str:
    text = THREE.splitlines(keepends=True)
    return "".join(
        one.replace("[ ]", "[x]") if n in ticked else one for n, one in enumerate(text, 1)
    )


@pytest.mark.parametrize("line", [3, 4, 5])
def test_an_undo_takes_off_its_own_tick_of_three_lines_that_say_the_same(s, on, line):
    save(s, THREE)
    runs = {n: tick(s, n)["undo"] for n in (line, *{3, 4, 5} - {line})}
    ok(s.dispatch("docs.undo", run_id=runs.pop(line)))
    assert text_of(s) == three(*runs)

    def since(text: str) -> str:
        """With a line above them, and one that says the same in a part before and one after."""
        more = text.replace("## Plan\n\n", "## Plan\n\n- [ ] New\n")
        return f"- [x] Ask Bo\n\n{more}\n- [x] Ask Bo\n"

    save(s, since(text_of(s)))
    for n in sorted(runs, reverse=True):
        ok(s.dispatch("docs.undo", run_id=runs.pop(n)))
        assert text_of(s) == since(three(*runs))


@pytest.mark.parametrize("since", ["one more", "one less"])
def test_an_undo_that_can_t_say_which_of_the_same_it_was_is_refused_and_says_why(s, on, since):
    save(s, THREE)
    done = tick(s, 4)
    tick(s, 3)
    tick(s, 5)
    same = "- [x] Ask Bo\n"
    now = text_of(s).replace(same * 3, same * (4 if since == "one more" else 2))
    save(s, now)
    error = refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert "says the same came or went since" in error.message
    assert text_of(s) == now


@pytest.mark.parametrize(("pairs", "by_now"), [(2, 1), (1, 2)])
def test_an_undo_is_refused_when_what_is_beside_those_alike_came_or_went_with_them(
    s, on, pairs, by_now
):
    """A line beside them says which it was only while it is there once itself."""
    pair = "- [ ] Ask Bo\n- [ ] Mail\n"
    save(s, pair * pairs)
    done = tick(s, 1)
    now = pair.replace("[ ] Ask", "[x] Ask") * by_now
    save(s, now)
    error = refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert "says the same came or went since" in error.message
    assert text_of(s) == now


def test_a_rename_since_is_no_change_of_the_line(s, on):
    id_ = new(s, "Slot plan")
    save(s, "## Plan\n\n- [ ] Read [[Slot plan]]\n")
    done = tick(s, 3)
    ok(s.dispatch("docs.rename", doc=id_, to="Slots"))
    assert "- [x] Read [[Slots]]" in text_of(s)
    ok(s.dispatch("docs.undo", run_id=done["undo"]))
    assert "- [ ] Read [[Slots]]" in text_of(s)


def test_the_last_log_s_offer_goes_on_beside_it(s, on):
    on(FRIDAY)
    save(s, "## Plan\n\n- [ ] Ask Bo\n")
    on(MONDAY)
    daily(s)
    carried = ok(s.dispatch("docs.daily_carry"))
    line = next(one["line"] for one in lines(s)["plan"])
    tick(s, line)
    refused(s.dispatch("docs.undo", run_id=carried["undo"]), "CHANGED_SINCE")
    assert [said(one) for one in lines(s)["plan"]] == ["Ask Bo"]


def test_a_line_carried_twice_is_not_put_in_again_for_a_tick(s, on):
    """What came into a text after it was offered is looked for there: a tick is no line."""
    on(FRIDAY)
    save(s, "## Plan\n\n- [ ] Ask Bo\n- [ ] Ask Anna\n")
    on(MONDAY)
    save(s, "## Plan\n\n- [ ] Load\n")
    offer = ok(s.dispatch("docs.daily_days"))["offer"]
    tick(s, 3)
    ok(s.dispatch("docs.daily_carry", lines=[3], of=offer["of"]))
    assert text_of(s) == "## Plan\n\n- [x] Load\n- [ ] Ask Bo\n"


def test_no_run_says_what_the_line_says(s, on):
    save(s, "## Plan\n\n- [ ] Bo has the flu\n")
    tick(s, 3)
    kept = str(rows("SELECT * FROM runs WHERE operation = 'docs.daily_tick'", module="runs"))
    assert "docs.daily_tick" in kept and "flu" not in kept
