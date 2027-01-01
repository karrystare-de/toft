"""How the console's screens were left, as a page asks for it and keeps it (ticket 135): by level
and screen, in no run, without a filter on what is gone since."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts.addresses import FILTERS, THINGS, Address, Names, Values
from toft.artifacts.catalog import SHOWN
from toft.console.screens.asleft import STILL
from toft.contracts import Issue
from toft.core.errors import ErrorCategory
from toft.core.params import describe
from toft.core.personal import NOT_READ
from toft.core.tenant import TenantContext, toft_home
from toft.modules import MODULES

from .conftest import Browser, failed, result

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


LISTS = {"pins": [], "recent": [], "opened": 3}


def test_a_level_s_menu_comes_with_what_is_pinned_and_recent_there(start):
    """So the first thing that is drawn has them, and nothing moves when they would come."""
    kept = {"artifacts.screen": {"screen": "menu", "kept": {}}}
    up = start(
        {**kept, "personal:artifacts.screen": kept["artifacts.screen"], "artifacts.pages": LISTS}
    )
    said = up.browser.get(f"{ACME}screens/menu").json()
    assert said["pages"] == {"pins": [], "recent": [], "opened": 3}
    assert ("read", "artifacts.pages", {"limit": 100}) in up.session("acme").calls
    assert "pages" not in up.browser.get(f"{PERSONAL}screens/global-menu").json()
    assert "pages" not in up.browser.get(f"{ACME}screens/runs").json()


def test_a_menu_opens_without_its_lists_when_they_can_t_be_read(start):
    broken = failed("artifacts.pages", "CATALOG_BUSY", ErrorCategory.CONFLICT, "busy")
    up = start({"artifacts.screen": {"screen": "menu", "kept": {"Data": "open"}},
                "personal:artifacts.screen": {"screen": "everywhere", "kept": {}},
                "artifacts.pages": broken})  # fmt: skip
    said = up.browser.get(f"{ACME}screens/menu")
    assert (said.status, said.json()["kept"]) == (200, {"Data": "open"})
    assert "pages" not in said.json()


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

    kept = {"artifacts.screen": {"kept": {"tags": "gone one,q3"}}}
    up = start({**kept, "artifacts.find": find, "artifacts.counts": {"counts": []}})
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


# -- another process, and a personal that is left out ----------------------------------------------


def _catalog(level: str) -> Path:
    return TenantContext.at(toft_home(), level).catalog_path("artifacts")


def test_a_pick_is_kept_at_once_or_not_at_all_and_holds_up_nothing_else(real):
    """Another process writes the level's artifacts catalog: what was picked is not worth the 5 s
    that a change waits for it, as the level's next lists would wait for it too."""
    assert real.post(f"{ACME}screens/runs", {"changed": {"status": "failed"}}).status == 200
    other = sqlite3.connect(_catalog("acme"), isolation_level=None)
    with closing(other):
        other.execute("BEGIN IMMEDIATE")
        before = time.perf_counter()
        refused = real.post(f"{ACME}screens/runs", {"changed": {"status": "success"}})
        took = time.perf_counter() - before
        assert (refused.error["code"], took < 2) == ("CATALOG_BUSY", True), took
        assert real.get(f"{ACME}screens/runs").json()["kept"] == {"status": "failed"}
        other.execute("ROLLBACK")
    assert real.post(f"{ACME}screens/runs", {"changed": {"status": "success"}}).status == 200
    assert real.get(f"{ACME}screens/runs").json()["kept"] == {"status": "success"}


def test_nor_does_a_page_wait_long_to_hear_how_it_was_left(real):
    real.post(f"{ACME}screens/runs", {"changed": {"status": "failed"}})
    other = sqlite3.connect(_catalog("acme"), isolation_level=None)
    with closing(other):
        other.execute("PRAGMA locking_mode = EXCLUSIVE")
        other.execute("BEGIN EXCLUSIVE")
        before = time.perf_counter()
        assert real.get(f"{ACME}screens/runs").error["code"] == "CATALOG_BUSY"
        assert time.perf_counter() - before < 2
        other.execute("ROLLBACK")


