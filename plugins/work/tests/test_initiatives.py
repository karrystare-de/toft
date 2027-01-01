"""An initiative: made, changed, ended, put away and undone, and what each of these refuses."""

from __future__ import annotations

import pytest

import toft_work
from toft.testing import act_before, inline_session, tenant_command
from toft_work.catalog import WorkCatalog
from toft_work.initiatives import Initiatives

from .conftest import (
    GOAL,
    artifact,
    initiative,
    initiatives,
    link,
    new,
    ok,
    refused,
    rows,
    runs,
    set_status,
    show,
    start,
    unlink,
)

MARKER = "hunter2-marker"


def names(s, **params) -> list[str]:
    return [one["name"] for one in initiatives(s, **params)]


def update(s, ref, **given):
    return s.dispatch("work.initiative_update", initiative=ref, **given)


def test_a_goal_that_somebody_changed_meanwhile_is_not_written_over(s):
    id_ = ok(s.dispatch("work.initiative_create", name="x", goal="one"))["id"]
    ok(update(s, id_, goal="two", was="one"))
    refused(update(s, id_, goal="three", name="y", was="one"), "GOAL_CHANGED")
    shown = ok(s.dispatch("work.initiative_show", initiative=id_))
    assert (shown["goal"], shown["name"]) == ("two", "x")
    ok(update(s, id_, name="z", was="one"))  # it is of the goal alone


def test_a_new_one_has_a_name_a_goal_a_status_and_its_days(s):
    id_ = start(s, "  Migrate billing ", end="31 mar")
    one = initiative(s, "MIGRATE BILLING")
    assert one["id"] == id_ and one["name"] == "Migrate billing"
    assert (one["goal"], one["status"], one["level"]) == (GOAL, "active", "tenant")
    assert (one["start"], one["end"], one["closed_at"]) == ("2026-12-21", "2027-03-31", None)
    assert (one["tasks"], one["things"], one["runs"]) == ([], [], [])
    assert initiative(s, start(s, "No day", start="none"))["start"] is None
    found = artifact(s, "get", id=id_)
    assert (found["type"], found["name"]) == ("initiative", "Migrate billing")


@pytest.mark.parametrize(
    "given",
    [
        {"name": ""},
        {"name": "two\nlines"},
        {"name": "x" * 201},
        {"name": "@last"},
        {"goal": "  "},
        {"goal": "x" * 2001},
        {"goal": "bell \x07"},
        {"start": "24 Dec", "end": "23 Dec"},
        {"end": "20 Dec"},  # it starts today
        {"start": "someday"},
    ],
)
def test_what_an_initiative_can_t_be_is_refused(s, given):
    call = {"name": "Migrate billing", "goal": GOAL, **given}
    error = refused(s.dispatch("work.initiative_create", **call), "INVALID_PARAMS")
    assert error.param == next(reversed(given))
    assert names(s) == []


def test_a_day_alone_may_be_the_first_and_the_last(s):
    one = initiative(s, start(s, "A day", start="24 Dec", end="24 Dec"))
    assert one["start"] == one["end"] == "2026-12-24"


def test_a_secret_is_no_name_and_no_goal(s):
    secret = "password=hunter2-marker-secret"
    for given in ({"name": secret, "goal": GOAL}, {"name": "x", "goal": f"Use {secret}"}):
        error = refused(s.dispatch("work.initiative_create", **given), "SECRET_IN_TEXT")
        assert MARKER not in str(error)
    assert names(s) == []


def test_two_active_ones_never_share_a_name(s, clock):
    first = start(s, "Billing")
    error = refused(
        s.dispatch("work.initiative_create", name="BILLING", goal=GOAL), "INITIATIVE_EXISTS"
    )
    assert ("Billing" in error.message, error.param) == (False, "name")
    clock.move(seconds=1)
    other = start(s, "Payroll")
    assert refused(update(s, other, name="billing"), "INITIATIVE_EXISTS").param == "name"
    secret = update(s, other, name="password=hunter2-hunter2")
    assert refused(secret, "SECRET_IN_TEXT").param == "name"
    assert names(s) == ["Payroll", "Billing"]
    artifact(s, "set_status", id=first, status="archived")
    second = start(s, "Billing")  # the name is free again
    assert initiative(s, "billing")["id"] == second
    artifact(s, "set_status", id=second, status="archived")
    error = refused(s.dispatch("work.initiative_show", initiative="billing"),
                    "INITIATIVE_AMBIGUOUS")  # fmt: skip
    assert first in error.hint and second in error.hint


