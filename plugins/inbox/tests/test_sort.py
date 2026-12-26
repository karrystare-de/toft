"""`inbox.list`, `inbox.sort`, `inbox.delete`, and one Undo for each: what was captured gets a place
and leaves the Inbox, and comes back whole."""

from __future__ import annotations

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import TenantContext, toft_home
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
        ("Numbers for Bo fri", "note", "task"),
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
    kept, link = capture(s, file=str(file)), capture(s, "https://example.com/a b")
    before = picture(s)
    all_ = [note["id"], task["id"], kept["id"], link["id"]]
    done = ok(s.dispatch("inbox.delete", captures=all_))
    assert [one["now"] for one in done["captures"]] == ["trash", "dropped", "trash", "trash"]
    assert waiting(s) == [] and ok(s.dispatch("work.list"))["tasks"] == []
    assert show(s, note["id"])["status"] == "trashed"
    undo(s, done)
    assert picture(s) == before and len(waiting(s)) == 4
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
    for dated in ("daily log", "review"):  # a day and a week give those
        error = refused(
            s.dispatch("inbox.sort", captures=["Load failed"], as_=dated), "KIND_UNKNOWN"
        )
        assert "runbook" in error.hint and dated not in error.hint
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


# --- a task that is over, a day's capture, links ---


@pytest.mark.parametrize("status", ["done", "dropped"])
def test_deleting_a_task_that_is_over_only_takes_it_out_of_the_inbox(s, status):
    task = capture(s, "Pay the bill", kind="task")["id"]
    ok(s.dispatch("work.set_status", status=status, tasks=[task]))
    assert listed(s)["Pay the bill"]["status"] == status  # its row says what it is
    before = picture(s), ok(s.dispatch("work.show", task=task))
    said = ok(s.dispatch("inbox.delete", captures=[task], dry_run=True))["captures"]
    done = ok(s.dispatch("inbox.delete", captures=[task]))
    assert [one["now"] for one in (*said, *done["captures"])] == [status, status]
    assert waiting(s) == [] and ok(s.dispatch("work.show", task=task))["status"] == status
    undo(s, done)
    assert (picture(s), ok(s.dispatch("work.show", task=task))) == before
    assert waiting(s) == ["Pay the bill"]


def test_a_task_that_is_open_has_no_status_to_say(s):
    capture(s, "Pay the bill", kind="task")
    capture(s, "A note")
    assert [one["status"] for one in listed(s).values()] == [None, None]


def test_the_list_reads_a_day_as_it_was_when_it_was_captured(s, clock):
    capture(s, "Numbers for Bo tomorrow")
    capture(s, "Review budget 24 Dec")  # that day is over by now
    clock.later(days=8)
    assert [one["suggested"] for one in listed(s).values()] == ["task", "task"]


def test_links_go_along_as_they_were_but_for_the_one_a_document_replaces(s):
    a, b = (ok(s.dispatch("docs.new", title=name))["id"] for name in ("A", "B"))
    note = capture(s, "Call Anna")["id"]
    for source, type_, target in ((a, "used_by", note), (note, "part_of", b), (note, "supersedes",
                                                                             a)):  # fmt: skip
        ok(s.dispatch("artifacts.link", source=source, type=type_, target=target))
    before = picture(s)
    done = sort(s, note, as_="task")
    (task,) = ok(s.dispatch("work.list"))["tasks"]

    def links(id_):
        found = ok(s.dispatch("artifacts.linked", ids=[id_]))["links"]
        return sorted((one["direction"], one["type"], one["id"]) for one in found)

    assert links(task["id"]) == sorted([("<-", "used_by", a), ("->", "part_of", b)])
    assert links(note) == [("->", "supersedes", a)]
    undo(s, done)
    assert picture(s) == before


# --- what a task can't hold ---

TOO_MUCH = {
    "too long": "x" * 100_001,
    "a password": "postgresql://bo:hunter2secret@db/x",
}


