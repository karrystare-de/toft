"""`docs.make_task`: a line of a document's checklist becomes a task, by a call for that line and
by nothing else."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import toft_docs
import toft_work
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import HandlerContext
from toft.testing import inline_session
from toft_docs import clock

from .conftest import new, ok, refused, rows, show

TEXTS = json.loads(
    (Path(__file__).parents[3] / "console" / "tests" / "todo.json").read_text(encoding="utf-8")
)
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


def times_made():
    """How often it was asked to make one, also one that was taken back at once."""
    runs = "SELECT count(*) FROM runs WHERE operation = 'work.create_for'"
    return rows(runs, module="runs")[0][0]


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


def test_letters_that_nobody_sees_are_not_in_its_title(s):
    text = "- [ ] Ask\u200b the \u202eDBA\u2066\n"
    id_ = new(s, "Reload", text=text)
    done = made(s, id_, 1)
    assert done["task_title"] == "Ask the DBA" and tasks(s) == ["Ask the DBA"]
    assert text_of(s, id_) == text.replace("\n", " [[task:Ask the DBA|task]]\n")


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


LINK = "[[task:Ask|task]]"
MODULES = (toft_docs.MODULE, toft_work.MODULE)


def late(s, text, typed):
    """The first line to do of `text` becomes a task while `typed` was made of `text`: what the
    document has of that, and what its writer is told."""
    id_ = new(s, text=text)
    base = show(s, id_)["edit"]
    made(s, id_, text[: text.index("- [ ]")].count("\n") + 1)
    done = s.dispatch("docs.draft", id=id_, text=typed, base=base)
    assert done.ok and text_of(s, id_) == done.report.get("text", typed)
    unplaced = done.report.get("unplaced")
    assert [one.code for one in done.warnings] == (["LINE_NOT_KNOWN"] if unplaced else [])
    return text_of(s, id_), unplaced


@pytest.mark.parametrize(
    ("text", "typed", "becomes"),
    [
        # typed on in the line itself, one letter or many, and a blank that more words come after
        ("- [ ] Ask\n", "- [ ] Ask A\n", "- [ ] Ask A{}\n"),
        ("- [ ] Ask\n", "- [ ] Ask Ana and Bo", "- [ ] Ask Ana and Bo{}"),
        ("- [ ] Ask\n", "- [ ] Ask \n", "- [ ] Ask {}\n"),
        ("One.\n\n- [ ] Ask\n\nTwo.\n", "One!\n\n- [ ] Ask Ana\n\nTwo!\n",
         "One!\n\n- [ ] Ask Ana{}\n\nTwo!\n"),
        # its indent, and its mark
        ("- a\n- [ ] Ask\n", "- a\n  - [ ] Ask\n", "- a\n  - [ ] Ask{}\n"),
        ("- [ ] Ask\n", "1. [ ] Ask Ana\n", "1. [ ] Ask Ana{}\n"),
        # the only line that was changed is that one, whatever was changed in it
        ("- [ ] Ask\n- [ ] Tell\n", "- [ ] Do ask\n- [ ] Tell\n", "- [ ] Do ask{}\n- [ ] Tell\n"),
        ("- [ ] Ask\n- [ ] Ask\n", "- [ ] Ask Ana\n- [ ] Ask\n", "- [ ] Ask Ana{}\n- [ ] Ask\n"),
        ("- [ ] Ask\n- [ ] Ask\n", "- [ ] Ask\n- [ ] Ask Ana\n", "- [ ] Ask{}\n- [ ] Ask Ana\n"),
        # with new lines around it, or moved
        ("- [ ] Ask\n", "- [ ] Ask Ana\n- [ ] Tell\n", "- [ ] Ask Ana{}\n- [ ] Tell\n"),
        ("- [ ] Ask\n- [ ] Tell\n", "- [ ] Tell\n- [ ] Ask\n", "- [ ] Tell\n- [ ] Ask{}\n"),
        ("- [ ] Ask\n- [ ] Tell\n", "- [ ] Ask Ana\n- [ ] Tell\n- [ ] Ask\n",
         "- [ ] Ask Ana\n- [ ] Tell\n- [ ] Ask{}\n"),
        ("- [ ] Ask\n- [ ] Tell\n- [ ] Read\n", "- [ ] Tell\n- [ ] Read\n- [ ] Ask\n",
         "- [ ] Tell\n- [ ] Read\n- [ ] Ask{}\n"),
        # its writer has the link there already, typed or pasted
        ("- [ ] Ask\n", "- [ ] Ask [[task:Ask|task]] fri\n\nMore.\n", "- [ ] Ask{} fri\n\nMore.\n"),
        ("- [ ] Ask\n- [ ] Ask Ana\n", "- [ ] Ask Bo\n- [ ] Ask Ana\n\nMore.\n",
         "- [ ] Ask Bo{}\n- [ ] Ask Ana\n\nMore.\n"),
    ],
)  # fmt: skip
def test_who_types_on_in_the_line_has_the_link_behind_the_words(s, text, typed, becomes):
    assert late(s, text, typed) == (becomes.format(f" {LINK}"), None)


@pytest.mark.parametrize(
    ("text", "typed"),
    [
        ("- [ ] Ask\n- [ ] Tell\n", "- [ ] Tell\n\nMore.\n"),  # it is gone
        ("- [ ] Ask\n", "- [ ] \n"),
        ("- [ ] Ask\n", "Ask\n"),
        # one of two went, or two begin so: which is it?
        ("- [ ] Ask\n- [ ] Ask\n", "- [ ] Ask\n\nMore.\n"),
        ("- [ ] Ask\n", "- [ ] Ask Ana\n- [ ] Ask Bo\n"),
        # another one is there in its place, and more was changed
        ("- [ ] Ask\n\nMore.\n", "- [ ] Tell\n\nLess.\n"),
    ],
)
def test_who_changed_the_line_so_that_nobody_can_tell_it_is_told(s, text, typed):
    """The text stays as it was typed, and its writer hears which link it has not."""
    assert late(s, text, typed) == (typed, [LINK])


def test_a_save_of_such_a_text_says_it_too(s):
    id_ = new(s, text="- [ ] Ask\n")
    base = show(s, id_)["edit"]
    made(s, id_, 1)
    result = s.dispatch("docs.save", doc=id_, text="Gone.\n", base=base)
    assert result.ok and result.report["unplaced"] == [LINK]
    (warning,) = result.warnings
    assert warning.code == "LINE_NOT_KNOWN"
    assert "Ask" not in warning.message + warning.hint  # run history keeps it


def test_the_link_goes_behind_the_words_that_were_typed_as_the_task_was_made(s, monkeypatch):
    id_ = new(s, text="- [ ] Ask\n")
    typing(monkeypatch, id_, "- [ ] Ask Ana\n\nMore.\n")
    assert made(s, id_, 1)["task_title"] == "Ask"
    assert text_of(s, id_) == f"- [ ] Ask Ana {LINK}\n\nMore.\n"


def test_a_line_that_got_its_link_meanwhile_gets_no_second(s, monkeypatch):
    id_ = new(s, text="- [ ] Ask\n")
    typing(monkeypatch, id_, "- [ ] Ask [[task:Tell|task]]\n")
    refused(make(s, id_, 1), "LINE_CHANGED")
    assert text_of(s, id_) == "- [ ] Ask [[task:Tell|task]]\n" and tasks(s) == []


def typing(monkeypatch, id_, text):
    """`text` is saved between the making of the task and its link."""
    real = HandlerContext.dispatch

    def dispatch(context, op, *args, **params):
        done = real(context, op, *args, **params)
        if op == "work.create_for" and not params["dry_run"]:
            monkeypatch.setattr(HandlerContext, "dispatch", real)
            with inline_session(modules=(toft_docs.MODULE,)) as other:
                ok(other.dispatch("docs.save", doc=id_, text=text))
        return done

    monkeypatch.setattr(HandlerContext, "dispatch", dispatch)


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
        ("- [ ] Send it\n  password=Hunter2-Zx91-marker\n", 1, "SECRET_IN_TEXT"),
    ],
)
def test_a_line_that_is_none_is_refused(s, text, line, code):
    id_ = new(s, text=text)
    was = show(s, id_)
    for params in ({}, {"dry_run": True}):
        e = refused(make(s, id_, line, **params), code)
        assert "Hunter2" not in e.message + e.hint
        assert code != "SECRET_IN_TEXT" or "Take it out of the document" in e.hint
    assert show(s, id_) == was and tasks(s) == []


@pytest.mark.parametrize("before", ["", "See [[Notes]].\n\n"])
def test_a_line_that_leaves_code_open_is_refused(s, before):
    """A link behind it would be code, whatever other links the text has."""
    text = f"{before}- [ ] Run `load\n  all` again\n"
    id_ = new(s, text=text)
    for params in ({"dry_run": True}, {}):
        refused(make(s, id_, before.count("\n") + 1, **params), "LINE_TAKES_NO_LINK")
    assert tasks(s) == [] and text_of(s, id_) == text


@pytest.mark.parametrize("one", TEXTS, ids=lambda one: one["text"][:30])
def test_the_lines_that_may_become_one_are_those_that_the_page_offers(s, one):
    """`console/tests/ticks.test.ts` reads the same table."""
    id_ = new(s, text=one["text"])
    listed = ok(s.dispatch("docs.make_task", doc=id_))["lines"]
    assert [line["line"] for line in listed] == one["lines"]
    for line in range(1, one["text"].count("\n") + 1):
        if line not in one["lines"]:
            result = make(s, id_, line, dry_run=True)
            assert result.errors[0].code in ("LINE_NOT_FOUND", "LINE_TICKED", "LINE_ONLY_SHOWS")
        else:
            made(s, id_, line, dry_run=True)


def test_a_line_that_a_card_stands_alone_in_keeps_it(s):
    id_ = new(s, text="- [ ] ![[preset:nightly]]\n")
    e = refused(make(s, id_, 1), "LINE_ONLY_SHOWS")
    assert "above it" in e.hint
    assert text_of(s, id_) == "- [ ] ![[preset:nightly]]\n"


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
    for params in ({}, {"dry_run": True}):
        e = refused(make(s, id_, 1, **params), "TASK_TITLE_TAKEN")
        assert "[[task:Ask|task]]" in e.hint
    assert tasks(s) == ["Ask"] and text_of(s, id_) == "- [ ] Ask\n"
    assert times_made() == 0


def test_one_that_is_put_away_keeps_no_title_from_it(s):
    other = ok(s.dispatch("work.create", title="Ask"))["id"]
    ok(s.dispatch("artifacts.set_status", id=other, status="archived"))
    id_ = new(s, text="- [ ] Ask\n")
    done = made(s, id_, 1)
    said = ok(s.dispatch("artifacts.linked", ids=[id_], direction="out"))["links"]
    assert [one["id"] for one in said] == [done["task"]]


def test_a_former_title_that_a_text_still_links_by_is_refused(s):
    """The first line's link would lead to the new task, and a tick there would close that one."""
    first = new(s, "First", text="- [ ] Ask\n")
    task_id = made(s, first, 1)["task"]
    ok(s.dispatch("work.update", task=task_id, title="Asked by now"))
    second = new(s, "Second", text="- [ ] Ask\n")
    for params in ({"dry_run": True}, {}):
        e = refused(make(s, second, 1, **params), "TASK_TITLE_TAKEN")
        assert first in e.hint and "[[task:Asked by now|task]]" in e.hint
    assert tasks(s) == ["Asked by now"] and text_of(s, second) == "- [ ] Ask\n"
    assert leads_to(s, first) == [task_id]
    # as the hint says
    ok(s.dispatch("docs.save", doc=first, text="- [ ] Ask [[task:Asked by now|task]]\n"))
    done = made(s, second, 1)
    assert (leads_to(s, first), leads_to(s, second)) == ([task_id], [done["task"]])


