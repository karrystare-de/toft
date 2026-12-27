"""`docs.make_task`: a line of a document's checklist becomes a task, by a call for that line and
by nothing else."""

from __future__ import annotations

from datetime import timedelta

import pytest

import toft_docs
import toft_work
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import HandlerContext
from toft.testing import inline_session
from toft_docs import clock

from .conftest import new, ok, refused, rows, show

PLAN = """## Steps

- [ ] Ask the DBA for the grants !high #oracle
  He is there on Mondays.
  - [ ] Write it down
- [x] Read the code
- a point without a box
1. [ ] Load [[Load sap|the orders]] again
"""


@pytest.fixture
def s():
    with inline_session(modules=(toft_docs.MODULE, toft_work.MODULE)) as session:
        yield session


def make(s, doc, line, **params):
    return s.dispatch("docs.make_task", doc=doc, line=line, **params)


def made(s, doc, line, **params):
    return ok(make(s, doc, line, **params))


def tasks(s, **params):
    found = ok(s.dispatch("work.list", status="all", **params))["tasks"]
    return [one["title"] for one in found]


def task(s, id_):
    return ok(s.dispatch("work.show", task=id_))


def links(s, id_):
    found = ok(s.dispatch("artifacts.linked", ids=[id_]))["links"]
    return {(one["type"], one["direction"], one["name"]) for one in found}


def text_of(s, doc):
    return show(s, doc)["text"]


# -- the task, and the line that links to it -------------------------------------------------------


def test_a_line_becomes_a_task_and_links_to_it(s):
    id_ = new(s, "Reload", text=PLAN)
    done = made(s, id_, 3)
    its = task(s, done["task"])
    assert (its["title"], its["priority"], its["tags"]) == (
        "Ask the DBA for the grants", "high", ["oracle"],
    )  # fmt: skip
    assert its["description"] == "He is there on Mondays."
    link = "[[task:Ask the DBA for the grants|task]]"
    assert text_of(s, id_) == PLAN.replace("!high #oracle", f"!high #oracle {link}")
    assert (done["line"], done["link"], done["version"]) == (3, link, 2)
    # linked both ways: each has the other among its links
    assert ("part_of", "->", "Reload") in links(s, done["task"])
    assert ("mentions", "->", "Ask the DBA for the grants") in links(s, id_)


def test_the_task_has_the_day_that_the_line_ends_with(s):
    id_ = new(s, text="- [ ] Check the slots tomorrow\n")
    done = made(s, id_, 1)
    day = str(clock.today() + timedelta(days=1))
    assert (done["task_title"], done["due"]) == ("Check the slots", day)
    assert task(s, done["task"])["due"] == day
    assert text_of(s, id_) == "- [ ] Check the slots tomorrow [[task:Check the slots|task]]\n"


def test_a_link_in_the_line_is_said_in_words(s):
    id_ = new(s, text=PLAN)
    done = made(s, id_, 8)
    assert done["task_title"] == "Load the orders again"
    assert text_of(s, id_).endswith(
        "1. [ ] Load [[Load sap|the orders]] again [[task:Load the orders again|task]]\n"
    )


def test_a_line_under_another_is_one_of_its_own(s):
    id_ = new(s, text=PLAN)
    assert made(s, id_, 5)["task_title"] == "Write it down"
    assert "  - [ ] Write it down [[task:Write it down|task]]\n" in text_of(s, id_)
    assert tasks(s) == ["Write it down"]


def test_the_task_goes_where_the_document_belongs(s):
    id_ = new(s, "Reload", text="- [ ] Ask\n")
    billing = ok(s.dispatch("work.initiative_create", name="Billing", goal="Load it"))["id"]
    old = ok(s.dispatch("work.initiative_create", name="Old", goal="Load it"))["id"]
    for one in (billing, old):
        ok(s.dispatch("work.initiative_link", initiative=one, things=[id_]))
    ok(s.dispatch("artifacts.set_status", id=old, status="archived"))
    done = made(s, id_, 1)
    assert links(s, done["task"]) >= {("part_of", "->", "Reload"), ("part_of", "->", "Billing")}
    assert ("part_of", "->", "Old") not in links(s, done["task"])


