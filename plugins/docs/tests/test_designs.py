"""A design's baseline and its review checklist, which are kept beside its text; the list of every
design; and a design made of an idea."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import time
from typing import Any

import pytest

from toft.contracts import Status
from toft.testing import clock_at, inline_session, tenant_command
from toft_docs import clock
from toft_docs.design_templates import DESIGNS
from toft_docs.templates import TEMPLATES

from .conftest import (
    MODULES,
    MONDAY,
    TEXT,
    catalog_file,
    ids_of_a_process_ahead,
    new,
    ok,
    refused,
    rows,
    runs,
    show,
    titles,
)

SYSTEM, PIPELINE = DESIGNS[0], DESIGNS[1]
LINES = sum(len(lines) for _, lines in SYSTEM.checklist)
MARKER = "Hunter2-Zx91-marker"


@pytest.fixture
def id_(s) -> str:
    return ok(s.dispatch("docs.new", title="Orders extract", template="system"))["id"]


def design(s, doc: str) -> dict[str, Any]:
    return ok(s.dispatch("docs.design_show", doc=doc))


def save(s, doc: str, text: str, **params: Any) -> int:
    return ok(s.dispatch("docs.save", doc=doc, text=text, **params))["version"]


def baseline(s, doc: str, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("docs.design_baseline", doc=doc, **params))


def tick(s, doc: str, line: int, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("docs.design_tick", doc=doc, line=line, **params))


def undo(s, run_id: str) -> dict[str, Any]:
    return ok(s.dispatch("docs.undo", run_id=run_id))


def ticked(s, doc: str) -> list[int]:
    return [one["line"] for one in design(s, doc)["checklist"] if one["ticked_at"]]


def library(s, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("docs.design_list", **params))


def named(s, **params: Any) -> list[str]:
    return [one["title"] for one in library(s, **params)["designs"]]


# -- the baseline -----------------------------------------------------------------------------


def test_one_version_is_the_baseline_and_marking_another_moves_it(s, id_):
    assert (design(s, id_)["baseline"], design(s, id_)["since"]) == (None, None)
    save(s, id_, "two\n", name="After the review")
    save(s, id_, "three\n")
    done = baseline(s, id_, to_version=2)
    assert (done["baseline"], done["was"]) == (2, None)
    shown = design(s, id_)
    assert (shown["baseline"], shown["baseline_name"], shown["since"]) == (2, "After the review", 1)
    second = ok(s.dispatch("docs.versions", doc=id_))["versions"][1]
    assert (second["version"], second["saved_at"]) == (2, shown["baseline_saved_at"])
    moved = baseline(s, id_)  # the last one there is
    assert (moved["baseline"], moved["was"]) == (3, 2)
    assert design(s, id_)["since"] == 0
    cleared = baseline(s, id_, clear=True)
    assert (cleared["baseline"], cleared["was"]) == (None, 3)
    assert design(s, id_)["baseline"] is None


def test_what_marks_nothing_new_says_so_and_offers_no_undo(s, id_):
    first = baseline(s, id_)
    again = baseline(s, id_, to_version=1)
    assert first["undo"] and "undo" not in again and "nothing changed" in again["note"]
    baseline(s, id_, clear=True)
    none = baseline(s, id_, clear=True)
    assert "undo" not in none and "nothing changed" in none["note"]


TWICE = {
    "a tick": (lambda s, id_: tick(s, id_, 1), lambda s, id_: tick(s, id_, 1, off=True)),
    "a baseline": (lambda s, id_: baseline(s, id_), lambda s, id_: baseline(s, id_, clear=True)),
    "a line": (lambda s, id_: add(s, id_, "Mine"), lambda s, id_: tick(s, id_, LINES + 1)),
    "a line that goes": (
        lambda s, id_: add(s, id_, "Mine"),
        lambda s, id_: ok(s.dispatch("docs.design_remove_line", doc=id_, line=LINES + 1)),
    ),
}


@pytest.mark.parametrize("kind", TWICE)
def test_two_changes_of_one_thing_are_taken_back_one_after_the_other(s, id_, kind):
    was = [design(s, id_)]
    first, second = TWICE[kind]
    one = first(s, id_)
    was.append(design(s, id_))
    two = second(s, id_)
    undo(s, two["undo"])
    assert design(s, id_) == was[1]
    undo(s, one["undo"])
    assert design(s, id_) == was[0]


GIVEN = "- [x] Ask Ana\n## Security\n- [X] Who can write is said\n- [ ] Ask Bo\n"


def lines(s, id_: str) -> list[tuple[int, str, str, bool, bool]]:
    return [(o["line"], o["topic"], o["text"], o["ticked_at"] is not None, o["own"])
            for o in design(s, id_)["checklist"]]  # fmt: skip


def test_a_new_design_can_have_lines_and_ticks_of_another(s, id_):
    """What the template has too is ticked, or not; every other line is one of this design's own."""
    theirs = [one for one in lines(s, id_) if one[1] == "Security"]
    first = theirs[0]
    text = f"- [x] Ask Ana\n\n## security\n- [X] {first[2]}\n- [ ] Ask Bo\n- [ ] {first[2]}\n"
    new = ok(s.dispatch("docs.new", title="Copy", template="system", checklist=text))
    made = lines(s, new["id"])
    last = max(one[0] for one in lines(s, id_))
    assert (first[0], "Security", first[2], True, False) in made
    assert [one for one in made if one[4]] == [
        (last + 2, "Security", "Ask Bo", False, True),
        (last + 3, "Security", first[2], False, True),
        (last + 1, "This design", "Ask Ana", True, True),
    ]
    assert design(s, new["id"])["ticked"] == 2 and len(made) == last + 3
    assert add(s, new["id"], "Later")["line"] == last + 4


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Ask Ana 7731", "line 1"),
        ("## Security\n- [y] 7731", "line 2"),
        ("- [ ] 7731\n- [ ]  ", "line 2"),
        ("## \n- [ ] 7731", "line 1"),
        ("- [ ] " + "7731" * 60, "line 1"),
        ("- [ ] 7731\n" * 200, "200"),
    ],
)
def test_a_checklist_that_can_not_be_read_makes_nothing(s, text, said):
    for dry_run in (True, False):
        result = s.dispatch("docs.new", title="T", template="api", checklist=text, dry_run=dry_run)
        (error,) = result.errors
        assert not result.ok and said in error.message + str(error.hint)
        assert "7731" not in error.message + str(error.hint)
    secret = f"- [ ] password={MARKER}"
    e = refused(
        s.dispatch("docs.new", title="T", template="api", checklist=secret), "SECRET_IN_TEXT"
    )
    assert MARKER not in f"{e.message} {e.hint}"
    assert titles(s.dispatch("docs.list")) == []