def test_a_change_changes_what_is_given_and_nothing_else(s):
    id_ = start(s, "Billing", end="2027-03-31")
    done = ok(update(s, id_, name="Billing, again", start="1 dec"))
    assert (done["name"], done["start"], done["changed"]) == ("Billing, again", "2026-12-01", True)
    assert done["end"] == "2027-03-31" and done["goal"] == GOAL
    done = ok(update(s, id_, goal="Another", end="none"))
    assert (done["goal"], done["end"], done["start"]) == ("Another", None, "2026-12-01")
    same = ok(update(s, id_, goal="Another", name="Billing, again"))
    assert same["changed"] is False and "undo" not in same
    refused(update(s, id_), "INVALID_PARAMS")
    assert refused(update(s, id_, end="30 Nov 2026"), "INVALID_PARAMS").param == "end"
    assert initiative(s, id_)["end"] is None


def test_the_status_says_when_it_ended_and_a_done_one_stays_in_the_list(s, clock):
    id_ = start(s, "Billing")
    for status, closed in (("paused", False), ("done", True), ("dropped", True), ("active", False)):
        done = ok(set_status(s, id_, status))
        assert (done["status"], done["changed"]) == (status, True)
        one = initiative(s, id_)
        assert (one["status"], one["closed_at"] is not None) == (status, closed)
        assert names(s) == ["Billing"]
    assert ok(set_status(s, id_, "active"))["changed"] is False


def test_ending_one_with_tasks_open_says_how_many_and_ends_it(s):
    id_ = start(s, "Billing")
    left = [new(s, title, initiative=id_) for title in ("a", "b", "c")]
    ok(s.dispatch("work.set_status", status="done", tasks=left[:1]))
    for status in ("done", "dropped"):
        result = set_status(s, id_, status)
        assert ok(result)["tasks_open"] == 2
        (warning,) = result.warnings
        assert warning.code == "TASKS_OPEN" and warning.message.startswith("2 tasks")
        assert f"--initiative {id_}" in warning.hint
    assert [show(s, task)["status"] for task in left[1:]] == ["open", "open"]
    assert set_status(s, id_, "paused").warnings == ()


def test_one_that_is_put_away_leaves_the_list_keeps_its_links_and_takes_no_change(s):
    id_, task = start(s, "Billing"), new(s, "a")
    link(s, id_, task)
    ok(set_status(s, id_, "done"))
    artifact(s, "set_status", id=id_, status="archived")
    assert names(s) == [] and names(s, archived=True) == ["Billing"]
    one = initiative(s, id_)
    assert one["archived"] is True and [t["id"] for t in one["tasks"]] == [task]
    for operation, params in (
        ("work.initiative_update", {"goal": "x"}),
        ("work.initiative_set_status", {"status": "active"}),
        ("work.initiative_link", {"things": [task]}),
        ("work.initiative_unlink", {"things": [task]}),
    ):
        error = refused(s.dispatch(operation, initiative=id_, **params), "INITIATIVE_ARCHIVED")
        assert f"toft artifacts set-status {id_} active" in error.hint
    refused(s.dispatch("work.create", title="b", initiative=id_), "INITIATIVE_ARCHIVED")
    artifact(s, "set_status", id=id_, status="active")
    assert names(s) == ["Billing"] and initiative(s, id_)["status"] == "done"


