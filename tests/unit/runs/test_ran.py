"""`runs.ran`: how often each thing ran lately, and its newest runs, each with how the run went
that did its work. The query module asks it for a list of thousands and for one of them."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ErrorCategory, ExecutionResult, Issue, Status
from toft.core import ages
from toft.core.ids import new_id
from toft.core.tenant import TenantContext
from toft.dispatch import ModuleSpec, Opener, RunStart
from toft.runs.catalog import BEGAN, MIGRATIONS, OF, RunCatalog, RunHistory, RunsConfig, end_session
from toft.sessions.catalog import Opening, SessionsCatalog
from toft.testing import clock_at

from ..notebooks import MAKER, written
from .conftest import MARKER, catalog_bytes, err, ok
from .shop import SHOP

NOW = datetime(2026, 7, 15, 9, 0, tzinfo=UTC)
ORDERS, LATE = "01ORDERS0000000000000000AA", "01LATE00000000000000000000"
LOAD, READ = "etl.load", "etl.read"


@pytest.fixture
def specs(specs) -> tuple[ModuleSpec, ...]:
    return (*specs, SHOP, MAKER)


@pytest.fixture(autouse=True)
def clock():
    with clock_at(NOW) as clock:
        yield clock


def record(
    home: Path,
    of: str | None = ORDERS,
    operation: str = LOAD,
    *,
    status: Status | None = Status.SUCCESS,
    code: str | None = None,
    params: dict[str, Any] | None = None,
    metrics: dict[str, float] | None = None,
    took: float = 0,
    **start: Any,
) -> str:
    """A run in acme's history, as the Dispatcher records it; `status` None: it runs still."""
    run_id = new_id()
    begun = {
        "module": "etl", "safety_tier": "S0", "caller": None, "parent_run_id": None,
        "tenant": "acme", "level": "tenant", "environment": None, "session_id": new_id(),
        "params": params or {"name": "orders"}, "started_at": ages.now(), **start,
    }  # fmt: skip
    history = RunHistory(TenantContext.at(home, "acme"), RunsConfig())
    history.started(RunStart(run_id=run_id, operation=operation, **begun))
    if status is not None:
        report = {} if of is None else {"id": of}
        errors = () if code is None else (Issue(code, "no", None, ErrorCategory.EXTERNAL),)
        history.finished(
            ExecutionResult(
                run_id=run_id, operation=operation, status=status, report=report, errors=errors,
                metrics=metrics or {}, executor_keys=tuple(report),
            ),
            at=ages.now() + timedelta(seconds=took),
        )  # fmt: skip
    return run_id


def ran(s, **params: Any) -> dict[str, dict[str, Any]]:
    report = ok(s.read("runs.ran", **{"operations": [LOAD], **params}))
    return {one.pop("of"): one for one in report["ran"]}


def test_each_thing_has_its_newest_run_and_how_often_it_ran_in_the_last_days(s, home, clock):
    clock.move(days=-31)
    record(home), record(home, LATE)
    clock.move(days=2)
    record(home)
    clock.move(days=29)
    newest = record(home)
    found = ran(s)
    assert {of: one["times"] for of, one in found.items()} == {ORDERS: 2, LATE: 0}
    assert [run["run_id"] for run in found[ORDERS]["runs"]] == [newest]
    assert ran(s, days=40)[ORDERS]["times"] == 3


def test_a_run_counts_by_when_it_began_also_when_the_clock_was_wrong(s, home, clock):
    """It is the last one by when it came, as everywhere in run history."""
    record(home)
    clock.move(days=-400)
    while_wrong = record(home)
    clock.move(days=400)
    assert ran(s)[ORDERS]["times"] == 1
    assert ran(s)[ORDERS]["runs"][0]["run_id"] == while_wrong
    record(home)
    assert ran(s)[ORDERS]["times"] == 2


def test_one_thing_has_its_last_runs_the_newest_first(s, home):
    runs = [record(home) for _ in range(7)]
    record(home, LATE)
    found = ran(s, of=[ORDERS], last=5)
    assert list(found) == [ORDERS] and found[ORDERS]["times"] == 7
    assert [run["run_id"] for run in found[ORDERS]["runs"]] == runs[:1:-1]


def test_a_run_that_kept_no_id_is_of_the_name_it_was_asked_for(s, home):
    record(home)
    failed = record(home, None, status=Status.FAILED, code="NO_PROFILE")
    ((run,),) = (one["runs"] for of, one in ran(s).items() if of == "orders")
    assert (run["run_id"], run["status"], run["code"]) == (failed, "failed", "NO_PROFILE")
    assert list(ran(s, of=["orders"])) == ["orders"]