def test_only_a_design_has_a_checklist(s):
    refused(s.dispatch("docs.new", title="T", checklist=GIVEN), "INVALID_PARAMS")
    refused(s.dispatch("docs.new", title="T", kind="idea", checklist=GIVEN), "INVALID_PARAMS")


def test_the_lines_of_a_new_design_are_in_no_run(s):
    ok(s.dispatch("docs.new", title="T", template="api", checklist="- [ ] marker-7731\n"))
    assert "marker-7731" not in str(ok(s.dispatch("runs.list", limit=20)))


def test_a_baseline_is_a_version_there_is(s, id_):
    for version in (0, 2, -1, 2**70):
        none = s.dispatch("docs.design_baseline", doc=id_, to_version=version)
        assert "docs versions" in refused(none, "VERSION_NOT_FOUND").hint
    both = s.dispatch("docs.design_baseline", doc=id_, to_version=1, clear=True)
    refused(both, "INVALID_PARAMS")
    assert design(s, id_)["baseline"] is None


def test_a_draft_is_no_part_of_the_baseline_which_is_said(s, id_):
    ok(s.dispatch("docs.draft", id=id_, text="typed\n", base=1))
    done = baseline(s, id_)
    assert done["baseline"] == 1 and "draft" in done["note"] and "docs save" in done["note"]
    baseline(s, id_, clear=True)
    # a page names the version it marks
    assert baseline(s, id_, to_version=1)["note"] == done["note"]
    save(s, id_, "two\n")
    ok(s.dispatch("docs.draft", id=id_, text="typed again\n", base=show(s, id_)["edit"]))
    assert "draft" in baseline(s, id_)["note"]
    older = baseline(s, id_, to_version=1)
    assert older["undo"] and "note" not in older  # the draft was made from a later one


def test_the_versions_after_the_baseline_are_counted_and_any_two_compare(s, id_):
    baseline(s, id_)
    for n in range(3):
        save(s, id_, f"text {n}\n")
    assert design(s, id_)["since"] == 3
    diff = ok(s.dispatch("docs.diff", doc=id_, a=design(s, id_)["baseline"], b=4))
    assert (diff["a"], diff["b"]) == (1, 4) and "+text 2" in diff["diff"]


def test_a_changed_diagram_diffs_as_text(s, id_):
    text = show(s, id_)["text"]
    save(s, id_, text.replace("source[Source system] --> this", "source[Oracle ERP] --> this"))
    diff = ok(s.dispatch("docs.diff", doc=id_))["diff"]
    assert "-  source[Source system] --> this" in diff and "+  source[Oracle ERP] --> this" in diff


# -- the checklist ----------------------------------------------------------------------------


