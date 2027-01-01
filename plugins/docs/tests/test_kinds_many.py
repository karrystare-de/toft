"""The kind of many documents, set in one change with one undo (ticket 138)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

import toft_docs.kinds_many
import toft_docs.titled
from toft.core.errors import ErrorCategory, HandlerError
from toft.session import Session
from toft.testing import clock_at
from toft_docs import clock
from toft_docs.kinds import KINDS
from toft_docs.kinds_many import AT_ONCE

from .conftest import TEXT, new, ok, refused, runs, show

SET, UNDO = "docs.set_kind_many", "docs.undo"


def state(s: Session, *ids: str) -> list[tuple[Any, ...]]:
    """Of each its kind, its text, its stage as its artifact has it, and its status."""
    return [
        (one["kind"], one["text"], ok(s.dispatch("artifacts.get", id=id_))["stage"], one["status"])
        for id_ in ids
        for one in [show(s, id_)]
    ]


def seen(s: Session, by: str = "mark") -> dict[str, str]:
    listed = ok(s.dispatch("docs.list", status="all"))["documents"]
    return {one["id"]: one[by] for one in listed}


def template(s: Session, kind: str, text: str) -> None:
    ok(s.dispatch("docs.template_save", template=kind, text=text))


def gone(s: Session, monkeypatch, *ids: str) -> None:
    """They go to the trash, which is emptied long after."""
    for id_ in ids:
        ok(s.dispatch("docs.delete", doc=id_))
    later = clock.now() + timedelta(days=40)
    with monkeypatch.context() as then:
        then.setattr(clock, "now", lambda: later)
        assert ok(s.dispatch("docs.gc"))["deleted"] == len(ids)


def stops(monkeypatch, what: str) -> None:
    """The process is ended as it comes to that step: no `except` of toft's sees it."""

    def ended(*_: Any, **__: Any) -> None:
        raise SystemExit(what)

    monkeypatch.setattr(toft_docs.kinds_many, what, ended)


@pytest.fixture
def three(s) -> list[str]:
    """A note with a text, one that is its template still, and a decision that was accepted."""
    done = new(s, "Settled", kind="decision")
    ok(s.dispatch("docs.set_fields", doc=done, fields={"status": "accepted"}))
    return [new(s, "Written"), new(s, "Untouched", text=None), done]


@pytest.mark.parametrize("kind", ["idea", "decision", "runbook"])
def test_a_dry_run_says_what_it_then_does_and_one_undo_takes_it_back(s, three, kind):
    before = state(s, *three)
    asked = s.dispatch(SET, docs=three, kind=kind, dry_run=True)
    would = ok(asked)
    assert state(s, *three) == before and "undo" not in would and asked.artifacts == ()
    made = s.dispatch(SET, docs=three, kind=kind)
    did = ok(made)
    assert did.pop("undo") == made.run_id
    assert did == would | {"dry_run": False}
    changed = [line["id"] for line in did["documents"] if line["changes"]]
    assert len(changed) == did["changed"] == (2 if kind == "decision" else 3)
    assert list(made.artifacts) == changed
    now = state(s, *three)
    assert [one[0] for one in now] == [kind] * 3
    assert now[0][1] == TEXT and now[1][1] == KINDS[kind].template  # as `docs.set_kind` has it
    assert [one[2] for one in now[:2]] == ["captured" if kind == "idea" else None] * 2
    undone = ok(s.dispatch(UNDO, run_id=made.run_id))
    assert (undone["undone"], undone["documents"]) == (SET, len(changed))
    assert state(s, *three) == before
    assert show(s, three[2])["fields"] == {"status": "accepted"}
    refused(s.dispatch(UNDO, run_id=made.run_id), "CHANGE_NOT_FOUND")


def test_it_says_of_each_what_it_was_and_becomes(s, three):
    report = ok(s.dispatch(SET, docs=["Written", three[2], three[0]], kind="Decision"))
    assert report["kind"] == "decision"
    assert (report["changed"], report["unchanged"], report["left"]) == (1, 1, 0)
    assert report["documents"] == [
        {"id": three[0], "title": "Written", "was": "note", "kind": "decision", "changes": True,
         "why": None},
        {"id": three[2], "title": "Settled", "was": "decision", "kind": "decision",
         "changes": False, "why": None},
    ]  # fmt: skip


def test_a_design_and_a_log_keep_their_kind_and_are_told(s, three):
    """A design has a checklist and a baseline of its own, and a log is its day's."""
    design = new(s, "Extract", kind="design")
    log = ok(s.dispatch("docs.daily"))["id"]
    result = s.dispatch(SET, docs=[design, three[0], log], kind="note")
    report = dict(result.report)
    assert (report["changed"], report["unchanged"], report["left"]) == (0, 1, 2)
    assert [(one["kind"], one["why"]) for one in report["documents"]] == [
        ("design", "a design keeps its kind"), ("note", None),
        ("daily log", "a daily log keeps its kind"),
    ]  # fmt: skip
    assert "undo" not in report
    (warning,) = result.warnings
    assert warning.code == "DOCUMENTS_LEFT" and warning.message.startswith("2 documents were left")
    assert [one[0] for one in state(s, design, log)] == ["design", "daily log"]


