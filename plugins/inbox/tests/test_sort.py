"""`inbox.list`, `inbox.sort`, `inbox.delete`, and one Undo for each: what was captured gets a place
and leaves the Inbox, and comes back whole."""

from __future__ import annotations

import pytest

from toft.dispatch import HandlerContext

from .conftest import capture, ok, refused, rows, show, undo, waiting, warned


def listed(s):
    return {one["name"]: one for one in ok(s.dispatch("inbox.list"))["captures"]}


def sort(s, *captures, **params):
    return ok(s.dispatch("inbox.sort", captures=list(captures), **params))


def picture(s):
    """Everything there is of each artifact, for a before and after."""
    found = ok(s.dispatch("artifacts.find", status="all", wide=True))["artifacts"]
    names = ("id", "name", "kind", "status", "stage", "tags", "links", "updated_at")
    return {one["id"]: {n: one[n] for n in names} for one in found}


@pytest.fixture
def initiative(s):
    return ok(s.dispatch("work.initiative_create", name="Oracle move", goal="Off 11g"))["id"]


# --- what waits ---


def test_only_what_waits_is_listed_the_last_captured_first(s):
    ok(s.dispatch("docs.new", title="Not captured", text="x"))
    ok(s.dispatch("work.add", line="Nor this"))
    capture(s, "First")
    capture(s, "Second !low fri", kind="task")
    capture(s, "Third #a #b", kind="idea")
    found = ok(s.dispatch("inbox.list"))["captures"]
    assert [(one["name"], one["kind"]) for one in found] == [
        ("Third", "idea"), ("Second", "task"), ("First", "note"),
    ]  # fmt: skip
    assert found[0]["tags"] == "a, b" and found[1]["due"] == "2026-12-25"


def test_an_empty_inbox_and_a_list_leave_no_run(s):
    assert ok(s.dispatch("inbox.list"))["captures"] == []
    capture(s, "First")
    before = rows("runs", "SELECT count(*) FROM runs")
    ok(s.dispatch("inbox.list"))
    ok(s.dispatch("inbox.undoable"))
    assert rows("runs", "SELECT count(*) FROM runs") == before


@pytest.mark.parametrize(
    ("text", "kind", "suggested"),
    [
        ("https://a.example/x", None, "reference"),
        ("Call Anna about the lock", "note", "task"),
        ("Anna is back fri", "note", "task"),
        ("How to drop a slot", "note", "runbook"),
        ("We decided to keep 18", "note", "decision"),
        ("What if it ran by SCN", "note", "idea"),
        ("Load failed with ORA-01555", "note", "problem"),
        ("Does Postgres keep WAL?", "note", "research"),
        ("Bo sits on floor 3", "note", None),
        ("Clear the slot", "task", "task"),
    ],
)
def test_a_suggestion_says_what_and_why(s, text, kind, suggested):
    capture(s, text, kind=kind)
    ((_, one),) = listed(s).items()
    assert one["suggested"] == suggested and bool(one["why"]) == (suggested is not None)


def test_an_initiative_the_title_names_is_suggested(s, initiative):
    capture(s, "Ask about the Oracle move")
    capture(s, "Ask about the oracle moves")
    found = listed(s)
    assert found["Ask about the Oracle move"]["initiative"] == "Oracle move"
    assert found["Ask about the oracle moves"]["initiative"] is None


# --- filing ---


def test_filing_clears_the_flag_and_changes_the_kind(s):
    made = capture(s, "Load failed")
    done = sort(s, made["id"], as_="problem")
    assert (done["changed"], done["left"]) == (1, 0)
    assert waiting(s) == [] and show(s, made["id"])["kind"] == "problem"
    undo(s, done)
    assert waiting(s) == ["Load failed"] and show(s, made["id"])["kind"] == "note"


def test_a_capture_may_be_named_by_its_title_and_filed_as_it_is(s):
    capture(s, "Load failed")
    done = sort(s, "load failed")
    assert done["captures"][0]["now"] == "note" and waiting(s) == []


def test_a_note_filed_as_a_task_goes_along_whole(s, clock, initiative):
    about = ok(s.dispatch("docs.new", title="Orders load", text="x"))["id"]
    note = capture(s, "Call Anna mon !high #oracle\nAs [[Orders load]] says", about=about)
    clock.later(days=8)  # its day was said on the Monday it was captured
    before = picture(s)
    done = sort(s, note["id"], as_="task", initiative="oracle move")
    (task,) = ok(s.dispatch("work.list"))["tasks"]
    shown = ok(s.dispatch("work.show", task=task["id"]))
    assert (shown["title"], shown["due"], shown["priority"]) == ("Call Anna", "2026-12-28", "high")
    assert shown["description"] == "As [[Orders load]] says" and shown["tags"] == ["oracle"]
    links = [one["type"] for one in shown["links"] if one["id"] == about]
    assert links == ["related_to"]  # the owner's; the one of its text stays with the note
    assert initiative in str(shown)
    assert waiting(s) == [] and show(s, note["id"])["status"] == "trashed"
    undo(s, done)
    assert picture(s) == before
    assert ok(s.dispatch("work.list"))["tasks"] == [] and waiting(s) == ["Call Anna mon !high"]