def test_a_former_title_that_no_text_says_is_free(s):
    other = ok(s.dispatch("work.create", title="Ask"))["id"]
    ok(s.dispatch("work.update", task=other, title="Asked by now"))
    new(s, "By its new one", text="See [[task:Asked by now]].\n")
    id_ = new(s, text="- [ ] Ask\n")
    assert leads_to(s, id_) == [] and leads_to(s, id_, made(s, id_, 1)["task"])


def test_one_that_was_put_away_and_that_a_text_links_to_keeps_its_title(s):
    first = new(s, "First", text="- [ ] Ask\n")
    ok(s.dispatch("artifacts.set_status", id=made(s, first, 1)["task"], status="archived"))
    e = refused(make(s, new(s, "Second", text="- [ ] Ask\n"), 1), "TASK_TITLE_TAKEN")
    assert first in e.hint


def test_a_text_in_the_trash_keeps_no_title(s):
    first = new(s, "First", text="- [ ] Ask\n")
    ok(s.dispatch("work.update", task=made(s, first, 1)["task"], title="Asked by now"))
    ok(s.dispatch("docs.delete", doc=first))
    second = new(s, "Second", text="- [ ] Ask\n")
    assert leads_to(s, second, made(s, second, 1)["task"])


def leads_to(s, id_, only=None):
    """The tasks that a document's text links to; whether `only` is the one."""
    said = ok(s.dispatch("artifacts.linked", ids=[id_], direction="out", type="mentions"))["links"]
    found = [one["id"] for one in said]
    return found if only is None else found == [only]