@pytest.mark.parametrize("text", TOO_MUCH.values(), ids=TOO_MUCH)
@pytest.mark.parametrize("dry_run", [True, False])
def test_what_no_task_can_hold_is_said_before_anything_is_filed(s, text, dry_run):
    ids = [capture(s, "Call Bo")["id"], capture(s, "Call Anna")["id"]]
    with_text(s, ids[1], text)
    before = picture(s)
    asked = {"captures": ids, "as_": "task", "dry_run": dry_run}
    done = warned(s.dispatch("inbox.sort", **asked), "CAPTURES_LEFT")
    first, second = done["captures"]
    assert first["changes"] and not second["changes"] and "description" in second["why"]
    assert (done["changed"], done["left"]) == (1, 1)
    alone = refused(
        s.dispatch("inbox.sort", captures=[ids[1]], as_="task", dry_run=dry_run), "CAPTURE_LEFT"
    )
    assert "hunter2" not in f"{alone} {second}" and "description" in alone.message
    if dry_run:
        assert picture(s) == before


def with_text(s, doc, text):
    """The document says `text`, a password too, which an older toft let in."""
    from toft_docs.catalog import DocsCatalog

    edit = show(s, doc)["edit"]
    ok(s.dispatch("docs.save", doc=doc, text="later", base=edit))
    with DocsCatalog.for_tenant(TenantContext.at(toft_home(), "t")) as catalog:
        catalog.execute("UPDATE versions SET text = ? WHERE document_id = ?", (text, doc))


def test_a_capture_can_t_be_about_itself(s):
    ids = [capture(s, name)["id"] for name in ("A", "B")]
    for dry_run in (True, False):
        done = warned(
            s.dispatch("inbox.sort", captures=ids, about=ids[0], dry_run=dry_run), "CAPTURES_LEFT"
        )
        assert [one["changes"] for one in done["captures"]] == [False, True]


# --- what one capture is called, when it is due and its tags, as it is filed ---


@pytest.mark.parametrize(
    ("given", "title", "due", "tags"),
    [
        ({"title": "Call Bo fri"}, "Call Bo fri", "2026-12-28", ["oracle"]),
        (
            {"title": "Call Anna mon !high"},  # what it is called already, said as it is
            "Call Anna mon !high",
            "2026-12-28",
            ["oracle"],
        ),
        ({"due": "24 Dec"}, "Call Anna", "2026-12-24", ["oracle"]),
        ({"due": "none"}, "Call Anna", None, ["oracle"]),
        ({"tags": ["dwh", "exit"]}, "Call Anna", "2026-12-28", ["dwh", "exit"]),
        ({"tags": [""]}, "Call Anna", "2026-12-28", []),
        (
            {"title": "Ring Bo", "due": "tomorrow", "tags": ["dwh"]},
            "Ring Bo",
            "2026-12-22",
            ["dwh"],
        ),
    ],
)
def test_what_is_said_of_one_is_what_the_task_has_and_the_rest_is_read(s, given, title, due, tags):
    note = capture(s, "Call Anna mon !high #oracle\nHe knows the DWH")
    before = picture(s)
    done = sort(s, note["id"], as_="task", **given)
    (task,) = ok(s.dispatch("work.list"))["tasks"]
    shown = ok(s.dispatch("work.show", task=task["id"]))
    assert (shown["title"], shown["due"], shown["priority"]) == (title, due, "high")
    assert (shown["tags"], shown["description"]) == (tags, "He knows the DWH")
    assert done["captures"][0]["name"] == given.get("title", note["name"])
    undo(s, done)
    assert picture(s) == before and waiting(s) == [note["name"]]


def test_a_document_gets_another_title_and_other_tags_with_its_kind_in_one_change(s):
    note = capture(s, "Load failed #oracle")
    other = ok(s.dispatch("docs.new", title="Day", text="See [[Load failed]]"))["id"]
    before = picture(s)
    done = sort(s, note["id"], as_="problem", title="The nightly load fails", tags=["dwh"])
    shown = show(s, note["id"])
    assert (shown["title"], shown["kind"], shown["tags"]) == (
        "The nightly load fails", "problem", ["dwh"],
    )  # fmt: skip
    assert "[[The nightly load fails]]" in show(s, other)["text"] and waiting(s) == []
    undo(s, done)
    now = picture(s)
    assert now[note["id"]] == before[note["id"]] and waiting(s) == ["Load failed"]
    assert "[[Load failed]]" in show(s, other)["text"]