@pytest.mark.parametrize("kind", ["design", "daily log", "review"])
def test_none_becomes_a_design_or_a_log_with_others(s, three, kind):
    e = refused(s.dispatch(SET, docs=three, kind=kind), "INVALID_PARAMS")
    assert kind in e.message and ("docs set_kind" in e.hint) == (kind == "design")


def test_named_by_hand_all_change_or_none(s, three, personal):
    ok(personal.dispatch("docs.new", title="Mine"))
    gone = new(s, "Gone")
    ok(s.dispatch("docs.delete", doc=gone))
    before = state(s, *three)
    for doc, code in (
        ("No such title", "DOCUMENT_NOT_FOUND"),
        (gone, "DOCUMENT_TRASHED"),
        ("personal:Mine", "PERSONAL_READ_ONLY"),
    ):
        e = refused(s.dispatch(SET, docs=[*three, doc], kind="idea"), code)
        assert e.message.startswith("document 4 of 4: ")
    assert state(s, *three) == before


def test_one_that_was_changed_or_went_since_it_was_seen_is_left_and_told(s, three):
    trashed, kept = new(s, "In the trash"), new(s, "Kept")
    held = seen(s)
    ok(s.dispatch("docs.delete", doc=trashed))
    ok(s.dispatch("docs.save", doc=three[0], text="written since"))
    docs = [*three[:2], trashed, kept]
    result = s.dispatch(SET, docs=docs, kind="idea", seen={id_: held[id_] for id_ in docs})
    report = dict(result.report)
    assert [(one["id"], one["changes"], one["why"]) for one in report["documents"]] == [
        (three[0], False, "changed meanwhile"), (three[1], True, None),
        (trashed, False, "in the trash"), (kept, True, None),
    ]  # fmt: skip
    assert result.warnings[0].message.endswith("1 changed meanwhile, 1 in the trash")
    assert state(s, three[0]) == [("note", "written since", None, "active")]
    e = refused(s.dispatch(SET, docs=[kept], kind="idea", seen={three[0]: "x"}), "INVALID_PARAMS")
    assert "`seen`" in e.message


@pytest.mark.parametrize("by_title", [False, True])
def test_one_that_was_changed_in_the_moment_it_was_seen_in_is_left_too(s, three, by_title):
    with clock_at(clock.now()):
        ok(s.dispatch("docs.save", doc=three[0], text="seen"))
        held = seen(s)
        ok(s.dispatch("docs.save", doc=three[0], text="written since"))
        docs = ["Written", "Untouched", "Settled"] if by_title else three
        report = s.dispatch(SET, docs=docs, kind="idea", seen=held).report
    assert [one["why"] for one in report["documents"]] == ["changed meanwhile", None, None]


def test_who_saw_only_the_time_of_each_is_understood(s, three):
    """A page that was open before toft was updated, and a script of then, have no mark."""
    held = seen(s, by="updated")
    ok(s.dispatch("docs.save", doc=three[0], text="written since"))
    report = s.dispatch(SET, docs=three, kind="idea", seen=held).report
    assert [one["why"] for one in report["documents"]] == ["changed meanwhile", None, None]


def test_an_undo_hides_no_change_of_the_same_moment(s, three):
    """What made the document before both is not as it was (`artifacts.marks`)."""
    marks = lambda: ok(s.dispatch("artifacts.marks", ids=three[:1]))["artifacts"]  # noqa: E731
    with clock_at(clock.now()):
        was = marks()
        made = ok(s.dispatch(SET, docs=three[:1], kind="idea"))
        ok(s.dispatch(UNDO, run_id=made["undo"]))
        assert marks() == was
        made = ok(s.dispatch(SET, docs=three[:1], kind="idea"))
        ok(s.dispatch("artifacts.tag", id=three[0], tags=["mine"]))
        ok(s.dispatch(UNDO, run_id=made["undo"]))
        assert marks() != was


@pytest.mark.parametrize("many", [0, AT_ONCE + 1])
def test_at_most_so_many_at_once(s, many):
    e = refused(s.dispatch(SET, docs=["x"] * many, kind="idea"), "INVALID_PARAMS")
    assert f"1 to {AT_ONCE}" in e.message


