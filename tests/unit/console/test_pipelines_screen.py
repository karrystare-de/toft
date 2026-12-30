"""Screen 22, Pipelines (ticket 102), as its page asks for it: every look is no run, a run and a
dry run are ones that say how each step went, and personal's pipelines are read-only from a
tenant."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Iterator
from typing import Any

import pyarrow as pa
import pytest

from toft.console.rows import CELL_MAX
from toft.console.screens import pipelines
from toft.console.screens.verdicts import rows_shown, verdict_shown, verdicts_shown
from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory
from toft.core.ids import new_id
from toft.core.tenant import toft_home
from toft.testing import inline_session, ok

from .conftest import Browser, failed, kept_under, over_own_sessions, result
from .test_commands import begin, ended

ACME = "/api/levels/acme/"
DAILY = f"{ACME}pipelines/pipeline/daily"
MARKER = "zq-marker-value-zq"  # in a rule of a document, which the level keeps
GIVEN = "zq-given-for-one-run-zq"


# -- over fake sessions ----------------------------------------------------------------------------


def line(name: str, **fields: Any) -> dict[str, Any]:
    return {"id": f"ID-{name}", "name": name, "rev": 1, "last": None, "before": [], **fields}


def test_the_list_is_the_plugins_overview_and_a_very_long_one_is_cut_and_says_so(
    start, monkeypatch
):
    up = start({"pipeline.overview": {"pipelines": [line("a"), line("b"), line("personal:c")]}})
    said = up.browser.get(ACME + "pipelines").json()
    assert [one["name"] for one in said["pipelines"]] == ["a", "b", "personal:c"]
    assert said["more"] == 0 and {how for how, *_ in up.calls} == {"read"}
    monkeypatch.setattr(pipelines, "MOST", 2)
    said = up.browser.get(ACME + "pipelines").json()
    assert (len(said["pipelines"]), said["more"]) == (2, 1)


def test_global_counts_the_levels_own_and_those_that_failed_and_names_none(start):
    ran = {"a": "failed", "b": "success", "c": None, "personal:d": "failed"}
    listed = {"pipelines": [{"name": name, "last_status": last} for name, last in ran.items()]}
    told = result("pipeline.list", listed, status=Status.SUCCESS,
                  warnings=(Issue("CATALOG_OUTDATED", "secret-name", "Look."),))  # fmt: skip
    up = start({"pipeline.list": told})
    reply = up.browser.get(ACME + "pipelines/count")
    assert [params for _, _, params in up.calls] == [{"inputs": False}]  # it looks at no table
    assert reply.json() == {"pipelines": 3, "failed": 1, "warnings": []}


SHOWN: dict[str, Any] = {
    "id": "ID", "name": "daily", "rev": 2, "latest": 2, "count": 2, "description": None,
    "runtime": None, "graph": "s1 lake", "variables": [], "revisions": [], "problem": None,
}  # fmt: skip


def test_an_arg_and_a_variable_are_text_that_loses_no_digit(start):
    args = {"max_rows": 12345678901234567890, "on": ["a", "é"], "expr": "x" * 3000, "how": "left"}
    none = {"sql_sha256": None, "reads": None, "writes": None, "query": None}
    steps = [{"id": "s1", "op": "lake", "inputs": [], "args": args, **none},
             {"id": "s2", "op": "newer", "inputs": ["s1"], "args": None, **none}]  # fmt: skip
    given = {"since": "2026-03-01", "n": 98765432109876543210, "on": True, "none": None}
    shown = {**SHOWN, "steps": steps, "variables": [
        {"name": name, "kind": "scalar", "value": value, "required": value is None,
         "is_date": name == "since"}
        for name, value in given.items()
    ]}  # fmt: skip
    said = start({"pipeline.show": shown}).browser.get(DAILY).json()
    first, second = said["steps"]
    told = {arg["name"]: arg["text"] for arg in first["args"]}
    assert told["max_rows"] == "12345678901234567890" and told["on"] == '["a", "é"]'
    assert len(told["expr"]) == pipelines.ARG_MAX and told["expr"].endswith("…")
    assert told["how"] == "left" and second["args"] is None and "graph" not in said
    assert [(one["value"], one["is_text"], one["required"]) for one in said["variables"]] == [
        ("2026-03-01", True, False), ("98765432109876543210", False, False),
        ("true", False, False), (None, False, True),
    ]  # fmt: skip


LOOKS = ["", "/count", f"/answer/{'0' * 26}", *(f"/pipeline/daily{rest}" for rest in (
    "", "/runs", "/revisions", "/diff?a=1&b=2", "/sql?rev=1&step=s1&sha256=x",
))]  # fmt: skip


@pytest.mark.parametrize("look", LOOKS)
def test_no_look_waits_for_a_call_of_the_level_nor_holds_one_up(start, look):
    making, go = threading.Event(), threading.Event()

    def slow(session: Any, **params: Any) -> dict[str, Any]:
        making.set()
        assert go.wait(30)
        return {"notes": []}

    up = start({
        "sessions.list": slow,
        "pipeline.overview": {"pipelines": []},
        "pipeline.list": {"pipelines": []},
        "pipeline.show": {**SHOWN, "steps": []},
        "pipeline.runs": {"id": "ID", "name": "daily", "runs": []},
        "pipeline.diff": {"changes": []},
        "pipeline.load": {"document": {"steps": []}},
    })  # fmt: skip
    call = threading.Thread(target=up.browser.get, args=(ACME + "sessions",))
    call.start()
    try:
        assert making.wait(30)
        began = time.monotonic()
        reply = up.browser.get(f"{ACME}pipelines{look}")
        none = ("STEP_SQL_NOT_FOUND", "STARTED_NOT_FOUND")
        assert reply.status == 200 or reply.error["code"] in none
        assert time.monotonic() - began < 20 and not go.is_set()
    finally:
        go.set()
        call.join(30)
    assert not call.is_alive()


def kept_run(run_id: str, **fields: Any) -> dict[str, Any]:
    return {"run_id": run_id, "rev": 1, "status": "success", "started_at": f"at {run_id}",
            "finished_at": f"end {run_id}", "steps": [], "writes": [], "error": None,
            **fields}  # fmt: skip


def ran(run_id: str, **fields: Any) -> dict[str, Any]:
    return {"run_id": run_id, "operation": "pipeline.run", "status": "failed",
            "started_at": f"at {run_id}", "duration": "1.4s", "opened_by": "cli",
            "notebook": None, **fields}  # fmt: skip


def test_a_dry_run_is_among_the_runs_and_one_the_index_lacks_is_no_dry_run(start):
    """The index holds real runs alone. What history has besides is a dry run, unless it says
    that it was none: a real run of before the index."""

    def history(session: Any, where: str, limit: int, **params: Any) -> dict[str, Any]:
        assert params["operation"] == "pipeline.run" and params["exact"] and params["wide"]
        if where == "dry_run=true":  # those of every pipeline, but none older than need be
            assert params["since"] == ("at R4" if limit_asked == 2 else "at R1")
            return {"runs": [ran("R9"), ran("R4")]}
        assert where == "id=ID"
        return {"runs": [ran("R5"), ran("R4"), ran("R2"), ran("R1")][:limit]}

    limit_asked = 50
    index = {"id": "ID", "name": "daily", "runs": [kept_run("R5"), kept_run("R3"), kept_run("R2")]}
    up = start({"pipeline.runs": index, "runs.list": history})
    said = up.browser.get(f"{DAILY}/runs").json()
    told = [(run["run_id"], run["dry_run"], run["status"], run["steps"]) for run in said["runs"]]
    assert told == [
        ("R5", False, "success", []), ("R4", True, "failed", None), ("R3", False, "success", []),
        ("R2", False, "success", []), ("R1", False, "failed", None),
    ]  # fmt: skip
    assert [run["opened_by"] for run in said["runs"]] == ["cli", "cli", None, "cli", "cli"]
    assert (said["runs"][1]["finished_at"], said["runs"][1]["duration"]) == (None, "1.4s")
    assert said["more"] is False
    limit_asked = 2
    two = up.browser.get(f"{DAILY}/runs?limit={limit_asked}").json()
    assert [run["run_id"] for run in two["runs"]] == ["R5", "R4"] and two["more"] is True


def test_the_runs_are_in_the_order_that_they_came_in_though_the_clock_was_put_back(start):
    """An id has its time in front: between two runs that both lists have, there is no more."""
    index = {"id": "ID", "name": "daily", "runs": [*map(kept_run, ("B7", "B4", "B2", "Z4", "Z3"))]}
    history = {"runs": [*map(ran, ("B6", "B5", "B2", "Z5", "Z4", "Z2"))]}
    up = start({"pipeline.runs": index, "runs.list": history})
    said = up.browser.get(f"{DAILY}/runs").json()["runs"]
    assert [run["run_id"] for run in said] == [
        "B7", "B6", "B5", "B4", "B2", "Z5", "Z4", "Z3", "Z2",
    ]  # fmt: skip


def test_older_runs_are_said_to_be_there_though_the_index_has_none(start):
    index = {"id": "ID", "name": "daily", "runs": []}

    def history(session: Any, where: str, limit: int, **params: Any) -> dict[str, Any]:
        return {"runs": [ran("R3"), ran("R2"), ran("R1")][:limit]}

    get = start({"pipeline.runs": index, "runs.list": history}).browser.get
    two, three = get(f"{DAILY}/runs?limit=2").json(), get(f"{DAILY}/runs?limit=3").json()
    assert [run["run_id"] for run in two["runs"]] == ["R3", "R2"] and two["more"] is True
    assert len(three["runs"]) == 3 and three["more"] is False


def test_a_run_from_before_the_dry_runs_that_are_read_is_not_said_to_be_real(start, monkeypatch):
    """History tells of the last dry runs of every pipeline: of an older run than those, which the
    index has none of, nobody said whether it was one."""
    monkeypatch.setattr(pipelines, "MOST", 2)
    dry = [ran("R9"), ran("R6")]

    def history(session: Any, where: str, limit: int, **params: Any) -> dict[str, Any]:
        mine = ["R8", "R6", "R5", "R4"]
        return {"runs": dry if where == "dry_run=true" else [ran(id_) for id_ in mine]}

    index = {"id": "ID", "name": "daily", "runs": [kept_run("R4")]}
    get = start({"pipeline.runs": index, "runs.list": history}).browser.get
    asked = f"{DAILY}/runs?limit=9"
    known = {run["run_id"]: run["dry_run"] for run in get(asked).json()["runs"]}
    assert known == {"R8": False, "R6": True, "R5": None, "R4": False}
    dry.pop()  # those are all of them
    known = {run["run_id"]: run["dry_run"] for run in get(asked).json()["runs"]}
    assert known == {"R8": False, "R6": False, "R5": False, "R4": False}


def test_the_level_has_no_history_of_personals_runs(start):
    wrote = [{"step": "s1", "table": "mine.year", "version": 0, "rows": 3}]
    index = {"id": "personal:ID", "name": "personal:year", "runs": [kept_run("R1", writes=wrote)]}
    up = start({"pipeline.runs": index})
    said = up.browser.get(f"{ACME}pipelines/pipeline/personal:year/runs").json()
    assert [(run["run_id"], run["opened_by"]) for run in said["runs"]] == [("R1", None)]
    assert said["runs"][0]["writes"][0]["table"] == "personal:mine.year"
    assert "runs.list" not in {operation for _, operation, _ in up.calls}


def test_older_runs_of_personals_are_said_to_be_there_though_history_tells_none(start):
    """The index is asked for one more than the page shows, and only that says so."""
    kept = [kept_run("R3"), kept_run("R2"), kept_run("R1")]

    def index(session: Any, limit: int, **params: Any) -> dict[str, Any]:
        return {"id": "personal:ID", "name": "personal:year", "runs": kept[:limit]}

    get = start({"pipeline.runs": index}).browser.get
    at = f"{ACME}pipelines/pipeline/personal:year/runs"
    two, three = get(f"{at}?limit=2").json(), get(f"{at}?limit=3").json()
    assert [run["run_id"] for run in two["runs"]] == ["R3", "R2"] and two["more"] is True
    assert len(three["runs"]) == 3 and three["more"] is False


def test_a_very_long_value_in_a_row_is_cut_and_says_so_as_a_grids_cell_does():
    row = {"note": "x" * 5000, "gone": None, "just": "y" * CELL_MAX}
    ((cell, null, just),) = rows_shown([row])["rows"]
    assert cell == {"cut": "x" * CELL_MAX, "size": 5000}
    assert null is None and just == "y" * CELL_MAX


def test_what_a_rule_says_of_its_rows_is_cut_as_a_cell_is():
    said = verdict_shown(2, {"type": "range", "passed": False, "detail": "x" * 5000})
    assert (said["place"], said["type"], len(said["detail"])) == (2, "range", CELL_MAX)


def test_a_rule_has_its_place_among_those_of_its_own_step():
    said = [{"step": step, "type": "unique"} for step in ("first", "first", "second", "first")]
    assert [(v["step"], v["place"]) for v in verdicts_shown(said)] == [
        ("first", 1),
        ("first", 2),
        ("second", 1),
        ("first", 3),
    ]
    assert [v["place"] for v in verdicts_shown([{}, {}])] == [1, 2]  # a table's, with no step


def test_a_very_long_side_of_a_change_is_cut(start):
    long = "x" * (pipelines.SQL_MAX + 1)
    changes = [{"step": "s", "what": "op", "before": json.dumps(long), "after": f"[{long}]"}]
    said = start({"pipeline.diff": {"changes": changes}}).browser.get(f"{DAILY}/diff?a=1&b=2")
    (one,) = said.json()["changes"]
    assert len(one["before"]) == len(one["after"]) == pipelines.SQL_MAX
    assert one["before"].endswith("…")


def test_a_very_long_sql_is_cut_and_says_by_how_much(start):
    query = "select 1 " + "x" * pipelines.SQL_MAX
    sha256 = hashlib.sha256(query.encode()).hexdigest()
    step = {"id": "s1", "op": "sql", "args": {"query": query}, "inputs": []}
    up = start({"pipeline.load": {"document": {"steps": [step]}}})
    said = up.browser.get(f"{DAILY}/sql?rev=1&step=s1&sha256={sha256}").json()
    assert (said["sql"], said["more"]) == (query[: pipelines.SQL_MAX], 9)


def test_what_changed_is_said_as_text_with_its_line_breaks(start):
    changes = [
        {"step": "s1", "what": "args.query", "before": json.dumps("select 1"),
         "after": json.dumps("select\n  2")},
        {"step": None, "what": "vars.n", "before": None, "after": "12345678901234567890"},
        {"step": "s2", "what": "step", "before": '{"op":"lake"}', "after": None},
    ]  # fmt: skip
    answer = {"id": "ID", "name": "daily", "a": 1, "b": 2, "changes": changes, "changed": True}
    said = start({"pipeline.diff": answer}).browser.get(f"{DAILY}/diff?a=1&b=2").json()
    assert [(one["before"], one["after"]) for one in said["changes"]] == [
        ("select 1", "select\n  2"), (None, "12345678901234567890"), ('{"op":"lake"}', None),
    ]  # fmt: skip


# -- over toft's own sessions ----------------------------------------------------------------------


def rows(n: int = 6, **more: Any) -> pa.Table:
    return pa.table({"id": list(range(n)), "name": [f"name {i}" for i in range(n)], **more})


def document(name: str, *steps: tuple[str, dict[str, Any]], **fields: Any) -> dict[str, Any]:
    made = [
        {"id": f"s{n}", "op": op, "args": args, "inputs": [f"s{n - 1}"] if n > 1 else []}
        for n, (op, args) in enumerate(steps, 1)
    ]
    return {"schema_version": 1, "name": name, "vars": {}, "steps": made, **fields}


READ = ("lake", {"table": "sales.orders"})
KEEP = ("filter", {"expr": "id >= :low"})
WRITE = ("write", {"table": "sales.kept", "mode": "overwrite"})
CHECK = ("check", {"rules": [
    {"type": "range", "column": "id", "max": 2, "level": "warn"},
    {"type": "accepted_values", "column": "name", "values": [MARKER]},
]})  # fmt: skip


def session(level: str, environment: str | None = None) -> Any:
    return inline_session(level, environment=environment)


@pytest.fixture
def page() -> Iterator[Browser]:
    """A browser in a console over tenant acme, whose pipelines `daily` and `strict` read its lake
    `sales`, beside personal's `year`."""
    with session("acme") as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake", alias="sales"))
        ok(s.dispatch("dataset.write", rows(), table="sales.orders"))
        for made in (document("daily", READ, KEEP, WRITE, vars={"low": 2}),
                     document("strict", READ, WRITE, CHECK, WRITE)):  # fmt: skip
            ok(s.dispatch("pipeline.save", document=made))
    with session("personal") as s:
        ok(s.dispatch("storage.create", scope="mine", kind="lake"))
        ok(s.dispatch("dataset.write", rows(2), table="mine.days"))
        write = ("write", {"table": "mine.year"})
        ok(s.dispatch("pipeline.save", document=document("year", ("lake", {"table": "mine.days"}),
                                                         write)))  # fmt: skip
        ok(s.dispatch("pipeline.run", name="year"))
    with over_own_sessions(session, open_in=session) as browser:
        yield browser


