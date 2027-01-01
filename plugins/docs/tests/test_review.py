"""The Review queue (`docs.review`): documents with open questions and what nobody looked at for a
while; that it is still right (`docs.still_right`); and an open question that is ticked where it
stands (`docs.tick_question`). Looking at the queue changes nothing."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, time, timedelta

import pytest

import toft_docs
import toft_query
import toft_work
from toft.core.errors import HandlerError
from toft.testing import clock_at, inline_session
from toft_docs import clock, questions
from toft_docs.checklist import unticked
from toft_docs.configs import DocsConfig

from .conftest import (
    QUESTIONS,
    catalog_file,
    daily,
    ids_of_a_process_ahead,
    new,
    ok,
    refused,
    rows,
    runs,
    show,
)

ASKED = "## Open questions\n\n- [ ] Who owns it?\n"
MODULES = (toft_docs.MODULE, toft_work.MODULE, toft_query.MODULE)


@pytest.fixture
def s():
    with inline_session(modules=MODULES) as session:
        yield session


def review(s, **params):
    return ok(s.dispatch("docs.review", **params))


def asked(s, **params):
    """Its open questions: the title of the document, and what each says."""
    return [(one["title"], one["question"]) for one in review(s, **params)["questions"]]


def stale(s, **params):
    return [one["title"] for one in review(s, **params)["stale"]]


def aged(id_, days):
    """The artifact was last changed that many days ago."""
    at = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="milliseconds")
    with closing(sqlite3.connect(catalog_file(module="artifacts"))) as con, con:
        con.execute("UPDATE artifacts SET updated_at = ? WHERE id = ?", (at, id_))


def draft(s, id_, text):
    """What a page keeps of a text that is typed: no version yet."""
    base = show(s, id_)["edit"]
    return ok(s.dispatch("docs.draft", id=id_, text=text, base=base, writer="page", number=base))


def said(s, id_):
    return ok(s.dispatch("docs.still_right", thing=id_))


# -- open questions ------------------------------------------------------------------------------


def test_a_question_of_any_kind_of_document_is_listed_until_it_is_ticked(s):
    id_ = new(s, "Orders extract", QUESTIONS, kind="note")
    new(s, "Nothing asked", "## Plan\n\n- [ ] do it\n\nOpen questions are none.\n")
    found = review(s)
    assert [(one["line"], one["question"]) for one in found["questions"]] == [
        (7, "Who owns the vault entry?"), (10, "@ana: how long is a watermark kept?"),
    ]  # fmt: skip
    one = found["questions"][0]
    assert (one["id"], one["kind"], one["open"], one["ticked"]) == (id_, "note", 2, 1)
    assert one["more"] == "Ana, or Bo."
    counts = {one["why"]: one["things"] for one in found["counts"]}
    assert counts == {"unsorted": 0, "questions": 1, "stale": 0}


def test_a_draft_says_what_is_open_not_the_version_before_it(s):
    id_ = new(s, "Orders", ASKED)
    draft(s, id_, ASKED.replace("[ ]", "[x]"))
    assert asked(s) == []
    draft(s, id_, ASKED + "- [ ] And when?\n")
    assert asked(s) == [("Orders", "Who owns it?"), ("Orders", "And when?")]


def test_what_is_archived_in_the_trash_or_unsorted_is_not_among_them(s):
    archived, trashed, unsorted = (
        new(s, title, ASKED, **more)
        for title, more in (("A", {}), ("B", {}), ("C", {}))
    )  # fmt: skip
    ok(s.dispatch("artifacts.set_status", id=archived, status="archived"))
    ok(s.dispatch("docs.delete", doc=trashed))
    with_sql(unsorted, "unsorted = 1")
    found = review(s)
    assert found["questions"] == []
    assert found["counts"][0] == {"why": "unsorted", "things": 1}


def with_sql(id_, setting):
    with closing(sqlite3.connect(catalog_file(module="artifacts"))) as con, con:
        con.execute(f"UPDATE artifacts SET {setting} WHERE id = ?", (id_,))


def test_a_question_that_a_later_daily_log_has_taken_over_is_not_asked_twice(s, on):
    on(date(2026, 12, 17))
    ok(s.dispatch("docs.save", doc=daily(s)["id"],
                  text="## Plan\n\n## Open questions\n\n- [ ] Who?\n- [ ] When?\n"))  # fmt: skip
    on(date(2026, 12, 18))
    ok(s.dispatch("docs.save", doc=daily(s)["id"], text="## Plan\n\n- [ ] Who?\n"))
    assert [question for _, question in asked(s)] == ["When?"]


def test_the_last_made_is_first_and_a_long_list_says_how_many_there_are(s):
    for n in range(4):
        new(s, f"Doc {n}", ASKED)
    found = review(s, limit=2)
    assert [one["title"] for one in found["questions"]] == ["Doc 3", "Doc 2"]
    assert found["counts"][1] == {"why": "questions", "things": 4}


def test_a_tick_moves_no_document_in_the_list(s):
    ids = [new(s, f"Doc {n}", ASKED + "- [ ] When?\n") for n in range(3)]
    was = [title for title, _ in asked(s)][::2]
    for id_ in (ids[1], ids[0]):
        ok(tick(s, id_, line=3))
        assert list(dict.fromkeys(title for title, _ in asked(s))) == was


def test_of_a_document_that_asks_a_lot_the_first_are_listed(s):
    many = "## Open questions\n\n" + "".join(f"- [ ] Question {n}\n" for n in range(60))
    new(s, "Long", many)
    listed = review(s)["questions"]
    assert (len(listed), listed[0]["open"], listed[-1]["question"]) == (20, 60, "Question 19")


# -- not looked at --------------------------------------------------------------------------------


def test_what_nobody_changed_for_the_time_is_listed_the_oldest_first(s):
    a, b, c = (new(s, title) for title in ("A", "B", "C"))
    aged(a, 91), aged(b, 400), aged(c, 89)
    found = review(s)
    assert [(one["title"], one["type"], one["kind"]) for one in found["stale"]] == [
        ("B", "document", "note"), ("A", "document", "note"),
    ]  # fmt: skip
    assert found["stale_after_days"] == 90
    assert stale(s, stale_after_days=30) == ["B", "A", "C"]


def test_what_no_review_is_of_is_not_listed_however_old_it_is(s):
    aged(ok(s.dispatch("work.initiative_create", name="Billing", goal="x"))["id"], 400)
    ok(s.dispatch("docs.template_save", template="note", text="## Why\n"))
    aged(rows("SELECT id FROM artifacts WHERE type = 'template'", module="artifacts")[0][0], 400)
    aged(new(s, "A"), 400)
    assert stale(s) == ["A"]


@pytest.mark.parametrize("days", [0, -1])
def test_the_time_is_a_day_at_least(days):
    with pytest.raises(HandlerError) as refusal:
        DocsConfig(stale_after_days=days)
    assert refusal.value.code == "INVALID_CONFIG" and "stale_after_days" in refusal.value.message


def test_the_time_is_a_setting():
    config = DocsConfig(stale_after_days=5)
    with inline_session(modules=MODULES, docs=config) as s:
        aged(new(s, "A"), 6)
        assert stale(s) == ["A"]


def test_a_query_is_reviewed_and_a_task_is_not(s):
    query = ok(s.dispatch("query.save", name="orders_by_day", sql="select 1", engine="sqlite"))
    aged(query["id"], 200)
    task = ok(s.dispatch("work.create", title="Do it"))
    aged(task["id"], 200)
    assert [(one["title"], one["type"]) for one in review(s)["stale"]] == [
        ("orders_by_day", "query")
    ]


def test_an_artifact_is_listed_once_under_the_first_reason_it_has(s):
    aged(new(s, "Both", ASKED), 200)
    unsorted = new(s, "Caught")
    aged(unsorted, 200)
    with_sql(unsorted, "unsorted = 1")
    found = review(s)
    assert ([one["title"] for one in found["questions"]], found["stale"]) == (["Both"], [])
    assert [one["things"] for one in found["counts"]] == [1, 1, 0]


def test_what_is_typed_and_not_a_version_yet_was_looked_at(s):
    id_ = new(s, "A")
    draft(s, id_, "typed just now")
    aged(id_, 200)
    assert stale(s) == []


def test_a_daily_log_grows_old_and_nobody_is_asked_about_it(s, on):
    aged(daily(s)["id"], 200)
    assert stale(s) == []


def test_the_review_of_a_week_is_asked_about_for_its_open_questions_alone(s):
    aged(ok(s.dispatch("docs.new", title="W51", kind="review"))["id"], 200)
    found = review(s)
    assert [one["things"] for one in found["counts"]] == [0, 0, 0]
    ok(s.dispatch("docs.new", title="W52", kind="review", text=ASKED))
    assert {one["title"] for one in review(s)["questions"]} == {"W52"}


# -- still right ----------------------------------------------------------------------------------


def test_still_right_starts_its_days_again_and_changes_nothing_of_it(s, monkeypatch):
    id_ = new(s, "How the old extract runs")
    aged(id_, 100)
    before = (show(s, id_), rows("SELECT * FROM artifacts", module="artifacts"))
    done = said(s, id_)
    assert (done["id"], done["title"]) == (id_, "How the old extract runs")
    assert stale(s) == []
    assert (show(s, id_), rows("SELECT * FROM artifacts", module="artifacts")) == before
    later = datetime.now(UTC) + timedelta(days=90, minutes=1)
    monkeypatch.setattr(clock, "now", lambda: later)
    listed = review(s)["stale"]
    assert [(one["title"], bool(one["said_at"])) for one in listed] == [
        ("How the old extract runs", True)
    ]
    assert done["again"] == (later - timedelta(minutes=1)).astimezone().date().isoformat()


@pytest.mark.parametrize("at", [time(0, 5), time(23, 55)])
def test_the_day_it_is_asked_again_is_one_of_this_computers_clock(s, on, at):
    id_ = new(s, "A")
    on(date(2026, 12, 14), at)
    assert said(s, id_)["again"] == "2027-03-14"


def test_still_right_can_be_undone_once_and_only_while_it_is_the_last_word(s):
    id_ = new(s, "A")
    aged(id_, 100)
    first = said(s, id_)["undo"]
    second = said(s, id_)["undo"]
    assert refused(s.dispatch("docs.undo", run_id=first), "CHANGED_SINCE").hint
    ok(s.dispatch("docs.undo", run_id=second))
    assert stale(s) == []  # as the first said
    ok(s.dispatch("docs.undo", run_id=first))
    assert stale(s) == ["A"]
    refused(s.dispatch("docs.undo", run_id=first), "CHANGE_NOT_FOUND")


def test_one_that_was_said_again_in_the_same_moment_is_undone_last_first(s):
    id_ = new(s, "A")
    aged(id_, 100)
    with clock_at(clock.now()):
        one, two, three = (said(s, id_)["undo"] for _ in range(3))
        for early in (one, two):
            refused(s.dispatch("docs.undo", run_id=early), "CHANGED_SINCE")
        ok(s.dispatch("docs.undo", run_id=three))
        refused(s.dispatch("docs.undo", run_id=one), "CHANGED_SINCE")
        ok(s.dispatch("docs.undo", run_id=two))
        assert stale(s) == []
        ok(s.dispatch("docs.undo", run_id=one))
        assert stale(s) == ["A"]


def test_who_said_it_last_is_told_though_the_ids_of_two_processes_say_otherwise(s, monkeypatch):
    """Two of them in one millisecond: their runs' ids are in any order."""
    id_ = new(s, "A")
    aged(id_, 100)
    with clock_at(clock.now()):
        another = ids_of_a_process_ahead(monkeypatch)
        one = said(s, id_)["undo"]
        another()
        two = said(s, id_)["undo"]
        assert two < one
        refused(s.dispatch("docs.undo", run_id=one), "CHANGED_SINCE")
        ok(s.dispatch("docs.undo", run_id=two))
        ok(s.dispatch("docs.undo", run_id=one))
        assert stale(s) == ["A"]


