"""A level's own templates: kept, edited, looked at, put back to the built-in one, and undone. What
a new document starts from is `test_fill_ins.py`'s."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from toft.testing import inline_session, tenant_command
from toft_docs import own_templates
from toft_docs.catalog import DocsCatalog
from toft_docs.templates import TEMPLATES

from .conftest import MODULES, catalog_file, new, ok, refused, rows, runs, show

TEXT = "## Why\n\n## What we do\n"
API = "## Context\n\n## Contract\n\n## Open questions\n"
FIELD = {"outcome": "kept|dropped"}


def save(s, template="decision", text=TEXT, **params):
    return ok(s.dispatch("docs.template_save", template=template, text=text, **params))


def shown(s, template="decision", **params):
    return ok(s.dispatch("docs.template_show", template=template, **params))


def artifacts(s):
    found = s.dispatch("artifacts.find", type="template", status="all")
    return [(one["name"], one["status"]) for one in ok(found)["artifacts"]]


def its(s, template="decision"):
    """How `docs.templates` lists it."""
    listed = ok(s.dispatch("docs.templates"))["templates"]
    return next(one for one in listed if one["name"] == template)


def started(s, template="decision", title="X"):
    """The text a new document gets."""
    id_ = ok(s.dispatch("docs.new", title=title, template=template))["id"]
    return show(s, id_)["text"]


def test_every_template_is_built_in_until_one_is_saved(s):
    listed = ok(s.dispatch("docs.templates"))["templates"]
    assert [one["name"] for one in listed] == list(TEMPLATES)
    assert {(one["own"], one["version"], one["id"]) for one in listed} == {(False, None, None)}
    now = shown(s)
    assert (now["own"], now["version"], now["latest"]) == (False, None, 0)
    assert now["text"] == TEMPLATES["decision"].text
    assert [one["name"] for one in now["fields"]] == ["status"]
    assert artifacts(s) == []


def test_a_saved_template_is_the_levels_own_and_a_new_document_starts_from_it(s):
    before = new(s, "Before", text=None, kind="decision")
    was = show(s, before)
    done = save(s)
    assert (done["template"], done["version"], done["was"], done["changed"]) == (
        "decision", 1, None, True,
    )  # fmt: skip
    one = its(s)
    assert (one["own"], one["version"], one["id"]) == (True, 1, done["id"])
    assert [section["title"] for section in one["sections"]] == ["Why", "What we do"]
    assert started(s) == TEXT
    assert show(s, before) == was  # what is there stays as it is, its times too
    about = ok(s.dispatch("artifacts.get", id=done["id"]))
    assert (about["type"], about["name"], about["kind"]) == (
        "template", "decision template", "decision",
    )  # fmt: skip
    assert its(s, "idea")["own"] is False


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("# {{title}}\n\n{{date}}, for {{initiative}}\n\n## Why\n\n## What\n", 6),
        ("# {{title}}\n\n## Why\n\n## What\n", 4),  # not under the title, which has sections
        ("Ask Bo first.\n\n## Why\n\nSay it in a line.\n\n## What next?\n\n## Then", 8),
        ("```\n# no heading\n```\n## For whom\n\n- [ ] ask\n\nWhy\n---\n\n", 10),
        ("## Why\n\n## What\n", None),  # under the first heading, as any document opens
        ("## Why\n\nSay it.\n", None),
        ("None has a heading.\n", None),
    ],
)
def test_a_document_of_the_levels_own_template_opens_where_its_reader_begins_to_write(
    s, text, line
):
    save(s, text=text)
    made = ok(s.dispatch("docs.new", title="X", kind="decision"))["id"]
    at = show(s, made)
    assert at["place"] == (None if line is None else {"line": line, "letter": 0})
    assert line is None or not at["text"].split("\n")[line - 1]
    mine = ok(s.dispatch("docs.new", title="Y", kind="decision", text=text.replace("{{", "")))
    assert show(s, mine["id"])["place"] is None  # it is no text of the template


def test_a_new_title_changes_the_mentions_in_the_documents_and_not_in_the_template(s):
    on_call = new(s, "On call")
    save(s, text="## Who\n\nSee [[On call]].\n")
    id_ = ok(s.dispatch("docs.new", title="X", template="decision"))["id"]
    ok(s.dispatch("docs.rename", doc=on_call, to="Duty"))
    assert "[[Duty]]" in show(s, id_)["text"]
    assert "[[On call]]" in shown(s)["text"]


def test_it_opens_behind_a_heading_that_ends_the_text(s):
    save(s, text="## Why\n\nSay it.\n\n## What 🎉")
    made = ok(s.dispatch("docs.new", title="X", kind="decision"))["id"]
    assert show(s, made)["place"] == {"line": 5, "letter": 10}  # as an editor counts them


def test_each_save_is_a_version_and_an_earlier_one_comes_back(s):
    save(s)
    done = save(s, text="## Two\n")
    assert (done["version"], done["was"]) == (2, 1)
    same = save(s, text="## Two\n")
    assert (same["version"], same["changed"]) == (2, False)
    assert started(s) == "## Two\n"
    assert shown(s, from_version=1)["text"] == TEXT
    back = ok(s.dispatch("docs.template_save", template="decision", from_version=1))
    assert back["version"] == 3 and shown(s)["text"] == TEXT
    listed = ok(s.dispatch("docs.template_versions", template="decision"))["versions"]
    assert [(one["version"], one["in_use"]) for one in listed] == [
        (3, True), (2, False), (1, False),
    ]  # fmt: skip
    refused(s.dispatch("docs.template_show", template="decision", from_version=9),
            "VERSION_NOT_FOUND")  # fmt: skip
    refused(s.dispatch("docs.template_save", template="decision", from_version=9),
            "VERSION_NOT_FOUND")  # fmt: skip


def test_back_to_the_built_in_one_keeps_what_was_written(s):
    first = save(s)
    done = ok(s.dispatch("docs.template_reset", template="decision"))
    assert (done["changed"], done["was"]) == (True, 1)
    assert its(s)["own"] is False and started(s) == TEMPLATES["decision"].text
    assert ok(s.dispatch("artifacts.get", id=first["id"]))["status"] == "archived"
    assert shown(s)["latest"] == 1 and shown(s, from_version=1)["text"] == TEXT
    again = ok(s.dispatch("docs.template_reset", template="decision"))
    assert again["changed"] is False
    # a template of its own again is another one, numbered on
    later = ok(s.dispatch("docs.template_save", template="decision", from_version=1))
    assert later["version"] == 2 and later["id"] != first["id"]
    assert started(s, title="Y") == TEXT


def test_the_built_in_one_can_be_read_beside_the_levels_own(s):
    save(s)
    assert shown(s, builtin=True)["text"] == TEMPLATES["decision"].text
    e = refused(
        s.dispatch("docs.template_show", template="decision", builtin=True, from_version=1),
        "INVALID_PARAMS",
    )
    assert "one of them" in e.hint


@pytest.mark.parametrize("after", [None, 0, 1])
def test_a_save_says_which_one_it_was_made_from(s, after):
    save(s)
    save(s, text="## Theirs\n", after=1)  # another tab
    result = s.dispatch("docs.template_save", template="decision", text="## Mine\n", after=after)
    if after is None:
        assert ok(result)["version"] == 3  # a person's own command
        return
    e = refused(result, "TEMPLATE_CHANGED")
    assert "toft docs template-show decision" in e.hint
    assert shown(s)["text"] == "## Theirs\n"
    ok(s.dispatch("docs.template_reset", template="decision", after=2))
    refused(s.dispatch("docs.template_reset", template="decision", after=2), "TEMPLATE_CHANGED")


def test_a_dry_run_says_what_a_save_would_do_and_does_nothing(s):
    done = save(s, dry_run=True)
    assert (done["dry_run"], done["changed"], done["version"]) == (True, True, None)
    assert its(s)["own"] is False
    assert artifacts(s) == []
    done = ok(s.dispatch("docs.template_reset", template="decision", dry_run=True))
    assert done["changed"] is False


def test_a_save_and_a_reset_are_undone_and_nothing_written_goes(s):
    first = save(s)
    made = ok(s.dispatch("docs.new", title="X", template="decision"))["id"]
    was = show(s, made)
    second = save(s, text="## Two\n")
    reset = ok(s.dispatch("docs.template_reset", template="decision"))
    offered = ok(s.dispatch("docs.undoable"))["changes"]
    assert [one["operation"] for one in offered] == [
        "docs.template_reset", "docs.template_save", "docs.template_save",
    ]  # fmt: skip
    assert {one["artifact"] for one in offered} == {first["id"]}

    ok(s.dispatch("docs.undo", run_id=reset["undo"]))
    assert (shown(s)["version"], shown(s)["text"]) == (2, "## Two\n")
    done = ok(s.dispatch("docs.undo", run_id=second["undo"]))
    assert done["version"] == 3 and shown(s)["text"] == TEXT
    assert shown(s, from_version=2)["text"] == "## Two\n"  # no version goes
    ok(s.dispatch("docs.undo", run_id=first["undo"]))
    assert shown(s)["own"] is False
    assert len(ok(s.dispatch("docs.template_versions", template="decision"))["versions"]) == 3
    refused(s.dispatch("docs.undo", run_id=first["undo"]), "CHANGE_NOT_FOUND")
    assert show(s, made) == was  # the document that was made of the first is as it was


def test_an_undo_after_another_change_is_refused(s):
    first = save(s)
    save(s, text="## Two\n")
    e = refused(s.dispatch("docs.undo", run_id=first["undo"]), "CHANGED_SINCE")
    assert "template-show" in e.hint
    assert shown(s)["text"] == "## Two\n"


@pytest.fixture
def meanwhile(s, monkeypatch):
    """`meanwhile(name, operation, **params)`: another session does that on the decision template
    right before `own_templates.NAME` is called next, or right `behind` it. What it was answered,
    once it was."""
    said = []

    def comes(name, operation, *, behind=False, **params):
        real = getattr(own_templates, name)

        def other():
            monkeypatch.setattr(own_templates, name, real)
            with inline_session(modules=MODULES) as session:
                said.append(session.dispatch(operation, template="decision", **params))

        def then(*args, **kwargs):
            if behind:
                done = real(*args, **kwargs)
                other()
                return done
            other()
            return real(*args, **kwargs)

        monkeypatch.setattr(own_templates, name, then)
        return said

    return comes


def test_of_two_saves_at_once_the_second_is_refused_and_goes_over_nothing(s, meanwhile):
    save(s)
    said = meanwhile("artifact_of", "docs.template_save", text="## Theirs\n", after=1)
    refused(s.dispatch("docs.template_save", template="decision", text="## Mine\n", after=1),
            "TEMPLATE_CHANGED")  # fmt: skip
    assert ok(said[0])["version"] == 2
    assert (shown(s)["version"], shown(s)["text"]) == (2, "## Theirs\n")


@pytest.mark.parametrize("behind", [False, True])  # it finds the artifact of the other, or not yet
def test_of_two_first_saves_at_once_too(s, meanwhile, behind):
    said = meanwhile("artifacts", "docs.template_save", text="## Theirs\n", behind=behind)
    refused(s.dispatch("docs.template_save", template="decision", text="## Mine\n"),
            "TEMPLATE_CHANGED")  # fmt: skip
    assert ok(said[0])["version"] == 1
    assert shown(s)["text"] == "## Theirs\n" and len(artifacts(s)) == 1


def test_a_save_while_another_goes_back_to_the_built_in_one_is_refused(s, meanwhile):
    first = save(s)
    said = meanwhile("artifact_of", "docs.template_reset", after=1)
    e = refused(s.dispatch("docs.template_save", template="decision", text="## Mine\n", after=1),
                "TEMPLATE_CHANGED")  # fmt: skip
    reset = ok(said[0])
    assert reset["changed"] is True and shown(s)["own"] is False
    # its text is kept all the same, and the refusal says where
    assert "version 2" in e.message and "--from-version 2" in e.hint
    assert shown(s, from_version=2)["text"] == "## Mine\n"
    offered = [one["run_id"] for one in ok(s.dispatch("docs.undoable"))["changes"]]
    assert offered == [reset["undo"], first["undo"]]


@pytest.mark.parametrize("back", ["reset", "undo"])
def test_going_back_while_another_saves_is_refused_and_that_one_is_used(s, meanwhile, back):
    first = save(s)
    said = meanwhile("put_away", "docs.template_save", text="## Theirs\n", after=1)
    if back == "reset":
        done = s.dispatch("docs.template_reset", template="decision", after=1)
        refused(done, "TEMPLATE_CHANGED")
    else:
        refused(s.dispatch("docs.undo", run_id=first["undo"]), "CHANGED_SINCE")
    theirs = ok(said[0])
    now = shown(s)
    assert (now["version"], now["text"], theirs["version"]) == (2, "## Theirs\n", 2)
    offered = [one["run_id"] for one in ok(s.dispatch("docs.undoable"))["changes"]]
    assert offered == [theirs["undo"], first["undo"]]


def test_a_reset_that_was_stopped_halfway_can_be_undone(s, monkeypatch):
    save(s)
    real = own_templates.put_away

    def stopped(*args, **kwargs):
        real(*args, **kwargs)
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr(own_templates, "put_away", stopped)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("docs.template_reset", template="decision")
    assert shown(s)["own"] is False
    last, _ = ok(s.dispatch("docs.undoable"))["changes"]
    assert last["operation"] == "docs.template_reset"
    ok(s.dispatch("docs.undo", run_id=last["run_id"]))
    assert shown(s)["text"] == TEXT


def test_fields_of_its_own_are_added_changed_and_taken_out(s):
    done = save(s, template="note", text=None, fields=FIELD, field_help={"outcome": "How it ended"})
    assert done["version"] == 1
    assert shown(s, "note")["text"] == TEMPLATES["note"].text
    want = {"name": "outcome", "help": "How it ended", "choices": ["kept", "dropped"],
            "default": "kept", "own": True}  # fmt: skip
    assert shown(s, "note")["fields"] == [want]
    kinds = {one["name"]: one for one in ok(s.dispatch("docs.kinds"))["kinds"]}
    assert kinds["note"]["fields"] == [want] and kinds["idea"]["fields"][0]["own"] is False

    save(s, template="note", text=None, fields={"outcome": "kept|dropped|in between"},
         starts={"outcome": "dropped"})  # fmt: skip
    (field,) = shown(s, "note")["fields"]
    assert (field["choices"], field["default"], field["help"]) == (
        ["kept", "dropped", "in between"], "dropped", "How it ended",
    )  # fmt: skip
    save(s, template="note", text=None, fields={"decided_by": "me|the team"})
    assert [one["name"] for one in shown(s, "note")["fields"]] == ["outcome", "decided_by"]
    save(s, template="note", text=None, drop=["outcome"])
    assert [one["name"] for one in shown(s, "note")["fields"]] == ["decided_by"]


BAD_FIELDS = {
    "one choice": {"fields": {"outcome": "kept"}},
    "no name": {"fields": {"How it ended": "kept|dropped"}},
    "twice": {"fields": {"outcome": "kept|Kept"}},
    "empty": {"fields": {"outcome": "kept| |dropped"}},
    "every document has it": {"fields": {"title": "a|b"}},
    "every document has a stage": {"fields": {"stage": "a|b"}},
    "built in": {"fields": {"status": "a|b"}},
    "starts as none of them": {"fields": FIELD, "starts": {"outcome": "lost"}},
    "starts what is not there": {"starts": {"outcome": "kept"}},
    "help for what is not there": {"field_help": {"outcome": "x"}},
    "takes out the built-in one": {"drop": ["status"]},
    "takes out what is not there": {"drop": ["outcome"]},
}


@pytest.mark.parametrize("params", BAD_FIELDS.values(), ids=BAD_FIELDS)
def test_a_field_that_makes_no_sense_is_refused_and_not_said(s, params):
    e = refused(s.dispatch("docs.template_save", template="decision", **params), "INVALID_PARAMS")
    for word in ("How it ended", "outcome", "lost"):
        assert word not in e.message
    assert shown(s)["own"] is False


def test_a_design_has_its_five_templates_and_no_field_of_its_own(s):
    save(s, template="api", text=API)
    assert started(s, "api") == API
    assert started(s, "system", "Y") == TEMPLATES["system"].text
    kinds = {one["name"]: one for one in ok(s.dispatch("docs.kinds"))["kinds"]}
    assert kinds["design"]["template"] == TEMPLATES["system"].text
    e = refused(s.dispatch("docs.template_save", template="api", fields=FIELD), "INVALID_PARAMS")
    assert "stage" in e.hint


@pytest.mark.parametrize(
    ("text", "code"),
    [("##\n\nx\n", "SECTION_UNNAMED"), ("## Why\n\n###  \n", "SECTION_UNNAMED"),
     ("x" * 100_001, "TEMPLATE_TOO_LARGE")],
)  # fmt: skip
def test_a_text_that_makes_no_template_is_refused(s, text, code):
    refused(s.dispatch("docs.template_save", template="decision", text=text), code)
    assert shown(s)["own"] is False


@pytest.mark.parametrize("was_a_note", [False, True])
def test_the_page_of_a_design_compares_with_the_template_it_was_made_of(s, was_a_note):
    save(s, template="system", text="## Context\n\n## Ours\n\n## Open questions\n")
    if was_a_note:
        id_ = new(s, "Lake", text=None)
        ok(s.dispatch("docs.set_kind", doc=id_, kind="design"))
    else:
        id_ = new(s, "Lake", text=None, kind="design")
    save(s, template="system", text="## Context\n\n## Newer\n\n## Open questions\n")
    shown = ok(s.dispatch("docs.design_show", doc=id_))
    assert [one["title"] for one in shown["sections"]] == ["Context", "Ours", "Open questions"]


def test_a_template_that_only_another_toft_has_is_left_alone(s):
    id_ = save(s)["id"]
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute("UPDATE template_versions SET template = 'poem' WHERE artifact_id = ?", (id_,))
    assert not any(one["own"] for one in ok(s.dispatch("docs.templates"))["templates"])
    assert started(s) == TEMPLATES["decision"].text


def test_a_heading_in_code_needs_no_name(s):
    text = "## Code\n\n```sh\n#\n# a comment\n```\n"
    save(s, text=text)
    assert [one["title"] for one in its(s)["sections"]] == ["Code"]


def test_a_section_that_toft_uses_may_go_and_it_says_what_that_means(s):
    done = s.dispatch("docs.template_save", template="daily log", text="## Notes\n")
    assert [w.code for w in done.warnings] == ["SECTION_USED"]
    assert "Plan" in done.warnings[0].message and "Log" in done.warnings[0].message
    assert done.warnings[0].hint
    save(s, template="daily log", text="## Log\n\n## Plan\n\n## Open questions\n")
    (gone,) = s.dispatch("docs.template_save", template="review", text="## Notes\n").warnings
    assert (
        "“Done”, “Dropped”, “Planned”, “Written” and “Failed”" in gone.message
        and "without “Failed” a finished review" in gone.hint
    )
    assert "“Notes”" not in gone.message


def test_it_says_what_a_document_of_a_title_begins_with(s):
    begins = shown(s, "review", title="W51")["begins"]
    assert begins == shown(s, "review")["text"] and begins.startswith("## Notes\n")
    s.dispatch("docs.template_save", template="review", text="# {{title}}\n\nFor {{initiative}}\n")
    report = shown(s, "review", title="W51 {{date}}")
    assert report["begins"] == "# W51 {{date}}\n\nFor no initiative\n"
    assert "{{title}}" in report["text"] and "begins" not in shown(s, "review")
    assert shown(s, "review", title="W51", builtin=True)["begins"] == begins


def test_nothing_the_owner_wrote_is_in_history_or_an_error(s):
    word = "Zanzibar"
    save(s, text=f"## {word}\n", fields={"zanzibar": f"{word}|no"},
         field_help={"zanzibar": word})  # fmt: skip
    refused(s.dispatch("docs.template_save", template="decision", text="{{Zanzibar}}"),
            "FILL_IN_UNKNOWN")  # fmt: skip
    s.dispatch("docs.template_save", template="decision", fields={word: "a|b"})
    s.dispatch("docs.template_save", template="decision", drop=[word])
    kept = rows("SELECT * FROM runs", module="runs")
    assert word.casefold() not in repr(kept).casefold()
    assert ("docs.template_save", None) in runs()


def test_reading_records_nothing(s):
    save(s)
    before = runs()
    shown(s)
    ok(s.dispatch("docs.templates"))
    ok(s.dispatch("docs.template_versions", template="decision"))
    assert runs() == before


def test_each_level_keeps_its_own_and_a_tenant_reads_personals(s, personal):
    mine = save(personal, text="## Mine\n")
    assert its(s)["own"] is False and started(s) == TEMPLATES["decision"].text
    one = shown(s, "personal:decision")
    assert (one["text"], one["read_only"], one["id"]) == (
        "## Mine\n", True, f"personal:{mine['id']}",
    )  # fmt: skip
    listed = ok(s.dispatch("docs.templates", level="personal"))["templates"]
    assert [(one["name"], one["own"]) for one in listed if one["own"]] == [
        ("personal:decision", True)
    ]
    for operation, params in (
        ("docs.template_save", {"text": "## Theirs\n"}),
        ("docs.template_reset", {}),
    ):
        e = refused(
            s.dispatch(operation, template="personal:decision", **params), "PERSONAL_READ_ONLY"
        )
        assert "personal" in e.hint
    save(s)
    assert shown(personal)["text"] == "## Mine\n"


def test_an_archived_tenant_shows_its_own_and_takes_no_change(s):
    save(s)
    s.close()
    tenant_command("tenant.archive", name="t")
    with inline_session(modules=MODULES) as archived:
        one = shown(archived)
        assert (one["text"], one["read_only"]) == (TEXT, True)
        refused(archived.dispatch("docs.template_save", template="decision", text="x"),
                "TENANT_ARCHIVED")  # fmt: skip


def test_a_template_that_no_kind_has_is_refused_with_the_names(s):
    for operation in ("docs.template_show", "docs.template_save", "docs.template_reset",
                      "docs.template_versions"):  # fmt: skip
        e = refused(s.dispatch(operation, template="decison"), "TEMPLATE_UNKNOWN")
        assert "Did you mean `decision`?" in e.hint


@pytest.fixture
def half(s, monkeypatch):
    """A template whose making was stopped before it had a text."""
    with monkeypatch.context() as patched:

        def stop(*args, **kwargs):
            raise KeyboardInterrupt

        patched.setattr(DocsCatalog, "add_template", stop)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("docs.template_save", template="decision", text=TEXT)


def test_a_template_whose_making_stopped_halfway_is_found_by_the_doctor(s, half, monkeypatch):
    save(s, template="note")
    assert ok(s.dispatch("docs.doctor"))["found"] == 0  # another process may be making it now
    monkeypatch.setattr("toft_docs.clock.now", lambda: datetime.now(UTC) + timedelta(hours=1))
    found = s.dispatch("docs.doctor")
    assert [(w.code, "--repair" in w.hint) for w in found.warnings] == [
        ("TEMPLATE_UNFINISHED", True)
    ]
    assert sorted(artifacts(s)) == [("decision template", "active"), ("note template", "active")]
    done = ok(s.dispatch("docs.doctor", repair=True))
    assert [one["outcome"] for one in done["repaired"]] == ["fixed"]
    assert artifacts(s) == [("note template", "active")]
    assert ok(s.dispatch("docs.doctor"))["found"] == 0


def test_a_template_whose_making_stopped_halfway_is_the_built_in_one_until_it_is_saved(s, half):
    assert its(s)["own"] is False
    done = save(s)
    assert done["version"] == 1 and started(s) == TEXT
    assert artifacts(s) == [("decision template", "active")]