@pytest.mark.parametrize("template", DESIGNS, ids=[one.name for one in DESIGNS])
def test_a_design_has_the_checklist_of_its_template(s, template):
    id_ = ok(s.dispatch("docs.new", title="X", template=template.name))["id"]
    shown = design(s, id_)
    told = [(one["topic"], one["text"]) for one in shown["checklist"]]
    assert told == [(topic, text) for topic, lines in template.checklist for text in lines]
    assert [one["line"] for one in shown["checklist"]] == list(range(1, len(told) + 1))
    assert (shown["template"], shown["ticked"], shown["lines"]) == (template.name, 0, len(told))
    assert [one["title"] for one in shown["sections"]] == [one.title for one in template.sections]
    assert not any(one["own"] or one["ticked_at"] for one in shown["checklist"])


def test_each_tick_is_a_recorded_change_and_none_of_the_text(s, id_):
    before = show(s, id_)
    done = tick(s, id_, 3)
    assert (done["line"], done["ticked"], done["lines"]) == (3, 1, LINES) and done["on"] is True
    tick(s, id_, 1)
    assert ticked(s, id_) == [1, 3]
    off = tick(s, id_, 3, off=True)
    assert (off["on"], off["ticked"]) == (False, 1) and ticked(s, id_) == [1]
    assert [op for op, _ in runs()].count("docs.design_tick") == 3
    assert show(s, id_) == before  # no version, no draft, no new edit, and its time stays
    again = tick(s, id_, 1)
    assert "nothing changed" in again["note"] and "undo" not in again


def test_a_line_that_is_not_there_is_refused_with_where_to_see_them(s, id_):
    for line in (0, LINES + 1, -3, 2**70):
        e = refused(s.dispatch("docs.design_tick", doc=id_, line=line), "LINE_NOT_FOUND")
        assert "docs design-show" in e.hint


def test_a_line_can_be_added_for_this_design_alone_and_taken_away(s, id_):
    other = ok(s.dispatch("docs.new", title="Other", template="system"))["id"]
    done = ok(s.dispatch("docs.design_add_line", doc=id_, text=" Ask Ana ", topic="security"))
    assert (done["line"], done["lines"]) == (LINES + 1, LINES + 1)
    shown = design(s, id_)["checklist"]
    at = [one["line"] for one in shown].index(LINES + 1)
    assert at == 3  # under its topic, after the others of it
    assert (shown[at]["topic"], shown[at]["text"], shown[at]["own"]) == (
        "Security",
        "Ask Ana",
        True,
    )
    own = ok(s.dispatch("docs.design_add_line", doc=id_, text="Name it"))["line"]
    assert design(s, id_)["checklist"][-1]["topic"] == "This design"
    assert design(s, other)["lines"] == LINES
    ok(s.dispatch("docs.design_remove_line", doc=id_, line=own))
    assert design(s, id_)["lines"] == LINES + 1
    e = refused(s.dispatch("docs.design_remove_line", doc=id_, line=1), "LINE_OF_TEMPLATE")
    assert "tick" in e.hint
    refused(s.dispatch("docs.design_remove_line", doc=id_, line=own), "LINE_NOT_FOUND")


@pytest.mark.parametrize("text", ["", "  ", "two\nlines", "x" * 201])
def test_a_line_is_one_line_that_says_something(s, id_, text):
    refused(s.dispatch("docs.design_add_line", doc=id_, text=text), "INVALID_PARAMS")
    refused(s.dispatch("docs.design_add_line", doc=id_, text="x", topic=text), "INVALID_PARAMS")


def test_a_line_may_start_as_a_name_does_but_holds_no_secret(s, id_):
    ok(s.dispatch("docs.design_add_line", doc=id_, text="@Ana signs it off"))
    assert design(s, id_)["checklist"][-1]["text"] == "@Ana signs it off"
    for field in ("text", "topic"):
        given = {"text": "x", field: "password=Hunter2-Zx91!"}
        e = refused(s.dispatch("docs.design_add_line", doc=id_, **given), "SECRET_IN_TEXT")
        assert "Hunter2" not in f"{e.message} {e.hint}"


def test_a_checklist_has_an_end(s, id_):
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.executemany(
            "INSERT INTO design_lines (document_id, line, topic, text, own) "
            "VALUES (?, ?, 'T', 'x', 1)",
            [(id_, n) for n in range(LINES + 1, 201)],
        )
    e = refused(s.dispatch("docs.design_add_line", doc=id_, text="One more"), "CHECKLIST_FULL")
    assert "200" in e.message


def test_two_pages_that_tick_at_once_lose_no_tick(s, id_):
    def page(line: int) -> None:
        with inline_session(modules=MODULES) as other:
            tick(other, id_, line)

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(page, range(1, 7)))
    assert ticked(s, id_) == [1, 2, 3, 4, 5, 6]


