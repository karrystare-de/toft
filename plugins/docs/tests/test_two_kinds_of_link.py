"""A text that toft put a link of each kind into: a document's title in plain words that was made
one (`docs.link_mention`), and the task behind a line (`docs.make_task`). Both are kept in the same
way (`CarriedRow`), so each has to be told from the other wherever a text is written that was typed
before them, and whichever of the two is taken back first."""

from __future__ import annotations

from itertools import permutations

import pytest

import toft_docs
import toft_work
from toft.testing import inline_session

from .conftest import new, ok, refused, show

WORDS = "orders extract"
MENTION = f"[[Orders extract|{WORDS}]]"
TASK = " [[task:Ask about the orders extract|task]]"
# {m}: where the words are made a link; {t}: behind the line that becomes a task
APART = "# Plan\n\nSee the {m} here.\n\n- [ ] Ask about the orders extract{t}\n- [ ] Tell Ann\n"
IN_ONE_LINE = "# Plan\n\n- [ ] Ask about the {m}{t}\n- [ ] Tell Ann\n\nAll of it.\n"
KINDS = ("mention", "task")


@pytest.fixture
def s():
    with inline_session(modules=(toft_docs.MODULE, toft_work.MODULE)) as session:
        yield session


def with_links(text: str, *kinds: str) -> str:
    return text.format(
        m=MENTION if "mention" in kinds else WORDS, t=TASK if "task" in kinds else ""
    )


class Plan:
    """A document with `text`, and what toft put into it, by the kind of it."""

    def __init__(self, s, text: str) -> None:
        self.s, self.text = s, text
        self.of = new(s, "Orders extract", text="x\n")
        self.id = new(s, "Plan", text=with_links(text))
        self.runs: dict[str, str] = {}

    @property
    def now(self) -> str:
        return show(self.s, self.id)["text"]

    def put(self, kind: str) -> None:
        now = show(self.s, self.id)
        if kind == "task":
            line = now["text"][: now["text"].index("- [ ] Ask")].count("\n") + 1
            done = self.s.dispatch("docs.make_task", doc=self.id, line=line)
        else:
            at = self.text.index("{m}")
            done = self.s.dispatch(
                "docs.link_mention", doc=self.id, to=self.of, edit=now["edit"],
                start=at, end=at + len(WORDS),
            )  # fmt: skip
        self.runs[kind] = ok(done)["undo"]

    def undo(self, kind: str) -> dict:
        return ok(self.s.dispatch("docs.undo", run_id=self.runs.pop(kind)))

    def type(self, text: str, base: int) -> None:
        ok(self.s.dispatch("docs.draft", id=self.id, text=text, base=base))


FIRST_AND_LAST = [
    *((APART, made, undone) for made in permutations(KINDS) for undone in permutations(KINDS)),
    *((IN_ONE_LINE, made, made[::-1]) for made in permutations(KINDS)),
]


@pytest.mark.parametrize(("text", "made", "undone"), FIRST_AND_LAST)
def test_each_is_put_into_a_late_text_and_taken_back_by_itself(s, text, made, undone):
    plan = Plan(s, text)
    base = show(s, plan.id)["edit"]
    for kind in made:
        plan.put(kind)
    assert plan.now == with_links(text, *KINDS)
    # somebody typed on in the text of before both of them
    typed = f"{text}Typed on.\n"
    plan.type(with_links(typed), base)
    assert plan.now == with_links(typed, *KINDS)
    changes = ok(s.dispatch("docs.undoable"))["changes"]
    assert {one["run_id"]: one["operation"] for one in changes} == {
        plan.runs["mention"]: "docs.link_mention",
        plan.runs["task"]: "docs.make_task",
    }
    # and goes on in the text that has both, while they are taken back one by one
    seen = show(s, plan.id)["edit"]
    first, last = undone
    assert plan.undo(first)["removed"] == 1
    assert plan.now == with_links(typed, last)
    plan.type(with_links(f"{typed}More.\n", *KINDS), seen)
    assert plan.now == with_links(f"{typed}More.\n", last)
    assert plan.undo(last)["removed"] == 1
    assert plan.now == with_links(f"{typed}More.\n")
    assert ok(s.dispatch("work.list", status="all"))["tasks"] == []
    assert ok(s.dispatch("docs.undoable"))["changes"] == []


@pytest.mark.parametrize("made", permutations(KINDS), ids="-".join)
def test_the_task_goes_with_its_link_when_words_of_its_line_were_linked_too(s, made):
    """Whichever was first, and with something typed elsewhere: the line is still known, as it
    says the same words."""
    plan = Plan(s, IN_ONE_LINE)
    for kind in made:
        plan.put(kind)
    typed = f"{IN_ONE_LINE}Typed on.\n"
    plan.type(with_links(typed, *KINDS), show(s, plan.id)["edit"])
    assert plan.undo("task")["removed"] == 1
    assert plan.now == with_links(typed, "mention")


def test_a_mention_whose_line_and_another_were_changed_is_left_and_said(s):
    """Nobody can tell its line then. It comes off once the line is as it was."""
    plan = Plan(s, IN_ONE_LINE)
    plan.put("mention")
    plan.put("task")
    typed = f"{IN_ONE_LINE}Typed on.\n"
    plan.type(with_links(typed, *KINDS), show(s, plan.id)["edit"])
    refused(s.dispatch("docs.undo", run_id=plan.runs["mention"]), "CHANGED_SINCE")
    assert plan.now == with_links(typed, *KINDS)
    plan.undo("task")
    assert plan.undo("mention")["removed"] == 1
    assert plan.now == with_links(typed)


@pytest.mark.parametrize("undone", permutations(KINDS), ids="-".join)
def test_a_text_from_before_one_that_was_taken_back_gets_the_other_alone(s, undone):
    first, last = undone
    plan = Plan(s, IN_ONE_LINE)
    base = show(s, plan.id)["edit"]
    for kind in KINDS:
        plan.put(kind)
    plan.undo(first)
    plan.type(with_links(f"{IN_ONE_LINE}Typed on.\n"), base)
    assert plan.now == with_links(f"{IN_ONE_LINE}Typed on.\n", last)


@pytest.mark.parametrize("undone", permutations(KINDS), ids="-".join)
def test_a_document_that_is_renamed_since_keeps_neither_of_them(s, undone):
    """The new title is in the mention's link by then, which shows the words that were there."""
    plan = Plan(s, IN_ONE_LINE)
    for kind in KINDS:
        plan.put(kind)
    ok(s.dispatch("docs.rename", doc=plan.of, to="Orders load"))
    assert f"[[Orders load|{WORDS}]]{TASK}\n" in plan.now
    for kind in undone:
        assert plan.undo(kind)["removed"] == 1
    assert plan.now == with_links(IN_ONE_LINE)