def test_still_right_is_said_of_a_name_and_of_what_the_queue_asks_about_alone(s):
    id_ = new(s, "How the old extract runs")
    assert ok(s.dispatch("docs.still_right", thing="how the OLD extract runs"))["id"] == id_
    task = ok(s.dispatch("work.create", title="Do it"))["id"]
    refused(s.dispatch("docs.still_right", thing=task), "NOT_REVIEWED")
    refused(s.dispatch("docs.still_right", thing=daily(s)["id"]), "NOT_REVIEWED")
    refused(s.dispatch("docs.still_right", thing="Nothing"), "ARTIFACT_NOT_FOUND")
    ok(s.dispatch("artifacts.set_status", id=id_, status="archived"))
    refused(s.dispatch("docs.still_right", thing=id_), "NOT_REVIEWED")


def test_personals_is_reviewed_in_personal_alone(s):
    with inline_session("personal", modules=MODULES) as personal:
        theirs = new(personal, "Reading list", ASKED)
        old = new(personal, "Old")
    assert review(s)["questions"] == [] and review(s, stale_after_days=1)["stale"] == []
    refused(s.dispatch("docs.still_right", thing=f"personal:{old}"), "PERSONAL_READ_ONLY")
    refused(s.dispatch("docs.tick_question", doc=f"personal:{theirs}", line=3),
            "PERSONAL_READ_ONLY")  # fmt: skip


