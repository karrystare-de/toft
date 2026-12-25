"""The open questions of a design, and what is said of them and of its review checklist when it is
moved ahead with them: a move is made all the same."""

from __future__ import annotations

import pytest

from toft.contracts import Status
from toft_docs.questions import questions_in

from .conftest import new, ok, refused, rows, show

QUESTIONS = """# Orders extract

- [ ] A line of its own, not under the questions

## Open questions

- [ ] Who owns the vault entry?
- [x] Which slot?
- [ ] Do late rows change the total?

  They came twice in May:

  - on the 3rd
  - [ ] Ask Ana about the 9th
- a plain point

### For later

1. [ ] Is a year of history enough?

## Risks

- [ ] A risk that is no question
"""


def asked(text: str) -> list[tuple[int, str, str]]:
    return [(one.line, one.text, one.more) for one in questions_in(text)]


def test_an_open_question_is_an_unticked_line_under_that_heading():
    assert asked(QUESTIONS) == [
        (7, "Who owns the vault entry?", ""),
        (9, "Do late rows change the total?", "They came twice in May:\n\n- on the 3rd"),
        (14, "Ask Ana about the 9th", ""),
        (19, "Is a year of history enough?", ""),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "## Open questions\n",
        "- [ ] Who?\n",  # under no heading
        "## Questions\n\n- [ ] Who?\n",
        "## Open questions\n\n- [x] Who?\n",
        "## Open questions\n\n```\n- [ ] Who?\n```\n",
        "## Open questions\n\n- [ ]\n",
    ],
)
def test_where_nothing_is_open_there_is_none(text):
    assert asked(text) == []


@pytest.mark.parametrize(
    "heading", ["# Open questions", "#### OPEN  questions:", "Open questions\n==="]
)
def test_the_heading_may_stand_at_any_level_and_in_any_case(heading):
    assert asked(f"{heading}\n\n- [ ] Who?\n")[0][1:] == ("Who?", "")


def test_each_heading_of_that_name_counts_and_the_same_line_twice_is_one_question():
    twice = "## Open questions\n\n- [ ] Who?\n- [ ] Who?\n\n## Notes\n\n"
    text = twice + "## Open questions\n\n- [ ] When?\n"
    assert [one[1] for one in asked(text)] == ["Who?", "When?"]


def test_a_long_text_is_read_in_a_time_that_grows_with_its_length():
    text = "## Open questions\n\n" + "".join(f"- [ ] Is it {n}?\n" for n in range(5_000))
    assert len(asked(text)) == 5_000


# -- moving a design ahead ---------------------------------------------------------------------


@pytest.fixture
def design(s) -> str:
    return new(s, "Orders extract", QUESTIONS, kind="design")


def tick_all(s, doc: str) -> None:
    for one in ok(s.dispatch("docs.design_show", doc=doc))["checklist"]:
        ok(s.dispatch("docs.design_tick", doc=doc, line=one["line"]))


BY = {
    "artifacts": lambda s, doc, to: s.dispatch("artifacts.set_stage", id=doc, stage=to),
    "docs": lambda s, doc, to: s.dispatch("docs.set_fields", doc=doc, fields={"stage": to}),
}


@pytest.mark.parametrize("by", BY)
def test_a_design_moves_ahead_and_the_warnings_name_what_is_open(s, design, by):
    result = BY[by](s, design, "building")
    assert result.status is Status.SUCCESS
    assert show(s, design)["fields"]["stage"] == "building"
    questions, checklist = result.warnings
    assert (questions.code, checklist.code) == ("QUESTIONS_OPEN", "CHECKLIST_OPEN")
    assert questions.message.startswith("4 open questions: ")
    assert "Who owns the vault entry?" in questions.message and "1 more" in questions.message
    first = ok(s.dispatch("docs.design_show", doc=design))["checklist"][0]
    assert first["text"] in checklist.message
    assert design in questions.hint and design in checklist.hint
    # neither what the owner asked nor what they wrote stands in run history
    kept = str(rows("SELECT * FROM runs", module="runs")) + str(rows("SELECT * FROM sqlite_master"))
    assert "QUESTIONS_OPEN" in kept and "vault entry" not in kept


@pytest.mark.parametrize("by", BY)
def test_with_all_of_it_done_a_move_warns_of_nothing(s, by):
    doc = new(s, "Done", "## Open questions\n\n- [x] Who?\n", kind="design")
    tick_all(s, doc)
    result = BY[by](s, doc, "in_use")
    assert result.status is Status.SUCCESS and result.warnings == ()


def test_the_questions_are_those_of_the_draft_when_there_is_one(s, design):
    edit = show(s, design)["edit"]
    text = "## Open questions\n\n- [ ] Only this one?\n"
    ok(s.dispatch("docs.draft", id=design, text=text, base=edit))
    questions = s.dispatch("artifacts.set_stage", id=design, stage="building").warnings[0]
    assert questions.message == "1 open question: “Only this one?”"
    assert ok(s.dispatch("docs.design_show", doc=design))["questions"] == [
        {"line": 3, "text": "Only this one?"}
    ]


def test_a_move_back_and_an_idea_warn_of_nothing(s, design):
    s.dispatch("artifacts.set_stage", id=design, stage="building")
    assert s.dispatch("artifacts.set_stage", id=design, stage="captured").warnings == ()
    idea = new(s, "Reload at night", QUESTIONS, kind="idea")
    assert s.dispatch("artifacts.set_stage", id=idea, stage="building").warnings == ()


def test_only_an_idea_and_a_design_have_a_stage(s):
    note = new(s, "Groceries")
    e = refused(s.dispatch("artifacts.set_stage", id=note, stage="building"), "NO_STAGE")
    assert "document (idea, design)" in e.hint and "project" in e.hint


def test_a_long_question_is_named_by_its_start(s):
    doc = new(s, "Long", f"## Open questions\n\n- [ ] {'why ' * 200}?\n", kind="design")
    (first, _) = s.dispatch("artifacts.set_stage", id=doc, stage="building").warnings
    assert len(first.message) < 200 and "…" in first.message
    assert "why why" not in str(rows("SELECT * FROM runs", module="runs"))


def test_one_made_halfway_and_a_personal_one_are_told_of_too(s, personal):
    doc = new(personal, "Mine", QUESTIONS, kind="design")
    said = ok(s.dispatch("artifacts.unfinished", id=f"personal:{doc}"))["unfinished"]
    assert [one["code"] for one in said] == ["QUESTIONS_OPEN", "CHECKLIST_OPEN"]
    assert f"personal:{doc}" in said[1]["hint"]