def test_a_task_that_got_the_title_meanwhile_keeps_it(s, monkeypatch):
    """`toft work add` in the moment before: the link would lead to that one."""
    id_ = new(s, text="- [ ] Ask\n")
    real = HandlerContext.dispatch

    def dispatch(context, op, *args, **params):
        if op == "work.create_for" and not params["dry_run"]:
            monkeypatch.setattr(HandlerContext, "dispatch", real)
            with inline_session(modules=(toft_work.MODULE,)) as other:
                ok(other.dispatch("work.create", title="Ask"))
        return real(context, op, *args, **params)

    monkeypatch.setattr(HandlerContext, "dispatch", dispatch)
    refused(make(s, id_, 1), "TASK_TITLE_TAKEN")
    assert tasks(s) == ["Ask"] and text_of(s, id_) == "- [ ] Ask\n"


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


@pytest.mark.parametrize("dry", [True, False])
def test_a_text_that_would_be_too_large_with_its_link_makes_none(dry):
    text = "- [ ] Ask\n"
    config = toft_docs.DocsConfig(max_text_bytes=len(f"{text} {LINK}") - 1)
    with inline_session(modules=MODULES, docs=config) as s:
        id_ = new(s, text=text)
        refused(make(s, id_, 1, dry_run=dry), "TEXT_TOO_LARGE")
        assert text_of(s, id_) == text and tasks(s) == []
        assert times_made() == 0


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