# -- a question that is ticked ---------------------------------------------------------------------


def tick(s, id_, **which):
    return s.dispatch("docs.tick_question", doc=id_, **which)


def test_a_question_is_ticked_where_it_stands_and_nothing_else_is(s):
    text = "# T\r\n\r\n* [ ] Who?\r\n\r\n## Open questions\r\n\r\n* [ ]  Who?\t\r\n1. [ ] When?\r\n"
    id_ = new(s, "Orders", text)
    done = ok(tick(s, id_, line=7))
    assert show(s, id_)["text"] == text.replace("* [ ]  Who?", "* [x]  Who?")
    assert (done["version"], done["left"], done["question"]) == (2, 1, "Who?")
    assert asked(s) == [("Orders", "When?")]


def test_a_question_is_told_by_what_it_is_not_by_its_line(s):
    id_ = new(s, "Orders", ASKED + "- [ ] When?\n")
    who, when = review(s)["questions"]
    ok(s.dispatch("docs.save", doc=id_, text="New first line\n\n" + ASKED + "- [ ] When?\n"))
    ok(tick(s, id_, key=when["key"]))
    assert show(s, id_)["text"] == "New first line\n\n" + ASKED + "- [x] When?\n"
    # it was reworded, or ticked, meanwhile: nothing is ticked in its place
    e = refused(tick(s, id_, key=when["key"]), "QUESTION_CHANGED")
    assert "toft docs review" in e.hint
    ok(s.dispatch("docs.save", doc=id_, text=ASKED.replace("it?", "the entry?")))
    refused(tick(s, id_, key=who["key"]), "QUESTION_CHANGED")
    assert show(s, id_)["text"] == ASKED.replace("it?", "the entry?")


