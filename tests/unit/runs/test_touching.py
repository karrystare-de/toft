"""`runs.touching` and `runs.named`: the last runs that changed some artifacts, and what a run
is. The work plugin's initiatives ask both: what moved last, and which runs belong to one."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from toft import modules
from toft.contracts import Status
from toft.core.ages import stamp
from toft.core.config import ModuleConfig
from toft.core.ids import new_id
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.runs.catalog import RunCatalog
from toft.session import Session

from .conftest import err, ok, rows


@dataclass(frozen=True, kw_only=True)
class MakeParams(Params):
    ids: list[str] = field(default_factory=list, metadata={"help": "What it changes."})
    of_child: list[str] = field(default_factory=list, metadata={"help": "What its child does."})
    says: dict[str, Any] = field(default_factory=dict, metadata={"help": "Its report."})
    run_id: str | None = field(default=None, metadata={"help": "The run it takes back."})
    dry_run: bool = field(default=False, metadata={"help": "Change nothing."})
    fails: bool = field(default=False, metadata={"help": "Fail part way."})


def operation(name_: str, tier: str = "S1") -> type[Handler]:
    class Make(Handler):
        name = f"maker.{name_}"
        module = "maker"
        params_cls = MakeParams
        safety_tier = tier
        history_keys = ("changed", "new", "note")

        def on_handle(self, request: Request) -> Outcome:
            p = request.params
            if p.of_child:
                self.context.dispatch("maker.write", ids=p.of_child)
            status = Status.PARTIAL if p.fails else Status.SUCCESS
            return Outcome(status, report=p.says, artifacts=tuple(p.ids))

    return Make


MAKER = ModuleSpec(
    "maker",
    ModuleConfig,
    tuple(operation(*each) for each in (("write",), ("rename",), ("undo",), ("read", "S0"))),
)


@pytest.fixture
def specs() -> tuple[ModuleSpec, ...]:
    return (*modules.MANAGING, MAKER)


def make(s, *ids: str, by: str = "write", **given) -> str:
    result = s.dispatch(f"maker.{by}", ids=list(ids), **given)
    assert result.run_id is not None
    return result.run_id


def touching(s, groups: dict[str, list[str]], **params) -> dict[str, list[tuple[str, list[str]]]]:
    report = ok(s.read("runs.touching", artifacts=groups, **params))
    return {g["key"]: [(r["run_id"], r["artifacts"]) for r in g["runs"]] for g in report["groups"]}


def test_the_last_run_that_changed_one_of_each_group_is_given(s, home):
    make(s, "A")
    both = make(s, "A", "B")
    last = make(s, "C", says={"note": "x", "other": "y"})
    make(s, "Z")
    found = touching(s, {"one": ["A", "B"], "two": ["C", "B"], "none": ["Q"], "empty": []})
    assert found == {"one": [(both, ["A", "B"])], "two": [(last, ["C"])], "none": [], "empty": []}
    report = ok(s.read("runs.touching", artifacts={"two": ["C"]}, tell=["note"]))
    (run,) = report["groups"][0]["runs"]
    assert (run["operation"], run["status"]) == ("maker.write", "success")
    assert run["report"] == {"note": "x"} and run["at"] >= rows(home)[0]["started_at"]


def test_more_of_them_come_the_newest_first(s):
    first, second, third = make(s, "A"), make(s, "B"), make(s, "A")
    found = touching(s, {"g": ["A", "B"]}, limit=2)
    assert found == {"g": [(third, ["A"]), (second, ["B"])]}
    assert touching(s, {"g": ["A", "B"]}, limit=9)["g"][-1] == (first, ["A"])


def test_what_changed_nothing_is_no_change(s):
    was = make(s, "A")
    make(s, "A", by="read")
    make(s, "A", dry_run=True)
    make(s, "A", says={"changed": False})
    make(s, "A", says={"changed": 0})
    make(s, "A", by="rename")
    make(s, "A", says={"new": False})
    leave_out = {"*.rename": {}, "maker.*": {"new": False}, "*": {"changed": 0}}
    assert touching(s, {"g": ["A"]}, leave_out=leave_out) == {"g": [(was, ["A"])]}
    assert touching(s, {"g": ["A"]}, leave_out={"mak*": {}}) == {"g": []}
    ended = make(s, "A", fails=True)  # it did part of its work
    assert touching(s, {"g": ["A"]}, leave_out=leave_out) == {"g": [(ended, ["A"])]}


def test_an_undo_that_failed_took_nothing_back(s):
    make(s, "A")
    last = make(s, "A")
    make(s, "A", by="undo", run_id=last, fails=True)
    assert touching(s, {"g": ["A"]}, leave_out={"*.undo": {}}) == {"g": [(last, ["A"])]}


def test_a_run_that_was_undone_changed_nothing(s):
    was, undone = make(s, "A"), make(s, "A")
    make(s, "A", by="undo", run_id=f" {undone.lower()} ")
    assert touching(s, {"g": ["A"]}, leave_out={"*.undo": {}}) == {"g": [(was, ["A"])]}


def test_a_child_run_tells_what_it_changed_and_its_parent_the_rest(s, home):
    make(s, "P", "T", of_child=["T"])
    (child, parent) = rows(home, "SELECT * FROM runs WHERE module = 'maker' "
                           "ORDER BY id DESC")  # fmt: skip
    assert child["parent_run_id"] == parent["id"]
    both = touching(s, {"g": ["P", "T"]}, limit=5)["g"]  # in any order: they may end as one
    assert dict(both) == {parent["id"]: ["P"], child["id"]: ["T"]} and len(both) == 2
    assert touching(s, {"g": ["T"]}, limit=5) == {"g": [(child["id"], ["T"])]}


def kept(home, artifact: str, began: str, ended: str | None) -> str:
    """A run in acme's history that changed `artifact`, between two times of one day."""
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        (one, *_) = cat.query("SELECT * FROM runs WHERE operation = 'maker.write'")
        row = {
            **one,
            "id": new_id(),
            "status": "success" if ended else "running",
            "started_at": f"2026-12-01T{began}:00.000Z",
            "finished_at": ended and f"2026-12-01T{ended}:00.000Z",
            "artifacts_json": json.dumps([artifact]),
        }
        columns, marks = ", ".join(row), ", ".join("?" * len(row))
        cat.execute(f"INSERT INTO runs ({columns}) VALUES ({marks})", tuple(row.values()))
        return row["id"]


