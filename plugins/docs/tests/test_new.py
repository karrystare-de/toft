"""Making a document: a title is enough, each kind starts from its template, the text is kept as it
was given, and a creation that dies half way is finished by the next one."""

from __future__ import annotations

import pytest

from toft_docs import making
from toft_docs.kinds import KINDS, NOTE

from .conftest import TEXT, new, ok, refused, rows, runs, show, titles


def test_a_title_alone_makes_a_note_from_the_note_template(s):
    result = s.dispatch("docs.new", title="  Kafka naming ")
    made = ok(result)
    assert (made["title"], made["kind"], made["version"]) == ("Kafka naming", "note", 1)
    assert result.artifacts == (made["id"],)
    artifact = ok(s.dispatch("artifacts.get", id=made["id"]))
    assert (artifact["type"], artifact["module"], artifact["kind"]) == ("document", "docs", "note")
    # the text is the first version's row, for any SQLite tool to read (ADR 0003)
    kept = rows("SELECT document_id, version, name, text FROM versions")
    assert kept == [(made["id"], 1, None, KINDS[NOTE].template)]
    assert "## " in KINDS[NOTE].template
    shown = show(s, "Kafka naming")
    assert shown["text"] == KINDS[NOTE].template and shown["draft"] is False


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_starts_from_its_templates_sections_and_has_its_fields(s, kind):
    made = ok(s.dispatch("docs.new", title=f"A {kind}", kind=kind))
    shown = show(s, made["id"])
    assert shown["kind"] == kind and shown["text"] == KINDS[kind].template
    headings = [line for line in shown["text"].splitlines() if line.startswith("## ")]
    assert headings == [f"## {section}" for section in KINDS[kind].sections] and headings
    fields = {"decision": {"status": "proposed"}, "idea": {"stage": "captured"}}
    fields["design"] = fields["idea"]
    assert shown["fields"] == fields.get(kind, {})


def test_the_kinds_are_the_designs():
    assert list(KINDS) == [
        "note", "daily log", "concept", "article", "idea", "problem", "research", "design",
        "decision", "pattern", "runbook", "case study", "meeting notes", "reference", "snippet",
        "review",
    ]  # fmt: skip


@pytest.mark.parametrize("typed", ["Daily-Log", "daily_log", " DAILY  LOG "])
def test_a_kind_may_be_typed_as_a_word(s, typed):
    assert ok(s.dispatch("docs.new", title="Mon", kind=typed))["kind"] == "daily log"


def test_an_unknown_kind_is_refused_with_the_kinds_and_the_closest(s):
    e = refused(s.dispatch("docs.new", title="X", kind="desicion"), "KIND_UNKNOWN")
    assert "Did you mean `decision`?" in e.hint
    assert all(kind in e.hint for kind in KINDS)
    assert titles(s.dispatch("docs.list")) == []  # nothing was made


def test_a_title_is_one_active_documents_in_any_case(s):
    first = new(s, "Orders load")
    e = refused(s.dispatch("docs.new", title="ORDERS load"), "DOCUMENT_EXISTS")
    assert first in e.hint
    ok(s.dispatch("docs.archive", doc=first))
    assert new(s, "Orders load") != first  # an archived one frees its title


@pytest.mark.parametrize("title", ["", " \t ", "two\nlines", "x" * 201, "@last"])
def test_a_title_no_document_can_have_is_refused_before_anything_is_made(s, title):
    refused(s.dispatch("docs.new", title=title), "INVALID_PARAMS")
    assert not [op for op, _ in runs() if op == "artifacts.register"]


@pytest.mark.parametrize(
    "asked",
    [
        {"title": "orders LOAD"},
        {"title": "@last"},
        {"title": "personal:x"},
        {"title": "two\nlines"},
        {"title": "x", "kind": "desicion"},
        {"title": "x", "text": "a\ud800b"},
        {"title": "x", "text": "x" * 10_000_001},
        {"title": "x", "tags": ["a//b"]},
        {"title": "x", "description": "x" * 2001},
        {"title": "prod password=Hunter2-Zx91!"},
    ],
)
def test_a_dry_run_refuses_what_the_call_does_and_makes_nothing(s, asked):
    new(s, "Orders load")
    dry = s.dispatch("docs.new", dry_run=True, **asked)
    real = s.dispatch("docs.new", **asked)
    assert [(e.code, e.message) for e in dry.errors] == [(e.code, e.message) for e in real.errors]
    assert real.errors and titles(s.dispatch("docs.list")) == ["Orders load"]


def test_a_dry_run_says_what_the_document_would_be(s):
    said = ok(s.dispatch("docs.new", title=" Kafka ", text="ñ\n", dry_run=True))
    about = {"title": "Kafka", "kind": "note", "template": "note", "bytes": 3}
    assert said == {**about, "dry_run": True}
    assert titles(s.dispatch("docs.list")) == []
    assert ok(s.dispatch("artifacts.find", type="document"))["artifacts"] == []