def test_a_tick_beside_a_question_or_under_it_leaves_that_the_one_that_was_seen(s):
    text = "## Open questions\n\n- [ ] Scope?\n  - [ ] Which lake?\n  - [ ] Which day?\n"
    id_ = new(s, "Orders", text)
    scope, lake, day = (one["key"] for one in review(s)["questions"])
    for key in (lake, day, scope):
        ok(tick(s, id_, key=key))
    assert show(s, id_)["text"] == text.replace("[ ]", "[x]")
    refused(tick(s, id_, key=day), "QUESTION_CHANGED")


def test_of_two_alike_the_one_that_was_seen_is_ticked_or_none(s):
    one = "- [ ] Who?\n  - [{}] Ana\n"
    text = "## Open questions\n\n" + one.format("x") + one.format(" ")
    id_ = new(s, "Orders", text)
    first, second = (each["key"] for each in review(s)["questions"] if each["question"] == "Who?")
    assert first != second
    ok(tick(s, id_, key=second))
    assert show(s, id_)["text"] == text.replace("- [ ] Who?\n  - [ ]", "- [x] Who?\n  - [ ]")


@pytest.mark.parametrize("line", [1, 2, 4, 99, 0, -1])
def test_a_line_that_is_no_open_question_is_refused(s, line):
    id_ = new(s, "Orders", ASKED + "- [x] When?\n")
    refused(tick(s, id_, line=line), "QUESTION_CHANGED")