@pytest.mark.parametrize("code", sorted(NOT_READ))
@pytest.mark.parametrize(
    ("screen", "kept", "answers"),
    [
        ("artifacts", {"tags": "q3,ours"},
         {"artifacts.find": {"artifacts": []}, "artifacts.counts": {"counts": []}}),
        ("artifacts", {"kind": "essay"}, {"artifacts.find": {"artifacts": []}}),
        ("graph", {"kinds": "essay"},
         {"artifacts.types": {"types": []}, "artifacts.find": {"artifacts": []}}),
        ("knowledge", {"kind": "essay"}, {"docs.kinds": {"kinds": [{"name": "note"}]}}),
        ("inbox", {"kind": "essay"}, {"docs.kinds": {"kinds": [{"name": "note"}]}}),
        ("designs", {"project": "etl"}, {"docs.design_list": {"projects": []}}),
        ("designs", {"initiative": A}, named("missing", None)),
        ("tasks", {"initiative": A}, named("missing", None)),
    ],
)  # fmt: skip
def test_what_only_a_personal_that_is_left_out_may_have_is_not_gone(
    start, screen, kept, answers, code
):
    """As after an update, until Personal is opened: what is not found then can't be told."""
    out = Issue(code, "personal's are left out", "Open Personal.")
    told = {op: result(op, answer, warnings=(out,)) for op, answer in answers.items()}
    up = start({"artifacts.screen": {"screen": screen, "kept": kept}, **told})
    said = up.browser.get(f"{ACME}screens/{screen}").json()
    assert (said["kept"], said["gone"]) == (kept, [])


def _behind(level: str) -> None:
    """Its artifacts catalog is as an older toft left it."""
    with closing(sqlite3.connect(_catalog(level))) as con:
        (now,) = con.execute("PRAGMA user_version").fetchone()
        con.execute(f"PRAGMA user_version = {now - 1}")


def test_over_toft_s_own_sessions_a_tag_of_personal_s_outlives_an_update(real):
    note = {"title": "Mine", "kind": "note", "text": "x"}
    made = real.post(f"{PERSONAL}documents/new", note).json()
    assert real.post(f"{PERSONAL}artifacts/{made['id']}/tag", {"tags": ["only-mine"]}).status == 200
    kept = {"tags": "only-mine"}
    real.post(f"{ACME}screens/artifacts", {"changed": kept})
    assert real.get(f"{ACME}screens/artifacts").json()["kept"] == kept
    _behind("personal")
    said = real.get(f"{ACME}screens/artifacts").json()
    assert (said["kept"], said["gone"]) == (kept, [])


@pytest.mark.parametrize("menu", ["acme/screens/menu", "personal/screens/global-menu"])
def test_a_menu_opens_though_what_every_level_shares_can_t_be_read(start, menu):
    shared = "artifacts.screen" if menu.startswith("personal") else "personal:artifacts.screen"
    broken = failed("artifacts.screen", "CATALOG_OUTDATED", ErrorCategory.UNSUPPORTED, "older")

    def screen(_session: Any, screen: str) -> Any:
        if screen == "everywhere":
            return broken
        return {"screen": screen, "kept": {"Data": "open"}}

    up = start({"artifacts.screen": screen, shared: screen})
    said = up.browser.get(f"/api/levels/{menu}")
    assert said.status == 200, said.text
    assert (said.json()["kept"], said.json()["everywhere"]) == ({"Data": "open"}, {})


def test_global_s_menu_says_what_every_level_shares_too(real):
    real.post(f"{PERSONAL}screens/everywhere", {"changed": {"folded": "yes"}})
    real.post(f"{PERSONAL}screens/global-menu", {"changed": {"Build": "shut"}})
    said = real.get(f"{PERSONAL}screens/global-menu").json()
    assert (said["kept"], said["everywhere"]) == ({"Build": "shut"}, {"folded": "yes"})


@pytest.mark.parametrize(
    ("screen", "name", "of"),
    [("knowledge", "tags", "document"), ("library", "tags", "library_file"),
     ("queries", "tag", "query"), ("artifacts", "tags", None), ("graph", "tags", None),
     ("search", "tags", None)],
)  # fmt: skip
def test_a_tag_is_there_as_long_as_its_screen_can_have_it(start, screen, name, of):
    """A tag that only a query has is no tag of a document: Knowledge would open empty with it."""

    def find(_session: Any, **params: Any) -> dict[str, Any]:
        return {"artifacts": [{}] if params.get("type") in (None, "other") else []}

    def counts(_session: Any, **params: Any) -> dict[str, Any]:
        asked.append(params)
        there = params.get("type") is None
        return {"counts": [{"filter": "tag", "value": "a", "artifacts": 1}] if there else []}

    asked: list[dict[str, Any]] = []
    kept = {"artifacts.screen": {"kept": {name: "a,b"}}}
    up = start({**kept, "artifacts.find": find, "artifacts.counts": counts})
    said = up.browser.get(f"{ACME}screens/{screen}").json()
    assert said["kept"] == ({} if of else {name: "a,b"})
    finds = [params for _, op, params in up.session("acme").calls if op == "artifacts.find"]
    assert {params.get("type") for params in [*finds, *asked]} == {of}