def test_of_a_name_only_the_runs_after_an_id_are_counted_and_told(s, home):
    """Another thing had the name before the one that has it now was made."""
    refused = {"status": Status.FAILED, "code": "NO_PROFILE"}
    record(home, None, **refused), record(home, None, **refused)
    made, late = new_id(), new_id()
    newest = record(home, None, **refused)
    record(home)
    found = ran(s, last=5, after={"orders": made, "nothing": late})
    assert found["orders"]["times"] == 1 and found[ORDERS]["times"] == 1
    assert [run["run_id"] for run in found["orders"]["runs"]] == [newest]
    assert list(ran(s, after={"orders": new_id()})) == [ORDERS]


def asked(s, monkeypatch, **params: Any) -> tuple[dict[str, dict[str, Any]], int]:
    """What `ran` gives, and how many questions its catalog was asked for it. Each is asked of an
    SQLite that gives rows in the other order wherever none is said."""
    questions = []
    with monkeypatch.context() as patch:
        for how in ("query", "one"):
            real = getattr(RunCatalog, how)

            def ask(self: RunCatalog, sql: str, *args: Any, real: Any = real, **more: Any) -> Any:
                questions.append(sql)
                self._connection().execute("PRAGMA reverse_unordered_selects = ON")
                return real(self, sql, *args, **more)

            patch.setattr(RunCatalog, how, ask)
        return ran(s, **params), len(questions)


def test_however_many_are_known_by_their_names_alone_it_is_one_question(s, home, monkeypatch):
    """A run that was refused before its query was found has no id: each query may have one."""
    names = [f"q{n:02}" for n in range(30)]
    refused = {"status": Status.FAILED, "code": "PROFILE_NOT_FOUND"}
    for name in names:
        record(home, None, params={"name": name}, **refused)
    made = {name: new_id() for name in names}
    for name in names:
        record(home, None, params={"name": name}, **refused)
    of_one, few = asked(s, monkeypatch, after=made, of=["q07"], last=5)
    of_all, many = asked(s, monkeypatch, after=made, last=5)
    assert (len(of_one), len(of_all)) == (1, 30) and of_all["q07"] == of_one["q07"]
    assert {one["times"] for one in of_all.values()} == {1} and many == few


def test_the_runs_after_an_id_begin_with_the_first_that_came(s, home, monkeypatch):
    refused = {"status": Status.FAILED, "code": "NO_PROFILE"}
    record(home, None, **refused)
    made = new_id()
    came = [record(home, None, **refused) for _ in range(3)]
    found, _ = asked(s, monkeypatch, after={"orders": made}, last=5)
    assert [run["run_id"] for run in found["orders"]["runs"]] == came[::-1]


def test_a_run_that_handed_its_work_on_went_as_that_one_did(s, home, clock):
    """A saved query's fetch is over once it found the SQL: the cursor's run has the rows."""
    query = record(home)
    clock.move(minutes=9)  # its reader looked at the first rows
    metrics = {"rows": 412, "batches": 3, "seconds": 1.25}
    record(home, None, READ, handed_by=query, metrics=metrics, params={})
    (run,) = ran(s)[ORDERS]["runs"]
    assert (run["run_id"], run["rows"], run["seconds"]) == (query, 412, 1.25)
    other = record(home, LATE)
    record(home, None, READ, handed_by=other, status=Status.FAILED, code="SQL_FAILED", params={})
    (run,) = ran(s)[LATE]["runs"]
    assert (run["run_id"], run["status"], run["code"]) == (other, "failed", "SQL_FAILED")


def test_a_cursor_that_kept_no_seconds_has_none_and_a_run_that_did_it_all_has_its_own(s, home):
    query = record(home)
    record(home, None, READ, handed_by=query, metrics={"rows": 1, "batches": 1}, params={})
    assert ran(s)[ORDERS]["runs"][0]["seconds"] is None  # an older toft's: nobody can tell
    record(home, LATE, metrics={"rows": 9}, took=2.5)
    (run,) = ran(s)[LATE]["runs"]
    assert (run["rows"], run["seconds"]) == (9, 2.5)