def test_a_key_of_a_line_that_is_no_question_ticks_nothing(s):
    text = "## Plan\n\n- [ ] Who owns it?\n\n" + ASKED
    id_ = new(s, "Orders", text)
    refused(tick(s, id_, key=unticked(text)[0].key), "QUESTION_CHANGED")
    refused(tick(s, id_), "INVALID_PARAMS")
    refused(tick(s, id_, line=1, key="x"), "INVALID_PARAMS")
    assert show(s, id_)["text"] == text


def test_a_tick_can_be_undone_also_when_something_was_written_since(s):
    id_ = new(s, "Orders", ASKED + "- [ ] When?\n")
    first, second = (one["key"] for one in review(s)["questions"])
    a, b = ok(tick(s, id_, key=first))["undo"], ok(tick(s, id_, key=second))["undo"]
    text = show(s, id_)["text"]
    ok(s.dispatch("docs.save", doc=id_, text="Above\n\n" + text))
    ok(s.dispatch("docs.undo", run_id=a))
    assert show(s, id_)["text"] == "Above\n\n" + ASKED + "- [x] When?\n"
    refused(s.dispatch("docs.undo", run_id=a), "CHANGE_NOT_FOUND")
    ok(s.dispatch("docs.save", doc=id_, text=show(s, id_)["text"].replace("When?", "How?")))
    refused(s.dispatch("docs.undo", run_id=b), "CHANGED_SINCE")


WHO = "- [ ] Who owns it?\n"
TICKED = WHO.replace("[ ]", "[x]")
TOP = "## Open questions\n\n"


def test_an_undo_unticks_the_line_that_was_ticked_and_none_that_says_the_same(s):
    was = TOP + TICKED + "- [ ] When?\n" + WHO
    id_ = new(s, "Orders", was)
    run = ok(tick(s, id_, line=5))["undo"]
    assert show(s, id_)["text"] == TOP + TICKED + "- [ ] When?\n" + TICKED
    ok(s.dispatch("docs.undo", run_id=run))
    assert show(s, id_)["text"] == was


def test_a_question_that_stands_twice_is_ticked_and_unticked_as_one(s):
    was = TOP + WHO + TICKED + WHO
    id_ = new(s, "Orders", was)
    run = ok(tick(s, id_, line=3))["undo"]
    assert show(s, id_)["text"] == TOP + TICKED * 3
    ok(s.dispatch("docs.undo", run_id=run))
    assert show(s, id_)["text"] == was


def test_an_undo_goes_by_the_place_when_the_owners_own_was_changed_since(s):
    id_ = new(s, "Orders", TOP + TICKED + WHO)
    run = ok(tick(s, id_, line=4))["undo"]
    ok(s.dispatch("docs.save", doc=id_, text=TOP + WHO + TICKED))
    ok(s.dispatch("docs.undo", run_id=run))
    assert show(s, id_)["text"] == TOP + WHO + WHO


