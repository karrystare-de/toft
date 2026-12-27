"""`day.show`, which `toft today` prints: the parts of the day, each by itself."""

from __future__ import annotations

from datetime import timedelta

import pytest

from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.runs.handlers import Show as ShowRun
from toft.testing import inline_session, tenant_command

from .conftest import MODULES, damage, new, ok, ran, refused, rows, runs, save_log, show

PARTS = [
    "schedule", "tasks", "log", "running", "failures", "inbox", "review", "pipelines", "backup",
]  # fmt: skip


def test_the_day_has_each_of_its_parts(s):
    report = show(s)
    assert (report["day"], report["week"]) == ("2026-12-21", 52)
    assert list(report)[2:] == PARTS


def test_an_empty_part_says_what_to_do_next(s):
    report = show(s, "schedule", "tasks", "log", "running", "failures", "inbox")
    for part, says in (
        ("schedule", "toft schedule create"), ("tasks", "toft work add"),
        ("log", "toft docs daily"), ("running", "toft"),
        ("failures", "toft runs list"), ("inbox", "toft capture"),
    ):  # fmt: skip
        assert says in report[part]["hint"], part


def test_it_is_no_run_and_makes_nothing(s, tmp_path):
    new(s, "Call Anna", due="today")
    save_log(s, "## Plan\n\n- [ ] [[Call Anna]]\n")
    before = runs()
    show(s)
    show(s, wide=True)
    assert runs() == before


# -- tasks -----------------------------------------------------------------------------------------


def test_what_is_due_today_and_what_was_carried_over(s):
    new(s, "today", due="today")
    late = new(s, "late", due="18 Dec")
    new(s, "tomorrow", due="tomorrow")
    new(s, "someday")
    done = new(s, "done", due="today")
    ok(s.dispatch("work.set_status", status="done", tasks=[done]))
    said = show(s, "tasks")["tasks"]
    assert [(one["title"], one["due"], one["late"]) for one in said["due"]] == [
        ("late", "2026-12-18", True), ("today", "2026-12-21", False),
    ]  # fmt: skip
    assert (said["total"], said["late"], said["due"][0]["id"]) == (2, 1, late)
    assert "hint" not in said


def test_a_subtask_that_is_due_is_one_of_them(s):
    parent = new(s, "the whole")
    new(s, "a part of it", due="today", parent=parent)
    (one,) = show(s, "tasks", wide=True)["tasks"]["due"]
    assert (one["title"], one["part_of"]) == ("a part of it", "the whole")


def test_who_waits_is_to_be_chased_once_the_day_has_come(s):
    waits = new(s, "Get the grant", due="today")
    ok(s.dispatch("work.set_status", status="waiting", tasks=[waits], waiting_for="the DBA team"))
    nobody = new(s, "Get the key", due="today")
    ok(s.dispatch("work.set_status", status="waiting", tasks=[nobody]))
    later = new(s, "Get the disk", due="tomorrow")
    ok(s.dispatch("work.set_status", status="waiting", tasks=[later], waiting_for="Bo"))
    said = show(s, "tasks")["tasks"]["due"]
    assert {one["title"]: one["note"] for one in said} == {
        "Get the grant": "Chase: the DBA team", "Get the key": "Chase it",
    }  # fmt: skip


def test_who_waits_is_not_late_when_the_day_has_passed(s):
    """As in Tasks: somebody else has it, and is to be chased."""
    waits, late = new(s, "Get the grant", due="18 Dec"), new(s, "Send it", due="18 Dec")
    ok(s.dispatch("work.set_status", status="waiting", tasks=[waits], waiting_for="Bo"))
    said = show(s, "tasks")["tasks"]
    assert {one["id"]: (one["late"], one["note"]) for one in said["due"]} == {
        waits: (False, "Chase: Bo"), late: (True, None),
    }  # fmt: skip
    assert (said["total"], said["late"], said["to_chase"]) == (2, 1, 1)


def test_nothing_is_late_when_midnight_falls_into_the_call(s, clock, monkeypatch):
    """What is late is so on the day that the page is of, also when `work` is asked after it."""
    clock.later(hours=14, minutes=59)
    for title in ("Call Anna", "Call Bo"):
        new(s, title, due="today")
    after = clock.at + timedelta(minutes=5)
    monkeypatch.setattr("toft_work.clock.now", lambda: after)
    for shown in (200, 1):
        monkeypatch.setattr("toft_day.tasks.TASKS", shown)
        report = show(s, "tasks")
        assert (report["day"], report["tasks"]["total"]) == ("2026-12-21", 2)
        assert report["tasks"]["late"] == 0 and not report["tasks"]["due"][0]["late"]