def test_a_title_that_holds_a_secret_is_refused_and_not_repeated(s, tmp_path):
    title = "prod password=Hunter2-Zx91!"
    id_ = new(s, "Plain")
    file = tmp_path / f"{title}.md"
    file.write_text("x", encoding="utf-8")
    calls = (
        ("docs.new", {"title": title}),
        ("docs.add", {"file": str(file)}),
        ("docs.rename", {"doc": id_, "to": title}),
    )
    for operation, params in calls:
        e = refused(s.dispatch(operation, **params), "SECRET_IN_TEXT")
        assert "Hunter2" not in f"{e.message} {e.hint}"
        assert e.message.startswith("the title looks like it holds a secret")
    e = refused(s.dispatch("docs.new", title="x", description=title), "SECRET_IN_TEXT")
    assert e.message.startswith("`description` looks like")


def test_tags_and_a_description_are_the_artifacts(s):
    id_ = new(s, tags=["oracle/scn", "Extract"], description="How to read only what changed")
    shown = show(s, id_)
    assert shown["tags"] == ["oracle/scn", "Extract"]
    assert shown["description"] == "How to read only what changed"
    assert shown["text"] == TEXT


def in_the_inbox(s) -> list[str]:
    found = s.dispatch("artifacts.find", unsorted=True, status="all")
    return sorted(one["name"] for one in ok(found)["artifacts"])


def test_one_may_be_made_waiting_in_the_inbox(s, maker):
    new(s, "Sorted")
    ok(maker("docs.new", title="Call Anna", unsorted=True))
    assert in_the_inbox(s) == ["Call Anna"]


def test_a_title_that_is_there_may_get_a_number_instead_of_a_refusal(s, maker):
    asked = {"title": "Call Anna", "text": "", "numbered": True, "unsorted": True}
    made = [ok(maker("docs.new", **asked))["title"] for _ in range(3)]
    assert made == ["Call Anna", "Call Anna (2)", "Call Anna (3)"]
    again = ok(maker("docs.new", **{**asked, "title": "call anna (2)"}))
    assert again["title"] == "call anna (4)"
    new(s, "Plan (2026)")
    assert ok(maker("docs.new", **{**asked, "title": "Plan (2026)"}))["title"] == (
        "Plan (2026) (2)"
    )
    long = "x" * 200
    new(s, long)
    assert ok(maker("docs.new", **{**asked, "title": long}))["title"] == "x" * 196 + " (2)"
    refused(s.dispatch("docs.new", title="Call Anna"), "DOCUMENT_EXISTS")


@pytest.mark.parametrize("begun", ["by us", "by them"])
def test_one_that_another_window_finished_first_is_as_that_one_made_it(s, monkeypatch, begun):
    """Both windows make the same title. The kind, the links and the rest are not those of this
    call, which is refused; and a link that both ask for stays, as it is the other one's."""
    ok(s.dispatch("work.initiative_create", name="Billing", goal="x"))
    new(s, "Why")
    theirs = {"title": "Late orders", "text": "theirs\n", "kind": "decision", "tags": ["ops"]}
    theirs |= {"derived_from": "Why"} if begun == "by them" else {}
    ours = {"title": "Late orders", "text": "ours\n", "kind": "idea", "tags": ["mine"],
            "description": "Mine", "initiative": "Billing", "derived_from": "Why"}  # fmt: skip
    real, held = making.add_text, []

    def slow(*args):
        held.append(args)
        raise SystemExit

    def theirs_first(*args):
        monkeypatch.setattr(making, "add_text", real)
        assert real(*held[0]) if held else ok(s.dispatch("docs.new", **theirs))
        return real(*args)

    if begun == "by them":
        monkeypatch.setattr(making, "add_text", slow)
        with pytest.raises(SystemExit):
            s.dispatch("docs.new", **theirs)
    monkeypatch.setattr(making, "add_text", theirs_first)
    refused(s.dispatch("docs.new", **ours), "DOCUMENT_EXISTS")
    shown = show(s, "Late orders")
    links = [one["type"] for one in ok(s.dispatch("artifacts.related", id=shown["id"]))["links"]]
    its = ["derived_from"] if begun == "by them" else []
    assert (shown["text"], shown["kind"], links) == ("theirs\n", "decision", its)
    if begun == "by them":
        assert (shown["tags"], shown["description"]) == (["ops"], None)


@pytest.mark.parametrize("its", [{}, {"initiative": "Billing"}], ids=["alone", "in an initiative"])
def test_one_that_was_made_halfway_is_finished_where_it_was_to_wait(s, maker, monkeypatch, its):
    """The first call was killed after the title was registered: before it was given a text. What
    belongs to an initiative waits nowhere."""
    ok(s.dispatch("work.initiative_create", name="Billing", goal="x"))
    s.dispatch("docs.new", title="other")
    with monkeypatch.context() as patch:
        patch.setattr("toft_docs.making.add_text", lambda *_: (_ for _ in ()).throw(SystemExit))
        with pytest.raises(SystemExit):
            s.dispatch("docs.new", title="Call Anna", tags=["phone"])
    asked = {"title": "Call Anna", "text": "now", "tags": ["today"], **its}
    done = ok(maker("docs.new", **asked, unsorted=True, numbered=True))
    shown = show(s, done["id"])
    assert (done["title"], shown["text"]) == ("Call Anna", "now")
    assert sorted(shown["tags"]) == ["phone", "today"]  # those that it had stay
    assert in_the_inbox(s) == ([] if its else ["Call Anna"])