# -- one that stopped between the task and its link ------------------------------------------------


def stops(s, monkeypatch, id_, line=1):
    """A call for a line that ends between the two, as a kill does: its task stays, unlinked."""
    with monkeypatch.context() as patch:
        patch.setattr("toft_docs.line_tasks.revise", busy)
        real = HandlerContext.dispatch

        def dispatch(context, op, *args, **params):
            if op == "work.undo_for":
                return SimpleNamespace(ok=False)
            return real(context, op, *args, **params)

        patch.setattr(HandlerContext, "dispatch", dispatch)
        return refused(make(s, id_, line), "CATALOG_BUSY")


SAID = ("due", "priority", "tags")  # of a task, by the line it was made of


def busy(*_args, **_params):
    raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is locked", "Again.")


def test_the_next_call_ends_one_that_stopped_before_its_link(s, monkeypatch):
    id_ = new(s, text="- [ ] Ask fri\n")
    assert "again" in stops(s, monkeypatch, id_).hint
    (left,) = ok(s.dispatch("work.list", status="all"))["tasks"]
    assert made(s, id_, 1, dry_run=True)["link"] == LINK
    done = made(s, id_, 1)
    assert (done["task"], done["due"]) == (left["id"], left["due"])
    assert tasks(s) == ["Ask"] and text_of(s, id_) == f"- [ ] Ask fri {LINK}\n"
    assert leads_to(s, id_) == [left["id"]]
    (change,) = ok(s.dispatch("docs.undoable"))["changes"]
    assert change["run_id"] == done["undo"]
    assert ok(undo(s, done["undo"]))["removed"] == 1
    assert text_of(s, id_) == "- [ ] Ask fri\n" and tasks(s) == []