def test_the_rest_of_a_long_list_is_counted(s, monkeypatch):
    monkeypatch.setattr("toft_day.tasks.TASKS", 2)
    for title, due in (("a", "15 Dec"), ("b", "16 Dec"), ("c", "17 Dec"), ("d", "today")):
        new(s, title, due=due)
    for title, due in (("e", "17 Dec"), ("f", "today"), ("g", "tomorrow")):
        waits = new(s, title, due=due)
        ok(s.dispatch("work.set_status", status="waiting", tasks=[waits]))
    said = show(s, "tasks")["tasks"]
    assert [one["title"] for one in said["due"]] == ["a", "b"]
    assert (said["total"], said["late"], said["to_chase"]) == (6, 3, 2)


def test_personals_tasks_stand_in_a_tenants_day_and_can_only_be_read(s, personal):
    new(personal, "Pay the rent", due="today")
    (one,) = show(s, "tasks", wide=True)["tasks"]["due"]
    assert (one["title"], one["read_only"]) == ("personal:Pay the rent", True)


# -- the log ---------------------------------------------------------------------------------------


def test_the_log_with_its_plan_and_the_state_of_each_task_it_links_to(s):
    a, b = new(s, "Call Anna"), new(s, "Call Bo", due="today")
    ok(s.dispatch("work.set_status", status="done", tasks=[b]))
    save_log(s, "## Plan\n\n- [ ] [[Call Anna]] first\n- [x] [[Call Bo]]\n- [ ] Read\n\n"
                "## Log\n\n- 08:40 In\n")  # fmt: skip
    said = show(s, "log")["log"]
    assert said["title"] == "Daily log 2026-12-21"
    assert [(one["line"], one["ticked"], one["text"], one["task"]) for one in said["plan"]] == [
        (3, False, "Call Anna first", "open"), (4, True, "Call Bo", "done"),
        (5, False, "Read", None),
    ]  # fmt: skip
    assert said["entries"] == [{"at": "08:40", "text": "In"}]
    wide = show(s, "log", wide=True)["log"]["plan"]
    assert [[(one["id"], one["status"]) for one in line["tasks"]] for line in wide] == [
        [(a, "open")], [(b, "done")], [],
    ]  # fmt: skip
    assert all(line["key"] for line in wide)


def test_with_no_log_yet_none_is_made(s):
    report = show(s, "log")["log"]
    assert report["id"] is None and report["plan"] == [] and "no log" in report["hint"].lower()
    assert ok(s.dispatch("docs.daily_days"))["id"] is None


def test_what_the_last_log_left_is_said(s, clock):
    save_log(s, "## Plan\n\n- [ ] Ask Ana\n- [ ] Ask Bo\n")
    clock.later(days=1)
    before = show(s, "log")["log"]
    assert before["id"] is None and before["offer"] == {"day": "2026-12-21", "lines": 2}
    assert before["hint"].startswith(
        "There is no log of today yet, and the last one, of 2026-12-21,"
    )
    ok(s.dispatch("docs.daily"))
    said = show(s, "log")["log"]
    assert said["offer"] == {"day": "2026-12-21", "lines": 2}
    assert "2 lines" in said["hint"] and "toft docs daily-carry" in said["hint"]


def test_when_the_states_of_the_tasks_are_not_known_the_plan_stands_and_says_so(s, breaks):
    new(s, "Call Anna")
    save_log(s, "## Plan\n\n- [ ] [[Call Anna]]\n")
    breaks("toft_work.listing.List")
    result = s.dispatch("day.show", parts=["log"], wide=True)
    assert result.status is Status.SUCCESS
    assert [w.code for w in result.warnings] == ["BROKEN"]
    assert "tasks" in result.warnings[0].message
    (line,) = result.report["log"]["plan"]
    assert line["tasks"] is None  # not known, and not: none


# -- each by itself --------------------------------------------------------------------------------


def test_a_part_that_fails_says_so_and_holds_up_no_other(s, breaks):
    breaks("toft_work.listing.List")
    result = s.dispatch("day.show")
    assert result.status is Status.PARTIAL
    assert [(e.code, bool(e.hint)) for e in result.errors] == [("BROKEN", True)]
    assert "tasks" in result.errors[0].message
    assert result.report["not_known"] == ["tasks"] and "tasks" not in result.report
    assert [p for p in PARTS if p in result.report] == [p for p in PARTS if p != "tasks"]


def test_the_one_part_that_was_asked_for_fails_as_its_own_error(s, breaks):
    breaks("toft_work.listing.List")
    refused(s.dispatch("day.show", parts=["tasks"]), "BROKEN")


def test_a_part_of_which_something_was_left_out_is_not_whole(s, personal):
    """Personal's tasks stand in this part: a day of which they are not known is not a clear one."""
    new(personal, "Pay the rent", due="20 Dec")
    damage("work", "personal")
    for parts in (["tasks"], ["tasks", "running"]):
        result = s.dispatch("day.show", parts=parts)
        assert (result.status, result.report["not_whole"]) == (Status.PARTIAL, ["tasks"])
        assert "personal's tasks are left out" in result.warnings[0].message
        said = result.report["tasks"]
        assert (said["total"], "Nothing is due" in said["hint"]) == (0, False)
    new(s, "Call Anna", due="today")
    result = s.dispatch("day.show")
    assert (result.report["tasks"]["total"], result.report["not_whole"]) == (1, ["tasks"])
    # its own alone are all there
    assert "not_whole" not in show(s, "tasks", own=True)


