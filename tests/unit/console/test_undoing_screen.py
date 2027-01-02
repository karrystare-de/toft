"""Which runs can still be undone, and by what: Undo on a run's page, Ctrl+Z for what another tab
changed, and the undo itself (ticket 118)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from toft.core.errors import ErrorCategory
from toft.session import Session, operations

from .conftest import failed
from .test_storage_screen import make

ACME = "/api/levels/acme/"
RUN, OTHER, UNDO = (f"01JF3ZK8Q2N4V6W8Y0A2C4E6G{n}" for n in (9, 1, "B"))
NOW = "2026-12-22T14:00:00.000+00:00"
KEEPERS = ("artifacts", "day", "docs", "inbox", "parcel", "schedule")
NO_CHANGE = {f"{module}.undoable": {"changes": []} for module in KEEPERS}


def ok(reply) -> dict[str, Any]:
    assert reply.status == 200, reply.text
    return reply.json()


def told(browser) -> list[tuple[str, str | None]]:
    """What the page is told that can be undone: each run's operation and what it was about."""
    changes = ok(browser.get(ACME + "changes"))["changes"]
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT.*", one["at"]) for one in changes)
    ids = [one["run_id"] for one in changes]
    assert ids == sorted(ids, reverse=True)
    return [(one["operation"], one["about"]) for one in changes]


def can_be_undone(browser, run_id: str) -> bool:
    return ok(browser.get(f"{ACME}runs/{run_id}"))["undo"]


def undo(browser, run_id: str) -> dict[str, Any]:
    return ok(browser.post(f"{ACME}changes/{run_id}/undo", {}))


def trashed(scope: str) -> str:
    """The run that moved a scope to the trash: the page starts one, and does not wait for it."""
    with Session("acme", opened_by="console") as session:
        return session.dispatch("storage.trash", scope=scope).raise_for_error().run_id


def runs(level: str = "acme") -> int:
    with Session(level, record=False) as session:
        return session.dispatch("runs.counts").report["counts"][0]["runs"]


def test_each_kind_of_change_is_told_and_taken_back(real):
    """One of each module that keeps what it changed, the words of the level, and a scope in the
    trash: each once, by the operation its module has for it."""
    make(raw="folder", old="folder")
    made = [
        ok(real.post(f"{ACME}artifacts/raw/tag", {"tags": ["late"]}))["undo"],
        ok(real.post(f"{ACME}tasks/create", {"title": "Ask for it"}))["undo"],
        ok(real.post(f"{ACME}settings/words", {"words": ["Contoso"], "base": 0}))["undo"],
        trashed("old"),
    ]
    before = runs()
    assert [operation for operation, _ in told(real)] == [
        "storage.trash", "tenant.set_promote_words", "work.create", "artifacts.tag",
    ]  # fmt: skip
    # by its name: the first text of a task's params is any word of them
    assert [about for _, about in told(real)] == ["old", "acme", "Ask for it", "raw"]
    assert [can_be_undone(real, run) for run in made] == [True] * 4
    assert runs() == before  # what is asked to show it is no run
    for run in made:
        undo(real, run)
        assert not can_be_undone(real, run)
        again = real.post(f"{ACME}changes/{run}/undo", {})  # the first one's answer got lost
        assert ok(again)["undone_before"] is True
    assert told(real) == []
    with Session("acme", record=False) as session:
        names = [s["name"] for s in session.dispatch("storage.list").report["scopes"]]
        assert "old" in names
        assert session.dispatch("tenant.settings", name="acme").report["promote_words"] == []


def test_a_change_made_in_a_terminal_is_undone_on_its_page_and_by_no_key(real):
    """Ctrl+Z takes back what the console did; the page of a run says which run it is of."""
    make(raw="folder")
    with Session("acme") as session:
        run = session.dispatch("artifacts.tag", id="raw", tags=["late"]).run_id
    assert told(real) == [] and can_be_undone(real, run)


def test_one_change_of_many_names_one_and_says_how_many_more_there_are(real):
    """After a reload the page has no words of its own for it: "of raw" alone would be wrong."""
    make(raw="folder", old="folder")
    ids = [one["id"] for one in ok(real.get(ACME + "artifacts"))["artifacts"]]
    ok(real.post(f"{ACME}artifacts/raw/tag", {"tags": ["late"]}))
    ok(real.post(f"{ACME}many/tag", {"ids": ids, "tags": ["q3"]}))
    changes = ok(real.get(ACME + "changes"))["changes"]
    assert [(one["operation"], one["others"]) for one in changes] == [
        ("artifacts.tag_many", len(ids) - 1), ("artifacts.tag", 0),
    ]  # fmt: skip