def test_one_that_stopped_and_was_worked_on_is_its_owners(s, monkeypatch):
    id_ = new(s, text="- [ ] Ask\n")
    stops(s, monkeypatch, id_)
    (left,) = ok(s.dispatch("work.list", status="all"))["tasks"]
    ok(s.dispatch("work.update", task=left["id"], description="By Monday"))
    before = times_made()
    refused(make(s, id_, 1), "TASK_TITLE_TAKEN")
    assert text_of(s, id_) == "- [ ] Ask\n" and times_made() == before


def test_one_that_stopped_is_no_other_documents(s, monkeypatch):
    id_ = new(s, "First", text="- [ ] Ask\n")
    stops(s, monkeypatch, id_)
    refused(make(s, new(s, "Second", text="- [ ] Ask\n"), 1), "TASK_TITLE_TAKEN")
    made(s, id_, 1)


def test_one_that_stopped_says_its_own_day_whatever_the_line_says_by_now(s, monkeypatch):
    id_ = new(s, text="- [ ] Ask fri !high #oracle\n")
    stops(s, monkeypatch, id_)
    (left,) = ok(s.dispatch("work.list", status="all"))["tasks"]
    ok(s.dispatch("docs.save", doc=id_, text="- [ ] Ask mon\n"))
    for params in ({"dry_run": True}, {}):
        said = made(s, id_, 1, **params)
        assert [said[one] for one in SAID] == [left[one] for one in SAID] and left["due"]
    assert tasks(s) == ["Ask"]


def test_one_whose_link_was_taken_out_by_hand_did_not_stop(s):
    id_ = new(s, text="- [ ] Ask\n")
    made(s, id_, 1)
    ok(s.dispatch("docs.save", doc=id_, text="- [ ] Ask\n"))
    refused(make(s, id_, 1), "TASK_TITLE_TAKEN")
    assert tasks(s) == ["Ask"] and text_of(s, id_) == "- [ ] Ask\n"


def test_one_that_a_text_links_to_did_not_stop(s, monkeypatch):
    id_ = new(s, text="- [ ] Ask\n\nFor [[task:Ask]].\n")
    stops(s, monkeypatch, id_)
    refused(make(s, id_, 1), "TASK_TITLE_TAKEN")
    assert tasks(s) == ["Ask"]