def test_a_later_toft_s_template_changes_no_design_s_checklist(s, id_, monkeypatch):
    tick(s, id_, 2)
    changed = {**TEMPLATES, "system": PIPELINE}
    monkeypatch.setattr("toft_docs.templates.TEMPLATES", changed)
    monkeypatch.setattr("toft_docs.templates.SYSTEM", PIPELINE)
    told = [(one["topic"], one["text"]) for one in design(s, id_)["checklist"]]
    assert told == [(topic, text) for topic, lines in SYSTEM.checklist for text in lines]


def test_a_design_from_before_or_by_its_kind_has_the_systems_and_can_be_ticked(s):
    id_ = new(s, kind="note")
    ok(s.dispatch("docs.set_kind", doc=id_, kind="design"))
    assert rows("SELECT * FROM designs") == []
    assert (design(s, id_)["template"], design(s, id_)["lines"]) == ("system", LINES)
    assert library(s)["designs"][0]["lines"] == LINES
    tick(s, id_, 2)
    assert (ticked(s, id_), design(s, id_)["lines"]) == ([2], LINES)
    assert show(s, id_)["text"] == TEXT


def add(s, doc: str, text: str) -> dict[str, Any]:
    return ok(s.dispatch("docs.design_add_line", doc=doc, text=text))


def remove(s, doc: str, line: int) -> dict[str, Any]:
    return ok(s.dispatch("docs.design_remove_line", doc=doc, line=line))


def own(s, doc: str) -> dict[int, str]:
    return {one["line"]: one["text"] for one in design(s, doc)["checklist"] if one["own"]}


def test_a_line_s_number_is_never_another_line_s(s, id_):
    ana = add(s, id_, "Ask Ana")["line"]
    gone = remove(s, id_, ana)
    budget = add(s, id_, "The budget is signed")["line"]
    assert (ana, budget) == (LINES + 1, LINES + 2)
    # a page that still shows the first one ticks no other
    e = refused(s.dispatch("docs.design_tick", doc=id_, line=ana), "LINE_NOT_FOUND")
    assert "taken away" in e.message and "design-show" in e.hint and ticked(s, id_) == []
    undo(s, gone["undo"])
    assert own(s, id_) == {ana: "Ask Ana", budget: "The budget is signed"}


def test_an_undone_line_gives_its_number_to_no_other(s, id_):
    undo(s, add(s, id_, "Ask Ana")["undo"])
    assert add(s, id_, "The budget is signed")["line"] == LINES + 2
    never = refused(s.dispatch("docs.design_tick", doc=id_, line=LINES + 3), "LINE_NOT_FOUND")
    assert "no line of that number" in never.message


@pytest.mark.parametrize("kept_before", [True, False], ids=["its own", "none yet"])
def test_a_restored_level_gives_no_number_again(s, kept_before):
    from toft_docs.catalog import DocsCatalog

    id_ = new(s, title="Old", kind="design")  # it has no checklist of its own yet
    if kept_before:
        tick(s, id_, 1)
    backup = catalog_file().with_name("backup.sqlite")
    with closing(sqlite3.connect(catalog_file())) as con, closing(sqlite3.connect(backup)) as to:
        con.backup(to)
    lines = [add(s, id_, f"Line {n}")["line"] for n in range(3)]
    add(s, new(s, title="Made since", kind="design"), "x")  # the backup has no such design
    remove(s, id_, lines[-1])
    with DocsCatalog(backup) as restored, DocsCatalog(catalog_file()) as today:
        restored.carry_over(today)
    with closing(sqlite3.connect(backup)) as con, closing(sqlite3.connect(catalog_file())) as to:
        con.backup(to)
    assert own(s, id_) == {}
    refused(s.dispatch("docs.design_tick", doc=id_, line=lines[0]), "LINE_NOT_FOUND")
    assert add(s, id_, "One more")["line"] == lines[-1] + 1


# -- undo -------------------------------------------------------------------------------------


def test_an_undo_puts_the_baseline_back_where_it_was(s, id_):
    save(s, id_, "two\n")
    baseline(s, id_, to_version=1)
    moved = baseline(s, id_, to_version=2)
    back = undo(s, moved["undo"])
    assert (back["undone"], back["id"]) == ("docs.design_baseline", id_)
    assert design(s, id_)["baseline"] == 1
    assert "once" in refused(s.dispatch("docs.undo", run_id=moved["undo"]), "CHANGE_NOT_FOUND").hint
    cleared = baseline(s, id_, clear=True)
    undo(s, f" {cleared['undo'].lower()} ")
    assert design(s, id_)["baseline"] == 1


def test_an_undo_takes_back_a_tick_and_a_line(s, id_):
    undo(s, tick(s, id_, 4)["undo"])
    assert ticked(s, id_) == []
    added = ok(s.dispatch("docs.design_add_line", doc=id_, text="Ask Ana"))
    tick(s, id_, added["line"])
    gone = ok(s.dispatch("docs.design_remove_line", doc=id_, line=added["line"]))
    undo(s, gone["undo"])
    (line,) = [one for one in design(s, id_)["checklist"] if one["own"]]
    assert (line["text"], line["line"], bool(line["ticked_at"])) == ("Ask Ana", added["line"], True)
    refused(s.dispatch("docs.undo", run_id=added["undo"]), "CHANGED_SINCE")  # it is ticked now


