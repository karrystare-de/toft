"""How the console's screens were left, as a page asks for it and keeps it (ticket 135): by level
and screen, in no run, without a filter on what is gone since."""

from __future__ import annotations

from typing import Any

import pytest

from toft.core.errors import ErrorCategory

from .conftest import Browser, failed

ACME, BETA = "/api/levels/acme/", "/api/levels/beta/"
PERSONAL = "/api/levels/personal/"
A = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"


def test_a_page_reads_its_own_and_keeps_what_changed(start):
    up = start({"artifacts.screen": {"screen": "runs", "kept": {"status": "failed"}}})
    said = up.browser.get(f"{ACME}screens/runs").json()
    assert said == {"kept": {"status": "failed"}, "names": {}, "gone": [], "warnings": []}
    body = {"changed": {"status": "none", "module": ""}}
    assert up.browser.post(f"{ACME}screens/storage%2Ftrash", body).status == 200
    assert up.session("acme").calls == [
        ("read", "artifacts.screen", {"screen": "runs"}),
        ("dispatch", "artifacts.keep_screen", {"screen": "storage/trash", **body}),
    ]


def test_the_menu_says_what_every_level_shares_too(start):
    shared = {"personal:artifacts.screen": {"screen": "everywhere", "kept": {"folded": "yes"}}}
    up = start({"artifacts.screen": {"screen": "menu", "kept": {"Data": "open"}}, **shared})
    said = up.browser.get(f"{ACME}screens/menu").json()
    assert (said["kept"], said["everywhere"]) == ({"Data": "open"}, {"folded": "yes"})


def went(name: str, value: str, why: str = "gone", called: str | None = "") -> dict[str, Any]:
    return {"filter": name, "value": value, "name": value if called == "" else called, "why": why}


def named(status: str, name: str | None) -> dict[str, Any]:
    return {"artifacts.named": {"artifacts": [{"id": A, "status": status, "name": name}]}}


@pytest.mark.parametrize(
    ("screen", "kept", "answers", "rest", "gone"),
    [
        ("tasks", {"initiative": A, "due": "late"}, named("archived", "Billing"), {"due": "late"},
         [went("initiative", A, "archived", "Billing")]),
        ("designs", {"initiative": A}, named("missing", None), {},
         [went("initiative", A, called=None)]),
        ("designs", {"initiative": "none"}, {}, {"initiative": "none"}, []),
        ("designs", {"project": "etl"}, {"docs.design_list": {"projects": [{"name": "other"}]}},
         {}, [went("project", "etl")]),
        ("artifacts", {"type": "slide", "status": "archived"},
         {"artifacts.types": {"types": [{"type": "document"}]}}, {"status": "archived"},
         [went("type", "slide")]),
        ("knowledge", {"kind": "essay", "stage": "designed"},
         {"docs.kinds": {"kinds": [{"name": "note"}]}}, {"stage": "designed"},
         [went("kind", "essay")]),
        ("inbox", {"kind": "essay"}, {"docs.kinds": {"kinds": [{"name": "note"}]}}, {},
         [went("kind", "essay")]),
        ("inbox", {"kind": "file"}, {"docs.kinds": {"kinds": []}}, {"kind": "file"}, []),
        ("inbox", {"kind": "task"}, {"docs.kinds": {"kinds": []}}, {"kind": "task"}, []),
        ("storage/doctor", {"of": "nothing"}, {}, {}, [went("of", "nothing")]),
    ],
)  # fmt: skip
def test_a_filter_on_what_is_gone_is_left_out_and_said(start, screen, kept, answers, rest, gone):
    up = start({"artifacts.screen": {"screen": screen, "kept": kept}, **answers})
    said = up.browser.get(f"{ACME}screens/{screen.replace('/', '%2F')}").json()
    assert (said["kept"], said["gone"]) == (rest, gone)


def test_of_several_tags_the_others_stay(start):
    def find(_session: Any, **params: Any) -> dict[str, Any]:
        assert (params["status"], params["level"]) == ("all", "all")
        return {"artifacts": [{}] if params["tags"] == ["q3"] else []}

    up = start({"artifacts.screen": {"kept": {"tags": "gone one,q3"}}, "artifacts.find": find})
    said = up.browser.get(f"{ACME}screens/artifacts").json()
    assert said["kept"] == {"tags": "q3"}
    assert [one["name"] for one in said["gone"]] == ["gone one"]


def test_what_is_there_says_its_name_and_what_can_t_be_told_stays(start):
    kept = {"artifacts.screen": {"kept": {"initiative": A}}}
    said = start({**kept, **named("active", "Billing")}).browser.get(f"{ACME}screens/tasks").json()
    assert (said["kept"], said["names"], said["gone"]) == (
        {"initiative": A},
        {"initiative": "Billing"},
        [],
    )
    broken = failed("artifacts.named", "CATALOG_BUSY", ErrorCategory.RESOURCE, "locked")
    said = start({**kept, "artifacts.named": broken}).browser.get(f"{ACME}screens/tasks").json()
    assert (said["kept"], said["gone"]) == ({"initiative": A}, [])


def _runs(browser: Browser, level: str) -> set[str]:
    return {run["operation"] for run in browser.get(f"{level}runs?all=true").json()["runs"]}


def test_over_toft_s_own_sessions_it_is_kept_by_level_and_makes_no_run(real):
    changed = {"status": "failed"}
    assert real.post(f"{ACME}screens/runs", {"changed": changed}).status == 200
    said = real.post(f"{PERSONAL}screens/everywhere", {"changed": {"folded": "yes"}}).json()
    assert "runs_made" not in said
    assert real.get(f"{ACME}screens/runs").json()["kept"] == changed
    assert real.get(f"{BETA}screens/runs").json()["kept"] == {}
    assert real.get(f"{BETA}screens/menu").json()["everywhere"] == {"folded": "yes"}
    assert real.get(f"{PERSONAL}screens/menu").json()["everywhere"] == {"folded": "yes"}
    assert _runs(real, ACME) == _runs(real, PERSONAL) == set()


def test_over_toft_s_own_sessions_a_tag_that_nothing_has_is_left_out(real):
    assert (
        real.post(f"{ACME}screens/knowledge", {"changed": {"tags": "q3", "kind": "note"}}).status
        == 200
    )
    said = real.get(f"{ACME}screens/knowledge").json()
    assert said["kept"] == {"kind": "note"}
    assert said["gone"] == [{"filter": "tags", "value": "q3", "name": "q3", "why": "gone"}]
