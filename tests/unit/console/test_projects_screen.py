"""Screen 24, Projects (ticket 50): the level's projects without git, git beside them, a project's
page, its files and runs, the form of a new one, and what Global shows. Nothing here is a run, and
nothing asks the network."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory
from toft.storage.configs import ProjectConfig

from .conftest import START_S, failed, result

ACME = "/api/levels/acme/"


def line(scope: str, **more: Any) -> dict[str, Any]:
    last = {"lint": None, "test": None}
    return {
        "id": f"ID-{scope}",
        "scope": scope,
        "status": "open",
        "purpose": None,
        "last": last,
    } | more


def ran(passed: bool) -> dict[str, Any]:
    return {"run_id": "R", "passed": passed, "finished_at": "2026-12-25T10:00:00.000+00:00"}


def run(run_id: str, about: str | None, **more: Any) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "operation": "storage.lint",
        "status": "success",
        "about": about,
    } | more


def test_the_list_has_each_project_with_its_stage_and_asks_git_apart(start):
    up = start(
        {
            "storage.projects": {"projects": [line("fx"), line("poller")]},
            "artifacts.find": {"artifacts": [{"id": "ID-fx", "stage": "building"}]},
            "storage.projects_git": {"projects": [{"scope": "fx", "branch": "main"}]},
        }
    )
    got = up.browser.get(f"{ACME}projects").json()
    assert [(p["scope"], p["stage"]) for p in got["projects"]] == [
        ("fx", "building"),
        ("poller", None),
    ]
    assert got["more"] == 0
    asked = {op: params for _, op, params in up.calls}
    assert set(asked) == {"storage.projects", "artifacts.find"}
    assert asked["artifacts.find"]["status"] == "all"  # an archived project has a stage too
    assert up.browser.get(f"{ACME}projects/git").json()["projects"] == [
        {"scope": "fx", "branch": "main"}
    ]
    assert {how for how, _, _ in up.calls} == {"read"}


def test_while_git_is_asked_the_rest_of_the_level_answers(start):
    """In a large level git takes seconds."""
    began, go = threading.Event(), threading.Event()

    def git(session: Any, **_: Any) -> dict[str, Any]:
        began.set()
        assert go.wait(START_S)
        return {"projects": []}

    up = start({"storage.projects_git": git, "storage.project_place": {"there": False}})
    with ThreadPoolExecutor(1) as pool:
        asked = pool.submit(up.browser.get, f"{ACME}projects/git")
        assert began.wait(START_S)
        try:
            assert up.browser.get(f"{ACME}projects/place?scope=fx").status == 200
            assert not asked.done()
        finally:
            go.set()
        assert asked.result(START_S).status == 200


def test_the_list_shows_when_the_stages_cant_be_read(start):
    gone = failed("artifacts.find", "CATALOG_UNREADABLE", ErrorCategory.EXTERNAL)
    up = start({"storage.projects": {"projects": [line("fx")]}, "artifacts.find": gone})
    got = up.browser.get(f"{ACME}projects").json()
    assert got["projects"][0]["stage"] is None
    assert [w["code"] for w in got["warnings"]] == ["CATALOG_UNREADABLE"]


def test_global_gets_how_many_there_are_and_no_name(start):
    lines = [line("fx", last={"lint": ran(False), "test": ran(False)}),
             line("poller", last={"lint": None, "test": ran(True)}), line("old")]  # fmt: skip
    told = result("storage.projects", {"projects": lines}, status=Status.SUCCESS,
                  warnings=(Issue("TOML_UNREADABLE", "fx has a mistake", "Mend it."),))  # fmt: skip
    up = start({"storage.projects": told})
    reply = up.browser.get(f"{ACME}projects/count")
    assert reply.json() == {"projects": 3, "failing": 1, "warnings": []}
    assert up.calls[0][2] == {"brief": True}  # no file of a project is read for a number
    assert "fx" not in reply.text and "poller" not in reply.text


def test_a_project_is_its_look_its_files_and_its_own_runs(start):
    seen = {
        "storage.project_look": {"id": "ID-fx", "scope": "work/fx"},
        "storage.project_files": {"entries": [], "total": 0},
        "runs.list": {
            "runs": [run("R3", "work/fx"), run("R2", "work/fx-rates"), run("R1", "work/fx")]
        },
    }
    up = start(seen)
    page = f"{ACME}projects/project/work%2Ffx"
    assert up.browser.get(page).json()["id"] == "ID-fx"
    up.browser.get(f"{page}/files?dir=src&limit=20")
    runs = up.browser.get(f"{ACME}runs/about?module=storage&name=work%2Ffx").json()["runs"]
    assert [r["run_id"] for r in runs] == ["R3", "R1"]
    asked = {op: params for _, op, params in up.calls}
    assert asked["storage.project_look"] == {"scope": "work/fx"}
    assert asked["storage.project_files"] == {"scope": "work/fx", "dir": "src", "limit": "20"}
    assert asked["runs.list"]["module"] == "storage" and asked["runs.list"]["find"] == "work/fx"
    assert "storage.outdated" not in asked and {how for how, _, _ in up.calls} == {"read"}


def test_runs_about_no_one_thing_are_those_of_the_whole_level(start):
    runs = [run("R3", None), run("R2", "dev"), run("R1", None)]
    up = start({"runs.list": {"runs": runs}})
    said = up.browser.get(f"{ACME}runs/about?module=runtimes").json()["runs"]
    assert [r["run_id"] for r in said] == ["R3", "R1"]
    ((_, _, params),) = up.calls
    assert params["module"] == "runtimes" and "find" not in params


@pytest.mark.parametrize(("runs", "more"), [(20, False), (21, True)])
def test_the_last_20_runs_about_a_thing_show_and_whether_there_are_more(start, runs, more):
    up = start({"runs.list": {"runs": [run(f"R{n}", "fx") for n in range(runs)]}})
    said = up.browser.get(f"{ACME}runs/about?module=storage&name=fx").json()
    assert (len(said["runs"]), said["more"]) == (20, more)


def test_what_is_at_the_place_of_a_new_project_is_said_before_it_is_made(start):
    there = {"scope": "mine", "there": True, "holds": 3, "git": False}
    up = start({"storage.project_place": there})
    assert up.browser.get(f"{ACME}projects/place?scope=mine").json() == there | {"warnings": []}
    assert up.calls == [("read", "storage.project_place", {"scope": "mine"})]


@pytest.mark.parametrize("asks", ["", "?name=fx"])
def test_runs_about_nothing_are_refused(start, asks):
    reply = start().browser.get(f"{ACME}runs/about{asks}")
    assert reply.status == 400 and reply.error["hint"]


def test_the_form_of_a_new_project_is_made_of_its_config(start):
    form = start().browser.get(f"{ACME}projects/form").json()
    names = [f["name"] for f in form["fields"]]
    assert names[:5] == ["scope", "kind", "python", "classification", "purpose"]
    assert sorted(names[1:]) == sorted(ProjectConfig.__dataclass_fields__)
    by = {f["name"]: f for f in form["fields"]}
    assert by["scope"]["required"] and by["kind"]["kind"] == "choice"
    assert by["kind"]["choices"][0] == "library" and by["python"]["default"] == "3.12"
    assert by["tasks"]["kind"] == by["secrets"]["kind"] == "pairs"
    assert form["name"] == "storage.create" and form["dry_run"] is False