def test_an_undo_changes_nothing_that_was_changed_since(s, id_):
    first = tick(s, id_, 1)
    tick(s, id_, 1, off=True)
    refused(s.dispatch("docs.undo", run_id=first["undo"]), "CHANGED_SINCE")
    marked = baseline(s, id_)
    save(s, id_, "two\n")
    baseline(s, id_)
    refused(s.dispatch("docs.undo", run_id=marked["undo"]), "CHANGED_SINCE")
    assert design(s, id_)["baseline"] == 2


@pytest.mark.parametrize("what", ["a tick", "the baseline"])
def test_what_was_done_again_in_the_same_moment_is_a_change_since(s, id_, what):
    """Its time says nothing then: it is ticked, or the baseline, as the first one left it."""
    do, drop = {
        "a tick": (lambda: tick(s, id_, 1), lambda: tick(s, id_, 1, off=True)),
        "the baseline": (lambda: baseline(s, id_), lambda: baseline(s, id_, clear=True)),
    }[what]
    with clock_at(clock.now()):
        was = design(s, id_)
        first = do()
        is_done = design(s, id_)
        since = [drop(), do()]
        assert design(s, id_) == is_done
        refused(s.dispatch("docs.undo", run_id=first["undo"]), "CHANGED_SINCE")
        assert design(s, id_) == is_done
        for one in (*reversed(since), first):  # the last first, each can go
            undo(s, one["undo"])
        assert design(s, id_) == was


def test_another_line_that_was_removed_later_is_no_change_since(s, id_):
    """Of each that is gone the same is left: nothing."""
    for text in ("Ask Ana", "Ask Bo"):
        add(s, id_, text)
    first = remove(s, id_, LINES + 1)
    remove(s, id_, LINES + 2)
    undo(s, first["undo"])
    assert own(s, id_) == {LINES + 1: "Ask Ana"}


@pytest.mark.parametrize("what", ["a tick", "the baseline"])
def test_the_last_one_is_undone_though_the_clock_was_put_back(s, id_, what, monkeypatch):
    """The ids of its run and its time are lower then than those of the changes before it."""
    do, drop = {
        "a tick": (lambda: tick(s, id_, 1), lambda: tick(s, id_, 1, off=True)),
        "the baseline": (lambda: baseline(s, id_), lambda: baseline(s, id_, clear=True)),
    }[what]
    with clock_at(clock.now()) as now:
        another = ids_of_a_process_ahead(monkeypatch)
        do()
        first = drop()
        is_off = design(s, id_)
        again = do()
        is_on = design(s, id_)
        another()
        now.move(minutes=-10)
        last = drop()
        refused(s.dispatch("docs.undo", run_id=first["undo"]), "CHANGED_SINCE")
        assert design(s, id_) == is_off
        undo(s, last["undo"])
        assert design(s, id_) == is_on
        undo(s, again["undo"])
        undo(s, first["undo"])


def test_a_change_of_another_line_since_does_not_stop_an_undo(s, id_):
    with clock_at(clock.now()):
        first = tick(s, id_, 1)
        tick(s, id_, 2)
        undo(s, first["undo"])
    assert ticked(s, id_) == [2]


def test_an_undo_is_for_an_hour_and_keeps_nothing_after_it(s, on, id_):
    done = ok(s.dispatch("docs.design_add_line", doc=id_, text=MARKER))
    gone = ok(s.dispatch("docs.design_remove_line", doc=id_, line=done["line"]))
    told = ok(s.dispatch("docs.undoable"))["changes"]
    assert [one["run_id"] for one in told] == [gone["undo"], done["undo"]]
    assert {one["artifact"] for one in told} == {id_} and MARKER not in str(told)
    on(MONDAY, time(13))
    assert ok(s.dispatch("docs.undoable"))["changes"] == []
    refused(s.dispatch("docs.undo", run_id=gone["undo"]), "CHANGE_NOT_FOUND")
    with closing(sqlite3.connect(catalog_file())) as other:  # a console: the log stays while it is
        other.execute("SELECT count(*) FROM documents").fetchone()
        tick(s, id_, 1)
        assert len(rows("SELECT run_id FROM design_changes")) == 1  # its own
        files = list(catalog_file().parent.glob("docs.sqlite*"))
        assert "docs.sqlite-wal" in [one.name for one in files]
        assert not [one.name for one in files if MARKER.encode() in one.read_bytes()]


def test_an_archived_tenant_s_design_says_that_it_takes_no_change(s, id_):
    assert design(s, id_)["read_only"] is False
    s.close()
    tenant_command("tenant.archive", name="t")
    with inline_session(modules=MODULES) as again:
        assert design(again, id_)["read_only"] is True
        refused(again.dispatch("docs.design_tick", doc=id_, line=1), "TENANT_ARCHIVED")