def test_what_names_no_initiative_says_so(s):
    start(s, "Migrate billing")
    task = new(s, "Billing")
    error = refused(s.dispatch("work.initiative_show", initiative="billing"),
                    "INITIATIVE_NOT_FOUND")  # fmt: skip
    assert "Did you mean `Migrate billing`?" in error.hint and "illing" not in error.message
    refused(s.dispatch("work.initiative_show", initiative=task), "NOT_AN_INITIATIVE")
    refused(s.dispatch("work.show", task=start(s, "x")), "NOT_A_TASK")
    refused(s.dispatch("work.initiative_show", initiative=" "), "INITIATIVE_NOT_FOUND")


CHANGES = {
    "a new one": lambda s, id_: s.dispatch("work.initiative_create", name="Payroll", goal=GOAL),
    "a name": lambda s, id_: update(s, id_, name="Billing, again"),
    "a goal and days": lambda s, id_: update(s, id_, goal="Another", start="none", end="fri"),
    "done": lambda s, id_: set_status(s, id_, "done"),
    "links": lambda s, id_: s.dispatch(
        "work.initiative_link", initiative=id_, things=["other"], instead=True
    ),
    "no link": lambda s, id_: s.dispatch("work.initiative_unlink", initiative=id_, things=["erp"]),
}


@pytest.mark.parametrize("change", CHANGES)
def test_each_change_can_be_undone_once(s, change):
    id_ = start(s, "Billing", end="2027-01-31")
    for scope in ("erp", "other"):
        ok(s.dispatch("storage.create", scope=scope))
    link(s, id_, "erp")
    link(s, start(s, "Another"), "other")
    before = state(s)
    run = ok(CHANGES[change](s, id_))["undo"]
    assert state(s) != before
    ok(s.dispatch("work.undo", run_id=run))
    assert state(s) == before
    refused(s.dispatch("work.undo", run_id=run), "CHANGE_NOT_FOUND")


def state(s):
    lines = initiatives(s, archived=True)
    said = ("name", "goal", "status", "start", "end", "closed_at", "archived", "things", "id")
    return sorted([line[key] for key in said] for line in lines), [
        sorted((one["name"], one["link_id"]) for one in initiative(s, line["id"])["things"])
        for line in sorted(lines, key=lambda line: line["name"])
    ]


def test_undo_is_refused_once_something_later_changed_the_same(s):
    id_ = start(s, "Billing")
    first = ok(update(s, id_, end="fri"))["undo"]
    ok(update(s, id_, end="none"))
    refused(s.dispatch("work.undo", run_id=first), "CHANGED_SINCE")
    named = ok(update(s, id_, name="Invoices"))["undo"]
    start(s, "Billing")
    refused(s.dispatch("work.undo", run_id=named), "CHANGED_SINCE")  # its old name is another's
    assert initiative(s, id_)["name"] == "Invoices"
    ended = ok(set_status(s, id_, "done"))["undo"]
    artifact(s, "set_status", id=id_, status="archived")
    refused(s.dispatch("work.undo", run_id=ended), "INITIATIVE_ARCHIVED")


@pytest.mark.parametrize("way", ["link", "instead", "unlink"])
def test_undo_changes_no_links_of_one_that_was_put_away(s, way):
    """An archived initiative takes no change, by undo either: the one a thing was linked to, and
    the one it was taken out of."""
    id_, former, task = start(s, "Billing"), start(s, "Payroll"), new(s, "a")
    if way == "unlink":
        link(s, id_, task)
        run = unlink(s, id_, task)["undo"]
    else:
        if way == "instead":
            link(s, former, task)
        run = link(s, id_, task, instead=way == "instead")["undo"]
    before = state(s)
    away = former if way == "instead" else id_
    artifact(s, "set_status", id=away, status="archived")
    error = refused(s.dispatch("work.undo", run_id=run), "INITIATIVE_ARCHIVED")
    assert f"toft artifacts set-status {away} active" in error.hint
    artifact(s, "set_status", id=away, status="active")
    assert state(s) == before
    ok(s.dispatch("work.undo", run_id=run))  # and now it goes