@pytest.mark.parametrize(
    ("line", "title"),
    [
        ("Ask about [x] in `a[0]`", "Ask about [x] in `a[0]`"),
        ("Read C# notes | twice", "Read C# notes | twice"),
        ("Ask  the\tDBA", "Ask the DBA"),
        ("Ask the DBA   ", "Ask the DBA"),
        ("personal:Load it", "Task: personal:Load it"),
        ("@ana: how long?", "Task: @ana: how long?"),
        (f"Ask {'very ' * 60}much", None),
    ],
)
@pytest.mark.parametrize("end", ["\n", "\r\n", ""])
def test_whatever_the_line_says_its_link_leads_to_the_task(s, line, title, end):
    text = f"Before{end or chr(10)}{end or chr(10)}- [ ] {line}{end}"
    id_ = new(s, "Reload", text=text)
    done = made(s, id_, 3)
    now = text_of(s, id_)
    assert title is None or done["task_title"] == title
    kept = line.rstrip()
    assert now == text.replace(kept, f"{kept} {done['link']}")  # and no other letter of it
    said = ok(s.dispatch("artifacts.linked", ids=[id_], direction="out"))["links"]
    assert [one["id"] for one in said if one["type"] == "mentions"] == [done["task"]]
    if title is None:
        assert task(s, done["task"])["description"] == kept


def test_it_is_of_the_text_as_the_page_shows_it(s):
    """A draft that was not saved yet is that text: it becomes a version with the link in it."""
    id_ = new(s, text="- [ ] Ask\n")
    base = show(s, id_)["edit"]
    ok(s.dispatch("docs.draft", id=id_, text="Typed just now.\n\n- [ ] Ask\n", base=base))
    made(s, id_, 3, says="- [ ] Ask")
    assert text_of(s, id_) == "Typed just now.\n\n- [ ] Ask [[task:Ask|task]]\n"


def test_who_types_meanwhile_keeps_what_was_typed_and_gets_the_link(s):
    id_ = new(s, text="- [ ] Ask\n- [ ] Tell\n")
    base = show(s, id_)["edit"]
    made(s, id_, 1)
    late = "- [ ] Ask\n- [ ] Tell them\n\nMore.\n"
    done = ok(s.dispatch("docs.draft", id=id_, text=late, base=base))
    assert done["text"] == late.replace("Ask", "Ask [[task:Ask|task]]") == text_of(s, id_)


# -- only when it is asked for ---------------------------------------------------------------------


def test_no_other_call_makes_one(s):
    id_ = new(s, text=PLAN)
    ok(s.dispatch("docs.save", doc=id_, text=PLAN + "- [ ] One more\n"))
    show(s, id_)
    ok(s.dispatch("docs.make_task", doc=id_))
    made(s, id_, 3, dry_run=True)
    assert tasks(s) == [] and "[[task:" not in text_of(s, id_)


def test_a_dry_run_says_what_it_would_make(s):
    id_ = new(s, text=PLAN)
    was = show(s, id_)
    would = made(s, id_, 3, dry_run=True)
    assert (would["task"], would["task_title"], would["priority"]) == (
        None, "Ask the DBA for the grants", "high",
    )  # fmt: skip
    assert would["link"] == "[[task:Ask the DBA for the grants|task]]" and would["dry_run"]
    assert show(s, id_) == was


def test_without_a_line_it_lists_those_that_may_become_one(s):
    id_ = new(s, "Reload", text=PLAN)
    made(s, id_, 5)
    said = ok(s.dispatch("docs.make_task", doc=id_))
    assert [(one["line"], one["says"], one["task"]) for one in said["lines"]] == [
        (3, "Ask the DBA for the grants !high #oracle", None),
        (5, "Write it down [[task:Write it down|task]]", "Write it down"),
        (8, "Load [[Load sap|the orders]] again", None),
    ]
    assert said["task"] is None and len(tasks(s)) == 1


# -- what makes none -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "line", "code"),
    [
        (PLAN, 1, "LINE_NOT_FOUND"),
        (PLAN, 7, "LINE_NOT_FOUND"),
        (PLAN, 99, "LINE_NOT_FOUND"),
        (PLAN, 0, "LINE_NOT_FOUND"),
        ("```\n- [ ] In code\n```\n", 2, "LINE_NOT_FOUND"),
        ("- [ ]\n", 1, "LINE_NOT_FOUND"),
        (PLAN, 6, "LINE_TICKED"),
        ("- [ ] Send password=Hunter2-Zx91-marker\n", 1, "SECRET_IN_TEXT"),
    ],
)
def test_a_line_that_is_none_is_refused(s, text, line, code):
    id_ = new(s, text=text)
    was = show(s, id_)
    for params in ({}, {"dry_run": True}):
        e = refused(make(s, id_, line, **params), code)
        assert "Hunter2" not in e.message + e.hint
    assert show(s, id_) == was and tasks(s) == []


def test_a_line_that_has_a_task_gets_no_second(s):
    id_ = new(s, text="- [ ] Ask\n")
    first = made(s, id_, 1)["task"]
    e = refused(make(s, id_, 1), "LINE_HAS_TASK")
    assert first in e.hint
    assert tasks(s) == ["Ask"]