def test_a_design_in_the_trash_is_still_shown_and_takes_no_change(s, id_):
    ok(s.dispatch("docs.design_tick", doc=id_, line=1))
    ok(s.dispatch("docs.delete", doc=id_))
    assert design(s, id_)["ticked"] == 1
    refused(s.dispatch("docs.design_tick", doc=id_, line=2), "DOCUMENT_TRASHED")


def test_a_design_in_the_trash_or_gone_takes_no_undo(s, id_):
    done = tick(s, id_, 1)
    ok(s.dispatch("docs.delete", doc=id_))
    refused(s.dispatch("docs.undo", run_id=done["undo"]), "DOCUMENT_TRASHED")


# -- what is refused, and what is kept ---------------------------------------------------------


CHANGES = {
    "docs.design_baseline": {},
    "docs.design_tick": {"line": 1},
    "docs.design_add_line": {"text": "x"},
    "docs.design_remove_line": {"line": 1},
}


@pytest.mark.parametrize("operation", CHANGES)
def test_personals_designs_are_read_only_from_a_tenant(s, personal, operation):
    id_ = ok(personal.dispatch("docs.new", title="Mine", template="api"))["id"]
    ref = f"personal:{id_}"
    assert design(s, ref)["read_only"] is True and design(s, ref)["template"] == "api"
    e = refused(s.dispatch(operation, doc=ref, **CHANGES[operation]), "PERSONAL_READ_ONLY")
    assert e.hint
    refused(s.dispatch(operation, doc="personal:Mine", **CHANGES[operation]), "PERSONAL_READ_ONLY")
    assert ticked(personal, id_) == [] and design(personal, id_)["read_only"] is False


@pytest.mark.parametrize("operation", ["docs.design_show", *CHANGES])
def test_a_document_of_another_kind_is_no_design(s, operation):
    id_ = new(s, kind="idea")
    e = refused(s.dispatch(operation, doc=id_, **CHANGES.get(operation, {})), "NOT_A_DESIGN")
    assert f"docs set-kind {id_} design" in e.hint


def test_run_history_keeps_no_word_of_a_line_or_a_title(s):
    id_ = ok(s.dispatch("docs.new", title=MARKER, template="system", text=MARKER))["id"]
    done = ok(s.dispatch("docs.design_add_line", doc=MARKER, text=f"{MARKER} a", topic=MARKER))
    save(s, id_, "two\n", name=MARKER)
    baseline(s, MARKER)
    design(s, MARKER)
    tick(s, MARKER, done["line"])
    ok(s.dispatch("docs.design_remove_line", doc=MARKER, line=done["line"]))
    refused(s.dispatch("docs.design_add_line", doc=id_, text=f"{MARKER}\n" * 2), "INVALID_PARAMS")
    s.dispatch("docs.design_tick", doc=f"{MARKER} no", line=1)
    s.dispatch("docs.new", title="Y", template=MARKER)
    library(s, title=MARKER)
    ok(s.dispatch("docs.new", title="From it", template="system", derived_from=MARKER))
    kept = catalog_file(module="runs")
    for file in kept.parent.glob("runs.sqlite*"):
        assert MARKER.encode() not in file.read_bytes(), file.name


def test_a_restored_level_has_its_designs_and_no_undo(s, id_):
    from toft_docs.catalog import DocsCatalog

    done = tick(s, id_, 1)
    with DocsCatalog(catalog_file()) as catalog:
        catalog.carry_over(None)
    refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGE_NOT_FOUND")
    assert ticked(s, id_) == [1]


def test_a_design_deleted_for_good_leaves_nothing_behind(s, on, id_):
    from datetime import timedelta

    ok(s.dispatch("docs.design_add_line", doc=id_, text=MARKER))
    ok(s.dispatch("docs.delete", doc=id_))
    on(MONDAY + timedelta(days=40))
    ok(s.dispatch("docs.gc"))
    for table in ("designs", "design_lines", "design_numbers", "design_changes"):
        assert rows(f"SELECT count(*) FROM {table}") == [(0,)]


# -- the library ------------------------------------------------------------------------------


@pytest.fixture
def many(s, personal) -> dict[str, str]:
    made = {}
    for session, title, template, stage in (
        (s, "Orders", "system", "building"),
        (s, "Lake layout", "data model", "designed"),
        (s, "Old one", "api", "archived"),
        (personal, "Backoff", "decision record", "captured"),
    ):
        id_ = ok(session.dispatch("docs.new", title=title, template=template))["id"]
        if stage != "captured":
            moved = session.dispatch("docs.set_fields", doc=id_, fields={"stage": stage})
            assert moved.status is Status.SUCCESS  # it warns of its checklist: test_questions.py
        made[title] = id_
    new(s, "A note")
    new(s, "An idea", kind="idea")
    return made