def test_one_that_is_ended_by_another_call_meanwhile_is_done(s, monkeypatch):
    """The first is no longer than a busy catalog behind: the second takes its task for one that
    stopped, and links it. There is one task, one link and one Undo."""
    id_ = new(s, text="- [ ] Ask\n")
    real, seconds = HandlerContext.dispatch, []

    def dispatch(context, op, *args, **params):
        done = real(context, op, *args, **params)
        if op == "work.create_for" and not params["dry_run"]:
            monkeypatch.setattr(HandlerContext, "dispatch", real)
            with inline_session(modules=(toft_docs.MODULE, toft_work.MODULE)) as other:
                seconds.append(made(other, id_, 1))
        return done

    monkeypatch.setattr(HandlerContext, "dispatch", dispatch)
    first = made(s, id_, 1)
    assert (first["task"], first["undo"]) == (seconds[0]["task"], seconds[0]["undo"])
    assert tasks(s) == ["Ask"] and text_of(s, id_) == f"- [ ] Ask {LINK}\n"
    assert ok(undo(s, first["undo"]))["removed"] == 1
    assert tasks(s) == [] and text_of(s, id_) == "- [ ] Ask\n"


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


def test_an_undo_is_refused_once_the_task_was_linked_to_the_document_by_hand(s):
    """The document's own words are no change of the task; what its owner links is."""
    id_ = new(s, text="- [ ] Ask\n")
    done = made(s, id_, 1)
    ok(s.dispatch("artifacts.link", source=id_, type="supports", target=done["task"]))
    refused(undo(s, done["undo"]), "CHANGED_SINCE")
    assert tasks(s) == ["Ask"] and LINK in text_of(s, id_)


def test_an_undo_finds_its_line_when_what_it_links_to_is_called_another_name_since(s):
    """toft writes the new name into the text, so that this is no change of its owner's."""
    other = new(s, "Load sap", text="x\n")
    id_ = new(s, text="- [ ] Read [[Load sap]] again\n- [ ] Tell\n")
    done = made(s, id_, 1)
    link = done["link"]
    text = f"As [[Load sap]] {link}\n\n{text_of(s, id_)}"
    ok(s.dispatch("docs.save", doc=id_, text=text))
    ok(s.dispatch("docs.rename", doc=other, to="Load all"))
    assert "[[Load all]] again" in text_of(s, id_)
    assert ok(undo(s, done["undo"]))["removed"] == 1
    assert (
        text_of(s, id_) == f"As [[Load all]] {link}\n\n- [ ] Read [[Load all]] again\n- [ ] Tell\n"
    )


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


def test_an_undo_where_the_text_has_no_link_is_over_with_the_task(s):
    """Another line's task was the last change of the text: that keeps its own Undo."""
    id_ = new(s, text="- [ ] Ask\n- [ ] Tell\n")
    first = made(s, id_, 1)["undo"]
    ok(s.dispatch("docs.save", doc=id_, text="- [ ] Ask Ana\n- [ ] Tell\n"))
    base = show(s, id_)["edit"]
    second = made(s, id_, 2)["undo"]
    assert ok(undo(s, first))["removed"] == 0
    assert tasks(s) == ["Tell"]
    assert [one["run_id"] for one in ok(s.dispatch("docs.undoable"))["changes"]] == [second]
    refused(undo(s, first), "CHANGE_NOT_FOUND")
    typed = ok(s.dispatch("docs.draft", id=id_, text="- [ ] Ask Ana\n- [ ] Tell Bo\n", base=base))
    assert typed["text"] == "- [ ] Ask Ana\n- [ ] Tell Bo [[task:Tell|task]]\n"
    assert ok(undo(s, second))["removed"] == 1
    assert tasks(s) == [] and text_of(s, id_) == "- [ ] Ask Ana\n- [ ] Tell Bo\n"


def test_who_types_over_such_an_undo_has_no_link_again(s):
    id_ = new(s, text="- [ ] Ask\n")
    base = show(s, id_)["edit"]
    writer = {"id": id_, "writer": "page", "base": base}
    done = made(s, id_, 1)["undo"]
    assert s.dispatch("docs.draft", text="Gone.\n", number=1, **writer).ok
    ok(undo(s, done))
    typed = "- [ ] Ask\n"
    ok(s.dispatch("docs.draft", text=typed, number=2, **writer))
    assert text_of(s, id_) == typed and tasks(s) == []