def test_a_line_that_was_changed_since_it_was_shown_makes_none(s):
    id_ = new(s, text="- [ ] Ask\n- [ ] Tell\n")
    refused(make(s, id_, 1, says="- [ ] Tell"), "LINE_CHANGED")
    assert tasks(s) == []
    made(s, id_, 2, says="- [ ] Tell")


def test_the_lines_are_counted_as_the_editor_counts_them(s):
    """A line separator or a form feed in a line ends none."""
    id_ = new(s, text="One\u2028two\x0cthree\r\n\r- [ ] Ask\x85Ana\n- [ ] Tell\n")
    assert made(s, id_, 3, says="- [ ] Ask\x85Ana")["task_title"] == "Ask Ana"


@pytest.mark.parametrize("status", ["open", "done"])
def test_a_title_that_a_task_has_already_is_refused(s, status):
    """A link names the task made first, so the line would lead to that one."""
    other = ok(s.dispatch("work.create", title="Ask"))["id"]
    ok(s.dispatch("work.set_status", tasks=[other], status=status))
    id_ = new(s, text="- [ ] Ask\n")
    e = refused(make(s, id_, 1), "TASK_TITLE_TAKEN")
    assert "[[task:Ask|task]]" in e.hint
    assert tasks(s) == ["Ask"] and text_of(s, id_) == "- [ ] Ask\n"


def test_one_that_is_put_away_keeps_no_title_from_it(s):
    other = ok(s.dispatch("work.create", title="Ask"))["id"]
    ok(s.dispatch("artifacts.set_status", id=other, status="archived"))
    id_ = new(s, text="- [ ] Ask\n")
    done = made(s, id_, 1)
    said = ok(s.dispatch("artifacts.linked", ids=[id_], direction="out"))["links"]
    assert [one["id"] for one in said] == [done["task"]]


def test_one_in_the_trash_and_one_of_personals_make_none(s):
    gone = new(s, "Gone", text="- [ ] Ask\n")
    ok(s.dispatch("docs.delete", doc=gone))
    refused(make(s, gone, 1), "DOCUMENT_TRASHED")
    with inline_session("personal", modules=(toft_docs.MODULE, toft_work.MODULE)) as mine:
        ok(mine.dispatch("docs.new", title="Mine", text="- [ ] Ask\n"))
    refused(make(s, "personal:Mine", 1), "PERSONAL_READ_ONLY")
    assert tasks(s) == []


def failing(monkeypatch, operation):
    """`operation` fails when a module calls it."""
    real = HandlerContext.dispatch

    def dispatch(context, op, *args, **params):
        if op == operation and not params.get("dry_run"):
            raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is locked", "Again.")
        return real(context, op, *args, **params)

    monkeypatch.setattr(HandlerContext, "dispatch", dispatch)


def test_a_task_that_cant_be_made_leaves_the_text(s, monkeypatch):
    id_ = new(s, text="- [ ] Ask\n")
    with monkeypatch.context() as patch:
        failing(patch, "work.create_for")
        refused(make(s, id_, 1), "CATALOG_BUSY")
    assert text_of(s, id_) == "- [ ] Ask\n" and tasks(s) == []


def test_a_text_that_cant_be_written_leaves_no_task(s, monkeypatch):
    id_ = new(s, text="- [ ] Ask\n")

    def revise(*_args, **_params):
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is locked", "Again.")

    with monkeypatch.context() as patch:
        patch.setattr("toft_docs.line_tasks.revise", revise)
        refused(make(s, id_, 1), "CATALOG_BUSY")
    assert text_of(s, id_) == "- [ ] Ask\n" and tasks(s) == []
    made(s, id_, 1)


def test_a_line_that_goes_while_it_is_made_leaves_no_task(s, monkeypatch):
    id_ = new(s, text="- [ ] Ask\n")
    real = HandlerContext.dispatch

    def dispatch(context, op, *args, **params):
        if op == "work.create_for" and not params["dry_run"]:
            with inline_session(modules=(toft_docs.MODULE,)) as other:
                ok(other.dispatch("docs.save", doc=id_, text="All of it is gone.\n"))
        return real(context, op, *args, **params)

    with monkeypatch.context() as patch:
        patch.setattr(HandlerContext, "dispatch", dispatch)
        refused(make(s, id_, 1), "LINE_CHANGED")
    assert text_of(s, id_) == "All of it is gone.\n" and tasks(s) == []


# -- taking it back --------------------------------------------------------------------------------


def undo(s, run_id):
    return s.dispatch("docs.undo", run_id=run_id)