def test_the_run_that_took_words_back_can_be_undone_but_ctrl_z_does_not_go_round(real):
    first = ok(real.post(f"{ACME}settings/words", {"words": ["Contoso"], "base": 0}))["undo"]
    again = undo(real, first)["undo"]
    assert told(real) == [] and can_be_undone(real, again)
    undo(real, again)
    assert ok(real.get(f"{ACME}settings"))["promote_words"] == ["Contoso"]
    assert told(real) == [("tenant.set_promote_words", "acme")]  # it is in effect again
    reply = real.post(f"{ACME}changes/{first}/undo")  # so nobody says that it was undone before
    assert (reply.status, reply.error["code"]) == (409, "CHANGED_SINCE")


def test_a_change_that_went_on_with_another_run_s_is_taken_back_as_that_one_s(start):
    """Its module keeps it by the run that began it, which failed; its report says so."""
    report = {"undo": OTHER, "project": "orders"}
    ran = {"run_id": RUN, "operation": "docs.start_project", "status": "success"}
    kept = {"run_id": OTHER, "operation": "docs.start_project", "artifact": "A1"}
    listed = {**ran, "about": "The design", "at": NOW, "params": {}, "report": report,
              "artifacts": ["S1", "A1"]}  # fmt: skip
    undone = {**listed, "run_id": UNDO, "operation": "docs.undo", "params": {"run_id": OTHER}}
    ended = [listed]
    up = start({"runs.show": {**ran, "result": {"report": report}}, "runs.kept": {"asks_for": []},
                "runs.ended": lambda s, **_: {"runs": ended},
                "artifacts.named": lambda s, ids: {
                    "artifacts": [{"name": {"S1": "a scope", "A1": "orders"}[one]} for one in ids]
                },
                **NO_CHANGE, "work.undoable": {"changes": []}, "tenant.settings": {"changes": []},
                "storage.trash_list": {"trash": []}, "docs.undoable": {"changes": [kept]},
                "docs.undo": {}})  # fmt: skip
    assert can_be_undone(up.browser, RUN)
    (told,) = ok(up.browser.get(ACME + "changes"))["changes"]
    assert (told["run_id"], told["about"], told["undoable"]) == (RUN, "orders", True)
    undo(up.browser, RUN)
    assert up.session("acme").dispatched == [("docs.undo", {"run_id": OTHER})]
    ended.insert(0, undone)  # in a terminal, by the run that its report named
    assert ok(up.browser.get(ACME + "changes"))["changes"] == []