def test_the_library_lists_every_design_with_its_baseline_and_progress(s, many):
    tick(s, many["Orders"], 1)
    tick(s, many["Orders"], 2)
    baseline(s, many["Orders"])
    save(s, many["Orders"], "two\n")
    listed = {one["title"]: one for one in library(s)["designs"]}
    # an archived one only when it is asked for
    assert set(listed) == {"Orders", "Lake layout", "personal:Backoff"}
    orders = listed["Orders"]
    told = {
        "template": "system", "stage": "building", "level": "tenant", "ticked": 2,
        "lines": LINES, "baseline": 1, "since": 1, "version": 2,
    }  # fmt: skip
    assert orders.items() >= told.items()
    backoff = listed["personal:Backoff"]
    assert backoff["level"] == "personal" and backoff["id"].startswith("personal:")
    assert listed["Lake layout"]["baseline"] is None and listed["Lake layout"]["projects"] == []


def test_the_library_is_filtered_by_stage_and_level_and_title(s, many):
    assert named(s, stages=["archived"]) == ["Old one"]
    assert set(named(s, stages=["building", "designed"])) == {"Orders", "Lake layout"}
    assert named(s, level="personal") == ["personal:Backoff"]
    assert set(named(s, level="tenant")) == {"Orders", "Lake layout"}
    assert named(s, title="LAKE") == ["Lake layout"]
    told = library(s, stages=["building"])
    counts = {one["stage"]: one["designs"] for one in told["counts"]}
    assert {k: n for k, n in counts.items() if n} == {
        "captured": 1, "designed": 1, "building": 1, "archived": 1,
    }  # fmt: skip
    assert list(counts)[0] == "captured" and len(counts) == 8  # each stage, in order
    assert (told["found"], told["open"]) == (1, 1)  # designed, with lines not ticked
    assert named(s, sort="title") == ["Lake layout", "Orders", "personal:Backoff"]
    assert named(s, sort="stage") == ["personal:Backoff", "Lake layout", "Orders"]
    tick(s, many["Orders"], 1)
    assert named(s, sort="checklist")[0] == "Orders"
    refused(s.dispatch("docs.design_list", limit=0), "INVALID_PARAMS")
    assert len(library(s, limit=1)["designs"]) == 1 and library(s, limit=1)["found"] == 3


def project(s, name: str, design_id: str) -> None:
    ok(s.dispatch("storage.create", scope=name, kind="project"))
    link = {"source": name, "source_type": "project", "type": "implements", "target": design_id}
    ok(s.dispatch("artifacts.link", **link))


def test_the_library_is_filtered_by_the_project_that_implements_a_design(s, personal, many):
    project(s, "orders-extract", many["Orders"])
    project(s, "orders-tests", many["Orders"])
    project(personal, "backoff", many["Backoff"])
    note = {"source": new(s, "Its notes"), "type": "implements"}  # which is no project
    ok(s.dispatch("artifacts.link", **note, target=many["Lake layout"]))
    listed = {one["title"]: one["projects"] for one in library(s)["designs"]}
    both = ["orders-extract", "orders-tests"]
    assert listed == {"Orders": both, "Lake layout": [], "personal:Backoff": ["personal:backoff"]}
    assert named(s, project="orders-tests") == ["Orders"]
    assert named(s, project="ORDERS-tests") == ["Orders"]
    assert set(named(s, implemented="yes")) == {"Orders", "personal:Backoff"}
    assert named(s, implemented="no") == ["Lake layout"]
    told = library(s, project="orders-tests")["projects"]  # every one there is to choose from
    assert [(one["name"], one["designs"]) for one in told] == [
        ("orders-extract", 1), ("orders-tests", 1), ("personal:backoff", 1),
    ]  # fmt: skip
    e = refused(s.dispatch("docs.design_list", project="order-tests"), "PROJECT_NOT_FOUND")
    assert "orders-tests" in e.hint
    both = s.dispatch("docs.design_list", project="orders-tests", implemented="no")
    refused(both, "INVALID_PARAMS")


def test_the_library_takes_the_designs_that_something_else_picked(s, many):
    ids = {one["title"]: one["id"] for one in library(s)["designs"]}
    picked = [ids["Orders"], ids["personal:Backoff"], "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"]
    assert set(named(s, among=picked)) == {"Orders", "personal:Backoff"}
    assert named(s, among=picked, level="tenant") == ["Orders"]
    told = library(s, among=picked, limit=1)  # its counts are of those alone
    assert (told["found"], len(told["designs"]), told["open"]) == (2, 1, 0)
    assert sum(one["designs"] for one in told["counts"]) == 2
    assert named(s, among=[]) == []