def test_a_run_that_was_cut_short_has_no_seconds_though_it_was_ended_later(s, home, clock):
    """When it stopped nobody knows: its end is when someone found it."""
    session = new_id()
    cut = record(home, status=None, params={"name": ORDERS}, session_id=session)
    clock.move(hours=3)
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        assert [run.id for run in end_session(cat, session, ages.now())] == [cut]
    (run,) = ran(s)[ORDERS]["runs"]
    assert (run["run_id"], run["status"], run["seconds"]) == (cut, "interrupted", None)


def test_one_that_runs_now_says_so_and_one_whose_process_is_gone_was_interrupted(s, home):
    record(home, None, status=None)
    assert ran(s)["orders"]["runs"][0]["status"] == "running"
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con, con:
        con.execute("UPDATE runs SET process_started = '1', pid = 1 WHERE operation = ?", (LOAD,))
    assert ran(s)["orders"]["runs"][0]["status"] == "interrupted"


def test_a_run_says_where_it_was_made_and_the_params_that_are_asked_for(s, home):
    params = {"name": "orders", "profile": "erp", "binds": {"region": MARKER}}
    opener = Opener(kind="notebook", notebook="returns.ipynb", typed=False)
    record(home, params=params, opener=opener)
    (run,) = ran(s, tell=["profile", "nothing"])[ORDERS]["runs"]
    assert (run["opened_by"], run["notebook"]) == ("notebook", "returns.ipynb")
    assert run["params"] == {"profile": "erp", "nothing": None}


def test_notebooks_says_which_ones_ran_it_and_how_often(s, home):
    for notebook in ("a.ipynb", "b.ipynb", "a.ipynb"):
        record(home, opener=Opener(kind="notebook", notebook=notebook, typed=False))
    record(home), record(home, LATE)
    found = ran(s, notebooks=True)
    assert found[ORDERS]["notebooks"] == [
        {"name": "a.ipynb", "place": None, "times": 2},
        {"name": "b.ipynb", "place": None, "times": 1},
    ]
    assert found[LATE]["notebooks"] == []
    assert ran(s, of=[ORDERS], notebooks=True) == {ORDERS: found[ORDERS]}
    assert "notebooks" not in ran(s)[ORDERS]  # it is read for who asks for it


def opened(s, notebook: str) -> str:
    """A session that was opened in the notebook of this path, and its token."""
    token = new_id()
    with SessionsCatalog.for_tenant(s.context) as catalog:
        opening = Opening(token=token, tenant="acme", environment=None, notebook=notebook, pid=1)
        catalog.opened(opening)
    return token


@pytest.mark.parametrize("last", [1, 5])
def test_of_two_notebooks_of_one_name_each_run_is_of_the_one_its_session_ran_in(s, home, last):
    """A run keeps the file's name alone, never the folders above it: its session has them."""
    third, fourth, late = (
        written(s, name) for name in ("q3/orders.ipynb", "q4/orders.ipynb", "late.ipynb")
    )
    made = {
        opened(s, third): 2, opened(s, fourth): 1, opened(s, third): 1,
        opened(s, "D:/elsewhere/q3/orders.ipynb"): 1, opened(s, r"E:\other\orders.ipynb"): 1,
        opened(s, late): 0,
    }  # fmt: skip
    for token, times in made.items():
        for _ in range(times):
            opener = Opener(kind="notebook", notebook="orders.ipynb", typed=False)
            record(home, session_id=token, opener=opener)
    opener = Opener(kind="notebook", notebook="late.ipynb", typed=False)
    record(home, opener=opener)  # the name of one notebook alone
    told = ran(s, notebooks=True, last=last)[ORDERS]["notebooks"]
    assert [(one["name"], one["place"], one["times"]) for one in told] == [
        ("late.ipynb", "late.ipynb", 1), ("orders.ipynb", None, 2),
        ("orders.ipynb", "q3/orders.ipynb", 3), ("orders.ipynb", "q4/orders.ipynb", 1),
    ]  # fmt: skip
    assert "elsewhere" not in str(told) and "other" not in str(told)


def test_a_preset_says_what_it_is_of_also_before_its_first_run(s):
    """By the id it asks for, or else by the name: whoever asks knows which name is whose."""
    for name, given in (("pens", {"name": "orders"}), ("late", {"name": "late", "count": 2})):
        ok(s.dispatch("runs.preset_save", name=name, operation="shop.order", params=given))
    told = ok(s.read("runs.ran", operations=["shop.order"]))
    assert told["ran"] == []
    of = {one["name"]: (one["operation"], one["of"]) for one in told["presets"]}
    assert of == {"pens": ("shop.order", "orders"), "late": ("shop.order", "late")}
    (pens,) = ok(s.read("runs.ran", operations=["shop.order"], of=["orders"]))["presets"]
    (named,) = ok(s.read("artifacts.find", type="preset", name="pens"))["artifacts"]
    assert pens["id"] == named["id"]
    assert ok(s.read("runs.ran", operations=[LOAD]))["presets"] == []