def test_a_task_and_a_file_get_other_tags_and_nothing_else(s, tmp_path):
    task = capture(s, "Call Anna fri #oracle", kind="task")
    (tmp_path / "a.txt").write_text("x", "utf-8")
    file = capture(s, file=str(tmp_path / "a.txt"))
    for one, tag in ((task, "dwh"), (file, "exit")):
        before = picture(s)
        done = sort(s, one["id"], tags=[tag])
        assert picture(s)[one["id"]]["tags"] == tag
        undo(s, done)
        assert picture(s) == before
        for wrong in ({"title": "Another"}, {"due": "fri"}):
            exc = refused(s.dispatch("inbox.sort", captures=[one["id"]], **wrong), "INVALID_PARAMS")
            assert one["id"] in exc.hint
    assert len(waiting(s)) == 2


@pytest.mark.parametrize(
    ("asked", "field"),
    [
        ({"as_": "note", "due": "fri"}, "due"),
        ({"as_": "task", "due": "someday"}, "due"),
        ({"as_": "task", "title": ""}, "title"),
        ({"as_": "task", "title": "x" * 201}, "title"),
        ({"as_": "problem", "title": "@home"}, "title"),
        ({"tags": ["a//b"]}, "tag"),
    ],
)
@pytest.mark.parametrize("dry_run", [True, False])
def test_what_can_t_be_said_of_one_is_refused_before_anything_is_done(s, asked, field, dry_run):
    note = capture(s, "Load failed")
    before = picture(s)
    result = s.dispatch("inbox.sort", captures=[note["id"]], dry_run=dry_run, **asked)
    assert not result.ok and field in result.errors[0].message
    assert picture(s) == before and waiting(s) == ["Load failed"]


@pytest.mark.parametrize("more", [{"title": "One"}, {"due": "fri", "as_": "task"}, {"tags": ["a"]}])
def test_what_is_said_of_one_is_not_said_of_two(s, more):
    ids = [capture(s, name)["id"] for name in ("A", "B")]
    refused(s.dispatch("inbox.sort", captures=ids, **more), "INVALID_PARAMS")


def test_a_title_that_another_has_leaves_everything_as_it_was(s):
    ok(s.dispatch("docs.new", title="Taken", text="x"))
    note = capture(s, "Load failed")
    before = picture(s)
    refused(
        s.dispatch("inbox.sort", captures=[note["id"]], as_="problem", title="Taken"),
        "DOCUMENT_EXISTS",
    )
    assert picture(s) == before