def test_every_step_back_and_the_capture_before_it_too(s):
    made = capture(s, "Load failed")
    done = sort(s, made["id"], as_="problem")
    undo(s, done)
    undo(s, made)
    assert waiting(s) == [] and show(s, made["id"])["status"] == "trashed"


def test_a_task_and_a_file_stay_what_they_are(s, tmp_path):
    task = capture(s, "Call Anna", kind="task")
    file = tmp_path / "a.txt"
    file.write_text("a", encoding="utf-8")
    kept = capture(s, file=str(file))
    for id_ in (task["id"], kept["id"]):
        refused(s.dispatch("inbox.sort", captures=[id_], as_="problem"), "CAPTURE_LEFT")
    assert len(waiting(s)) == 2
    done = sort(s, task["id"], kept["id"])
    assert [one["now"] for one in done["captures"]] == ["task", "file"] and waiting(s) == []
    undo(s, done)
    assert len(waiting(s)) == 2


def test_filing_by_suggestion_leaves_what_has_none(s, initiative):
    capture(s, "Bo sits on floor 3")
    capture(s, "Call Anna about the Oracle move")
    capture(s, "https://a.example/x")
    ids = [one["id"] for one in listed(s).values()]
    done = warned(s.dispatch("inbox.sort", captures=ids, suggested=True), "CAPTURES_LEFT")
    assert (done["changed"], done["left"]) == (2, 1)
    assert waiting(s) == ["Bo sits on floor 3"]
    (task,) = ok(s.dispatch("work.list"))["tasks"]
    assert initiative in str(ok(s.dispatch("work.show", task=task["id"])))


def test_an_initiative_for_them_all_goes_with_the_kind_suggested_for_each(s, initiative):
    capture(s, "Bo sits on floor 3")
    capture(s, "Call Anna about the lock")
    ids = [one["id"] for one in listed(s).values()]
    given = {"captures": ids, "initiative": "Oracle move"}
    said = ok(s.dispatch("inbox.sort", **given, suggested=True, dry_run=True))
    assert [(one["now"], one["initiative"]) for one in said["captures"]] == [
        ("task", "Oracle move"), ("note", "Oracle move"),
    ]  # fmt: skip
    refused(s.dispatch("inbox.sort", **given, suggested=True, as_="task"), "INVALID_PARAMS")


@pytest.mark.parametrize("operation", ["inbox.sort", "inbox.delete"])
def test_a_dry_run_says_what_would_change_and_changes_nothing(s, operation):
    ids = [capture(s, f"Load {n} failed", kind=k)["id"] for n, k in enumerate(["note", "task"])]
    before, runs = picture(s), rows("inbox", "SELECT * FROM changes")
    said = ok(s.dispatch(operation, captures=ids, dry_run=True))
    assert said["dry_run"] and said["changed"] == 2 and "undo" not in said
    assert picture(s) == before and rows("inbox", "SELECT * FROM changes") == runs


def test_forty_are_one_change_with_one_undo(s):
    ids = [capture(s, f"Load {n}", kind="task" if n % 4 == 0 else "note")["id"] for n in range(40)]
    before = picture(s)
    done = sort(s, *ids)
    assert done["changed"] == 40 and waiting(s) == []
    undo(s, done)
    assert picture(s) == before and len(waiting(s)) == 40


def test_deleting_puts_a_note_and_a_file_in_the_trash_and_drops_a_task(s, tmp_path):
    file = tmp_path / "a.txt"
    file.write_text("a", encoding="utf-8")
    note, task = capture(s, "Load failed #a"), capture(s, "Call Anna", kind="task")
    kept = capture(s, file=str(file))
    before = picture(s)
    done = ok(s.dispatch("inbox.delete", captures=[note["id"], task["id"], kept["id"]]))
    assert [one["now"] for one in done["captures"]] == ["trash", "dropped", "trash"]
    assert waiting(s) == [] and ok(s.dispatch("work.list"))["tasks"] == []
    assert show(s, note["id"])["status"] == "trashed"
    undo(s, done)
    assert picture(s) == before and len(waiting(s)) == 3
    ok(s.dispatch("inbox.delete", captures=[note["id"]]))
    ok(s.dispatch("docs.restore", doc=note["id"]))
    assert "Load failed" in waiting(s)


# --- what is refused ---


