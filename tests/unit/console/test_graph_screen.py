"""Screen 13, the knowledge graph, and the graph on each artifact's page, as they ask for it
(ticket 54): a read that is no run, personal's artifacts drawn in a tenant and marked, and
nothing of a tenant in personal or in another one."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from toft.console.screens import graph
from toft.contracts import Issue
from toft.core.sizes import Progress
from toft.session import Session, TenantCommands
from toft.vault import portable

from .conftest import START_S, result
from .test_backups_screen import PASSPHRASE, back_up, begin, call, ended

ACME = "/api/levels/acme/graph"
A = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
NONE = {"nodes": [], "links": [], "counts": []}


@pytest.mark.parametrize(
    ("target", "params"),
    [
        ("?limit=500", {"limit": 500}),
        (
            "?kinds=design,scope&tags=a,b&level=personal&link_types=explains&linked=true&limit=60",
            {"kinds": "design,scope", "tags": "a,b", "level": "personal",
             "link_types": "explains", "linked": "true", "limit": 60},
        ),
        (f"?id={A}&depth=3&limit=500", {"id": A, "depth": "3", "limit": 500}),
        ("?limit=100000", {"limit": graph.NODES}),  # no more than the page can draw
        ("?limit=60&unless_state=5f0c", {"limit": 60, "unless_state": "5f0c"}),
    ],
)  # fmt: skip
def test_the_graph_is_one_dispatch_with_recording_off(start, target, params):
    up = start({"artifacts.graph": NONE})
    assert up.browser.get(ACME + target).status == 200
    always = {"counted": True, "link_limit": graph.LINKS}
    asked = {"unless_state": "", **params, **always}
    assert up.session("acme").calls == [("read", "artifacts.graph", asked)]


@pytest.mark.parametrize("links_cut", [True, False])
def test_the_page_says_itself_what_was_cut_and_every_other_warning_is_passed_on(start, links_cut):
    codes = ["GRAPH_CUT", "GRAPH_RUNS_CUT", "OTHER", *(["GRAPH_LINKS_CUT"] if links_cut else [])]
    said = tuple(Issue(code, "showing 500 of 900", "Do.") for code in codes)
    up = start({"artifacts.graph": result("artifacts.graph", NONE, warnings=said)})
    answer = up.browser.get(ACME).json()
    assert [w["code"] for w in answer["warnings"]] == ["OTHER"]
    assert answer["more_links"] is links_cut


def ok(reply) -> dict[str, Any]:
    assert reply.status == 200, reply.text
    return reply.json()


@pytest.fixture
def made(real) -> dict[str, str]:
    """A scope in each level, by its level; acme's explains personal's."""
    ids = {}
    for level in ("personal", "acme", "beta"):
        with Session(level) as s:
            made = s.dispatch("storage.create", scope=f"plan-{level}", kind="folder")
            (ids[level],) = made.raise_for_error().artifacts
    with Session("acme") as s:
        target = f"personal:{ids['personal']}"
        s.dispatch(
            "artifacts.link", source=ids["acme"], type="explains", target=target
        ).raise_for_error()
    return ids


def test_the_page_is_told_when_nothing_changed_and_gets_the_graph_when_something_did(real, made):
    first = ok(real.get(ACME))
    again = ok(real.get(f"{ACME}?unless_state={first['state']}"))
    assert (first["unchanged"], again["unchanged"]) == (False, True)
    assert (again["state"], again["nodes"], again["links"]) == (first["state"], [], [])
    with Session("personal") as s:
        s.dispatch("artifacts.tag", id=made["personal"], tags=["q3"]).raise_for_error()
    after = ok(real.get(f"{ACME}?unless_state={first['state']}"))
    assert after["unchanged"] is False and len(after["nodes"]) == len(first["nodes"])


def test_loading_filtering_and_neighbours_add_no_run(real, made):
    def history() -> int:
        with Session("acme", record=False, runs=False) as s:
            return len(s.dispatch("runs.list", all=True, limit=1000).report["runs"])

    before = history()
    for more in ("", "?linked=true&kinds=folder", f"?id={made['acme']}&depth=2"):
        ok(real.get(ACME + more))
    assert history() == before


def test_a_tenants_graph_has_personals_marked_and_no_other_tenant(real, made):
    said = real.get(ACME)
    drawn = {(n["id"], n["name"], n["level"]) for n in ok(said)["nodes"]}
    theirs = f"personal:{made['personal']}"
    assert (made["acme"], "plan-acme", "tenant") in drawn
    assert (theirs, "personal:plan-personal", "personal") in drawn
    assert "plan-beta" not in said.text and made["beta"] not in said.text
    assert [(x["source"], x["target"]) for x in ok(said)["links"]] == [(made["acme"], theirs)]
    near = ok(real.get(f"{ACME}?id={theirs}"))["nodes"]  # its page in acme shows both levels too
    assert [n["id"] for n in near] == [theirs, made["acme"]]
    # and personal's own has nothing of any tenant, not even that acme links to it
    mine = real.get("/api/levels/personal/graph")
    assert {n["level"] for n in ok(mine)["nodes"]} == {"personal"} and ok(mine)["links"] == []
    assert not any(made[t] in mine.text or f"plan-{t}" in mine.text for t in ("acme", "beta"))
    refused = real.get("/api/levels/personal/graph?level=tenant")
    assert refused.error["code"] == "INVALID_PARAMS"


def test_an_archived_tenant_is_still_drawn(real, made):
    with TenantCommands() as commands:
        commands.dispatch("tenant.archive", name="acme").raise_for_error()
    assert made["acme"] in {n["id"] for n in ok(real.get(ACME))["nodes"]}


def test_a_filter_it_does_not_take_and_an_artifact_that_is_gone_say_so(real, made):
    assert real.get(f"{ACME}?typ=x").error["code"] == "INVALID_REQUEST"
    wrong = real.get(f"{ACME}?link_types=explain").error
    assert wrong["code"] == "INVALID_PARAMS" and "explains" in wrong["hint"]
    assert real.get(f"{ACME}?id={A}").error["code"] == "ARTIFACT_NOT_FOUND"


# -- a restore, which puts another level in the place of this one ----------------------------------


@pytest.fixture
def fast_exports(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(portable, "LOG2_N", min(portable.LOG2_N_ACCEPTED))


def add_and_link(level: str, name: str, target: str) -> str:
    """A scope of `level` that explains `target`: its id."""
    with Session(level) as s:
        (new,) = s.dispatch("storage.create", scope=name).raise_for_error().artifacts
        s.dispatch("artifacts.link", source=new, type="explains", target=target).raise_for_error()
    return new


@pytest.mark.parametrize("level", ["acme", "personal"])
def test_after_a_restore_the_graph_is_the_level_as_restored(real, made, fast_exports, level):
    """Also personal's in the graph of a tenant, which has read them before."""
    near = f"?id={'personal:' if level == 'personal' else ''}{made[level]}"
    name = back_up(real, level)
    before = ok(real.get(ACME)), ok(real.get(ACME + near))
    gone = add_and_link(level, "of-later", made[level])
    for more in ("", near):
        assert gone in real.get(ACME + more).text
    done = call(real, "backup.restore", level, name=name, passphrase=PASSPHRASE)
    assert done["status"] == "success", done
    after = ok(real.get(ACME)), ok(real.get(ACME + near))
    for old, now in zip(before, after, strict=True):
        assert {n["id"] for n in now["nodes"]} == {n["id"] for n in old["nodes"]}
        assert now["links"] == old["links"] and gone not in str(now)
    prefix = "personal:" if level == "personal" else ""
    assert real.get(f"{ACME}?id={prefix}{gone}").error["code"] == "ARTIFACT_NOT_FOUND"