@pytest.mark.parametrize(
    "now",
    [TICKED + WHO, TICKED * 3, TICKED + "- [x] Who owns this?\n"],
    ids=["unticked", "one more", "reworded"],
)
def test_an_undo_that_cant_say_which_line_it_was_is_refused(s, now):
    id_ = new(s, "Orders", TOP + TICKED + WHO)
    run = ok(tick(s, id_, line=4))["undo"]
    ok(s.dispatch("docs.save", doc=id_, text=TOP + now))
    refused(s.dispatch("docs.undo", run_id=run), "CHANGED_SINCE")
    assert show(s, id_)["text"] == TOP + now


def test_an_undo_leaves_the_owners_tick_in_a_text_that_was_typed_before_it_too(s):
    id_ = new(s, "Orders", TOP + TICKED + WHO)
    done = ok(tick(s, id_, line=4))
    mine = {"writer": "page", "number": 1, "base": show(s, id_)["edit"]}
    ok(s.dispatch("docs.undo", run_id=done["undo"]))
    ok(s.dispatch("docs.draft", id=id_, text="Above\n\n" + TOP + TICKED + TICKED, **mine))
    assert show(s, id_)["text"] == "Above\n\n" + TOP + TICKED + WHO


def test_a_tick_stays_in_a_text_that_was_typed_before_it(s):
    """A page has the document open, with something typed that is not sent yet."""
    id_ = new(s, "Orders", ASKED)
    mine = {"writer": "page", "number": 1, "base": show(s, id_)["edit"]}
    first = ok(s.dispatch("docs.draft", id=id_, text="One\n\n" + ASKED, **mine))
    done = ok(tick(s, id_, line=5))
    typed = {"writer": "page", "number": 2, "base": first["edit"]}
    wrote = ok(s.dispatch("docs.draft", id=id_, text="One two\n\n" + ASKED, **typed))
    assert show(s, id_)["text"] == wrote["text"] == "One two\n\n" + ASKED.replace("[ ]", "[x]")
    # and its undo, in one that was typed before that
    ok(s.dispatch("docs.undo", run_id=done["undo"]))
    typed = {"writer": "page", "number": 3, "base": wrote["edit"]}
    text = "One 2 3\n\n" + ASKED.replace("[ ]", "[x]")
    ok(s.dispatch("docs.draft", id=id_, text=text, **typed))
    assert show(s, id_)["text"] == "One 2 3\n\n" + ASKED


DAY = (
    "## Plan\n\n- [ ] Load the slot\n\n## Open questions\n\n"
    "- [ ] Who owns it?\n  - [ ] Is it Bo?\n  - [ ] Is it Ana?\n\n## Log\n"
)


def with_ticks(text, *says):
    for one in says:
        text = text.replace(f"[ ] {one}", f"[x] {one}")
    return text


@pytest.mark.parametrize("day_first", [True, False], ids=["the day's first", "the question first"])
@pytest.mark.parametrize(
    ("of_the_day", "asked"),
    [("Load", "Who"), ("Is it Bo", "Who"), ("Is it Bo", "Is it Ana"), ("Who", "Is it Ana")],
)
def test_a_line_and_a_question_of_one_log_are_each_ticked_and_unticked_alone(
    s, of_the_day, asked, day_first
):
    """Today ticks a line of the day's log and the Review queue one of its questions, while a page
    has the log open with something typed: it has both, and each Undo takes back its own."""
    id_ = daily(s)["id"]
    ok(s.dispatch("docs.save", doc=id_, text=DAY))
    base, typed = show(s, id_)["edit"], DAY.replace("## Log\n", "## Log\n\nTyped\n")
    runs = {}
    for says in (of_the_day, asked) if day_first else (asked, of_the_day):
        line = 1 + next(n for n, one in enumerate(DAY.splitlines()) if f"] {says}" in one)
        operation = "docs.daily_tick" if says == of_the_day else "docs.tick_question"
        of = {} if says == of_the_day else {"doc": id_}
        runs[says] = ok(s.dispatch(operation, line=line, **of))["undo"]
    assert show(s, id_)["text"] == with_ticks(DAY, *runs)

    def typing(number):
        mine = {"writer": "page", "number": number, "base": base}
        ok(s.dispatch("docs.draft", id=id_, text=typed, **mine))
        return show(s, id_)["text"]

    assert typing(1) == with_ticks(typed, *runs)
    for number, says in enumerate(list(runs), 2):  # the first made is the first to go
        undone = ok(s.dispatch("docs.undo", run_id=runs.pop(says)))["undone"]
        assert undone == ("docs.daily_tick" if says == of_the_day else "docs.tick_question")
        assert show(s, id_)["text"] == with_ticks(typed, *runs) == typing(number)