def test_a_level_without_a_history_has_none(home, specs):
    from toft.session import Session

    with Session("personal", opened_by="script", specs=specs) as s:
        assert ran(s) == {}


@pytest.mark.parametrize(
    "params",
    [{"operations": []}, {"last": 0}, {"days": 0}, {"days": 10**7}, {"tell": ["a') OR 1 --"]}],
)
def test_what_can_find_nothing_is_refused(s, params):
    assert err(s.dispatch("runs.ran", **{"operations": [LOAD], **params})).code == "INVALID_PARAMS"


# -- the index ----------------------------------------------------------------------------------


def plan(home: Path) -> list[str]:
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        what = f"{OF} AS of, notebook, rowid"
        sql = f"EXPLAIN QUERY PLAN SELECT {what} FROM runs WHERE operation IN (?, ?)"
        return [row["detail"] for row in cat.query(sql, (LOAD, READ))]


def test_what_each_run_was_of_is_read_from_the_index_alone(s, home):
    """Or a list would read each run of history, to say how often a thing ran."""
    record(home)
    assert all("COVERING INDEX runs_of" in step for step in plan(home))


def test_the_index_has_names_and_ids_alone_and_never_a_bound_value(s, home):
    """Not even of a run whose row had one: history itself keeps the binds' names alone."""
    record(home, params={"name": "orders", "binds": {"region": MARKER}, "sql": "SELECT 1"})
    record(home, None, READ, params={"binds": {"id": MARKER}, "sql": f"-- {ORDERS}"})
    record(home, None, status=Status.FAILED, params={"name": ["a", "list"], "binds": [MARKER]})
    s.dispatch("probe.ok", text="x", token=MARKER, binds={"name": MARKER, "id": MARKER})
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        columns = [row["name"] for row in cat.query("PRAGMA index_info(runs_of)")]
        (made,) = cat.query("SELECT sql FROM sqlite_schema WHERE name = 'runs_of'")
        held = cat.query(f"SELECT {OF} AS of, {BEGAN} AS began FROM runs")
    # None: an expression; a notebook is the name of its file, without its folders
    assert columns == ["operation", None, "notebook", None]
    assert made["sql"].endswith(f"(operation, {OF}, notebook, {BEGAN})")
    assert {row["of"] for row in held} == {ORDERS, None}
    assert {type(row["began"]) for row in held} == {int}


def test_what_history_keeps_of_a_call_s_binds_is_in_no_byte_of_the_file(s, home):
    ok(s.dispatch("probe.ok", text="x", token=MARKER))
    ran(s, tell=["token"])
    assert MARKER.encode() not in catalog_bytes(home)


DIES = """
import os, sys
from pathlib import Path
from toft.runs.catalog import RunCatalog

def dies(self, version):  # the index is made, and nothing is committed yet
    assert version == int(sys.argv[2]) and self.query(
        "SELECT 1 FROM sqlite_master WHERE name = 'runs_of'")
    os._exit(9)

RunCatalog.migrated = dies
RunCatalog(Path(sys.argv[1])).query('SELECT 1')
"""


def before(path: Path) -> None:
    """The history as the toft before the index left it."""
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("DROP INDEX runs_of")
        con.execute("PRAGMA user_version = 9")


def test_a_process_that_is_killed_as_it_brings_a_history_up_to_date_leaves_the_old_one_whole(
    s, home
):
    runs = [record(home) for _ in range(30)]
    path = home / "tenants/acme/catalogs/runs.sqlite"
    s.close()
    before(path)
    killed = subprocess.run(
        [sys.executable, "-c", DIES, str(path), str(len(MIGRATIONS))],
        env=dict(os.environ), timeout=120, check=False,
    )  # fmt: skip
    assert killed.returncode == 9
    with closing(sqlite3.connect(path)) as con:
        assert con.execute("PRAGMA user_version").fetchone() == (9,)
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'runs_of'").fetchall()
        there = {id_ for (id_,) in con.execute("SELECT id FROM runs WHERE operation = ?", (LOAD,))}
        assert there == set(runs)
    with RunCatalog(path) as cat:
        assert cat.pragma("user_version") == len(MIGRATIONS) == 10
    assert all("COVERING INDEX runs_of" in step for step in plan(home))