@pytest.mark.parametrize(
    ("typed", "left", "removed", "stay"),
    [
        # the owner's own, ours was taken out by hand, or went with its line
        ("See {} there\n\n- [ ] Ask\n", "See {} there\n\n- [ ] Ask\n", 0, 1),
        ("See {} there\n", "See {} there\n", 0, 1),
        # both: ours goes, and that the other leads nowhere now is said
        ("See {} there\n\n- [ ] Ask Ana {}\n", "See {} there\n\n- [ ] Ask Ana\n", 1, 1),
        ("- [ ] Ask {}\n\nWaiting for [[task:Ask]].\n", "- [ ] Ask\n\nWaiting for [[task:Ask]].\n",
         1, 1),
        # moved over two others, and it's still known which of the two is ours
        ("- [ ] Tell\n- [ ] Read\n- [ ] Ask {}\n\nAs {} says.\n",
         "- [ ] Tell\n- [ ] Read\n- [ ] Ask\n\nAs {} says.\n", 1, 1),
        # its line is gone, and the link was pasted behind another one
        ("- [ ] Tell {}\n", "- [ ] Tell {}\n", 0, 1),
        # what links elsewhere is none of it
        ("- [ ] Ask\n\nSee [[Notes]].\n", "- [ ] Ask\n\nSee [[Notes]].\n", 0, 0),
        ("- [ ] Ask {}\n\nSee [[task:Ask Ana]].\n", "- [ ] Ask\n\nSee [[task:Ask Ana]].\n", 1, 0),
        # without it a link would be there that nobody typed; and in code it's none any more
        ("- [ ] Ask [ {}[Notes]]\n", "- [ ] Ask [ {}[Notes]]\n", 0, 1),
        ("- [ ] Ask `as {} was`\n", "- [ ] Ask `as {} was`\n", 0, 0),
        # typed on behind it, or the line went elsewhere with it
        ("- [ ] Ask {} on Monday\n", "- [ ] Ask on Monday\n", 1, 0),
        ("First.\n\n## Later\n\n- [ ] Ask {}\n", "First.\n\n## Later\n\n- [ ] Ask\n", 1, 0),
        ("- [ ] Tell\n- [ ] Ask Ana {}\n", "- [ ] Tell\n- [ ] Ask Ana\n", 1, 0),
        # of two the one that says what ours said; and when neither does, nobody can tell
        ("- [ ] Ask Ana {}\n- [ ] Tell\n- [ ] Ask {}\n",
         "- [ ] Ask Ana {}\n- [ ] Tell\n- [ ] Ask\n", 1, 1),
        ("- [ ] Ask Ana {}\n- [ ] Ask Bo {}\n", "- [ ] Ask Ana {}\n- [ ] Ask Bo {}\n", 0, 1),
    ],
)  # fmt: skip
def test_an_undo_takes_the_link_of_its_line_and_no_other(s, typed, left, removed, stay):
    id_ = new(s, text="- [ ] Ask\n- [ ] Tell\n")
    done = made(s, id_, 1)
    ok(s.dispatch("docs.save", doc=id_, text=typed.replace("{}", LINK)))
    back = ok(undo(s, done["undo"]))
    assert text_of(s, id_) == left.replace("{}", LINK)
    assert (back["removed"], back["stay"]) == (removed, stay)
    assert ("leads nowhere" in back.get("note", "")) == bool(stay)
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
    for word in ("Ask", "the DBA", "Reload"):
        assert word not in kept


def test_a_line_that_is_copied_has_its_task_there_too(s):
    """The link is the text's own, so it goes where the line goes."""
    id_ = new(s, text="- [ ] Ask\n")
    made(s, id_, 1)
    copy = new(s, "The next day", text=text_of(s, id_))
    refused(make(s, copy, 1), "LINE_HAS_TASK")
    assert tasks(s) == ["Ask"]
