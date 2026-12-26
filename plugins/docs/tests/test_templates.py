"""The templates of a new document: a kind's own, and the five of a design."""

from __future__ import annotations

import pytest

from toft.core.markdown import outline_of
from toft_docs.design_templates import DESIGNS, QUESTIONS, SECTIONS
from toft_docs.kinds import KINDS
from toft_docs.templates import TEMPLATES

from .conftest import TEXT, new, ok, refused, rows, runs, show, titles

NAMES = ["system", "data pipeline", "api", "data model", "decision record"]
FENCE = "```mermaid\n"
DRAWN = {  # what a diagram's kind is written as, in Mermaid
    "context": "flowchart ", "component": "flowchart ", "data flow": "flowchart ",
    "sequence": "sequenceDiagram", "ER": "erDiagram", "state": "stateDiagram-v2",
}  # fmt: skip


def headings(text: str, level: int = 2) -> list[str]:
    return [one.title for one in outline_of(text).headings if one.level == level]


def test_a_design_has_five_templates_and_every_other_kind_its_own(s):
    told = ok(s.dispatch("docs.templates"))["templates"]
    assert [one["name"] for one in told if one["kind"] == "design"] == NAMES
    others = [one for one in told if one["kind"] != "design"]
    assert [one["name"] for one in others] == [one["kind"] for one in others]  # a kind's own
    assert {one["kind"] for one in told} == set(KINDS)
    assert len({one["name"] for one in told}) == len(told)  # so a name says which it is
    assert all(one["text"] == KINDS[one["kind"]].template for one in others)


def test_a_designs_sections_are_the_designs_whatever_its_template():
    assert SECTIONS == (
        "Context", "Goals and non-goals", "Options", "Decision", "Interfaces and contracts",
        "Diagrams", "Risks and failure modes", "Open questions",
    )  # fmt: skip
    for template in DESIGNS:
        said = headings(template.text)
        assert [one for one in said if one in SECTIONS] == list(SECTIONS), template.name
        assert said == [one.title for one in template.sections]
        assert all(one.about for one in template.sections)
    assert KINDS["design"].sections == SECTIONS  # a design's kind has the system's
    assert KINDS["design"].template == DESIGNS[0].text
    assert SECTIONS[-1] == QUESTIONS and QUESTIONS in KINDS["daily log"].sections


@pytest.mark.parametrize("template", DESIGNS, ids=NAMES)
def test_a_designs_template_starts_its_options_table_and_each_diagram(template):
    options = template.text.split("## Options\n")[1].split("\n## ")[0]
    header, dashes, *criteria = [line for line in options.splitlines() if line]
    assert header.count("|") == 4 and set(dashes) <= set("|- ") and len(criteria) >= 3
    drawn = template.text.split("## Diagrams\n")[1].split("\n## ")[0]
    assert drawn.count(FENCE) == len(template.diagrams)
    assert headings(drawn, 3) == [f"{one[0].upper()}{one[1:]}" for one in template.diagrams]
    for name, text in zip(template.diagrams, drawn.split(FENCE)[1:], strict=True):
        assert text.startswith(DRAWN[name])
    assert "- [ ]" not in template.text  # an unticked line of a design is an open question


@pytest.mark.parametrize("template", DESIGNS, ids=NAMES)
def test_a_designs_template_has_a_review_checklist_of_its_own(template):
    topics = [topic for topic, _ in template.checklist]
    assert topics and len(set(topics)) == len(topics)
    assert all(lines and len(set(lines)) == len(lines) for _, lines in template.checklist)
    assert sum(one.checklist == template.checklist for one in DESIGNS) == 1


@pytest.mark.parametrize("name", NAMES)
def test_a_new_design_starts_from_the_template_it_names(s, name):
    made = ok(s.dispatch("docs.new", title=f"By {name}", template=name))
    assert (made["kind"], made["template"]) == ("design", name)
    shown = show(s, made["id"])
    assert (shown["kind"], shown["fields"]) == ("design", {"stage": "captured"})
    assert shown["text"] == TEMPLATES[name].text
    kept = rows("SELECT template, baseline FROM designs WHERE document_id = ?", made["id"])
    assert kept == [(name, None)]


@pytest.mark.parametrize("typed", ["Data-Pipeline", "data_pipeline", " DATA  pipeline "])
def test_a_template_may_be_typed_as_a_word(s, typed):
    assert ok(s.dispatch("docs.new", title="X", template=typed))["template"] == "data pipeline"


def test_a_design_made_by_its_kind_alone_has_the_systems(s):
    made = ok(s.dispatch("docs.new", title="X", kind="design"))
    assert made["template"] == "system"
    assert ok(s.dispatch("docs.new", title="Y", kind="idea"))["template"] == "idea"
    assert ok(s.dispatch("docs.new", title="Z"))["template"] == "note"
    mine = ok(s.dispatch("docs.new", title="W", template="api", text=TEXT))
    assert show(s, mine["id"])["text"] == TEXT and mine["template"] == "api"


def test_a_template_no_document_has_is_refused_with_the_names(s):
    e = refused(s.dispatch("docs.new", title="X", template="pipelin"), "TEMPLATE_UNKNOWN")
    assert "Did you mean `data pipeline`?" in e.hint and "decision record" in e.hint
    e = refused(s.dispatch("docs.new", title="X", template="design"), "TEMPLATE_UNKNOWN")
    assert e.hint == (
        "A design has 5 templates. Name one of them: system, data pipeline, api, data model, "
        "decision record."
    )
    e = refused(s.dispatch("docs.new", title="X", template="api", kind="idea"), "INVALID_PARAMS")
    assert "design" in e.hint
    assert titles(s.dispatch("docs.list")) == []
    assert "artifacts.register" not in [op for op, _ in runs()]


def test_an_untouched_template_of_a_design_becomes_the_new_kinds(s):
    id_ = ok(s.dispatch("docs.new", title="X", template="data model"))["id"]
    ok(s.dispatch("docs.set_kind", doc=id_, kind="idea"))
    assert show(s, id_)["text"] == KINDS["idea"].template
    ok(s.dispatch("docs.set_kind", doc=id_, kind="design"))
    assert show(s, id_)["text"] == TEMPLATES["data model"].text  # which it was made of
    other = new(s, "Y", text=None)
    ok(s.dispatch("docs.set_kind", doc=other, kind="design"))
    assert show(s, other)["text"] == TEMPLATES["system"].text


def test_an_untouched_design_of_before_there_were_templates_becomes_the_new_kinds_too(s):
    sections = ("Context", "Goals and non-goals", "Options", "Decision", "Interfaces and contracts",
                "Diagrams", "Risks and failure modes", "Open questions")  # fmt: skip
    earlier = "\n\n".join(f"## {one}" for one in sections) + "\n"
    id_ = new(s, "X", text=earlier, kind="design")
    ok(s.dispatch("docs.set_kind", doc=id_, kind="idea"))
    assert show(s, id_)["text"] == KINDS["idea"].template
    written = new(s, "Y", text=earlier.replace("Context\n", "Context\n\nMine.\n"), kind="design")
    note = new(s, "Z", text=earlier)
    for one in (written, note):
        was = show(s, one)["text"]
        ok(s.dispatch("docs.set_kind", doc=one, kind="idea"))
        assert show(s, one)["text"] == was