def test_a_personal_session_reads_only_its_own_designs(s, personal, many):
    assert named(personal) == ["Backoff"]
    refused(personal.dispatch("docs.design_list", level="tenant"), "INVALID_PARAMS")


def test_personals_older_catalog_leaves_the_tenants_designs_standing(s, many):
    with closing(sqlite3.connect(catalog_file("personal"))) as con, con:
        con.execute("PRAGMA user_version = 3")
    result = s.dispatch("docs.design_list")
    assert {one["title"] for one in result.report["designs"]} == {"Orders", "Lake layout"}
    assert [w.code for w in result.warnings] == ["CATALOG_OUTDATED"]


def test_looking_at_designs_records_no_run(s, id_):
    before = runs()
    library(s)
    design(s, id_)
    ok(s.dispatch("docs.templates"))
    assert runs() == before


# -- made of an idea --------------------------------------------------------------------------


IDEA = "## Problem\n\nThe reload takes *3 h 40 min*.\n\n- one\n\n## Approach\n\nBy SCN.\n"


def links(s, id_: str) -> list[tuple[str, str, str]]:
    found = ok(s.dispatch("artifacts.related", id=id_))["links"]
    return [(one["type"], one["id"], one["written_by"]) for one in found]


def test_a_design_made_of_an_idea_is_linked_to_it_and_starts_with_what_it_says_first(s):
    idea = new(s, "Extract by SCN", IDEA, kind="idea")
    made = ok(
        s.dispatch("docs.new", title="D", template="data pipeline", derived_from="extract by scn")
    )
    assert made["derived_from"] == idea
    assert links(s, made["id"]) == [("derived_from", idea, "docs")]
    text = show(s, made["id"])["text"]
    template = TEMPLATES["data pipeline"].text
    context = "## Context\n\nThe reload takes *3 h 40 min*.\n\n- one\n"
    assert text == template.replace("## Context\n", context, 1)
    assert show(s, idea)["text"] == IDEA


def test_personals_idea_can_be_a_tenants_designs_start(s, personal):
    idea = new(personal, "Mine", "Before any heading.\n\n## Problem\n\nLater.\n", kind="idea")
    made = ok(s.dispatch("docs.new", title="D", template="system", derived_from="personal:Mine"))
    assert links(s, made["id"]) == [("derived_from", f"personal:{idea}", "docs")]
    assert "## Context\n\nBefore any heading.\n\n## Goals" in show(s, made["id"])["text"]
    ok(personal.dispatch("docs.show", doc=idea))


@pytest.mark.parametrize(
    "text",
    [
        "",
        "## Problem\n\n## Approach\n\nx\n",  # an empty first section
        "```\nnever closed\n",  # it would swallow the sections after it
        "<!-- never closed\n",
        "x" * 20_000 + "\n",
    ],
)
def test_a_start_that_would_break_the_template_only_links(s, text):
    idea = new(s, "I", text, kind="idea")
    made = ok(s.dispatch("docs.new", title="D", template="system", derived_from=idea))
    assert show(s, made["id"])["text"] == SYSTEM.text
    assert links(s, made["id"])[0][:2] == ("derived_from", idea)


def test_your_own_text_stays_as_it_is_and_is_linked(s):
    idea = new(s, "I", IDEA, kind="idea")
    made = ok(s.dispatch("docs.new", title="D", text="mine\n", derived_from=idea))
    assert (made["kind"], show(s, made["id"])["text"]) == ("note", "mine\n")
    assert links(s, made["id"])[0][:2] == ("derived_from", idea)


def test_a_start_that_is_not_there_makes_nothing(s):
    refused(s.dispatch("docs.new", title="D", derived_from="Nothing of it"), "DOCUMENT_NOT_FOUND")
    refused(
        s.dispatch("docs.new", title="D", derived_from="No", dry_run=True), "DOCUMENT_NOT_FOUND"
    )
    gone = new(s, "Gone")
    ok(s.dispatch("docs.delete", doc=gone))
    refused(s.dispatch("docs.new", title="D", derived_from=gone), "DOCUMENT_TRASHED")
    assert titles(s.dispatch("docs.list")) == []


def test_a_link_that_can_t_be_written_is_said_and_the_design_is_made(s, monkeypatch):
    from toft.artifacts.changes import Link
    from toft.core.errors import ErrorCategory, HandlerError

    idea = new(s, "I", IDEA, kind="idea")

    def fails(self, *args):
        raise HandlerError(ErrorCategory.CONFLICT, "CATALOG_BUSY", "it is busy", "Wait.")

    monkeypatch.setattr(Link, "run", fails)
    result = s.dispatch("docs.new", title="D", template="system", derived_from=idea)
    made = result.report["id"]
    (warning,) = result.warnings
    assert warning.code == "CATALOG_BUSY" and "not linked" in warning.message
    assert f"toft artifacts link {made} derived_from {idea}" in warning.hint
    assert show(s, made)["title"] == "D"
