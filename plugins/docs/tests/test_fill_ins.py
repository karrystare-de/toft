"""The fill-ins of a template, `{{date}}`, `{{title}}` and `{{initiative}}`: what a new document has
in their place, and what is refused."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

import toft_docs
import toft_work
from toft.artifacts.changes import SetStatus
from toft.core.errors import ErrorCategory, HandlerError
from toft.testing import inline_session
from toft_docs.kinds import KINDS
from toft_docs.trash import Delete
from toft_work.initiative_changes import Link

from .conftest import TEXT, catalog_file, daily, new, ok, refused, rows, show, titles

# What the console's page of a template says of these texts too, before anything is sent.
SHARED = json.loads(
    (Path(__file__).parents[3] / "console" / "tests" / "fillins.json").read_text(encoding="utf-8")
)
FILLED = "# {{title}}\n\n{{ Date }}, for {{initiative}}.\n"


@pytest.fixture
def s():
    with inline_session(modules=(toft_docs.MODULE, toft_work.MODULE)) as session:
        yield session


def save(s, text, template="decision", **params):
    return ok(s.dispatch("docs.template_save", template=template, text=text, **params))


def made(s, title="Keep it", kind="decision", **params):
    return show(s, ok(s.dispatch("docs.new", title=title, kind=kind, **params))["id"])


@pytest.mark.parametrize("case", SHARED["texts"], ids=lambda case: repr(case["text"])[:40])
def test_the_page_and_the_server_say_the_same_of_a_template(s, on, case):
    on(date.fromisoformat(SHARED["day"]))
    given = {"template": "decision", "text": case["text"]}
    for what, code in (("unknown", "FILL_IN_UNKNOWN"), ("unnamed", "SECTION_UNNAMED")):
        if what in case:
            e = refused(s.dispatch("docs.template_save", **given), code)
            assert f"line {case[what]} " in e.message
            near = f"Did you mean `{case['near']}`?" if "near" in case else ""
            assert e.hint.startswith(near) and ("Did you mean" in e.hint) == bool(near)
            return
    ok(s.dispatch("docs.template_save", **given))
    assert ok(s.dispatch("docs.template_show", template="decision"))["fill_ins"] == case["used"]
    ok(s.dispatch("work.initiative_create", name=SHARED["initiative"], goal="x"))
    one = made(s, SHARED["title"], initiative=SHARED["initiative"])
    assert one["text"] == case["filled"]


def test_each_is_filled_in_once_as_the_document_is_made(s, on):
    save(s, FILLED)
    assert made(s)["text"] == "# Keep it\n\nMon 14 Dec 2026, for no initiative.\n"
    on(date(2026, 12, 21))
    # what a title says is no fill-in
    assert made(s, "About {{date}} and {{title}}")["text"].startswith(
        "# About {{date}} and {{title}}\n\nMon 21 Dec 2026"
    )


def test_a_text_of_your_own_is_kept_as_it_is(s):
    save(s, FILLED)
    assert made(s, text=FILLED)["text"] == FILLED


def test_a_backslash_makes_it_text(s):
    save(s, "Write \\{{title}} in it, {{title}}.\n\n    { {date} } {{date\n}}\n")
    assert made(s)["text"] == "Write {{title}} in it, Keep it.\n\n    { {date} } {{date\n}}\n"


@pytest.mark.parametrize("word", ["titel", "date:short", "", "initiatives"])
def test_one_that_there_is_not_is_refused_with_those_there_are(s, word):
    text = "## Why\n\nFor {{date}}\n{{" + word + "}}\n"
    result = s.dispatch("docs.template_save", template="decision", text=text)
    e = refused(result, "FILL_IN_UNKNOWN")
    assert "line 4" in e.message
    assert "date, initiative, title" in e.hint and "\\{{" in e.hint
    if word == "titel":
        assert "Did you mean `title`?" in e.hint and "titel" not in e.message
    assert ok(s.dispatch("docs.template_show", template="decision"))["own"] is False


def test_the_initiative_is_filled_in_and_linked(s):
    ok(s.dispatch("work.initiative_create", name="Billing {{date}}", goal="Off the old one"))
    save(s, "For {{initiative}}\n")
    one = made(s, initiative="billing {{date}}")
    assert one["text"] == "For Billing {{date}}\n"
    links = ok(s.dispatch("artifacts.related", id=one["id"]))["links"]
    assert [(link["type"], link["name"]) for link in links] == [("part_of", "Billing {{date}}")]


def test_a_document_with_a_text_of_its_own_is_linked_too(s):
    ok(s.dispatch("work.initiative_create", name="Billing", goal="x"))
    one = made(s, text=TEXT, initiative="Billing")
    assert one["text"] == TEXT
    assert len(ok(s.dispatch("artifacts.related", id=one["id"]))["links"]) == 1


def test_an_initiative_that_there_is_not_makes_no_document(s):
    e = refused(s.dispatch("docs.new", title="X", initiative="Biling"), "INITIATIVE_NOT_FOUND")
    assert "Biling" not in e.message
    assert titles(s.dispatch("docs.list")) == []


def test_personals_initiative_takes_no_document_of_a_tenants(s):
    with inline_session("personal", modules=(toft_docs.MODULE, toft_work.MODULE)) as personal:
        ok(personal.dispatch("work.initiative_create", name="Mine", goal="x"))
    refused(s.dispatch("docs.new", title="X", initiative="personal:Mine"), "PERSONAL_READ_ONLY")
    assert titles(s.dispatch("docs.list")) == []


@pytest.mark.parametrize("dry_run", [True, False])
def test_an_archived_initiative_is_refused_before_anything_is_made(s, dry_run):
    its = ok(s.dispatch("work.initiative_create", name="Billing", goal="x"))["id"]
    ok(s.dispatch("artifacts.set_status", id=its, status="archived"))
    result = s.dispatch("docs.new", title="X", initiative="Billing", dry_run=dry_run)
    e = refused(result, "INITIATIVE_ARCHIVED")
    assert "Billing" not in e.message and "toft artifacts set-status" in e.hint
    assert titles(s.dispatch("docs.list", status="all")) == []


@pytest.fixture
def no_link(monkeypatch):
    """Nothing can be put in an initiative: another program is writing there."""

    def busy(self, request):
        raise HandlerError(ErrorCategory.CONFLICT, "CATALOG_BUSY", "it is busy", "Try again.")

    monkeypatch.setattr(Link, "on_handle", busy)


def test_a_document_that_cannot_be_linked_is_in_the_trash_and_the_refusal_says_so(s, no_link):
    ok(s.dispatch("work.initiative_create", name="Billing", goal="x"))
    e = refused(s.dispatch("docs.new", title="X", initiative="Billing"), "CATALOG_BUSY")
    assert titles(s.dispatch("docs.list")) == []
    (one,) = ok(s.dispatch("docs.list", status="trashed"))["documents"]
    assert "in the trash" in e.message and f"toft docs restore {one['id']}" in e.hint


@pytest.mark.parametrize("halfway", [False, True])
def test_when_the_trash_fails_too_the_refusal_says_that_there_is_a_document(
    s, no_link, monkeypatch, halfway
):
    its = ok(s.dispatch("work.initiative_create", name="Billing", goal="x"))["id"]

    def busy(self, request, real=(Delete if halfway else SetStatus).on_handle):
        if halfway:
            monkeypatch.setattr(SetStatus, "on_handle", busy_too)
            return real(self, request)
        raise HandlerError(ErrorCategory.CONFLICT, "CATALOG_BUSY", "it is busy", "Try again.")

    def busy_too(self, request):
        raise HandlerError(ErrorCategory.CONFLICT, "CATALOG_BUSY", "it is busy", "Try again.")

    monkeypatch.setattr(Delete, "on_handle", busy)
    e = refused(s.dispatch("docs.new", title="X", initiative="Billing"), "CATALOG_BUSY")
    ((id_,),) = rows("SELECT id FROM documents")
    assert "the document is made" in e.message
    if halfway:
        assert "toft docs doctor --repair" in e.hint and f"toft docs restore {id_}" in e.hint
    else:
        assert f"toft work initiative-link {its} {id_}" in e.hint


def test_a_dry_run_looks_at_the_initiative_too(s):
    refused(
        s.dispatch("docs.new", title="X", initiative="Biling", dry_run=True), "INITIATIVE_NOT_FOUND"
    )


def test_a_daily_log_starts_from_the_levels_own(s, on):
    save(s, "# {{title}}\n\n## Plan\n\n{{date}}\n\n## Log\n\n## Open questions\n", "daily log")
    log = show(s, daily(s)["id"])
    assert log["text"].startswith("# Daily log 2026-12-14\n\n## Plan\n\nMon 14 Dec 2026\n")


def test_a_document_of_a_file_has_the_kinds_own_fields(s, tmp_path):
    save(s, None, "note", fields={"outcome": "kept|dropped"}, starts={"outcome": "dropped"})
    file = tmp_path / "a.md"
    file.write_text("x\n", encoding="utf-8")
    added = ok(s.dispatch("docs.add", file=str(file)))["id"]
    assert show(s, added)["own_fields"] == {"outcome": "dropped"}


def test_a_new_document_has_the_field_as_it_starts_and_those_there_have_it_not_set(s):
    old = new(s, "Old")
    save(s, None, "note", fields={"outcome": "kept|dropped"}, starts={"outcome": "dropped"})
    young = new(s, "Young")
    assert show(s, old)["own_fields"] == {}
    assert show(s, young)["own_fields"] == {"outcome": "dropped"}
    # a document keeps what it has, whatever the template says later
    save(s, None, "note", starts={"outcome": "kept"})
    assert show(s, young)["own_fields"] == {"outcome": "dropped"}
    done = ok(s.dispatch("docs.set_fields", doc=old, fields={"outcome": "KEPT"}))
    assert (done["own_fields"], done["changed"]) == ({"outcome": "kept"}, True)
    assert show(s, old)["own_fields"] == {"outcome": "kept"}
    e = refused(s.dispatch("docs.set_fields", doc=old, fields={"outcome": "x"}), "INVALID_PARAMS")
    assert "kept|dropped" in e.hint and "outcome" not in e.message
    done = ok(s.dispatch("docs.set_fields", doc=young, fields={"outcome": ""}))
    assert (done["own_fields"], done["changed"]) == ({}, True)
    assert show(s, young)["own_fields"] == {}
    save(s, None, "note", drop=["outcome"])
    assert show(s, old)["own_fields"] == {"outcome": "kept"}  # what was said of it stays
    refused(s.dispatch("docs.set_fields", doc=old, fields={"outcome": "kept"}), "INVALID_PARAMS")


def test_a_field_that_the_template_has_no_more_can_be_cleared_and_not_chosen_anew(s):
    save(s, None, "note", fields={"outcome": "kept|dropped"})
    id_, other = new(s, "One"), new(s, "Other")
    ok(s.dispatch("docs.set_fields", doc=other, fields={"outcome": ""}))
    save(s, None, "note", drop=["outcome"])

    def given(doc: str, value: str, **more: bool):
        return s.dispatch("docs.set_fields", doc=doc, fields={"outcome": value}, **more)

    refused(given(id_, "dropped"), "INVALID_PARAMS")
    refused(given(other, ""), "INVALID_PARAMS")  # which has none to clear
    done = ok(given(id_, ""))
    assert (done["own_fields"], done["changed"]) == ({}, True)
    assert show(s, id_)["own_fields"] == {}
    # its Undo: as a version of the template that had the field takes it
    refused(given(id_, "thrown away", earlier=True), "INVALID_PARAMS")
    assert ok(given(id_, "KEPT", earlier=True))["own_fields"] == {"outcome": "kept"}


def test_undo_gives_back_a_choice_that_the_template_has_no_more(s):
    save(s, None, "note", fields={"outcome": "kept|dropped"})
    id_ = new(s, "One")
    save(s, None, "note", fields={"outcome": "thrown away|dropped"})
    ok(s.dispatch("docs.set_fields", doc=id_, fields={"outcome": "dropped"}))
    back = {"doc": id_, "fields": {"outcome": "kept"}}
    e = refused(s.dispatch("docs.set_fields", **back), "INVALID_PARAMS")
    assert "thrown away|dropped" in e.hint
    assert ok(s.dispatch("docs.set_fields", **back, earlier=True))["own_fields"] == {
        "outcome": "kept"
    }


def test_no_word_of_a_field_is_in_history(s):
    save(s, None, "note", fields={"sentinel_word": "Sentinel A|Sentinel B"})
    id_ = new(s, "One")
    for given in ({"sentinel_word": "x"}, {"another": "x"}):
        refused(s.dispatch("docs.set_fields", doc=id_, fields=given), "INVALID_PARAMS")
    ok(s.dispatch("docs.set_fields", doc=id_, fields={"sentinel_word": "sentinel b"}))
    save(s, None, "note", fields={"other": "a|b"}, drop=["sentinel_word"])
    for given in ("Sentinel A", ""):
        s.dispatch("docs.set_fields", doc=id_, fields={"sentinel_word": given})
    kept = repr(rows("SELECT * FROM runs", module="runs")).casefold()
    assert "docs.set_fields" in kept and "sentinel" not in kept


def test_a_document_that_gets_a_number_says_its_own_title(maker, s):
    save(s, "# {{title}}\n", "note")
    given = {"title": "Call Anna", "unsorted": True, "numbered": True}
    ids = [ok(maker("docs.new", **given))["id"] for _ in range(2)]
    assert [show(s, id_)["text"] for id_ in ids] == ["# Call Anna\n", "# Call Anna (2)\n"]


def test_a_document_that_was_made_halfway_says_the_day_it_was_made(s):
    save(s, FILLED, "decision")
    id_ = new(s, "Half", kind="decision")
    for table in ("documents", "versions"):
        with closing(sqlite3.connect(catalog_file())) as con, con:
            column = "id" if table == "documents" else "document_id"
            con.execute(f"DELETE FROM {table} WHERE {column} = ?", (id_,))
    with closing(sqlite3.connect(catalog_file(module="artifacts"))) as con, con:
        at = datetime(2026, 11, 2, 12).astimezone(UTC).isoformat(timespec="milliseconds")
        con.execute("UPDATE artifacts SET created_at = ? WHERE id = ?", (at, id_))
    ok(s.dispatch("docs.doctor", repair=True))
    assert show(s, id_)["text"] == "# Half\n\nMon 2 Nov 2026, for no initiative.\n"


def test_a_field_is_the_kinds_and_is_there_again_with_it(s):
    save(s, None, "note", fields={"outcome": "kept|dropped"})
    id_ = new(s, "One")
    ok(s.dispatch("docs.set_kind", doc=id_, kind="decision"))
    one = show(s, id_)
    assert (one["fields"], one["own_fields"]) == ({"status": "proposed"}, {})
    ok(s.dispatch("docs.set_kind", doc=id_, kind="note"))
    assert show(s, id_)["own_fields"] == {"outcome": "kept"}


def test_built_in_and_own_fields_are_set_in_one_call(s):
    save(s, None, "decision", fields={"decided_by": "me|the team"})
    id_ = new(s, "One", kind="decision")
    done = ok(s.dispatch("docs.set_fields", doc=id_,
                         fields={"status": "accepted", "decided_by": "The-Team"}))  # fmt: skip
    assert (done["fields"], done["own_fields"], done["state"]) == (
        {"status": "accepted"}, {"decided_by": "the team"}, "accepted",
    )  # fmt: skip


def test_an_untouched_template_becomes_the_new_kinds(s, on):
    save(s, FILLED)
    save(s, "# {{title}}, an idea of {{date}}\n", "idea")
    id_ = made(s)["id"]
    on(date(2026, 12, 21))
    ok(s.dispatch("docs.set_kind", doc=id_, kind="idea"))
    assert show(s, id_)["text"] == "# Keep it, an idea of Mon 14 Dec 2026\n"  # the day it was made
    ok(s.dispatch("docs.set_kind", doc=id_, kind="note"))
    assert show(s, id_)["text"] == KINDS["note"].template


@pytest.mark.parametrize("since", ["typed", "renamed", "edited template"])
def test_a_text_that_may_be_the_owners_stays_as_the_kind_changes(s, since):
    save(s, FILLED)
    id_ = made(s)["id"]
    untouched = show(s, id_)["text"]
    if since == "typed":
        untouched += "Mine.\n"
        ok(s.dispatch("docs.save", doc=id_, text=untouched))
    elif since == "renamed":  # nobody can say any more what it began with
        ok(s.dispatch("docs.rename", doc=id_, to="Another"))
    else:
        save(s, "## Another\n")
    ok(s.dispatch("docs.set_kind", doc=id_, kind="idea"))
    now = show(s, id_)["text"]
    assert now == (KINDS["idea"].template if since == "edited template" else untouched)


def test_a_document_made_halfway_gets_the_levels_own(s, on, monkeypatch):
    from datetime import time

    from toft_docs.catalog import DocsCatalog

    save(s, FILLED)
    with monkeypatch.context() as patched:

        def stop(*args, **kwargs):
            raise KeyboardInterrupt

        patched.setattr(DocsCatalog, "add", stop)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("docs.new", title="Half", kind="decision")
    on(date(2030, 1, 1), time(13))
    s.dispatch("docs.doctor", repair=True)
    (text,) = rows("SELECT text FROM versions")[0]
    assert text.startswith("# Half\n\n") and "{{" not in text


def test_a_design_that_goes_on_from_an_idea_has_what_that_says_as_it_says_it(s):
    idea = new(s, "Idea", text="Of {{date}}.\n", kind="idea")
    save(s, "## Context\n\n{{title}}\n\n## Open questions\n", "api")
    text = made(s, "Design", None, template="api", derived_from=idea)["text"]
    assert text == "## Context\n\nOf {{date}}.\n\nDesign\n\n## Open questions\n"


@pytest.mark.parametrize(
    "section", ["## context", "## Context ", "##  CONTEXT ##", "# Context:", "Context\n---"]
)
def test_the_section_that_an_idea_goes_into_is_the_one_whose_loss_is_warned_of(s, section):
    """However it is written: a save that says nothing of it, and an idea that is not put in
    after it, would be a loss that nobody is told of."""
    idea = new(s, "Idea", text="Say it once.\n", kind="idea")
    done = s.dispatch("docs.template_save", template="api", text=f"{section}\n\n## Open questions")
    assert (ok(done)["changed"], done.warnings) == (True, ())
    text = made(s, "Design", None, template="api", derived_from=idea)["text"]
    assert text == f"{section}\n\nSay it once.\n\n## Open questions"
    done = s.dispatch("docs.template_save", template="api", text=f"## Open questions\n\n{section}")
    assert (ok(done)["changed"], done.warnings) == (True, ())
    text = made(s, "Other", None, template="api", derived_from=idea)["text"]
    assert text == f"## Open questions\n\n{section}\n\nSay it once.\n"
