"""Screen 13, the knowledge graph, and the graph on each artifact's page, as they ask for it
(ticket 54): a read that is no run, personal's artifacts drawn in a tenant and marked, and
nothing of a tenant in personal or in another one."""

from __future__ import annotations

from typing import Any

import pytest

from toft.console.screens import graph
from toft.contracts import Issue
from toft.session import Session, TenantCommands

from .conftest import result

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
    ],
)  # fmt: skip
def test_the_graph_is_one_dispatch_with_recording_off(start, target, params):
    up = start({"artifacts.graph": NONE})
    assert up.browser.get(ACME + target).status == 200
    assert up.session("acme").calls == [("read", "artifacts.graph", {**params, "counted": True})]


def test_the_page_says_itself_that_the_limit_cut_and_every_other_warning_is_passed_on(start):
    said = [Issue("GRAPH_CUT", "showing 500 of 900", "--limit"), Issue("OTHER", "left out", "Do.")]
    up = start({"artifacts.graph": result("artifacts.graph", NONE, warnings=tuple(said))})
    assert [w["code"] for w in up.browser.get(ACME).json()["warnings"]] == ["OTHER"]


def test_more_links_than_the_page_can_draw_are_cut_and_it_is_told(start):
    link = {"id": "L", "source": A, "type": "explains", "target": A, "written_by": "owner"}
    links = [link] * (graph.LINKS + 1)
    up = start({"artifacts.graph": lambda s, **p: {**NONE, "links": links}})
    said = up.browser.get(ACME).json()
    assert len(said["links"]) == graph.LINKS and said["more_links"] is True
    links.pop()
    assert up.browser.get(ACME).json()["more_links"] is False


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