def test_a_question_under_another_can_be_unticked_too(s):
    """What it is said under changes with it: that has a tick in it then."""
    id_ = new(s, "Orders", DAY)
    runs = [ok(tick(s, id_, line=line))["undo"] for line in (8, 7, 9)]
    ok(s.dispatch("docs.undo", run_id=runs[0]))
    ok(s.dispatch("docs.undo", run_id=runs[1]))
    assert show(s, id_)["text"] == with_ticks(DAY, "Is it Ana")


def test_two_that_say_the_same_are_two_when_not_the_same_is_ticked_under_them(s):
    first, bo = TOP + WHO + "  - [x] Is it Bo?\n", "  - [ ] Is it Bo?\n"
    id_ = new(s, "Orders", first + WHO + bo)
    ok(tick(s, id_, line=5))
    assert show(s, id_)["text"] == first + TICKED + bo


def test_a_question_that_was_typed_once_more_meanwhile_is_ticked_there_too(s):
    id_ = new(s, "Orders", TOP + WHO)
    mine = {"writer": "page", "number": 1, "base": show(s, id_)["edit"]}
    ok(tick(s, id_, line=3))
    ok(s.dispatch("docs.draft", id=id_, text=TOP + WHO + WHO, **mine))
    assert show(s, id_)["text"] == TOP + TICKED + TICKED


def test_a_text_typed_before_a_tick_gets_that_one_not_all_that_say_the_same(s):
    """Of two that say it Today ticked the other, and that was taken back."""
    id_ = daily(s)["id"]
    ok(s.dispatch("docs.save", doc=id_, text=TOP + WHO + WHO))
    mine = {"writer": "page", "number": 1, "base": show(s, id_)["edit"]}
    todays = ok(s.dispatch("docs.daily_tick", line=4))["undo"]
    ok(tick(s, id_, line=3))
    ok(s.dispatch("docs.undo", run_id=todays))
    ok(s.dispatch("docs.draft", id=id_, text=TOP + WHO + WHO + "\nTyped\n", **mine))
    assert show(s, id_)["text"] == TOP + TICKED + WHO + "\nTyped\n"


# -- looking, history and the command line -------------------------------------------------------


def test_looking_is_no_run_and_makes_no_catalog():
    with inline_session(modules=MODULES) as s:
        found = review(s)
        assert (found["questions"], found["stale"]) == ([], [])
        assert not any(catalog_file(module=module).exists() for module in ("docs", "runs"))
        new(s, "A", ASKED)
        before = runs()
        assert asked(s) == [("A", "Who owns it?")]
        assert runs() == before


def test_a_question_is_in_no_run_and_what_the_history_has_is_no_word_of_it(s):
    id_ = new(s, "Orders", ASKED.replace("Who owns it?", "Is SENTINELWORD right?"))
    key = review(s)["questions"][0]["key"]
    ok(tick(s, id_, key=key))
    refused(tick(s, id_, key=key), "QUESTION_CHANGED")
    kept = json.dumps(rows("SELECT * FROM runs", module="runs"), default=str)
    assert "docs.tick_question" in kept
    assert "SENTINELWORD" not in kept and key not in kept