def test_several_tags_are_looked_for_together(real):
    note = {"title": "A note", "kind": "note", "text": "x"}
    made = real.post(f"{ACME}documents/new", note).json()
    tags = ["q1", "q2", "area/north"]
    assert real.post(f"{ACME}artifacts/{made['id']}/tag", {"tags": tags}).status == 200
    kept = {"tags": "q1,Q2,area,area/north"}
    real.post(f"{ACME}screens/knowledge", {"changed": kept})
    assert real.get(f"{ACME}screens/knowledge").json()["kept"] == kept
    real.post(f"{ACME}screens/knowledge", {"changed": {"tags": "q1,gone one,area"}})
    said = real.get(f"{ACME}screens/knowledge").json()
    assert (said["kept"], [one["name"] for one in said["gone"]]) == (
        {"tags": "q1,area"}, ["gone one"],
    )  # fmt: skip


# -- against the page's own table (`console/src/keeps.ts`, `console/tests/keeps.test.ts`) ----------

KEPT = Path(__file__).parents[3] / "console" / "tests" / "kept.json"
# the operation whose param says which values a filter can have, by the screen and the filter
VALUES = {
    "artifacts stage": ("artifacts.find", "stage"),
    "artifacts status": ("artifacts.find", "status"),
    "artifacts level": ("artifacts.find", "level"),
    "designs stages": ("artifacts.set_stage", "stage"),
    "designs level": ("docs.design_list", "level"),
    "designs sort": ("docs.design_list", "sort"),
    "graph level": ("artifacts.graph", "level"), "graph links": ("artifacts.link", "type"),
    "knowledge stage": ("docs.list", "stage"), "knowledge status": ("docs.list", "status"),
    "knowledge level": ("docs.list", "level"), "knowledge sort": ("docs.list", "sort"),
    "projects kind": ("docs.start_project", "kind"),
    "projects stage": ("artifacts.set_stage", "stage"),
    "runs status": ("runs.list", "status"), "runs opened_by": ("runs.list", "opened_by"),
    "search level": ("artifacts.search", "level"), "search stage": ("artifacts.search", "stage"),
    "storage kind": ("storage.list", "kind"), "storage status": ("storage.list", "status"),
    "storage classification": ("storage.create", "classification"),
}  # fmt: skip

# addresses with what a browser and the server could each write in its own way
PAGES = (
    "runs", "runs?status=failed", "runs?started=7d&status=failed,partial",
    "runs?artifact=01K00000000000000000000021&status=failed",
    "knowledge?tags=orders%2Feu,a%20%26%20b&kind=decision", "queries?tag=100%25+(x)!*'~",
    "tasks?initiative=none", "storage/trash?which=past", "designs/new",
    "lakes/sales.orders", "lakes/personal:sales.orders", "lakes/r%C3%BCck%20(1).a%2Bb",
    "storage/scopes/work%2Fq3", "templates/daily-log", "daily/2026-12-30", "review/2026-W53",
    "commands/docs.new", "artifacts/personal:01K00000000000000000000021",
)  # fmt: skip


def test_the_page_s_tests_have_what_the_server_knows_of_each_filter():
    """`kept.json`: which filters the server looks after (`STILL`), and the values that each of the
    others can have. And what can be kept of a page's address when it is pinned or in Recent: of
    each filter the values, which thing it is of, and how one is written. `keeps.test.ts` and
    `recent.test.ts` hold the page's own tables to it, both ways."""
    asked = {op for op, _ in VALUES.values()}
    of = {h.name: h for spec in MODULES for h in spec.handlers if h.name in asked}
    takes = {
        name: [
            str(one)
            for f in describe(of[op].params_cls)
            if f.name == param
            for one in f.choices or ()
        ]
        for name, (op, param) in VALUES.items()
    }
    assert all(takes.values())
    told = {
        "still": sorted(" ".join(one) for one in STILL),
        "takes": takes | {"artifacts sort": list(SHOWN)},
        "pages": {
            "screens": {
                at: {name: _values(takes) for name, takes in names.items()}
                for at, names in sorted(FILTERS.items())
            },
            "things": {
                at: {"types": thing.artifacts, "by_name": thing.by_name, "named": thing.named}
                for at, thing in sorted(THINGS.items())
            },
            "as_kept": {page: Address.read(page).text for page in PAGES},
        },
    }
    if os.environ.get("TOFT_WRITE_ANSWERS"):
        KEPT.write_text(json.dumps(told, indent=1) + "\n", encoding="utf-8", newline="\n")
    assert json.loads(KEPT.read_text(encoding="utf-8")) == json.loads(json.dumps(told))


def _values(takes: Values) -> dict[str, list[str]]:
    """The words that a filter takes, and what else it names."""
    return {
        "words": [one for one in takes if not isinstance(one, Names)],
        "names": [one for one in takes if isinstance(one, Names)],
    }