@pytest.mark.parametrize("lost", ["the former initiative", "the thing"])
def test_undo_links_nothing_to_what_is_gone(s, lost):
    id_, task = start(s, "Billing"), new(s, "a")
    if lost == "the thing":
        link(s, id_, task)
        run = unlink(s, id_, task)["undo"]
        rows("DELETE FROM artifacts WHERE id = ?", task, module="artifacts")
    else:
        short = ok(s.dispatch("work.initiative_create", name="Short", goal=GOAL))
        link(s, short["id"], task)
        run = link(s, id_, task, instead=True)["undo"]
        ok(s.dispatch("work.undo", run_id=short["undo"]))
    before = state(s), rows("SELECT * FROM links", module="artifacts")
    error = refused(s.dispatch("work.undo", run_id=run), "CHANGED_SINCE")
    assert "is gone" in error.message and "nothing was changed" in error.hint
    assert (state(s), rows("SELECT * FROM links", module="artifacts")) == before


@pytest.mark.parametrize("door", ["a goal", "a link", "a tag", "a task"])
def test_a_new_one_that_was_worked_on_is_not_taken_away(s, door):
    made = ok(s.dispatch("work.initiative_create", name="Billing", goal=GOAL))
    id_ = made["id"]
    {
        "a goal": lambda: update(s, id_, goal="x"),
        "a link": lambda: link(s, id_, new(s, "a")),
        "a tag": lambda: artifact(s, "tag", id=id_, tags=["x"]),
        "a task": lambda: new(s, "a", initiative=id_),
    }[door]()
    error = refused(s.dispatch("work.undo", run_id=made["undo"]), "CHANGED_SINCE")
    assert f"toft work initiative-set-status dropped {id_}" in error.hint
    assert names(s) == ["Billing"]


@pytest.mark.parametrize("first", ["the initiative", "the task"])
@pytest.mark.parametrize("change", CHANGES)
def test_what_was_made_is_taken_back_once_its_later_changes_are(s, change, first):
    """An undo puts back what lets the change before it go on: two presses, two changes."""
    ok(s.dispatch("storage.create", scope="erp"))
    ok(s.dispatch("storage.create", scope="other"))
    made = ok(s.dispatch("work.initiative_create", name="Billing", goal=GOAL, end="2027-01-31"))
    task = ok(s.dispatch("work.create", title="a"))
    earlier = [link(s, made["id"], "erp")["undo"], link(s, made["id"], task["id"])["undo"]]
    last = ok(CHANGES[change](s, made["id"]))["undo"]
    for run in (last, *reversed(earlier)):
        ok(s.dispatch("work.undo", run_id=run))
    one = made if first == "the initiative" else task
    ok(s.dispatch("work.undo", run_id=one["undo"]))


def test_no_change_reaches_personal_from_a_tenant_and_reading_does(s, personal):
    mine, own = start(personal, "Learn Rust"), new(s, "a")
    task = new(personal, "Read the book", initiative=mine)
    ref = f"personal:{mine}"
    assert names(s) == ["personal:Learn Rust"] and names(s, level="tenant") == []
    (line,) = initiatives(s)
    assert (line["id"], line["level"], line["read_only"]) == (ref, "personal", True)
    assert line["next_id"] == f"personal:{task}"
    for name in (ref, "personal:learn rust"):
        one = initiative(s, name)
        assert (one["goal"], one["read_only"]) == (GOAL, True)
        assert [t["id"] for t in one["tasks"]] == [f"personal:{task}"]
    before = rows("SELECT * FROM initiatives", level="personal")
    for operation, params in (
        ("work.initiative_create", {"name": "personal:x", "goal": GOAL}),
        ("work.initiative_update", {"initiative": ref, "goal": "x"}),
        ("work.initiative_set_status", {"initiative": ref, "status": "done"}),
        ("work.initiative_link", {"initiative": ref, "things": [own]}),
        ("work.initiative_unlink", {"initiative": ref, "things": [own]}),
        ("work.create", {"title": "x", "initiative": ref}),
        ("artifacts.set_status", {"id": ref, "status": "archived"}),
    ):
        refused(s.dispatch(operation, **params), "PERSONAL_READ_ONLY")
    assert rows("SELECT * FROM initiatives", level="personal") == before


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("work.initiative_create", {"name": "y", "goal": GOAL}),
        ("work.initiative_update", {"initiative": "x", "goal": "z"}),
        ("work.initiative_set_status", {"initiative": "x", "status": "done"}),
        ("work.initiative_link", {"initiative": "x", "things": ["a"]}),
        ("work.initiative_unlink", {"initiative": "x", "things": ["a"]}),
    ],
)
def test_an_archived_tenant_s_initiatives_are_read_and_never_changed(operation, params, s):
    start(s, "x")
    s.close()
    tenant_command("tenant.archive", name="t")
    with inline_session(modules=(toft_work.MODULE,)) as archived:
        assert names(archived) == ["x"] and initiative(archived, "x")["read_only"] is True
        refused(archived.dispatch(operation, **params), "TENANT_ARCHIVED")
        assert names(archived) == ["x"]