def test_undo_takes_back_all_or_none(s, three):
    made = ok(s.dispatch(SET, docs=three[:2], kind="idea"))
    ok(s.dispatch("docs.set_kind", doc=three[0], kind="concept"))
    now = state(s, *three)
    e = refused(s.dispatch(UNDO, run_id=made["undo"]), "CHANGED_SINCE")
    assert e.message.startswith("1 of the 2 is not as the change left it, so none was changed.")
    assert three[0] in e.hint and three[1] not in e.hint
    assert state(s, *three) == now
    ok(s.dispatch("docs.set_kind", doc=three[0], kind="note"))  # as it was: this one is done
    ok(s.dispatch(UNDO, run_id=made["undo"]))
    assert [one[0] for one in state(s, *three[:2])] == ["note"] * 2


def test_undo_leaves_what_was_written_since_and_a_stage_that_was_set_since(s, three):
    made = ok(s.dispatch(SET, docs=three[:2], kind="idea"))
    ok(s.dispatch("docs.save", doc=three[1], text="mine now"))
    ok(s.dispatch("docs.set_fields", doc=three[1], fields={"stage": "building"}))
    ok(s.dispatch(UNDO, run_id=made["undo"]))
    assert state(s, *three[:2]) == [
        ("note", TEXT, None, "active"), ("note", "mine now", "building", "active"),
    ]  # fmt: skip


def test_undo_gives_back_the_text_that_it_had_and_not_the_template_as_it_is_now(s):
    template(s, "note", "## One\n")
    ids = [new(s, title, text=None) for title in ("A", "B", "C")]
    edit = ok(s.dispatch("docs.save", doc=ids[2], text="mine"))["edit"]
    typed = {"base": edit, "writer": "a page", "number": 1, "text": "## One\n"}
    ok(s.dispatch("docs.draft", id=ids[2], **typed))  # as it began, and no version yet
    before, times = state(s, *ids), seen(s)
    made = ok(s.dispatch(SET, docs=ids, kind="idea"))
    assert [one[1] for one in state(s, *ids)] == [KINDS["idea"].template] * 3
    template(s, "note", "## Two\n")
    ok(s.dispatch("docs.save", doc=ids[1], text="written since"))
    ok(s.dispatch(UNDO, run_id=made["undo"]))
    now = state(s, *ids)
    assert [now[0], now[2]] == [before[0], before[2]]
    assert now[1] == ("note", "written since", None, "active")
    assert {id_: seen(s)[id_] == times[id_] for id_ in ids} == {
        ids[0]: True, ids[1]: False, ids[2]: True,
    }  # fmt: skip


@pytest.mark.parametrize("ends_at", ["set_kinds", "keep_marks"])
def test_a_call_that_was_ended_halfway_is_done_by_the_same_call_and_can_be_undone(
    s, three, monkeypatch, ends_at
):
    before = state(s, *three)
    with monkeypatch.context() as ended:
        stops(ended, ends_at)
        with pytest.raises(SystemExit):
            s.dispatch(SET, docs=three[:2], kind="idea")
    (kept,) = ok(s.dispatch("docs.undoable"))["changes"]
    ok(s.dispatch(SET, docs=three[:2], kind="idea"))
    assert [one[:2] for one in state(s, *three[:2])] == [
        ("idea", TEXT), ("idea", KINDS["idea"].template),
    ]  # fmt: skip
    ok(s.dispatch(UNDO, run_id=kept["run_id"]))
    assert state(s, *three) == before


def test_undo_of_a_call_that_was_ended_halfway_takes_back_what_it_did(s, three, monkeypatch):
    before = state(s, *three)
    with monkeypatch.context() as ended:
        stops(ended, "set_kinds")
        with pytest.raises(SystemExit):
            s.dispatch(SET, docs=three[:2], kind="idea")
    assert state(s, *three) != before
    (kept,) = ok(s.dispatch("docs.undoable"))["changes"]
    ok(s.dispatch(UNDO, run_id=kept["run_id"]))
    assert state(s, *three) == before


def test_one_whose_kind_is_changed_in_that_moment_refuses_all_and_leaves_no_undo(
    s, three, monkeypatch
):
    """Two calls at once: the other one is through as this one comes to the kinds."""
    before, set_kinds = state(s, *three), toft_docs.kinds_many.set_kinds

    def later(*args: Any, **more: Any) -> Any:
        ok(s.dispatch("docs.set_kind", doc=three[0], kind="concept"))
        return set_kinds(*args, **more)

    monkeypatch.setattr(toft_docs.kinds_many, "set_kinds", later)
    refused(s.dispatch(SET, docs=three, kind="idea"), "KIND_CHANGED")
    assert state(s, *three[1:]) == before[1:] and state(s, three[0])[0][0] == "concept"
    assert ok(s.dispatch("docs.undoable"))["changes"] == []