def test_an_undo_takes_both_back_and_nothing_typed_since(s):
    id_ = new(s, text="- [ ] Ask\n")
    done = made(s, id_, 1)
    typed = text_of(s, id_).replace("- [ ] Ask", "- [ ] Ask Ana") + "\nMore.\n"
    ok(s.dispatch("docs.save", doc=id_, text=typed))
    (change,) = ok(s.dispatch("docs.undoable"))["changes"]
    assert (change["run_id"], change["operation"]) == (done["undo"], "docs.make_task")
    back = ok(undo(s, done["undo"]))
    assert (back["undone"], back["removed"], back["stay"]) == ("docs.make_task", 1, 0)
    assert text_of(s, id_) == "- [ ] Ask Ana\n\nMore.\n" and tasks(s) == []
    refused(undo(s, done["undo"]), "CHANGE_NOT_FOUND")


def test_an_undo_is_refused_once_the_task_was_worked_on(s):
    id_ = new(s, text="- [ ] Ask\n")
    done = made(s, id_, 1)
    ok(s.dispatch("work.set_status", tasks=[done["task"]], status="done"))
    refused(undo(s, done["undo"]), "CHANGED_SINCE")
    assert "[[task:Ask|task]]" in text_of(s, id_) and tasks(s) == ["Ask"]


def test_an_undo_of_a_link_that_was_taken_out_takes_the_task(s):
    id_ = new(s, text="- [ ] Ask\n")
    done = made(s, id_, 1)
    ok(s.dispatch("docs.save", doc=id_, text="- [ ] Ask\n"))
    assert ok(undo(s, done["undo"]))["removed"] == 0
    assert text_of(s, id_) == "- [ ] Ask\n" and tasks(s) == []


def test_an_undo_of_a_link_that_was_changed_says_that_it_stays(s):
    id_ = new(s, text="- [ ] Ask\n")
    done = made(s, id_, 1)
    ok(s.dispatch("docs.save", doc=id_, text="- [ ] Ask ([[task:Ask|by now]])\n"))
    back = ok(undo(s, done["undo"]))
    assert (back["removed"], back["stay"]) == (0, 1) and "stays" in back["note"]
    assert tasks(s) == []


def test_two_lines_that_say_the_same_the_undo_finds_its_own(s):
    """The one that was copied with its link keeps it: nobody asked for that one."""
    id_ = new(s, text="- [ ] Ask\n\n## Later\n")
    done = made(s, id_, 1)
    link = done["link"]
    ok(s.dispatch("docs.save", doc=id_, text=f"- [ ] Ask {link}\n\n## Later\n\nAs {link}\n"))
    ok(undo(s, done["undo"]))
    assert text_of(s, id_) == f"- [ ] Ask\n\n## Later\n\nAs {link}\n"


def test_who_types_over_an_undo_has_no_link_again(s):
    id_ = new(s, text="- [ ] Ask\n")
    done = made(s, id_, 1)
    seen = show(s, id_)
    ok(undo(s, done["undo"]))
    late = ok(s.dispatch("docs.draft", id=id_, text=seen["text"] + "More.\n", base=seen["edit"]))
    assert late["text"] == "- [ ] Ask\nMore.\n" == text_of(s, id_)


def test_an_undo_that_stopped_halfway_is_ended_by_the_next(s, monkeypatch):
    id_ = new(s, text="- [ ] Ask\n")
    done = made(s, id_, 1)

    def revise(*_args, **_params):
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is locked", "Again.")

    with monkeypatch.context() as patch:
        patch.setattr("toft_docs.line_tasks.revise", revise)
        refused(undo(s, done["undo"]), "CATALOG_BUSY")
    assert ok(undo(s, done["undo"]))["removed"] == 1
    assert text_of(s, id_) == "- [ ] Ask\n" and tasks(s) == []


# -- beside the rest -------------------------------------------------------------------------------


def test_history_keeps_no_word_of_it(s):
    id_ = new(s, "Reload it", text="- [ ] Ask the DBA\n")
    done = made(s, id_, 1, says="- [ ] Ask the DBA")
    ok(undo(s, done["undo"]))
    kept = str(rows("SELECT * FROM runs", module="runs"))
    assert done["task"] in kept
    for word in ("Ask", "DBA", "Reload"):
        assert word not in kept


def test_a_line_that_is_copied_has_its_task_there_too(s):
    """The link is the text's own, so it goes where the line goes."""
    id_ = new(s, text="- [ ] Ask\n")
    made(s, id_, 1)
    copy = new(s, "The next day", text=text_of(s, id_))
    refused(make(s, copy, 1), "LINE_HAS_TASK")
    assert tasks(s) == ["Ask"]