def test_what_is_not_there_is_said(s):
    capture(s, "Load failed")
    error = refused(s.dispatch("inbox.sort", captures=["Laod failed"]), "CAPTURE_NOT_FOUND")
    assert "Load failed" in error.hint
    gone = "01K0000000000000000000RVN1"
    refused(s.dispatch("inbox.sort", captures=[gone]), "CAPTURE_NOT_FOUND")
    refused(s.dispatch("inbox.sort", captures=["Load failed"], as_="porblem"), "KIND_UNKNOWN")
    refused(s.dispatch("inbox.sort", captures=[]), "INVALID_PARAMS")
    refused(s.dispatch("inbox.sort", captures=["x"] * 101), "INVALID_PARAMS")
    capture(s, "Load failed", kind="task")
    refused(s.dispatch("inbox.sort", captures=["Load failed"]), "CAPTURE_AMBIGUOUS")
    assert len(waiting(s)) == 2


def test_one_that_was_sorted_elsewhere_is_told_and_the_others_go_through(s):
    ids = [capture(s, name)["id"] for name in ("A", "B")]
    sort(s, ids[0])
    done = warned(s.dispatch("inbox.sort", captures=ids), "CAPTURES_LEFT")
    assert (done["changed"], done["left"]) == (1, 1) and waiting(s) == []
    refused(s.dispatch("inbox.sort", captures=[ids[0]]), "CAPTURE_NOT_FOUND")


def test_personal_s_captures_are_read_only_from_a_tenant(s, personal):
    made = capture(personal, "Of the owner")
    for ref in (f"personal:{made['id']}", "personal:Of the owner"):
        for operation in ("inbox.sort", "inbox.delete"):
            refused(s.dispatch(operation, captures=[ref]), "PERSONAL_READ_ONLY")
    refused(s.dispatch("inbox.sort", captures=[made["id"]]), "CAPTURE_NOT_FOUND")
    assert waiting(personal) == ["Of the owner"] and waiting(s) == []


def test_an_undo_is_refused_when_what_was_filed_changed_since(s):
    made = capture(s, "Load failed")
    done = sort(s, made["id"], as_="problem")
    ok(s.dispatch("docs.set_kind", doc=made["id"], kind="runbook"))
    refused(s.dispatch("inbox.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert waiting(s) == [] and show(s, made["id"])["kind"] == "runbook"


def test_what_stops_in_between_keeps_what_was_done_and_can_be_undone(s, monkeypatch):
    ids = [capture(s, f"Load {n} failed")["id"] for n in range(3)]
    before = picture(s)
    real, calls = HandlerContext.dispatch, []

    def dies(self, operation, *args, **params):
        calls.append(operation)
        if operation == "docs.set_kind" and calls.count(operation) == 2:
            raise KeyboardInterrupt
        return real(self, operation, *args, **params)

    monkeypatch.setattr(HandlerContext, "dispatch", dies)
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("inbox.sort", captures=ids, as_="problem")
    monkeypatch.setattr(HandlerContext, "dispatch", real)
    assert len(waiting(s)) == 2
    changes = ok(s.dispatch("inbox.undoable"))["changes"]
    assert changes[0]["operation"] == "inbox.sort"
    ok(s.dispatch("inbox.undo", run_id=changes[0]["run_id"]))
    assert picture(s) == before


def test_one_that_is_refused_midway_is_put_back_and_told(s, monkeypatch):
    from toft.core.errors import ErrorCategory, HandlerError

    ids = [capture(s, f"Load {n} failed")["id"] for n in range(2)]
    real, seen = HandlerContext.dispatch, []

    def refuses(self, operation, *args, **params):
        if operation == "docs.delete" and not seen:
            seen.append(params)
            raise HandlerError(ErrorCategory.CONFLICT, "NO", "it is open in an editor", "Close it.")
        return real(self, operation, *args, **params)

    monkeypatch.setattr(HandlerContext, "dispatch", refuses)
    done = warned(s.dispatch("inbox.sort", captures=ids, as_="task"), "CAPTURES_LEFT")
    assert (done["changed"], done["left"]) == (1, 1) and len(waiting(s)) == 1
    assert len(ok(s.dispatch("work.list"))["tasks"]) == 1
    undo(s, done)
    assert len(waiting(s)) == 2 and ok(s.dispatch("work.list"))["tasks"] == []


def test_no_run_says_a_title(s):
    capture(s, "Bo has the flu")
    sort(s, "Bo has the flu", as_="task")
    capture(s, "Bo has the flu")  # which the hint names
    said = refused(s.dispatch("inbox.sort", captures=["Bo has teh flu"]), "CAPTURE_NOT_FOUND")
    assert "flu" not in str(rows("runs", "SELECT * FROM runs")) and "flu" in said.hint