def test_an_older_personal_catalog_is_left_out_with_how_to_bring_it_in(s, personal):
    start(personal, "Learn Rust")
    start(s, "Billing")
    rows("PRAGMA user_version = 1", level="personal")
    result = s.dispatch("work.initiatives")
    assert [one["name"] for one in ok(result)["initiatives"]] == ["Billing"]
    assert [one.code for one in result.warnings] == ["CATALOG_OUTDATED"]
    refused(s.dispatch("work.initiatives", level="personal"), "CATALOG_OUTDATED")


def test_a_personal_session_has_no_tenant_level(personal):
    for operation in ("work.initiatives", "work.initiative_counts"):
        error = refused(personal.dispatch(operation, level="tenant"), "INVALID_PARAMS")
        assert "initiatives" in error.hint


def test_run_history_and_errors_hold_no_word_of_the_owner_s(s):
    words = f"{MARKER} billing"
    id_ = start(s, words, goal=f"{MARKER} goal")
    task = new(s, f"{MARKER} task")
    link(s, words, f"{MARKER} task")
    ok(update(s, words, name=f"{MARKER} again", goal=f"{MARKER} other"))
    ok(set_status(s, f"{MARKER} again", "done"))
    errors = [
        s.dispatch("work.initiative_create", name=f"{MARKER} again", goal="x"),
        s.dispatch("work.initiative_show", initiative=f"{MARKER} agin"),
        s.dispatch("work.initiative_link", initiative=id_, things=[f"{MARKER} none"]),
        s.dispatch("work.initiatives", status="none", name=MARKER),
    ]
    assert all(not one.ok for one in errors)
    assert not any(MARKER in error.message for one in errors for error in one.errors)
    kept = rows("SELECT params_json || coalesce(result_json, '') FROM runs", module="runs")
    kept += rows("SELECT text FROM logs", module="runs")
    assert kept and not any(MARKER in one for (one,) in kept)
    assert ("work.initiatives", None) not in runs() and task


def test_a_kill_or_a_failure_halfway_makes_no_initiative(s, monkeypatch):
    def fails():
        raise RuntimeError("no disk")

    act_before(monkeypatch, WorkCatalog, "add", fails)
    assert not s.dispatch("work.initiative_create", name="Billing", goal=GOAL).ok
    assert names(s, archived=True) == []
    assert artifact(s, "find", type="initiative", status="all")["artifacts"] == []
    start(s, "Billing")


def test_a_name_that_someone_else_gave_meanwhile_stays(s, monkeypatch):
    id_ = start(s, "Billing")

    def meanwhile():
        with inline_session(modules=(toft_work.MODULE,)) as window:
            ok(update(window, id_, name="Theirs"))

    act_before(monkeypatch, Initiatives, "rename", meanwhile)
    refused(update(s, id_, name="Mine", goal="Another"), "INITIATIVE_RENAMED")
    assert (initiative(s, id_)["name"], initiative(s, id_)["goal"]) == ("Theirs", GOAL)