def test_a_run_counts_at_its_end_and_a_running_one_at_its_start(s, home):
    make(s, "seed")
    long = kept(home, "A", "08:00", "20:00")
    short = kept(home, "A", "09:00", "09:01")
    running = kept(home, "A", "10:00", None)
    newest_first = [(long, ["A"]), (running, ["A"]), (short, ["A"])]
    for limit in (1, 2, 3):  # the newest alone is the newest of many
        assert touching(s, {"g": ["A"]}, limit=limit) == {"g": newest_first[:limit]}
    report = ok(s.read("runs.touching", artifacts={"g": ["A"]}, limit=3))
    assert [run["at"][11:16] for run in report["groups"][0]["runs"]] == ["20:00", "10:00", "09:01"]


def test_a_run_that_ends_later_moves_to_its_end(s, home):
    """Its row is written twice, as it starts and as it ends, and again by a cancel after that."""
    make(s, "seed")
    long, short = kept(home, "A", "08:00", None), kept(home, "A", "09:00", "09:01")
    assert touching(s, {"g": ["A"]}, limit=9) == {"g": [(short, ["A"]), (long, ["A"])]}
    for ended in ("20:00", "21:00"):
        with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
            cat.execute(
                "UPDATE runs SET status = 'success', finished_at = ?, artifacts_json = ? "
                "WHERE id = ?",
                (f"2026-12-01T{ended}:00.000Z", json.dumps(["A", "B"]), long),
            )
            kept_at = cat.query("SELECT artifact, at FROM touched WHERE run_id = ?", (long,))
        assert sorted((row["artifact"], row["at"][11:16]) for row in kept_at) == [
            ("A", ended), ("B", ended),
        ]  # fmt: skip
        assert touching(s, {"g": ["A"]}, limit=9) == {"g": [(long, ["A"]), (short, ["A"])]}


def test_a_child_that_does_not_count_leaves_its_parent_to_tell_it(s, home):
    make(s, "T", of_child=["T"], says={"note": "x"})
    (child, parent) = rows(home, "SELECT * FROM runs WHERE module = 'maker' "
                           "ORDER BY id DESC")  # fmt: skip
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        cat.execute("UPDATE runs SET operation = 'maker.rename' WHERE id = ?", (child["id"],))
    assert touching(s, {"g": ["T"]}, leave_out={"*.rename": {}}, limit=5) == {
        "g": [(parent["id"], ["T"])]
    }


def test_personal_s_runs_are_read_from_a_tenant(home, specs):
    with Session("personal", specs=specs) as mine:
        own = make(mine, "A")
    with Session("acme", specs=specs) as s:
        make(s, "A")
        assert touching(s, {"g": ["personal:A"]}) == {"g": [(f"personal:{own}", ["personal:A"])]}
        named = ok(s.read("runs.named", ids=[f"personal:{own}"]))["runs"]
        assert [(one["run_id"], one["operation"]) for one in named] == [
            (f"personal:{own}", "maker.write")
        ]


def test_a_run_is_named_with_what_it_was_and_when(s):
    run = make(s, "A")
    (there, gone) = ok(s.read("runs.named", ids=[run, new_id()]))["runs"]
    assert (there["operation"], there["status"]) == ("maker.write", "success")
    assert there["started_at"] and (gone["operation"], gone["status"]) == (None, "missing")
    assert (there["opened_by"], gone["opened_by"]) == ("script", None)


