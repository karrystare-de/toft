"""Screen 29, Artifacts, and what Ctrl+K and screen 4 find, as their pages ask for it (ticket 47):
every action is a dispatch, a read is recorded as no run, one level's page is told nothing of
another's, and personal's artifacts are read-only in a tenant."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from typing import Any

import pytest

from toft.console.screens import base
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.session import Session

from .conftest import failed

ACME = "/api/levels/acme/"
A = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
RUN = "01JF3ZK8Q2N4V6W8Y0A2C4E6G9"


# -- every request is a dispatch in its level ------------------------------------------------------


@pytest.mark.parametrize(
    ("target", "calls"),
    [
        ("artifacts", [("artifacts.find", {"wide": True, "limit": 51})]),
        (
            "artifacts?type=scope&tags=a,b&level=all&sort=-name&limit=100&text=q3",
            [("artifacts.find", {"type": "scope", "tags": "a,b", "level": "all", "sort": "-name",
                                 "text": "q3", "wide": True, "limit": 101})],
        ),
        ("artifacts?name=raw&exact=true", [("artifacts.find", {"name": "raw", "exact": "true",
                                                              "wide": True, "limit": 51})]),
        ("artifacts/counts?status=all&trash=false",
         [("artifacts.counts", {"status": "all", "trash": "false"})]),
        ("artifacts/words", [("artifacts.types", {})]),
        (f"artifacts/{A}/runs",
         [("runs.list", {"artifact": A, "wide": True, "all": True, "limit": 11})]),
        ("views?counted=true", [("artifacts.saved", {"counted": "true"})]),
        ("pages?limit=100&text=q3&with_pinned=true",
         [("artifacts.pages", {"limit": "100", "text": "q3", "with_pinned": "true"})]),
    ],
)  # fmt: skip
def test_what_the_page_reads_is_dispatched_with_recording_off(start, target, calls):
    rows: dict[str, Any] = {"artifacts.find": {"artifacts": []}, "artifacts.types": {"types": []},
                            }  # fmt: skip
    up = start(rows)
    assert up.browser.get(ACME + target).status == 200
    assert up.session("acme").calls == [("read", *call) for call in calls]


@pytest.mark.parametrize(
    ("target", "body", "operation", "params"),
    [
        (f"artifacts/{A}/tag", {"tags": ["x"]}, "artifacts.tag",
         {"id": A, "tags": ["x"], "as_known": True}),
        (f"artifacts/{A}/untag", {"tags": ["x"]}, "artifacts.untag", {"id": A, "tags": ["x"]}),
        (f"artifacts/{A}/describe", {"text": ""}, "artifacts.describe", {"id": A, "text": ""}),
        (f"artifacts/{A}/describe", {"text": "b", "was": "a"}, "artifacts.describe",
         {"id": A, "text": "b", "was": "a"}),
        (f"artifacts/{A}/stage", {"stage": "building"}, "artifacts.set_stage",
         {"id": A, "stage": "building"}),
        (f"artifacts/{A}/status", {"status": "superseded", "superseded_by": "B"},
         "artifacts.set_status", {"id": A, "status": "superseded", "superseded_by": "B"}),
        (f"artifacts/{A}/link", {"type": "explains", "target": "B"}, "artifacts.link",
         {"source": A, "type": "explains", "target": "B"}),
        ("links/L1/unlink", {}, "artifacts.unlink", {"link_id": "L1"}),
        ("views/save",
         {"name": "v", "filter": {"type": "scope"}, "columns": ["name"], "sort": None},
         "artifacts.views", {"action": "save", "name": "v", "filter": {"type": "scope"},
                             "columns": ["name"], "sort": None}),
        ("views/delete", {"name": "v"}, "artifacts.views", {"action": "delete", "name": "v"}),
        ("views/pin", {"name": "v"}, "artifacts.views", {"action": "pin", "name": "v"}),
        ("views/unpin", {"name": "v"}, "artifacts.views", {"action": "unpin", "name": "v"}),
        ("pages/visit", {"page": "runs", "title": "Runs"}, "artifacts.visit",
         {"page": "runs", "title": "Runs"}),
        ("pages/pin", {"page": "runs?status=failed", "title": "Runs: Failed", "name": "Broken"},
         "artifacts.views", {"action": "pin", "page": "runs?status=failed",
                             "title": "Runs: Failed", "name": "Broken"}),
        ("pages/pin", {"id": A, "place": 1}, "artifacts.views",
         {"action": "pin", "id": A, "place": 1}),
        ("pages/unpin", {"id": A}, "artifacts.views", {"action": "unpin", "id": A}),
        ("pages/move", {"page": "runs", "place": 2}, "artifacts.views",
         {"action": "move", "page": "runs", "place": 2}),
        ("pages/rename", {"page": "runs?status=failed", "name": None}, "artifacts.views",
         {"action": "rename", "page": "runs?status=failed", "name": None}),
        ("pages/forget", {}, "artifacts.views", {"action": "forget"}),
        ("many/tag", {"ids": [A], "tags": ["x"], "seen": {A: "1"}}, "artifacts.tag_many",
         {"ids": [A], "tags": ["x"], "seen": {A: "1"}}),
        ("many/untag", {"ids": [A], "tags": ["x"], "dry_run": True}, "artifacts.untag_many",
         {"ids": [A], "tags": ["x"], "dry_run": True}),
        ("many/archive", {"ids": [A], "seen": {A: "1"}}, "artifacts.archive_many",
         {"ids": [A], "seen": {A: "1"}}),
        ("many/kind", {"docs": [A], "kind": "note", "seen": {A: "1"}}, "docs.set_kind_many",
         {"docs": [A], "kind": "note", "seen": {A: "1"}}),
    ],
)  # fmt: skip
def test_what_changes_something_is_a_dispatch(start, target, body, operation, params):
    up = start()
    assert up.browser.post(ACME + target, body).status == 200
    assert up.session("acme").dispatched == [(operation, params)]


def test_the_page_says_whether_there_are_more_and_asks_for_no_more_than_it_may(start):
    rows = [{"id": str(i)} for i in range(1200)]
    up = start({"artifacts.find": lambda s, limit, **p: {"artifacts": rows[:limit]}})

    def asked(query: str) -> tuple[int, bool]:
        said = up.browser.get(f"{ACME}artifacts?{query}").json()
        return len(said["artifacts"]), said["more"]

    assert asked("") == (50, True) and asked("limit=100") == (100, True)
    assert asked("limit=99999") == (base.MOST, True)
    for odd in ("0", "-1", "x", "%D9%A1", "1e3"):
        assert asked(f"limit={odd}") == (50, True)


# -- over toft's own sessions ----------------------------------------------------------------------


def ok(reply) -> dict[str, Any]:
    assert reply.status == 200, reply.text
    return reply.json()


@pytest.fixture
def made(real) -> dict[str, str]:
    """An artifact in each level, by its level: `plan`, tagged."""
    ids = {}
    for level in ("personal", "acme", "beta"):
        with Session(level) as s:
            made = s.dispatch("storage.create", scope="plan", kind="folder", purpose=f"of {level}")
            (ids[level],) = made.raise_for_error().artifacts
            s.dispatch("artifacts.tag", id=ids[level], tags=[f"by-{level}"]).raise_for_error()
    return ids


def history(level: str) -> int:
    with Session(level, record=False, runs=False) as s:
        return len(s.dispatch("runs.list", all=True, limit=1000).report["runs"])


def test_the_page_is_told_that_runs_that_touched_it_were_deleted(start):
    up = start({"runs.list": {"runs": [], "deleted": "The runs from before then."}})
    said = up.browser.get(f"{ACME}artifacts/{A}/runs").json()
    assert said["deleted"] == "The runs from before then." and not said["runs"]


def test_searching_and_looking_around_adds_no_run(real, made):
    before = history("acme")
    for target in ("search?text=pl&part=true", "views", "pages", "artifacts?level=all",
                   "artifacts/counts",
                   f"artifacts/{made['acme']}", f"artifacts/{made['acme']}/runs"):  # fmt: skip
        ok(real.get(ACME + target))
    ok(real.post(f"{ACME}pages/visit", {"page": f"artifacts/{made['acme']}"}))
    assert history("acme") == before
    (recent,) = ok(real.get(f"{ACME}pages"))["recent"]
    assert (recent["id"], recent["name"]) == (made["acme"], "plan")


def test_a_level_is_told_nothing_of_another(real, made):
    """Neither its artifacts, nor what it pinned, saved or opened last."""
    for level in ("beta", "personal"):
        at = f"/api/levels/{level}/"
        ok(real.post(f"{at}pages/visit", {"page": f"artifacts/{made[level]}"}))
        ok(real.post(f"{at}pages/visit", {"page": "runs", "title": f"Runs of {level}"}))
        ok(real.post(f"{at}pages/pin", {"id": made[level]}))
        ok(real.post(f"{at}views/save", {"name": f"view of {level}", "filter": {}}))
    told = [
        real.get(ACME + target).text
        for target in ("artifacts?level=all&status=all", "artifacts/counts?level=all",
                       "search?text=plan", "search?text=by&part=true", "views?counted=true",
                       f"artifacts/{made['acme']}", "pages?with_pinned=true",
                       f"artifacts/{made['beta']}")
    ]  # fmt: skip
    assert not any(made["beta"] in text for text in told[:-1])  # the last was asked by its id
    assert not any("of beta" in text or "by-beta" in text for text in told)
    said = json.loads(told[4])
    assert said["views"] == []
    seen = json.loads(told[6])
    assert (seen["pins"], seen["recent"], seen["all"]) == ([], [], 0)
    assert json.loads(told[7])["error"]["code"] == "ARTIFACT_NOT_FOUND"
    listed = json.loads(told[0])["artifacts"]
    assert {(r["name"], r["read_only"]) for r in listed} == {
        ("plan", False), ("personal:plan", True),
    }  # fmt: skip
    # personal reads no tenant's
    mine = ok(real.get("/api/levels/personal/artifacts?status=all"))["artifacts"]
    assert [r["id"] for r in mine] == [made["personal"]]


def test_personals_artifact_opens_read_only_in_a_tenant(real, made):
    ref = f"personal:{made['personal']}"
    page = ok(real.get(f"{ACME}artifacts/{ref}"))
    assert page["artifact"]["name"] == "personal:plan"
    for part, body in (
        ("tag", {"tags": ["x"]}), ("untag", {"tags": ["by-personal"]}), ("describe", {"text": "x"}),
        ("stage", {"stage": "building"}), ("status", {"status": "archived"}),
        ("link", {"type": "explains", "target": made["acme"]}),
    ):  # fmt: skip
        reply = real.post(f"{ACME}artifacts/{ref}/{part}", body)
        assert (reply.status, reply.error["code"]) == (403, "PERSONAL_READ_ONLY"), part
    ok(real.post(f"{ACME}artifacts/{made['acme']}/link", {"type": "explains", "target": ref}))
    (link,) = ok(real.get(f"{ACME}artifacts/{ref}"))["links"]
    assert (link["direction"], link["id"]) == ("<-", made["acme"])  # the tenant's own link


def test_a_name_close_to_what_was_typed_is_shown_and_not_kept(real, made):
    with Session("acme") as s:
        s.dispatch("docs.new", title="Zqsecret plan").raise_for_error()
    typed = {"type": "explains", "target": "Zqsecrit plan"}
    reply = real.post(f"{ACME}artifacts/{made['acme']}/link", typed)
    assert reply.error["code"] == "ARTIFACT_NOT_FOUND"
    assert "Did you mean `Zqsecret plan`?" in reply.error["hint"]
    runs = toft_home() / "tenants" / "acme" / "catalogs" / "runs.sqlite"
    with closing(sqlite3.connect(runs)) as db:
        kept = "".join(db.iterdump())
    assert "Zqsecrit plan" in kept and "Zqsecret" not in kept


def test_each_change_is_a_run_and_its_undo_takes_back_just_that(real, made):
    with Session("acme") as s:  # a project, which has a stage
        (lab,) = s.dispatch("storage.create", scope="lab", kind="project").artifacts
        s.dispatch("artifacts.tag", id=lab, tags=["by-acme"]).raise_for_error()
    here = f"{ACME}artifacts/{lab}"

    def now() -> dict[str, Any]:
        return ok(real.get(here))["artifact"]

    before, runs = now(), history("acme")
    changes = [
        ("tag", {"tags": ["late"]}), ("untag", {"tags": ["by-acme"]}),
        ("describe", {"text": "new"}),
        ("stage", {"stage": "building"}), ("stage", {"stage": "archived"}),
        ("stage", {"stage": "captured"}), ("link", {"type": "part_of", "target": f"run:{RUN}"}),
    ]  # fmt: skip
    undo = [ok(real.post(f"{here}/{part}", body))["undo"] for part, body in changes[:-1]]
    assert history("acme") == runs + len(undo)
    assert ok(real.get(f"{here}/runs"))["runs"][0]["run_id"] == undo[-1]
    # the third can't be taken back alone once the stage went on; the others can, in any order
    stale = real.post(f"{ACME}changes/{undo[3]}/undo")
    assert (stale.status, stale.error["code"]) == (409, "CHANGED_SINCE")
    for run_id in (undo[0], undo[2], undo[1], undo[5], undo[4], undo[3]):
        ok(real.post(f"{ACME}changes/{run_id}/undo"))
    kept = ("tags", "description", "stage", "status")
    assert {k: now()[k] for k in kept} == {k: before[k] for k in kept}
    assert ok(real.post(f"{ACME}changes/{undo[0]}/undo"))["undone_before"] is True


def test_many_are_changed_as_the_list_showed_them_and_one_undo_takes_all_back(real):
    with Session("acme") as s:
        for at in range(200):
            s.dispatch("storage.create", scope=f"s{at:03}", kind="folder").raise_for_error()

    def rows() -> list[dict[str, Any]]:
        listed = ok(real.get(f"{ACME}artifacts?type=scope&status=all&sort=name&limit=200"))
        return listed["artifacts"]

    before, runs = rows(), history("acme")
    seen = {row["id"]: row["updated_at"] for row in before}
    ok(real.post(f"{ACME}artifacts/{before[7]['id']}/tag", {"tags": ["later"]}))
    now, asked = rows(), {"ids": list(seen), "seen": seen}
    dry = ok(real.post(f"{ACME}many/tag", {**asked, "tags": ["late/loads"], "dry_run": True}))
    assert (dry["changed"], dry["left"], rows()) == (199, 1, now)
    said = ok(real.post(f"{ACME}many/tag", {**asked, "tags": ["late/loads"]}))
    assert (said["changed"], said["left"], len(said["runs_made"])) == (199, 1, 1)
    assert [row["tags"] for row in rows()].count("late/loads") == 199
    gone = ok(real.post(f"{ACME}many/archive", {"ids": list(seen)[:50]}))
    assert [row["status"] for row in rows()].count("archived") == 50
    for run in (gone["undo"], said["undo"]):
        ok(real.post(f"{ACME}changes/{run}/undo"))
    told = ("id", "tags", "status", "stage")
    assert [[row[k] for k in told] for row in rows()] == [[row[k] for k in told] for row in now]
    assert history("acme") == runs + 6  # one each, the two undos among them, and the first tag


def test_one_level_undoes_no_change_of_another(real, made):
    run = ok(real.post(f"{ACME}artifacts/{made['acme']}/tag", {"tags": ["x"]}))["undo"]
    refused = real.post(f"/api/levels/beta/changes/{run}/undo")
    assert refused.error["code"] == "CHANGE_NOT_FOUND"


def test_the_page_shows_who_superseded_it_and_what_is_gone(real, made):
    with Session("acme") as s:
        newer = s.dispatch("storage.create", scope="plan2", kind="folder").artifacts[0]
    here = f"{ACME}artifacts/{made['acme']}"
    ok(real.post(f"{here}/status", {"status": "superseded", "superseded_by": newer}))
    page = ok(real.get(here))
    assert page["superseded_by"]["name"] == "plan2" and page["artifact"]["status"] == "superseded"
    gone = real.get(f"{ACME}artifacts/{RUN}")
    assert (gone.status, gone.error["code"]) == (404, "ARTIFACT_NOT_FOUND")


def test_a_wrong_view_or_filter_says_what_to_pass(real, made):
    bad = real.post(f"{ACME}views/save", {"name": "v", "filter": {"typ": "scope"}})
    assert bad.error["code"] == "INVALID_PARAMS" and "type" in bad.error["hint"]
    bad = real.get(f"{ACME}artifacts?type=scpe")
    assert bad.error["code"] == "INVALID_PARAMS" and "scope" in bad.error["hint"]
    secret = real.post(f"{ACME}artifacts/{made['acme']}/describe", {"text": "password=Zq7plum99"})
    assert secret.error["code"] == "SECRET_IN_TEXT" and "Zq7plum99" not in secret.text


def test_a_failure_of_one_part_is_the_pages_failure(start):
    up = start({"artifacts.get": {"id": A, "superseded_by": None}, "artifacts.related": failed(
        "artifacts.related", "CATALOG_LOCKED", ErrorCategory.RESOURCE)})  # fmt: skip
    assert up.browser.get(f"{ACME}artifacts/{A}").error["code"] == "CATALOG_LOCKED"