@pytest.mark.parametrize("level", ["acme", "personal"])
def test_while_a_level_is_restored_its_graph_says_so_and_a_tenants_goes_on_with_personals(
    real, made, fast_exports, monkeypatch, level
):
    name = back_up(real, level)
    began, go = threading.Event(), threading.Event()
    adds = Progress.add

    def add(self: Progress, count: int) -> None:
        began.set()
        assert go.wait(START_S)
        adds(self, count)

    params = {"name": name, "passphrase": PASSPHRASE}
    asks = begin(real, "backup.restore", params, level=level)["asks"]
    with monkeypatch.context() as patch:
        patch.setattr(Progress, "add", add)
        try:
            run = begin(real, "backup.restore", params, level=level, confirmed=asks)["started"]
            assert began.wait(START_S)
            said = real.get(ACME)
        finally:
            go.set()
    assert ended(real, run, level=level)["status"] == "success"
    drawn = {made["acme"], f"personal:{made['personal']}"}
    if level == "acme":
        assert said.error["code"] == "LEVEL_BUSY" and "backup.restore" in said.error["message"]
    else:  # until the last moment it is all there
        assert {n["id"] for n in ok(said)["nodes"]} == drawn
    assert {n["id"] for n in ok(real.get(ACME))["nodes"]} == drawn