@pytest.mark.parametrize(
    "params",
    [
        {"artifacts": {"g": ["A"]}, "limit": 0},
        {"artifacts": {"g": ["A"]}, "tell": ["a') OR 1=1 --"]},
        {"artifacts": {"g": ["A"]}, "leave_out": {"*": {"a') OR 1=1 --": 1}}},
    ],
)
def test_params_that_can_find_nothing_are_refused(s, params):
    assert err(s.dispatch("runs.touching", **params)).code == "INVALID_PARAMS"


def filled(home, runs: int, artifacts: list[str]) -> None:
    """Add `runs` runs, each of which changed one of the artifacts, to acme's history."""
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat, cat.transaction():
        (one, *_) = cat.query("SELECT * FROM runs WHERE operation = 'maker.write'")
        columns, marks = ", ".join(one), ", ".join("?" * len(one))
        for i in range(runs):
            touched = json.dumps([artifacts[i % len(artifacts)]])
            row = {**one, "id": new_id(), "artifacts_json": touched}
            cat.execute(f"INSERT INTO runs ({columns}) VALUES ({marks})", tuple(row.values()))


def test_thousands_of_artifacts_are_read_quickly_from_a_long_history(s, home):
    """A list of 50 initiatives with 100 things each waits for it."""
    make(s, "A")
    ids = [new_id() for _ in range(5_000)]
    filled(home, 60_000, ids)
    groups = {str(n): ids[n * 100 : (n + 1) * 100] for n in range(50)}
    touching(s, {"g": ["A"]})  # its session's first call opens the catalog
    took = []
    for _ in range(3):  # the best says how long it takes, whatever else the computer does
        began = time.perf_counter()
        found = touching(s, groups, leave_out={"*.rename": {}, "*": {"changed": 0}})
        took.append(time.perf_counter() - began)
        assert all(len(each) == 1 for each in found.values())
    assert min(took) < 0.6, took  # a sixth of it on a computer that does nothing else


@pytest.fixture
def older(home, s, specs) -> Iterator[Session]:
    """The history of a toft that kept no list of what its runs changed."""
    import sqlite3
    from contextlib import closing

    make(s, "A", "B")
    make(s, "A", by="read")
    s.close()
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con:
        con.executescript(
            "DROP INDEX runs_of; "
            "DROP TRIGGER runs_touched_new; DROP TRIGGER runs_touched_ended; "
            "DROP TABLE touched; ALTER TABLE runs DROP COLUMN typed; PRAGMA user_version = 7;"
        )
    with Session("acme", specs=specs) as again:
        yield again


def test_a_history_of_an_older_toft_tells_what_its_runs_changed(older, home):
    first = rows(home, "SELECT id FROM runs WHERE operation = 'maker.write'")[0]["id"]
    make(older, "C")  # a run that is kept brings the history up to date
    assert touching(older, {"g": ["A"], "h": ["B"]}) == {
        "g": [(first, ["A"])], "h": [(first, ["B"])],
    }  # fmt: skip


def ended(s, **params) -> list[str]:
    return [one["run_id"] for one in ok(s.read("runs.ended", **{"since": "1h", **params}))["runs"]]


def test_the_runs_that_ended_well_are_told_the_last_to_end_first(s, home, specs):
    first = make(s, "A", says={"changed": 0, "other": "y"}, dry_run=False)
    make(s, "A", dry_run=True)
    partly = make(s, "B", fails=True)
    err(s.dispatch("maker.write", ids="not a list"))
    parent = make(s, of_child=["C"])
    with Session("acme", opened_by="console", specs=specs) as console:
        page = make(console, "D", by="read")
    assert ended(s) == [page, parent, partly, first]  # the child is a part of its parent
    assert ended(s, opened_by="console") == [page] and ended(s, limit=2) == [page, parent]
    line = ok(s.read("runs.ended", since="1h"))["runs"][-1]
    assert (line["operation"], line["artifacts"]) == ("maker.write", ["A"])
    assert line["report"] == {"changed": 0} and line["params"]["ids"] == ["A"]
    assert line["at"] == rows(home)[0]["finished_at"]


def test_what_ended_before_the_moment_is_left_out(s, home):
    make(s, "A")
    with sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        cat.execute("UPDATE runs SET finished_at = '2026-12-01T00:00:00.000+00:00'")
    long = make(s, "B")  # it began before the moment, and ended since
    with sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        cat.execute("UPDATE runs SET started_at = '2026-12-01T00:00:00.000+00:00'")
    assert ended(s) == [long]


def test_what_began_first_and_ended_last_comes_first(s, home):
    """A load that ran for ten minutes is newer than the tag that was put on something meanwhile."""
    long, short = make(s, "A"), make(s, "B")
    with sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        cat.execute(
            "UPDATE runs SET finished_at = ? WHERE id = ?",
            (stamp(datetime.now(UTC) + timedelta(minutes=10)), long),
        )
    assert ended(s) == [long, short]


def test_a_level_with_no_history_yet_has_none_that_ended(s):
    assert ended(s) == []