def test_the_texts_are_of_the_kind_that_was_given_when_two_calls_meet(s, three, monkeypatch):
    """The other one comes once this one made the texts, and leaves them: they are no note's."""
    set_kinds, others = toft_docs.kinds_many.set_kinds, list[str]()

    def later(*args: Any, **more: Any) -> Any:
        if not others:
            others.append("")
            others.append(ok(s.dispatch(SET, docs=three, kind="decision"))["undo"])
        return set_kinds(*args, **more)

    monkeypatch.setattr(toft_docs.kinds_many, "set_kinds", later)
    refused(s.dispatch(SET, docs=three, kind="idea"), "KIND_CHANGED")
    assert [one[:2] for one in state(s, *three[:2])] == [
        ("decision", TEXT), ("decision", KINDS["decision"].template),
    ]  # fmt: skip
    ok(s.dispatch(UNDO, run_id=others[1]))
    assert [one[0] for one in state(s, *three[:2])] == ["note"] * 2


def test_those_that_are_gone_are_told_with_no_search_over_every_title(s, monkeypatch):
    ids = [new(s, title) for title in "ABCD"]
    held = seen(s)
    gone(s, monkeypatch, *ids[1:3])
    ok(s.dispatch("docs.delete", doc=ids[3]))

    def looks(*_: Any) -> None:
        raise AssertionError("it looked for a title like an id")

    monkeypatch.setattr(toft_docs.titled, "closest", looks)
    report = s.dispatch(SET, docs=ids, kind="idea", seen=held).report
    assert [(one["title"], one["why"]) for one in report["documents"]] == [
        ("A", None), (None, "gone"), (None, "gone"), ("D", "in the trash"),
    ]  # fmt: skip


def test_undo_passes_over_one_that_is_gone_for_good_and_says_so(s, three, monkeypatch):
    made = ok(s.dispatch(SET, docs=three[:2], kind="idea"))
    ok(s.dispatch("docs.delete", doc=three[0]))
    e = refused(s.dispatch(UNDO, run_id=made["undo"]), "CHANGED_SINCE")
    assert e.message.endswith("Of the first: it is in the trash")
    ok(s.dispatch("docs.restore", doc=three[0]))
    gone(s, monkeypatch, three[0])
    undone = ok(s.dispatch(UNDO, run_id=made["undo"]))
    assert (undone["documents"], undone["gone"]) == (1, 1)
    assert state(s, three[1])[0][0] == "note"


def test_undo_of_those_that_are_all_gone_says_so(s, three, monkeypatch):
    made = ok(s.dispatch(SET, docs=three[:1], kind="idea"))
    gone(s, monkeypatch, three[0])
    refused(s.dispatch(UNDO, run_id=made["undo"]), "CHANGED_SINCE")


def test_an_archived_one_gets_the_kind_and_stays_archived(s):
    id_, other = new(s, "A"), new(s, "B")
    ok(s.dispatch("docs.archive", doc=id_))
    made = ok(s.dispatch(SET, docs=[id_, other], kind="idea"))
    assert [one[0::2] for one in state(s, id_, other)] == [("idea", None), ("idea", "captured")]
    assert show(s, id_)["status"] == "archived"
    ok(s.dispatch(UNDO, run_id=made["undo"]))
    assert [one[0] for one in state(s, id_, other)] == ["note", "note"]


def test_a_text_that_can_not_be_made_anew_refuses_all_and_the_same_call_can_do_it_later(
    s, three, monkeypatch
):
    other, make = new(s, "Untouched too", text=None), toft_docs.kinds_many.make_anew
    ids = [*three, other]
    before = state(s, *ids)

    def fails(documents: Any, id_: str, *more: Any) -> Any:
        if id_ == other:
            raise HandlerError(ErrorCategory.INTERNAL, "DISK_FULL", "no room", "Make some.")
        return make(documents, id_, *more)

    with monkeypatch.context() as full:
        full.setattr(toft_docs.kinds_many, "make_anew", fails)
        refused(s.dispatch(SET, docs=ids, kind="idea"), "DISK_FULL")
    assert state(s, *ids) == before
    assert ok(s.dispatch("docs.undoable"))["changes"] == []
    ok(s.dispatch(SET, docs=ids, kind="idea"))
    assert [one[1] for one in state(s, *ids)][1::2] == [KINDS["idea"].template] * 2


def test_it_is_one_run_and_no_title_is_in_it(s, three):
    before = len(runs())
    done = s.dispatch(SET, docs=["Written", "Untouched"], kind="idea")
    ok(done)
    assert [op for op, caller in runs()[before:] if caller is None] == [SET]
    shown = str(ok(s.dispatch("runs.show", run_id=done.run_id)))
    assert "Written" not in shown and "Untouched" not in shown
    changes = ok(s.dispatch("docs.undoable"))["changes"]
    assert [(one["run_id"], one["operation"]) for one in changes] == [(done.run_id, SET)]