def test_what_went_to_the_trash_over_an_hour_ago_has_no_undo(start):
    row = {"run_id": RUN, "value": "T", "parent_operation": None}
    up = start({"runs.show": {"run_id": RUN, "operation": "storage.trash", "status": "success"},
                "runs.kept": {"asks_for": []}, "storage.trash_list": {"trash": [{"trash_id": "T"}]},
                "runs.latest": lambda s, **_: {"latest": [row]}})  # fmt: skip
    for minutes, still in ((58, True), (62, False)):
        row["finished_at"] = (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()
        assert can_be_undone(up.browser, RUN) is still


def test_a_scope_that_went_to_the_trash_with_something_larger_does_not_come_back_alone(start):
    at = datetime.now(UTC).isoformat()
    row = {"run_id": RUN, "value": "T", "finished_at": at, "parent_operation": None}
    up = start({"runs.show": {"run_id": RUN, "operation": "storage.trash", "status": "success"},
                "runs.kept": {"asks_for": []}, "storage.trash_list": {"trash": [{"trash_id": "T"}]},
                "runs.latest": lambda s, **_: {"latest": [row]}})  # fmt: skip
    assert can_be_undone(up.browser, RUN)
    row["parent_operation"] = "library.remove_all"
    assert not can_be_undone(up.browser, RUN)


def test_what_left_the_trash_has_no_undo(start):
    """It was restored, or it is gone for good."""
    at = datetime.now(UTC).isoformat()
    row = {"run_id": RUN, "value": "T", "finished_at": at, "parent_operation": None}
    trash = {"trash": [{"trash_id": "OTHER"}]}
    up = start({"runs.show": {"run_id": RUN, "operation": "storage.trash", "status": "success"},
                "runs.kept": {"asks_for": []}, "storage.trash_list": trash,
                "runs.latest": lambda s, **_: {"latest": [row]}})  # fmt: skip
    assert not can_be_undone(up.browser, RUN)
    trash["trash"].append({"trash_id": "T"})
    assert can_be_undone(up.browser, RUN)


def test_a_change_that_ended_in_part_can_be_undone_and_one_that_failed_not(start):
    shown = {"run_id": RUN, "operation": "work.update"}
    up = start({"runs.show": shown, "runs.kept": {"asks_for": []},
                "work.undoable": {"changes": [{"run_id": RUN}]}})  # fmt: skip
    for status, can in (("partial", True), ("failed", False), ("running", False)):
        shown["status"] = status
        assert can_be_undone(up.browser, RUN) is can


def test_a_run_that_can_t_be_read_is_not_taken_back_as_another_module_s(start):
    """Which module made the change is not known, so none is asked: the next press tries again."""
    up = start({"runs.show": failed("runs.show", "CATALOG_BUSY", ErrorCategory.RESOURCE)})
    error = up.browser.post(f"{ACME}changes/{RUN}/undo", {}).error
    assert (error["code"], "over" in error) == ("CATALOG_BUSY", False)
    assert up.session("acme").dispatched == []


def test_a_run_that_changed_nothing_has_no_undo(real):
    make(old="folder")
    with Session("acme") as session:
        listed = session.dispatch("storage.list").run_id
        dry = session.dispatch("storage.trash", scope="old", dry_run=True).run_id
        refused = session.dispatch("artifacts.tag", id="nothing", tags=["x"]).run_id
        made = session.dispatch("storage.create", scope="new", kind="folder").run_id
    assert [can_be_undone(real, run) for run in (listed, dry, refused, made)] == [False] * 4


def test_each_module_with_an_undo_says_what_it_can_undo():
    names = {info.name for info in operations()}
    with_undo = {name for name in names if name.endswith(".undo")}
    assert {"artifacts.undo", "docs.undo", "work.undo"} <= with_undo
    assert {f"{name}able" for name in with_undo} <= names


def test_the_page_of_a_run_asks_only_the_module_that_made_the_change(start):
    up = start({"runs.show": {"run_id": RUN, "operation": "work.update", "status": "success"},
                "work.undoable": {"changes": [{"run_id": RUN}]}, "runs.kept": {"asks_for": []},
                })  # fmt: skip
    assert ok(up.browser.get(f"{ACME}runs/{RUN}"))["undo"] is True
    asked = [operation for _, operation, _ in up.session("acme").calls]
    assert [one for one in asked if one.endswith(".undoable")] == ["work.undoable"]


@pytest.mark.parametrize(
    "read", ["runs.ended", "work.undoable", "tenant.settings", "storage.trash_list"]
)
def test_that_a_catalog_can_t_be_read_does_not_say_that_nothing_can_be_undone(start, read):
    """The page takes what is missing in the list for a change that is over, and what is newest in
    it for the last change there is."""
    busy = failed(read, "CATALOG_BUSY", ErrorCategory.RESOURCE)
    others = {"work.undoable": {"changes": []}, "tenant.settings": {"changes": []}}
    up = start({**NO_CHANGE, **others, read: busy})
    assert up.browser.get(ACME + "changes").error["code"] == "CATALOG_BUSY"


def test_the_page_of_a_run_is_there_when_nobody_can_say_whether_it_can_be_undone(start):
    busy = failed("work.undoable", "CATALOG_BUSY", ErrorCategory.RESOURCE)
    up = start({"runs.show": {"run_id": RUN, "operation": "work.update", "status": "success"},
                "runs.kept": {"asks_for": []}, "work.undoable": busy})  # fmt: skip
    said = up.browser.get(f"{ACME}runs/{RUN}")
    assert (ok(said)["run_id"], ok(said)["undo"]) == (RUN, False)
    assert [one["code"] for one in ok(said)["warnings"]] == ["CATALOG_BUSY"]