def test_no_name_that_was_given_or_is_near_it_is_in_history(s):
    new(s, "Quarterly SENTINEL")
    one, two = new(s, "Sentinel twins"), new(s, "Another")
    ok(s.dispatch("docs.rename", doc=two, to="Sentinel twins 2"))
    for doc in (one, two):
        ok(s.dispatch("docs.archive", doc=doc))
    e = refused(s.dispatch("docs.still_right", thing="Quarterly SENTINEL?"), "ARTIFACT_NOT_FOUND")
    assert "Did you mean `Quarterly SENTINEL`?" in e.hint  # which the reader is told
    refused(s.dispatch("docs.still_right", thing="Sentinel twins"), "NOT_REVIEWED")
    ok(s.dispatch("docs.still_right", thing="quarterly sentinel"))
    refused(s.dispatch("docs.tick_question", doc="Quarterly SENTINEL?", line=1),
            "DOCUMENT_NOT_FOUND")  # fmt: skip
    kept = json.dumps(rows("SELECT * FROM runs", module="runs"), default=str)
    assert "docs.still_right" in kept and "sentinel" not in kept.casefold()


def test_a_tick_is_a_change_of_its_document_and_keeps_what_that_links_to(s):
    other = new(s, "Orders")
    id_ = new(s, "A", TOP + "- [ ] Is [[Orders]] right?\n")
    aged(id_, 3)
    was = ok(s.dispatch("artifacts.get", id=id_))
    ok(tick(s, id_, line=3))
    now = ok(s.dispatch("artifacts.get", id=id_))
    assert now["updated_at"] > was["updated_at"]
    links = ok(s.dispatch("artifacts.related", id=other))["links"]
    assert [one["type"] for one in links] == ["mentions"]


def test_what_undo_offers_names_both(s):
    id_ = new(s, "A", ASKED)
    a, b = said(s, id_)["undo"], ok(tick(s, id_, line=3))["undo"]
    offered = ok(s.dispatch("docs.undoable"))["changes"]
    assert [(one["run_id"], one["operation"], one["artifact"]) for one in offered] == [
        (b, "docs.tick_question", id_), (a, "docs.still_right", id_),
    ]  # fmt: skip


def test_the_command_line_lists_and_ticks(cli):
    assert cli("docs", "new", "Orders", "--text", ASKED)[0] == 0
    code, out, _ = cli("docs", "review", "--json")
    assert code == 0 and json.loads(out)["report"]["questions"][0]["question"] == "Who owns it?"
    assert "Who owns it?" in cli("docs", "review")[1]
    code, out, err = cli("docs", "tick-question", "Orders", "3")
    assert code == 0, err
    code, _, err = cli("docs", "tick-question", "Orders", "3")
    assert code != 0 and "toft --tenant acme docs review" in err
    code, out, err = cli("docs", "still-right", "Orders")
    assert code == 0, err


def test_a_text_is_read_for_its_questions_once_and_again_when_it_is_changed(s, monkeypatch):
    read = []
    real = questions.lines_under

    def lines_under(text, *more):
        read.append(text)
        return real(text, *more)

    monkeypatch.setattr(questions, "lines_under", lines_under)
    monkeypatch.setattr(questions, "_read", {})
    id_ = new(s, "Extract", "## Open questions\n\n- [ ] One?\n")
    new(s, "Load", "## Open questions\n\n- [ ] Two?\n")
    assert asked(s) == asked(s) and len(asked(s)) == 2 and len(read) == 2
    ok(s.dispatch("docs.save", doc=id_, text="## Open questions\n\n- [ ] Three?\n"))
    assert {question for _, question in asked(s)} == {"Two?", "Three?"} and len(read) == 3
    monkeypatch.setattr(questions, "KEPT", 3)
    ok(s.dispatch("docs.save", doc=id_, text="## Open questions\n\n- [ ] Four?\n"))
    assert {question for _, question in asked(s)} == {"Two?", "Four?"}
    assert len(questions._read) < 3  # it began anew, and does not grow for ever