def runs(level: str = "acme") -> list[dict[str, Any]]:
    with inline_session(level) as s:
        return s.read("runs.list", all=True, limit=200).report["runs"]


def listed(page: Browser) -> dict[str, dict[str, Any]]:
    return {one["name"]: one for one in page.get(ACME + "pipelines").json()["pipelines"]}


def run(page: Browser, name: str, **params: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run it as the page does: how the call went, and what the page's own answer says."""
    begun = begin(page, "pipeline.run", new_id(), None, name=name, **params).json()
    assert begun["started"], begun
    said = ended(page, begun["started"])
    return said, page.get(f"{ACME}pipelines/answer/{begun['started']}").json()


def test_looking_is_no_run_and_says_nothing_of_the_owners_folders(page):
    before = len(runs())
    found = listed(page)
    assert [*found] == ["daily", "strict", "personal:year"]
    said = [found]
    for name in found:
        at = f"{ACME}pipelines/pipeline/{name}"
        said += [page.get(at).json(), page.get(f"{at}/runs").json()]
        said += [page.get(f"{at}/diff?a=1&b=1").json(), page.get(f"{at}?rev=1").json()]
        said.append(page.get(f"{at}/revisions").json())
    said.append(page.get(ACME + "pipelines/count").json())
    assert not [one for one in said if "error" in one]
    assert said[-1]["pipelines"] == 2
    assert len(runs()) == before and str(toft_home()) not in json.dumps(said)


def test_a_page_shows_the_steps_of_the_revision_it_asks_for(page):
    with session("acme") as s:
        ok(s.dispatch("pipeline.save", document=document("daily", READ, WRITE)))
    now, before = page.get(DAILY).json(), page.get(f"{DAILY}?rev=1").json()
    assert (now["rev"], now["latest"], len(now["steps"])) == (2, 2, 2)
    assert (before["rev"], before["latest"], len(before["steps"])) == (1, 2, 3)
    low = {"name": "low", "kind": "scalar", "required": False, "value": "2"}
    assert before["variables"] == [{**low, "is_text": False, "is_date": False}]
    none = page.get(f"{DAILY}?rev=9").error
    assert none["code"] == "REVISION_NOT_FOUND" and none["hint"] == "Its revisions: 1-2."
    for rev in ("", "?rev=9"):
        gone = page.get(f"{ACME}pipelines/pipeline/dialy{rev}").error
        assert gone["code"] == "PIPELINE_NOT_FOUND" and "daily" in gone["hint"]


def test_the_revisions_are_asked_for_by_themselves_as_many_as_the_page_wants(page):
    with session("acme") as s:
        for low in (3, 4):
            changed = document("daily", READ, ("filter", {"expr": f"id > {low}"}), WRITE)
            ok(s.dispatch("pipeline.save", document=changed))
        ok(s.dispatch("pipeline.save", document=document("daily", READ, WRITE)))
    assert "revisions" not in page.get(DAILY).json()
    all_ = page.get(f"{DAILY}/revisions?limit=20").json()
    assert (all_["count"], [(one["rev"], one["steps"]) for one in all_["revisions"]]) == (
        4,
        [(4, 2), (3, 3), (2, 3), (1, 3)],
    )
    last = page.get(f"{DAILY}/revisions?limit=2").json()
    assert (last["count"], [one["rev"] for one in last["revisions"]]) == (4, [4, 3])


def test_no_page_has_the_revisions_of_years_read_at_once(start):
    asked = []

    def show(session: Any, limit: int, **params: Any) -> dict[str, Any]:
        asked.append(limit)
        return {**SHOWN, "count": 900, "revisions": []}

    get = start({"pipeline.show": show}).browser.get
    assert get(f"{DAILY}/revisions?limit=1000").json()["count"] == 900
    assert asked == [pipelines.REVISIONS]


def test_a_look_at_a_pipeline_reads_the_one_revision_it_shows(start):
    """200 revisions of 60 steps took seconds, at every look."""
    problem = {"code": "UNKNOWN_OP", "message": "no", "hint": "Upgrade."}
    lines = [
        {"rev": 3, "steps": None, "problem": None},
        {"rev": 1, "steps": [], "problem": problem},
    ]
    shown = {**SHOWN, "rev": 1, "latest": 3, "steps": [], "revisions": lines}
    up = start({"pipeline.show": shown})
    said = up.browser.get(f"{DAILY}?rev=1").json()
    assert said["problem"] == problem and "revisions" not in said  # of the one it shows
    assert [params for _, _, params in up.calls] == [{"name": "daily", "rev": "1", "limit": 1}]


def test_a_run_from_the_page_says_what_each_step_did(page):
    said, _ = run(page, "daily", rev="1", vars=["low=4"])
    assert said["status"] == "success", said
    (made,) = page.get(f"{DAILY}/runs").json()["runs"]
    assert (made["run_id"], made["dry_run"]) == (said["run_id"], False)
    assert made["opened_by"] == "script"  # what these sessions say that they are
    assert [(step["id"], step["rows"]) for step in made["steps"]] == [
        ("s1", 6),
        ("s2", 2),
        ("s3", 2),
    ]
    assert [(one["table"], one["rows"]) for one in made["writes"]] == [("sales.kept", 2)]
    assert listed(page)["daily"]["last"]["run_id"] == said["run_id"]


def test_the_answer_of_a_run_that_tells_of_no_step_says_so(page):
    """As that of a job that was killed does, whose steps and writes the run index has."""
    said, told = run(page, "daily", rev="1", id="another")
    assert (said["status"], told["errors"][0]["code"]) == ("failed", "PIPELINE_RENAMED")
    assert (told["steps"], told["writes"]) == (None, None)
    assert page.get(f"{DAILY}/runs").json()["runs"] == []


def test_a_dry_run_shows_the_first_rows_and_history_keeps_none(page):
    said, told = run(page, "strict", dry_run=True, rows="5")
    assert (said["status"], told["failed"], told["dry_run"]) == ("failed", "s3", True)
    assert [(step["id"], step["rows"], step["first_rows"]) for step in told["steps"]] == [
        ("s1", 5, 5), ("s2", 5, 5), ("s3", 5, 5), ("s4", 5, 5),
    ]  # fmt: skip
    assert told["steps"][0]["columns"][0]["name"] == "id"
    assert told["samples"]["s1"]["columns"] == ["id", "name"]
    assert told["samples"]["s1"]["rows"][1] == ["1", "name 1"]
    assert [(rule["step"], rule["place"], rule["passed"], rule["level"], rule["violations"])
            for rule in told["verdicts"]] == [
        ("s3", 1, False, "warn", 2), ("s3", 2, False, "error", 5),
    ]  # fmt: skip
    assert told["verdicts"][1]["sample"]["rows"][0] == ["0", "name 0"]
    assert told["errors"][0]["code"] == "CHECK_FAILED"
    assert not {"report", "cut"} & {*told}  # the rows go to the page once, cut to a grid's cells
    (kept,) = page.get(f"{ACME}pipelines/pipeline/strict/runs").json()["runs"]
    assert (kept["dry_run"], kept["steps"], kept["status"]) == (True, None, "failed")
    assert listed(page)["strict"]["last"] is None  # a dry run is no run of it


def test_what_a_dry_run_cut_of_a_value_is_known_as_cut(page):
    """The plugin cuts a value of a first row by itself, before the page's own cut, and the text
    that is left is no whole one."""
    texts = {"1": "a" * 200, "2": "b" * 201, "3": "c" * 5000, "4": "d" * 199 + "…"}
    with session("acme") as s:
        table = pa.table({"id": pa.array([*texts]), "note": pa.array([*texts.values()])})
        ok(s.dispatch("dataset.write", table, table="sales.long"))
        read = ("lake", {"table": "sales.long"})
        write = ("write", {"table": "sales.long_kept"})
        ok(s.dispatch("pipeline.save", document=document("long", read, write)))
    _, told = run(page, "long", dry_run=True)
    cells = dict(told["samples"]["s1"]["rows"])
    assert cells["1"] == texts["1"] and cells["4"] == texts["4"]
    assert cells["2"] == {"cut": "b" * 200, "size": None}  # nobody says how long it is
    assert cells["3"] == {"cut": "c" * 200, "size": None}


def test_a_dry_run_that_leaves_no_row_still_says_the_columns(page):
    with session("acme") as s:
        none = document("none", READ, ("filter", {"expr": "id > 100"}), WRITE)
        ok(s.dispatch("pipeline.save", document=none))
    _, told = run(page, "none", dry_run=True)
    assert told["samples"]["s2"] == {"columns": ["id", "name"], "rows": []}


def test_slices_say_what_they_make_and_their_variables_may_be_given_to_a_run(page):
    cut = {"op": "slice", "inputs": ["s1"]}
    last = {"expr": "id in :ids and id < :top"}
    steps = [
        {"id": "s1", "op": READ[0], "args": READ[1], "inputs": []},
        {"id": "ids", **cut, "args": {"name": "ids", "columns": ["id"], "where": "id > 3"}},
        {"id": "top", **cut, "args": {"name": "top", "columns": ["id"], "where": "id == 5",
                                      "scalar": True}},
        {"id": "all", **cut, "args": {"name": "big", "from_": "sales.orders"}, "inputs": []},
        {"id": "few", "op": "filter", "args": last, "inputs": ["big"]},
        {"id": "kept", "op": WRITE[0], "args": WRITE[1], "inputs": ["few"]},
    ]  # fmt: skip
    with session("acme") as s:
        ok(s.dispatch("pipeline.save", document=document("cuts", steps=steps)))
    said = page.get(f"{ACME}pipelines/pipeline/cuts").json()
    assert [(step["id"], step["makes"], step["reads"]) for step in said["steps"]] == [
        ("s1", None, "sales.orders"), ("ids", ":ids", None), ("top", ":top", None),
        ("all", "big", "sales.orders"), ("few", None, None), ("kept", None, None),
    ]  # fmt: skip
    assert [(one["name"], one["kind"], one["required"], one["value"])
            for one in said["variables"]] == [
        ("ids", "list", False, None), ("top", "scalar", False, None),
    ]  # fmt: skip
    for given, count in ([], 1), (["ids=[1, 2, 5]"], 2), (["ids=[1, 2, 5]", "top=2"], 1):
        _, told = run(page, "cuts", vars=given)
        assert told["writes"][0]["rows"] == count, told
        assert [step["id"] for step in told["steps"]] == [step["id"] for step in steps]


def test_a_value_given_for_a_run_is_kept_nowhere(page):
    with session("acme") as s:
        keep = ("filter", {"expr": "name != :who"})
        ok(s.dispatch("pipeline.save", document=document("who", READ, keep, WRITE,
                                                         vars={"who": None})))  # fmt: skip
    said, told = run(page, "who", vars=[f'who="{GIVEN}"'])
    assert said["status"] == "success", said
    dry, seen = run(page, "who", vars=[f'who="{GIVEN}"'], dry_run=True)
    values = dry["report"].pop("variable_values")  # shown to whoever runs it, there alone
    assert GIVEN in json.dumps(values)
    shown = page.get(f"{ACME}pipelines/pipeline/who/runs").json()
    assert GIVEN not in json.dumps([said, told, dry, seen, shown])
    assert GIVEN.encode() not in kept_under(toft_home())


def test_one_whose_value_holds_a_link_into_the_console_is_not_shown_without_it(page):
    """The page would say another value than the document has."""
    with session("acme") as s:
        made = document("linked", READ, KEEP, WRITE, vars={"low": page.console.link})
        ok(s.dispatch("pipeline.save", document=made))
    error = page.get(f"{ACME}pipelines/pipeline/linked").error
    assert error["code"] == "HOLDS_LINK" and error["hint"]


def test_the_sql_of_a_step_is_found_by_its_sha256(page):
    query = "select id from orders\nwhere id > 1"
    steps = [{"id": "s1", "op": "lake", "args": READ[1], "inputs": []},
             {"id": "s2", "op": "sql", "args": {"query": query}, "inputs": ["s1"]},
             {"id": "s3", "op": "write", "args": WRITE[1], "inputs": ["s2"]}]  # fmt: skip
    with session("acme") as s:
        made = {**document("asked"), "steps": steps}
        done = s.dispatch("pipeline.save", document=made)
        assert done.ok, done.errors
    at = f"{ACME}pipelines/pipeline/asked"
    step = page.get(at).json()["steps"][1]
    assert query not in json.dumps(step)
    asked = f"{at}/sql?rev=1&step=s2&sha256={step['sql_sha256']}"
    assert page.get(asked).json() == {"sql": query, "more": 0, "warnings": []}
    gone = page.get(f"{at}/sql?rev=1&step=s1&sha256={step['sql_sha256']}").error
    assert gone["code"] == "STEP_SQL_NOT_FOUND" and gone["hint"]


def test_the_list_says_what_is_newer_and_the_question_before_a_drop_who_reads_it(page):
    run(page, "daily")
    assert listed(page)["daily"]["inputs"]["state"] == "none_newer"
    with session("acme") as s:
        ok(s.dispatch("dataset.write", rows(), table="sales.orders"))
    (newer,) = listed(page)["daily"]["inputs"]["newer"]
    assert newer["table"] == "sales.orders" and newer["at"]
    before = len(runs())
    used = page.get(f"{ACME}pipelines/uses?table=sales.orders").json()
    assert [(one["name"], one["reads"]) for one in used["pipelines"]] == [
        ("daily", ["s1"]), ("strict", ["s1"]),
    ]  # fmt: skip
    asks = begin(page, "dataset.drop", new_id(), None, table="sales.orders").json()["asks"]
    said = "2 pipelines use it: `daily` reads it in step s1; `strict` reads it in step s1."
    assert said in asks and len(runs()) == before


def test_personals_pipeline_is_read_from_a_tenant_and_not_run_there(page):
    year = f"{ACME}pipelines/pipeline/personal:year"
    shown = page.get(year).json()
    assert (shown["name"], shown["rev"]) == ("personal:year", 1)
    assert [(step["reads"], step["writes"]) for step in shown["steps"]] == [
        ("personal:mine.days", None), (None, "personal:mine.year"),
    ]  # fmt: skip
    (made,) = page.get(f"{year}/runs").json()["runs"]
    assert made["status"] == "success" and len(made["steps"]) == 2
    before = len(runs("personal"))
    said, _ = run(page, "personal:year")
    assert said["errors"][0]["code"] == "PERSONAL_NOT_COPIED" and said["errors"][0]["hint"]
    assert len(runs("personal")) == before


def test_an_archived_tenant_shows_its_pipelines_and_runs_none_dry_or_not(page):
    ok_ = page.post("/api/tenants/acme/archive", {})
    assert ok_.status == 200, ok_.text
    assert listed(page)["daily"]["writes"] == ["sales.kept"]
    for dry in ({}, {"dry_run": True}):
        said, _ = run(page, "daily", **dry)
        assert said["errors"][0]["code"] == "TENANT_ARCHIVED", said


def test_the_answer_of_a_run_that_the_console_let_go_of_says_where_its_run_is(start):
    error = start({}).browser.get(f"{ACME}pipelines/answer/{'0' * 26}").error
    assert error["code"] == "STARTED_NOT_FOUND" and error["hint"]


def test_a_pipeline_that_cant_be_read_says_why(start):
    answer = failed("pipeline.show", "PIPELINE_CORRUPT", ErrorCategory.RESOURCE)
    error = start({"pipeline.show": answer}).browser.get(DAILY).error
    assert (error["code"], error["hint"]) == ("PIPELINE_CORRUPT", "Do this.")
