"""What a call is told of the task or the initiative it names, in each kind's own words, to the
letter: the core puts the sentences together (`toft.core.titled`)."""

from __future__ import annotations

from typing import Any

import pytest

from toft.contracts import ExecutionResult

from .conftest import new, refused, rows, start

DOCTOR = "toft work doctor"


def words(result: ExecutionResult, code: str) -> tuple[str, str | None]:
    error = refused(result, code)
    return error.message, error.hint


@pytest.mark.parametrize(
    ("make", "show", "code", "a", "called", "every", "find"),
    [
        (new, ("work.show", "task"), "TASK", "a task", "title",
         "toft work list (--status all for the done ones too).", "toft work list --title PART"),
        (start, ("work.initiative_show", "initiative"), "INITIATIVE", "an initiative", "name",
         "toft work initiatives (--archived for those put away too).",
         "toft work initiatives --name PART"),
    ],
    ids=["task", "initiative"],
)  # fmt: skip
def test_one_that_is_not_found_whole_is_told_in_its_own_words(
    s, make: Any, show, code, a, called, every, find
):
    (operation, param), noun = show, a.split(" ")[1]

    def shown(given: str) -> ExecutionResult:
        return s.dispatch(operation, **{param: given})

    lost, bare = make(s, "Lost"), make(s, "Bare")
    other, one = (start, "an initiative") if make is new else (new, "a task")
    other_id, type_ = other(s, "Another"), one.split(" ")[1]
    assert words(shown("Lots"), f"{code}_NOT_FOUND") == (
        f"no {noun} has that {called} or id", f"Did you mean `Lost`? List them: {every}",
    )  # fmt: skip
    assert words(shown(other_id), f"NOT_{a.upper().replace(' ', '_')}") == (
        f"that id is a {type_}'s, not {a}'s", f"Find the {noun}: {find}",
    )  # fmt: skip
    rows("DELETE FROM artifacts WHERE id = ?", lost, module="artifacts")
    assert words(shown(lost), f"{code}_UNREGISTERED") == (
        f"that {noun} is here, but toft's artifacts lost it, and its {called} with it",
        f"Bring it back into the lists: {DOCTOR} --repair",
    )
    rows(f"DELETE FROM {param}s WHERE id = ?", bare)
    assert words(shown("Bare"), f"{code}_UNFINISHED") == (
        f"that {noun} has only its {called}: a change to it stopped halfway",
        f"Put it right: {DOCTOR} --repair ({DOCTOR} says first what it does).",
    )


@pytest.mark.parametrize(
    ("operation", "given", "example"),
    [
        ("work.create", {"title": ""}, 'toft work create "Reply to the DBA"'),
        ("work.initiative_create", {"name": "", "goal": "Paid"},
         'toft work initiative-create "Migrate billing" --goal "Every invoice comes from it"'),
    ],
    ids=["task", "initiative"],
)  # fmt: skip
def test_a_title_that_can_t_be_one_is_told_with_a_good_one(s, operation, given, example):
    error, param = refused(s.dispatch(operation, **given), "INVALID_PARAMS"), next(iter(given))
    assert (error.param, error.hint) == (param, f"Pass a short one: {example}")


def test_a_run_with_no_change_is_told_what_can_be_undone(s):
    new(s, "Pay it")
    assert words(
        s.dispatch("work.undo", run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV"), "CHANGE_NOT_FOUND"
    ) == (
        "no change to undo by that run here",
        "The last 100 changes made to tasks and initiatives can be undone, each once and for an "
        "hour. A link's or a tag's is undone with toft artifacts undo RUN_ID.",
    )
