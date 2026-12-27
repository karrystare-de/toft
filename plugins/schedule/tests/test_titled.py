"""What a call is told of the entry it names, to the letter: the core puts the sentences together
(`toft.core.titled`)."""

from __future__ import annotations

from toft.contracts import ExecutionResult

from .conftest import new, refused, rows

DOCTOR = "toft schedule doctor"


def words(result: ExecutionResult, code: str) -> tuple[str, str | None]:
    error = refused(result, code)
    return error.message, error.hint


def test_one_that_is_not_found_whole_is_told_in_its_own_words(s):
    def shown(given: str) -> ExecutionResult:
        return s.dispatch("schedule.show", entry=given)

    lost, bare = new(s, "Lost"), new(s, "Bare")
    assert words(shown("Lots"), "ENTRY_NOT_FOUND") == (
        "no entry has that title or id",
        "Did you mean `Lost`? List them: toft schedule list month",
    )
    rows("UPDATE artifacts SET type = 'task' WHERE id = ?", bare, module="artifacts")
    assert words(shown(bare), "NOT_AN_ENTRY") == (
        "that id is a task's, not an entry's",
        "Find the entry: toft schedule list --title PART",
    )
    rows("UPDATE artifacts SET type = 'schedule_entry' WHERE id = ?", bare, module="artifacts")
    rows("DELETE FROM artifacts WHERE id = ?", lost, module="artifacts")
    assert words(shown(lost), "ENTRY_UNREGISTERED") == (
        "that entry is here, but toft's artifacts lost it, and its title with it",
        f"Bring it back into the lists: {DOCTOR} --repair",
    )
    rows("DELETE FROM entries WHERE id = ?", bare)
    assert words(shown("Bare"), "ENTRY_UNFINISHED") == (
        "that entry has only its title: a change to it stopped halfway",
        f"Put it right: {DOCTOR} --repair ({DOCTOR} says first what it does).",
    )


def test_a_title_that_can_t_be_one_is_told_with_a_good_one(s):
    error = refused(s.dispatch("schedule.create", title="", day="fri"), "INVALID_PARAMS")
    assert (error.param, error.hint) == (
        "title",
        'Pass a short one: toft schedule create "Grants review" --day fri --at 14:30 '
        '--length "45 min"',
    )


def test_a_run_with_no_change_is_told_what_can_be_undone(s):
    new(s, "Meet")
    result = s.dispatch("schedule.undo", run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV")
    assert words(result, "CHANGE_NOT_FOUND") == (
        "no change to undo by that run here",
        "The last 100 changes made to the schedule can be undone, each once and for an hour. A "
        "link's or a tag's is undone with toft artifacts undo RUN_ID.",
    )