@pytest.mark.parametrize("since", ["title", "taken", "tags"])
def test_the_undo_of_a_title_and_tags_is_refused_whole_when_they_are_others_by_now(s, since):
    note = capture(s, "Load failed #oracle")
    done = sort(s, note["id"], as_="problem", title="Nightly load", tags=["dwh"])
    if since == "title":
        ok(s.dispatch("docs.rename", doc=note["id"], to="Another"))
    elif since == "taken":
        ok(s.dispatch("docs.new", title="Load failed", text="x"))
    else:
        ok(s.dispatch("artifacts.tag", id=note["id"], tags=["more"]))
    before = picture(s)
    refused(s.dispatch("inbox.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert picture(s) == before and show(s, note["id"])["kind"] == "problem"


# --- a kill, and a catalog that is locked ---


class Killed(BaseException):
    """The process is gone: nothing of the call runs after it."""


def _killed_at(monkeypatch, many, operation, **params):
    """Run `operation`, and end it before its `many`th call of another module's change."""
    from toft_inbox.base import Record

    with monkeypatch.context() as m:
        real, calls = HandlerContext.dispatch, []

        def dies(self, op, *args, **given):
            if self.module == "inbox":
                calls.append(op)
                if len(calls) == many:
                    m.setattr(Record, "end", lambda self: None)  # nor does any `finally`
                    raise Killed
            return real(self, op, *args, **given)

        m.setattr(HandlerContext, "dispatch", dies)
        try:
            params.pop("s").dispatch(operation, **params)
        except Killed:
            return True
        return False


@pytest.mark.parametrize("as_", ["problem", "task"])
@pytest.mark.parametrize("many", [2, 3, 4, 5, 6])
def test_a_sorting_that_is_killed_can_be_undone(s, monkeypatch, many, as_):
    ids = [capture(s, f"Load {n} failed")["id"] for n in range(3)]
    before = {id_: one | {"updated_at": None} for id_, one in picture(s).items()}
    assert _killed_at(monkeypatch, many, "inbox.sort", s=s, captures=ids, as_=as_)
    (last, *_) = ok(s.dispatch("inbox.undoable"))["changes"]
    assert last["operation"] == "inbox.sort"
    ok(s.dispatch("inbox.undo", run_id=last["run_id"]))
    after = {id_: one | {"updated_at": None} for id_, one in picture(s).items()}
    assert {id_: after[id_] for id_ in before} == before and len(waiting(s)) == 3


def test_a_kill_right_after_the_kind_was_set_leaves_the_capture_waiting(s, monkeypatch):
    """Between what docs did and the word of it in the Inbox's catalog. That one has the kind that
    was asked for, waits still, and is filed by the same call again."""
    made = [capture(s, f"Load {n} failed\nbody")["id"] for n in range(2)]
    with monkeypatch.context() as m:
        real = HandlerContext.dispatch

        def dies(self, op, *args, **given):
            done = real(self, op, *args, **given)
            if op == "docs.set_kind" and given["doc"] == made[1]:
                m.setattr("toft_inbox.base.Record.end", lambda self: None)
                raise Killed
            return done

        m.setattr(HandlerContext, "dispatch", dies)
        with pytest.raises(Killed):
            s.dispatch("inbox.sort", captures=made, as_="problem")
    assert waiting(s) == ["Load 1 failed"] and show(s, made[1])["kind"] == "problem"
    (last, *_) = ok(s.dispatch("inbox.undoable"))["changes"]
    ok(s.dispatch("inbox.undo", run_id=last["run_id"]))
    assert len(waiting(s)) == 2 and show(s, made[0])["kind"] == "note"
    assert sort(s, *made, as_="problem")["changed"] == 2 and waiting(s) == []
    assert show(s, made[1])["text"].strip() == "body"


def _busy(monkeypatch, operation, after):
    """Every `operation` after the first `after` finds its catalog held by another program."""
    real, seen = HandlerContext.dispatch, []

    def held(self, op, *args, **params):
        if op in operation and self.module == "inbox":
            seen.append(op)
            if len(seen) > after:
                raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is in use", "Wait.")
        return real(self, op, *args, **params)

    monkeypatch.setattr(HandlerContext, "dispatch", held)
    return seen, lambda: monkeypatch.setattr(HandlerContext, "dispatch", real)


def test_a_catalog_that_is_locked_stops_it_at_the_first_and_says_how_many_are_left(s, monkeypatch):
    ids = [capture(s, f"Load {n} failed")["id"] for n in range(6)]
    seen, over = _busy(monkeypatch, ("docs.set_kind",), after=2)
    result = s.dispatch("inbox.sort", captures=ids, as_="problem")
    over()
    done = warned(result, "CAPTURES_LEFT")
    assert (done["changed"], done["left"], len(seen)) == (2, 4, 3)
    (said,) = result.warnings
    assert "4 were left as they are" in said.message and "3 not tried" in said.message
    assert len(waiting(s)) == 4
    undo(s, done)
    assert len(waiting(s)) == 6


@pytest.mark.parametrize("many", [1, 3])
def test_what_can_t_be_taken_back_either_is_told_and_has_an_undo(s, monkeypatch, many):
    ids = [capture(s, f"Load {n} failed")["id"] for n in range(many)]
    before = picture(s)
    _, over = _busy(monkeypatch, ("docs.delete", "work.undo"), after=0)
    result = s.dispatch("inbox.sort", captures=ids, as_="task")
    over()
    done = warned(result, "CAPTURES_LEFT")
    assert (done["changed"], done["left"]) == (0, many) and "undo" in done
    assert "a part of it is done" in done["captures"][0]["why"]
    assert len(ok(s.dispatch("work.list"))["tasks"]) == 1
    undo(s, done)
    assert picture(s) == before and ok(s.dispatch("work.list"))["tasks"] == []
