"""The kind of many documents, set in one change with one undo (ticket 138)."""

from __future__ import annotations

from typing import Any

import pytest

import toft_docs.kinds_many
from toft.core.errors import ErrorCategory, HandlerError
from toft.session import Session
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


def seen(s: Session) -> dict[str, str]:
    return {one["id"]: one["updated"] for one in ok(s.dispatch("docs.list"))["documents"]}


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


def test_an_archived_one_gets_the_kind_and_stays_archived(s):
    id_, other = new(s, "A"), new(s, "B")
    ok(s.dispatch("docs.archive", doc=id_))
    made = ok(s.dispatch(SET, docs=[id_, other], kind="idea"))
    assert [one[0::2] for one in state(s, id_, other)] == [("idea", None), ("idea", "captured")]
    assert show(s, id_)["status"] == "archived"
    ok(s.dispatch(UNDO, run_id=made["undo"]))
    assert [one[0] for one in state(s, id_, other)] == ["note", "note"]


def test_a_text_that_can_not_be_made_anew_is_told_and_the_kinds_are_set(s, three, monkeypatch):
    def fails(*_: Any) -> None:
        raise HandlerError(ErrorCategory.INTERNAL, "DISK_FULL", "no room", "Make some.")

    monkeypatch.setattr(toft_docs.kinds_many, "begin_as", fails)
    result = s.dispatch(SET, docs=three[:2], kind="idea")
    assert result.report["changed"] == 2 and result.report["undo"] == result.run_id
    assert [one.code for one in result.warnings] == ["DISK_FULL"] * 2
    assert [one[0] for one in state(s, *three[:2])] == ["idea"] * 2


def test_it_is_one_run_and_no_title_is_in_it(s, three):
    before = len(runs())
    done = s.dispatch(SET, docs=["Written", "Untouched"], kind="idea")
    ok(done)
    assert [op for op, caller in runs()[before:] if caller is None] == [SET]
    shown = str(ok(s.dispatch("runs.show", run_id=done.run_id)))
    assert "Written" not in shown and "Untouched" not in shown
    changes = ok(s.dispatch("docs.undoable"))["changes"]
    assert [(one["run_id"], one["operation"]) for one in changes] == [(done.run_id, SET)]
