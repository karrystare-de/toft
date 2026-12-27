"""A document's kind and its fields after it was made, and what a page needs to draw a form."""

from __future__ import annotations

from typing import get_args

import toft_docs.handlers
from toft.artifacts.catalog import Stage
from toft_docs.kinds import KINDS, StageName

from .conftest import TEXT, new, ok, refused, runs, show


def test_a_kind_can_be_given_later_and_keeps_what_was_written(s):
    id_ = new(s, tags=["scn"])
    done = ok(s.dispatch("docs.set_kind", doc=id_, kind="Decision"))
    assert (done["kind"], done["was"], done["new"], done["version"]) == (
        "decision",
        "note",
        False,
        1,
    )
    assert done["fields"] == {"status": "proposed"}
    shown = show(s, id_)
    assert (shown["kind"], shown["text"], shown["tags"]) == ("decision", TEXT, ["scn"])
    e = refused(s.dispatch("docs.set_kind", doc=id_, kind="desicion"), "KIND_UNKNOWN")
    assert "Did you mean `decision`?" in e.hint and "meeting notes" in e.hint


def test_an_untouched_template_becomes_the_new_kinds(s):
    id_ = ok(s.dispatch("docs.new", title="Retry"))["id"]
    done = ok(s.dispatch("docs.set_kind", doc=id_, kind="idea"))
    assert (done["new"], done["version"]) == (True, 2)
    assert show(s, id_)["text"] == KINDS["idea"].template
    # typed over since: it stays
    ok(s.dispatch("docs.draft", id=id_, text="mine", base=done["edit"]))
    ok(s.dispatch("docs.set_kind", doc=id_, kind="design"))
    assert show(s, id_)["text"] == "mine" and show(s, id_)["draft"] is True


def test_a_template_someone_writes_in_meanwhile_keeps_what_they_wrote(s, monkeypatch):
    id_ = new(s, text=None)
    real = toft_docs.handlers.cut

    def after_another(catalog, *args):
        ok(s.dispatch("docs.draft", id=id_, text="typed just now", base=1))
        return real(catalog, *args)

    monkeypatch.setattr(toft_docs.handlers, "cut", after_another)
    report = ok(s.dispatch("docs.set_kind", doc=id_, kind="idea"))
    assert (report["kind"], report["new"]) == ("idea", False)
    assert show(s, id_)["text"] == "typed just now"


def test_an_archived_document_given_a_kind_with_a_stage_stays_archived(s):
    """A stage makes an artifact active, so it waits until the document is."""
    id_ = new(s)
    ok(s.dispatch("docs.archive", doc=id_))
    other = new(s)  # the title is another's now
    done = ok(s.dispatch("docs.set_kind", doc=id_, kind="design"))
    assert (done["kind"], done["fields"]) == ("design", {"stage": "captured"})
    assert show(s, id_)["status"] == "archived"
    ok(s.dispatch("docs.rename", doc=other, to="Another"))
    ok(s.dispatch("docs.unarchive", doc=id_))
    about = ok(s.dispatch("artifacts.get", id=id_))
    assert (about["status"], about["stage"]) == ("active", "captured")


def test_a_stage_that_would_make_a_second_document_of_a_title_active_is_refused(s):
    id_ = new(s, kind="idea")
    ok(s.dispatch("docs.archive", doc=id_))
    other = new(s)
    stage = {"stage": "building"}
    e = refused(s.dispatch("docs.set_fields", doc=id_, fields=stage), "DOCUMENT_EXISTS")
    assert other in e.hint and f"docs rename {id_}" in e.hint


def test_a_kinds_fields_are_set_by_name_and_value(s):
    id_ = new(s, kind="decision")
    done = ok(s.dispatch("docs.set_fields", doc=id_, fields={"status": "Accepted"}))
    assert done["fields"] == {"status": "accepted"}
    idea = new(s, "An idea", kind="idea")
    ok(s.dispatch("docs.set_fields", doc=idea, fields={"stage": "in use"}))
    assert ok(s.dispatch("artifacts.get", id=idea))["stage"] == "in_use"  # the artifact's own
    ok(s.dispatch("artifacts.set_stage", id=idea, stage="reusable"))
    assert show(s, idea)["fields"] == {"stage": "reusable"}
    archived = ok(s.dispatch("docs.set_fields", doc=idea, fields={"stage": "archived"}))
    assert archived["status"] == "archived"


def test_a_change_of_a_field_is_a_run_of_its_own_and_never_in_the_text(s):
    id_ = new(s, kind="decision")
    before = len(runs())
    ok(s.dispatch("docs.set_fields", doc=id_, fields={"status": "accepted"}))
    assert [op for op, caller in runs()[before:] if caller is None] == ["docs.set_fields"]
    shown = show(s, id_)
    assert (shown["fields"], shown["text"]) == ({"status": "accepted"}, TEXT)


def test_a_field_the_kind_has_not_or_a_value_it_does_not_take_is_refused(s):
    id_ = new(s, kind="decision")
    e = refused(s.dispatch("docs.set_fields", doc=id_, fields={"stage": "building"}),
                "INVALID_PARAMS")  # fmt: skip
    assert "status=proposed|accepted|superseded|rejected" in e.hint
    e = refused(s.dispatch("docs.set_fields", doc=id_, fields={"status": "done"}),
                "INVALID_PARAMS")  # fmt: skip
    assert "accepted" in e.hint and "done" not in f"{e.message}{e.hint}"
    refused(s.dispatch("docs.set_fields", doc=id_, fields={}), "INVALID_PARAMS")
    e = refused(s.dispatch("docs.set_fields", doc=new(s, "N"), fields={"status": "x"}),
                "INVALID_PARAMS")  # fmt: skip
    assert "docs kinds" in e.hint
    assert show(s, id_)["fields"] == {"status": "proposed"}


def test_a_field_keeps_its_value_while_the_document_is_another_kind(s):
    id_ = new(s, kind="decision")
    ok(s.dispatch("docs.set_fields", doc=id_, fields={"status": "rejected"}))
    ok(s.dispatch("docs.set_kind", doc=id_, kind="note"))
    assert show(s, id_)["fields"] == {}
    ok(s.dispatch("docs.set_kind", doc=id_, kind="decision"))
    assert show(s, id_)["fields"] == {"status": "rejected"}


def test_a_page_can_draw_the_form_of_each_kind(s):
    kinds = {k["name"]: k for k in ok(s.dispatch("docs.kinds"))["kinds"]}
    assert list(kinds) == list(KINDS)
    (status,) = kinds["decision"]["fields"]
    assert (status["name"], status["default"]) == ("status", "proposed")
    assert status["choices"] == ["proposed", "accepted", "superseded", "rejected"]
    assert [name for name, kind in kinds.items() if kind["dated"]] == ["daily log", "review"]
    assert kinds["note"]["fields"] == [] and kinds["note"]["template"] == KINDS["note"].template


def test_the_stages_are_the_artifacts():
    assert get_args(StageName) == get_args(Stage)