def test_failures_of_which_it_is_not_known_what_was_seen_are_not_whole(s, clock):
    ok(s.dispatch("day.visit", at=clock.ago(days=9)))
    ran(s, clock, days=5)
    assert show(s, "failures")["failures"]["total"] == 1
    damage("day")
    result = s.dispatch("day.show", parts=["failures"])
    assert (result.status, result.report["not_whole"]) == (Status.PARTIAL, ["failures"])
    assert "it is not known when you last looked" in result.warnings[0].message
    said = result.report["failures"]
    assert (said["total"], "Nothing failed" in said["hint"]) == (0, False)


@pytest.mark.parametrize(
    ("module", "part"),
    [("schedule", "schedule"), ("work", "tasks"), ("inbox", "inbox"), ("pipeline", "pipelines")],
)
def test_a_toft_without_a_plugin_says_that_it_has_none(without, module, part):
    report = show(without(module))
    assert report["not_here"] == [part] and part not in report
    assert "not_known" not in report


def test_a_part_there_is_not_is_refused_with_those_there_are(s):
    error = refused(s.dispatch("day.show", parts=["task"]), "INVALID_PARAMS")
    assert "tasks" in error.hint and "backup" in error.hint


def test_midnight_is_the_same_for_every_part(s, clock):
    """Every part is of the day as the call began."""
    new(s, "Call Anna", due="22 Dec")
    clock.later(hours=14, minutes=59)
    assert show(s, "tasks")["tasks"]["due"] == []
    clock.later(minutes=1)
    report = show(s)
    assert report["day"] == "2026-12-22"
    assert [one["title"] for one in report["tasks"]["due"]] == ["Call Anna"]


# -- what runs, and the rest -----------------------------------------------------------------------


def test_what_runs_now(s, clock):
    run_id = ran(s, clock, minutes=5)
    rows("runs", "UPDATE runs SET status = 'running', finished_at = NULL WHERE id = ?", run_id)
    said = show(s, "running")["running"]
    assert [one["run_id"] for one in said["runs"]] == [run_id] and said["total"] == 1
    assert "toft runs cancel" in said["hint"]


def test_the_running_jobs_that_do_not_show_are_counted(s, clock, monkeypatch):
    monkeypatch.setattr("toft_day.running.SHOWN", 2)
    for minutes in (5, 4, 3):
        run_id = ran(s, clock, minutes=minutes)
        rows("runs", "UPDATE runs SET status = 'running', finished_at = NULL WHERE id = ?", run_id)
    said = show(s, "running")["running"]
    assert (len(said["runs"]), said["total"]) == (2, 3)


def test_whether_a_job_can_be_cancelled_is_not_known_when_that_can_t_be_read(s, clock, monkeypatch):
    run_id = ran(s, clock, minutes=5)
    rows("runs", "UPDATE runs SET status = 'running', finished_at = NULL WHERE id = ?", run_id)
    (run,) = show(s, "running", wide=True)["running"]["runs"]
    assert run["can_cancel"] is not None

    def broken(self, request):
        raise HandlerError(ErrorCategory.CONFLICT, "BROKEN", "it can't be read", "Mend it.")

    monkeypatch.setattr(ShowRun, "on_handle", broken)
    (run,) = show(s, "running", wide=True)["running"]["runs"]
    assert (run["can_cancel"], run["progress"], run["usually_takes"]) == (None, None, None)


def test_what_waits_in_the_inbox(s):
    for n in range(5):
        ok(s.dispatch("inbox.capture", text=f"Thought {n}"))
    said = show(s, "inbox")["inbox"]
    assert said["total"] == 5
    assert [one["name"] for one in said["captures"]] == ["Thought 4", "Thought 3", "Thought 2"]


def test_an_archived_tenant_s_day_shows_everything(s, clock):
    new(s, "Call Anna", due="today")
    save_log(s, "## Plan\n\n- [ ] Ask Ana\n")
    ok(s.dispatch("day.visit", at=clock.ago()))
    tenant_command("tenant.archive", name="t")
    with inline_session("t", modules=MODULES) as archived:
        result = archived.dispatch("day.show", wide=True)
        assert result.status is Status.SUCCESS, result.errors
        report = result.report
        assert report["tasks"]["total"] == 1 and report["tasks"]["due"][0]["read_only"] is True
        assert report["log"]["read_only"] is True
        assert ok(archived.dispatch("day.visit", at=clock.ago())) == {"kept": False}
        refused(archived.dispatch("day.seen", runs=["A"]), "TENANT_ARCHIVED")
