"""Personal's tasks from a tenant, an archived tenant, and an older personal catalog."""

from __future__ import annotations

import pytest

from .conftest import listed, new, ok, refused, rows, runs, show, titles


def test_personal_s_tasks_are_read_from_a_tenant(s, personal):
    mine = new(personal, "Buy a gift", due="today", description="A book")
    new(s, "Call", due="today")
    found = {one["title"]: one for one in listed(s)}
    assert set(found) == {"Call", "personal:Buy a gift"}
    line = found["personal:Buy a gift"]
    assert (line["id"], line["level"], line["read_only"]) == (f"personal:{mine}", "personal", True)
    assert titles(s, level="tenant") == ["Call"]
    assert titles(s, level="personal") == ["personal:Buy a gift"]
    for ref in (f"personal:{mine}", "personal:buy a gift"):
        task = show(s, ref)
        assert (task["description"], task["read_only"]) == ("A book", True)
    assert titles(personal) == ["Buy a gift"]
    assert ok(s.dispatch("work.counts"))["open"] == 1
    assert ok(s.dispatch("work.counts", level="personal"))["today"] == 1


def test_no_change_reaches_personal_from_a_tenant(s, personal):
    mine = new(personal, "Buy a gift")
    own = new(s, "Call")
    ref = f"personal:{mine}"
    before = rows("SELECT * FROM tasks", level="personal")
    for operation, params in (
        ("work.create", {"title": "personal:Another"}),
        ("work.create", {"title": "x", "parent": ref}),
        ("work.set_status", {"status": "done", "tasks": [ref]}),
        ("work.set_status", {"status": "done", "tasks": [own, "personal:Buy a gift"]}),
        ("work.update", {"task": ref, "due": "today"}),
        ("work.update", {"task": own, "parent": ref}),
    ):
        refused(s.dispatch(operation, **params), "PERSONAL_READ_ONLY")
    assert rows("SELECT * FROM tasks", level="personal") == before
    assert show(s, own)["status"] == "open"


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("work.create", {"title": "y"}),
        ("work.set_status", {"status": "done", "tasks": ["x"]}),
        ("work.update", {"task": "x", "due": "today"}),
        ("work.undo", {"run_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV"}),
        ("work.doctor", {"repair": True}),
    ],
)
def test_an_archived_tenant_s_tasks_are_read_and_never_changed(operation, params, s):
    import toft_work
    from toft.testing import inline_session, tenant_command

    new(s, "x")
    s.close()
    tenant_command("tenant.archive", name="t")
    with inline_session(modules=(toft_work.MODULE,)) as archived:
        assert titles(archived) == ["x"] and show(archived, "x")["read_only"] is True
        refused(archived.dispatch(operation, **params), "TENANT_ARCHIVED")
        assert titles(archived) == ["x"]


def test_an_older_personal_catalog_is_left_out_with_how_to_bring_it_in(s, personal):
    new(personal, "Buy a gift")
    new(s, "Call")
    rows("PRAGMA user_version = 0", level="personal")
    result = s.dispatch("work.list")
    assert [one["title"] for one in ok(result)["tasks"]] == ["Call"]
    (warning,) = result.warnings
    assert warning.code == "CATALOG_OUTDATED" and "personal work list" in warning.hint
    refused(s.dispatch("work.list", level="personal"), "CATALOG_OUTDATED")
    parted = s.dispatch("work.list", parent="Call")  # whose subtasks are of its own level
    assert ok(parted)["tasks"] == [] and parted.warnings == ()


def test_the_order_and_the_limit_are_of_both_levels_together(s, personal):
    for session, title, given in (
        (s, "3", {"due": "24 Dec"}), (s, "1", {"due": "today", "priority": "high"}),
        (s, "5", {}), (personal, "2", {"due": "today"}), (personal, "4", {"due": "25 Dec"}),
    ):  # fmt: skip
        new(session, title, **given)
    own = [title.removeprefix("personal:") for title in titles(s)]
    assert own == ["1", "2", "3", "4", "5"]
    report = ok(s.dispatch("work.list", limit=3))
    assert [one["due"][-2:] for one in report["tasks"]] == ["21", "21", "24"]
    assert report["total"] == 5


def test_a_personal_session_has_no_tenant_level(personal):
    for operation in ("work.list", "work.counts"):
        refused(personal.dispatch(operation, level="tenant"), "INVALID_PARAMS")


def test_a_link_to_a_task_shows_from_both_sides(s):
    """A task links to any artifact or run with the fixed link types, and a task page shows the
    links it makes and those made to it."""
    scope = ok(s.dispatch("storage.create", scope="erp"))["id"]
    task, other = new(s, "Load erp"), new(s, "Before it")
    run = rows("SELECT id FROM runs WHERE operation = 'storage.create'", module="runs")[0][0]
    ok(s.dispatch("artifacts.link", source=task, type="references", target=scope))
    ok(s.dispatch("artifacts.link", source=task, type="mentions", target=f"run:{run}"))
    ok(s.dispatch("artifacts.link", source=other, type="part_of", target=task))
    links = {(one["direction"], one["type"], one["id"]) for one in show(s, task)["links"]}
    assert links == {
        ("->", "references", scope),
        ("->", "mentions", f"run:{run}"),
        ("<-", "part_of", other),
    }
    refused(s.dispatch("artifacts.link", source=task, type="about", target=scope), "INVALID_PARAMS")
    assert ("work.show", None) not in runs()
