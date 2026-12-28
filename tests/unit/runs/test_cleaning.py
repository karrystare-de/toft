"""`runs.gc`: which old runs go, which stay whatever their age, and that nothing goes when a module
can't say. What the pages show before and after it is `tests/unit/test_runs_kept.py`."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from toft import modules
from toft.artifacts.catalog import ArtifactCatalog, LinkRow
from toft.contracts import ErrorCategory, Status
from toft.core.ages import parse_moment, stamp
from toft.core.catalog import Catalog
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.dispatch.needed_runs import NeedsRuns
from toft.runs import cleaning
from toft.runs.catalog import RunCatalog
from toft.runs.gone import deleted as deleted_from
from toft.runs.reading import local_time
from toft.testing import tally_of

from .conftest import OkParams, err, ok, rows, show

AGE = ("started_at", "finished_at")


def aged(home: Path, days: int = 100, where: str = "1", tenant: str = "acme") -> None:
    """Make the runs there are so much older, and their logs."""
    path = home / "tenants" / tenant / "catalogs" / "runs.sqlite"
    back = f"strftime('%Y-%m-%dT%H:%M:%f+00:00', {{}}, '{-days:+d} days')"
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("PRAGMA foreign_keys = ON")
        sets = ", ".join(f"{one} = {back.format(one)}" for one in AGE)
        con.execute(f"UPDATE runs SET {sets} WHERE {where}")
        con.execute(
            f"UPDATE logs SET kept_at = {back.format('kept_at')} "
            f"WHERE run_id IN (SELECT id FROM runs WHERE {where})"
        )


def ids(home: Path, operation: str | None = None) -> list[str]:
    return [r["id"] for r in rows(home) if operation in (None, r["operation"])]


def ran(s, operation: str = "probe.ok", **params: Any) -> str:
    done = s.dispatch(operation, **params)
    assert done.run_id is not None
    return done.run_id


def gc(s, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("runs.gc", **params))


def test_old_runs_go_with_their_logs_and_new_ones_stay(s, home):
    old = [ran(s, say="one"), ran(s, say="two")]
    last = ran(s, say="three")
    aged(home)
    new = ran(s, "probe.partial")
    told = gc(s, dry_run=True)
    assert told["would_remove"] == 2 and "removed" not in told
    assert [(one["operation"], one["runs"]) for one in told["goes"]] == [("probe.ok", 2)]
    assert ids(home, "probe.ok") == [*old, last]  # it only said so
    assert gc(s)["removed"] == 2
    assert ids(home, "probe.ok") == [last] and new in ids(home)
    logs = {row["run_id"] for row in rows(home, "SELECT run_id FROM logs")}
    assert not logs & {*old, last}  # the last one's log was older than keep_log_days
    assert gc(s)["removed"] == 0


def test_what_stays_is_said_with_the_reason(s, home):
    ran(s), ran(s)
    aged(home)
    told = gc(s, dry_run=True)
    assert told["stays"] == [{"why": cleaning.LAST, "runs": 1}]
    assert told["older_than"] == "90d" and told["before"] < rows(home)[-1]["started_at"]


def test_when_nothing_goes_the_dry_run_and_the_real_one_say_so_plainly(s, home):
    for params in ({"dry_run": True}, {}):
        assert gc(s, **params)["hint"] == "Nothing to delete: no run is older than 90d."
    ran(s, say="its log is old, and the run is the last one")
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        cat.execute("DELETE FROM runs WHERE operation = 'runs.gc'")
    aged(home)
    told = gc(s, dry_run=True)
    assert (told["would_remove"], told["logs"], told["goes"]) == (0, 1, [])
    assert told["hint"] == "Nothing to delete but 1 old log: the 1 run older than 90d stays."
    assert gc(s)["hint"] == told["hint"]
    ran(s), ran(s, "probe.partial")
    aged(home)
    many = gc(s, dry_run=True)
    assert many["would_remove"] > 0 and "hint" not in many
    assert "hint" not in gc(s) and gc(s)["removed"] == 1  # then the clean-up before that one
    (stays,) = gc(s, dry_run=True)["stays"]
    stay = stays["runs"]
    assert gc(s)["hint"] == f"Nothing to delete: the {stay} runs older than 90d all stay."


def test_the_last_run_that_went_well_stays_beside_the_last_one(s, home):
    ran(s), (well := ran(s))
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        failed = [ran(s), ran(s)]
        cat.execute("UPDATE runs SET status = 'failed' WHERE id >= ?", (failed[0],))
    ran(s, dry_run=True)  # it did nothing, so it is the last of nothing
    aged(home)
    assert gc(s)["removed"] == 3
    assert ids(home, "probe.ok") == [well, failed[1]]


def test_the_last_run_of_a_preset_stays(s, home):
    ok(s.dispatch("runs.preset_save", name="greeting", operation="probe.ok"))
    for _ in range(2):
        ok(s.dispatch("runs.preset_run", name="greeting"))
    _, by_preset = ids(home, "probe.ok")
    last = ran(s)  # of the operation, which no preset made
    aged(home)
    assert gc(s)["removed"] >= 1
    assert ids(home, "probe.ok") == [by_preset, last]
    (preset,) = ok(s.dispatch("runs.presets"))["presets"]
    assert preset["last_run"] == by_preset


def test_a_tree_goes_whole_or_stays_whole(s, home):
    first, second = ran(s, "probe.parent"), ran(s, "probe.parent")
    newest = ran(s)
    aged(home)
    trees = rows(home, "SELECT * FROM runs WHERE module = 'probe'")
    assert len(trees) == 9
    # one child of the first began with the rest, and ended long after them
    child = next(r for r in trees if r["parent_run_id"] == first)
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        for ended, goes in ((stamp(datetime.now(UTC)), 0), (child["finished_at"], 4)):
            cat.execute("UPDATE runs SET finished_at = ? WHERE id = ?", (ended, child["id"]))
            assert gc(s, dry_run=True)["would_remove"] == goes
    assert gc(s)["removed"] == 4
    left = rows(home, "SELECT id, parent_run_id FROM runs WHERE module = 'probe'")
    assert {r["id"] for r in left if r["parent_run_id"] is None} == {second, newest}
    assert all(r["parent_run_id"] in {x["id"] for x in left} for r in left if r["parent_run_id"])


def test_a_run_without_an_end_stays(s, home):
    runs = [ran(s) for _ in range(3)]
    aged(home)
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        cat.execute("UPDATE runs SET status = 'running', finished_at = NULL WHERE id = ?", runs[:1])
    told = gc(s)
    assert told["removed"] == 1 and ids(home, "probe.ok") == [runs[0], runs[2]]
    assert {"why": cleaning.NO_END, "runs": 1} in told["stays"]


def test_a_run_and_the_one_it_was_handed_by_go_together(s, home):
    query, cursor = ran(s), ran(s)
    ran(s), ran(s)
    aged(home)
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        cat.execute("UPDATE runs SET handed_by = ? WHERE id = ?", (query, cursor))
    aged(home, -100, f"id = '{cursor}'")
    assert gc(s)["removed"] == 1 and {query, cursor} <= set(ids(home))
    aged(home, 100, f"id = '{cursor}'")
    assert gc(s)["removed"] == 2 and not {query, cursor} & set(ids(home))


def test_less_than_an_hour_is_refused_as_an_undo_still_uses_those(s, home):
    ran(s), ran(s)
    aged(home, 1)
    for given in ("59m", "0s", "3599s"):
        assert err(s.dispatch("runs.gc", older_than=given)).code == "INVALID_PARAMS"
    assert err(s.dispatch("runs.gc", older_than="soon")).code == "INVALID_PARAMS"
    assert gc(s, older_than="1h")["removed"] == 1


def test_logs_older_than_the_config_keeps_go_though_their_run_stays(s, home):
    run = ran(s, say="hello")
    aged(home, 40)  # keep_log_days is 30
    told = gc(s, dry_run=True)
    assert (told["logs"], told["would_remove"]) == (1, 0)
    assert rows(home, "SELECT * FROM logs")
    assert gc(s)["logs"] == 1 and rows(home, "SELECT * FROM logs") == []
    assert show(s, run)["run_id"] == run


# -- what a module needs --------------------------------------------------------------------------


@pytest.fixture
def keeps(monkeypatch, probe) -> Iterator[type[NeedsRuns]]:
    """A module that needs the runs in `wanted`; `asked` is called each time it is asked."""

    class Keeps(NeedsRuns):
        name = "keeps.needs_runs"
        module = "keeps"
        wanted: Iterable[str] = ()
        times = 0
        asked: Callable[[int], None] = staticmethod(lambda _: None)

        def needed(self) -> Iterable[str]:
            Keeps.times += 1
            Keeps.asked(Keeps.times)
            return Keeps.wanted

    spec = ModuleSpec("keeps", ModuleConfig, (Keeps,))
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, probe, spec), raising=False)
    yield Keeps


def test_what_a_module_needs_stays_with_its_tree(keeps, s, home):
    trees = [ran(s, "probe.parent") for _ in range(3)]
    aged(home)
    (child, *_) = rows(home, f"SELECT id FROM runs WHERE parent_run_id = '{trees[0]}'")
    keeps.wanted = [child["id"]]
    told = gc(s)
    assert told["removed"] == 4 and set(ids(home, "probe.parent")) == {trees[0], trees[2]}
    assert {"why": "needed by keeps", "runs": 4} in told["stays"]


def test_when_a_module_can_t_say_nothing_goes(keeps, s, home):
    ran(s), ran(s)
    aged(home)

    def damaged(_: int) -> None:
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_CORRUPT", "its file is damaged", "Fix.")

    keeps.asked = staticmethod(damaged)
    for params in ({"dry_run": True}, {}):
        why = err(s.dispatch("runs.gc", **params))
        assert (why.code, why.hint) == ("CATALOG_CORRUPT", "Fix.")
        assert "keeps can't say" in why.message and "no run was deleted" in why.message
    assert len(ids(home, "probe.ok")) == 2


def test_a_catalog_whose_module_is_not_here_ends_it(s, home):
    ran(s), ran(s)
    aged(home)
    level = home / "tenants/acme"

    class Gone(Catalog):
        NAME = "gone"
        MIGRATIONS = ("CREATE TABLE kept (run_id TEXT)",)

    with Gone(level / "catalogs/gone.sqlite"):
        pass
    for params in ({"dry_run": True}, {}):
        why = err(s.dispatch("runs.gc", **params))
        assert why.code == "RUNS_NEEDED_UNKNOWN" and "toft-gone" in why.hint
    assert len(ids(home, "probe.ok")) == 2
    (level / "catalogs/gone.sqlite").rename(level / "gone.sqlite")  # as the hint says
    assert gc(s)["removed"] == 1


def test_what_is_needed_since_the_look_stays(keeps, s, home, monkeypatch):
    """Somebody links an old run while gc works: it asks again before each part."""
    monkeypatch.setattr(cleaning, "PART", 1)
    runs = [ran(s) for _ in range(4)]
    aged(home)

    def linked(times: int) -> None:
        if times == 3:  # once for the look, once for the first part: now for the second
            keeps.wanted = [runs[1]]

    keeps.asked = staticmethod(linked)
    assert gc(s)["removed"] == 2
    assert ids(home, "probe.ok") == [runs[1], runs[3]]


def linked_by_toft(home: Path, runs: Iterable[str]) -> None:
    """A link to each run, which a module made by itself."""
    with ArtifactCatalog(home / "tenants/acme/catalogs/artifacts.sqlite") as cat:
        for run in runs:
            at = stamp(datetime.now(UTC))
            cat.add_link(LinkRow(new_id(), new_id(), "produced_by", f"run:{run}", at, "maker"))


def links(home: Path) -> list[str]:
    """The runs that a link leads to."""
    with ArtifactCatalog(home / "tenants/acme/catalogs/artifacts.sqlite") as cat:
        rows = cat.query("SELECT target FROM links ORDER BY target")
        return [row["target"].removeprefix("run:") for row in rows]


def test_one_that_fails_part_way_leaves_whole_trees_and_says_how_many_went(
    keeps, s, home, monkeypatch
):
    monkeypatch.setattr(cleaning, "PART", 3)  # less than a tree has
    trees = [ran(s, "probe.parent") for _ in range(4)]
    linked_by_toft(home, trees)
    aged(home)

    def busy(times: int) -> None:
        if times == 3:
            raise HandlerError(ErrorCategory.CONFLICT, "CATALOG_BUSY", "it is locked", "Wait.")

    keeps.asked = staticmethod(busy)
    done = s.dispatch("runs.gc")
    assert done.status is Status.PARTIAL and done.report["removed"] == 4
    (why,) = done.errors
    assert why.code == "CATALOG_BUSY" and "after 4 runs" in why.message
    assert ids(home, "probe.parent") == trees[1:] == links(home)  # toft's own goes with its run
    assert len(rows(home, "SELECT id FROM runs WHERE module = 'probe'")) == 12
    keeps.asked = staticmethod(lambda _: None)
    assert gc(s)["removed"] == 8


def test_toft_s_own_link_goes_before_its_run_so_a_kill_leaves_no_link_to_nothing(
    s, home, monkeypatch
):
    runs = [ran(s), ran(s)]
    linked_by_toft(home, runs[:1])

    def killed(cat: RunCatalog, ids: Iterable[str]) -> int:
        assert links(home) == [] and list(ids) == runs[:1]
        raise KeyboardInterrupt

    aged(home)
    with monkeypatch.context() as patch:
        patch.setattr(cleaning, "_delete", killed)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("runs.gc")
    assert set(runs) <= set(ids(home))
    assert gc(s)["removed"] == 1 and runs[0] not in ids(home)


# -- what changed an artifact ---------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class ChangeParams(OkParams):
    run_id: str = field(default="", metadata={"help": "The run it takes back."})
    counts: str = field(default="changed", metadata={"help": "What `times` is the number of."})


class Change(Handler):
    """Change the artifacts that `text` names; none of them when `times` is 0."""

    name = "maker.write"
    module = "maker"
    safety_tier = "S1"
    params_cls = ChangeParams
    history_keys = ("changed", "links")

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        return Outcome(report={p.counts: p.times}, artifacts=tuple(p.text.split()))


@pytest.fixture
def maker(monkeypatch, probe) -> None:
    class Undo(Change):
        name = "maker.undo"

    spec = ModuleSpec("maker", ModuleConfig, (Change, Undo))
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, probe, spec), raising=False)


def last_to_change(s, artifact: str) -> list[str]:
    said = ok(s.read("runs.touching", artifacts={"g": [artifact]}, leave_out={"*": {"changed": 0}}))
    return [run["run_id"] for run in said["groups"][0]["runs"]]


def test_the_last_run_that_changed_each_artifact_stays(maker, s, home):
    ran(s, "maker.write", text="A B")
    second = ran(s, "maker.write", text="A")
    third = ran(s, "maker.write", text="B C")
    ran(s, "maker.write", text="C")
    ran(s, "maker.write", text="C", times=0)  # nothing changed
    before = {one: last_to_change(s, one) for one in "ABC"}
    aged(home)
    gc(s)
    assert {one: last_to_change(s, one) for one in "ABC"} == before
    kept = ids(home, "maker.write")
    assert len(kept) == 4 and kept[:2] == [second, third]
    there = {r["run_id"] for r in rows(home, "SELECT run_id FROM touched")}
    assert there == set(kept)  # nothing is left of those that went


def test_a_run_stands_for_none_that_counted_another_thing(maker, s, home):
    """No link and no change are not alike: who leaves the second out asks for the first."""
    no_link = ran(s, "maker.write", text="A", times=0, counts="links")
    no_change = ran(s, "maker.write", text="A", times=0)
    ran(s, "maker.write", text="Z")
    assert last_to_change(s, "A") == [no_link]
    aged(home)
    gc(s)
    assert last_to_change(s, "A") == [no_link] and no_change in ids(home)


def test_an_undo_that_failed_took_nothing_back(maker, s, home):
    was, last = (ran(s, "maker.write", text="A") for _ in range(2))
    failed = [ran(s, "maker.undo", text="", run_id=one) for one in (last, new_id())]
    ran(s, "maker.write", text="Z")
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        for undo in failed:
            cat.execute("UPDATE runs SET status = 'failed' WHERE id = ?", (undo,))
    aged(home)
    gc(s)
    assert last_to_change(s, "A") == [last] and not {was, failed[0]} & set(ids(home))


def test_a_run_that_was_undone_stands_for_none_before_it(maker, s, home):
    was = ran(s, "maker.write", text="A")
    undone = ran(s, "maker.write", text="A")
    ran(s, "maker.undo", text="X", run_id=undone.lower())
    ran(s, "maker.undo", text="Y", run_id=new_id())  # the last undo is of something else
    ran(s, "maker.write", text="Z")
    aged(home)
    gc(s)
    assert was in ids(home) and last_to_change(s, "A") == [was]


def test_an_undo_stays_with_the_run_it_undid(maker, s, home):
    was, undone = ran(s, "maker.write", text="A"), ran(s, "maker.write", text="A")
    undo = ran(s, "maker.undo", text="", run_id=undone)
    ran(s, "maker.undo", text="", run_id=new_id())
    ran(s, "maker.write", text="Z")
    aged(home)
    aged(home, -100, f"id = '{undone}'")  # it stays: it is new
    gc(s)
    assert {was, undone, undo} <= set(ids(home)) and last_to_change(s, "A") == [was]


# -- the file, and what is said afterwards ---------------------------------------------------------


def filled(home: Path, runs: int, size: int = 2000) -> None:
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat, cat.transaction():
        (one,) = cat.query("SELECT * FROM runs WHERE operation = 'probe.ok' LIMIT 1")
        marks = ", ".join("?" * len(one))
        for _ in range(runs):
            row = {**one, "id": new_id(), "params_json": f'{{"say": "{"x" * size}"}}'}
            cat.execute(f"INSERT INTO runs ({', '.join(one)}) VALUES ({marks})", [*row.values()])


def test_the_file_gets_smaller(s, home):
    ran(s)
    filled(home, 1500)
    ran(s)
    aged(home)
    path = home / "tenants/acme/catalogs/runs.sqlite"
    told = gc(s)
    assert told["removed"] == 1501 and told["size_was"].endswith("MiB")
    assert path.stat().st_size < 1024 * 1024
    assert rows(home, "PRAGMA integrity_check") == [{"integrity_check": "ok"}]
    assert b"xxxxxxxx" not in path.read_bytes()


@pytest.mark.parametrize("name", ["", "FREE", "MIB"], ids=["worth it", "a small part", "little"])
def test_what_was_deleted_leaves_the_file_and_its_log(s, home, monkeypatch, name):
    """Another program has the file open, and SQLite keeps the log as long as one has. The file is
    written anew only when that is worth it, and the deleted text is gone either way."""
    if name:
        monkeypatch.setattr(cleaning, name, 2.0 if name == "FREE" else 1 << 40)
    ran(s)
    filled(home, 1500)
    ran(s)
    aged(home)
    path = home / "tenants/acme/catalogs/runs.sqlite"
    was, log = path.stat().st_size, path.with_name(path.name + "-wal")
    with closing(sqlite3.connect(path)) as other:
        other.execute("SELECT count(*) FROM runs").fetchone()
        done = s.dispatch("runs.gc")
        assert done.ok and done.report["removed"] == 1501 and done.warnings == ()
        assert (path.stat().st_size < was / 10) == (not name)
        assert b"xxxxxxxx" not in path.read_bytes() + log.read_bytes()


@pytest.mark.skipif(os.name != "nt", reason="elsewhere SQLite's temp files have no name to see")
def test_no_copy_of_the_history_is_in_the_computer_s_temp_folder(s, home, monkeypatch, tmp_path):
    ran(s)
    filled(home, 1500)
    last = ids(home)[-1]
    filled(home, 2500)  # they stay: more than SQLite holds in memory by itself
    aged(home, where=f"id <= '{last}'")
    temp, was, seen = tmp_path / "temp", cleaning._smaller, set()
    temp.mkdir()
    path = home / "tenants/acme/catalogs/runs.sqlite"
    was_size = path.stat().st_size

    def watched(cat: RunCatalog):
        look = cat._connection().set_progress_handler
        look(lambda: seen.update(temp.iterdir()), 1000)
        try:
            return was(cat)
        finally:
            look(None, 0)

    with monkeypatch.context() as patch:
        for name in ("TMP", "TEMP"):
            patch.setenv(name, str(temp))
        patch.setattr(cleaning, "_smaller", watched)
        done = s.dispatch("runs.gc")
    assert done.ok and done.report["removed"] == 1501 and done.warnings == ()
    assert path.stat().st_size < was_size * 0.7 and seen == set()


def test_while_another_program_writes_the_file_keeps_its_size_and_a_warning_says_so(
    s, home, monkeypatch
):
    ran(s)
    filled(home, 1500)
    aged(home)
    monkeypatch.setattr("toft.core.catalog.BUSY_TIMEOUT_MS", 50)
    path = home / "tenants/acme/catalogs/runs.sqlite"
    was = cleaning._smaller

    def held(cat: RunCatalog):
        cat.execute("PRAGMA busy_timeout = 50")
        with closing(sqlite3.connect(path, isolation_level=None)) as other:
            other.execute("BEGIN IMMEDIATE")
            return was(cat)

    monkeypatch.setattr(cleaning, "_smaller", held)
    done = s.dispatch("runs.gc")
    assert done.ok and done.report["removed"] == 1500
    assert [w.code for w in done.warnings] == ["HISTORY_KEEPS_SIZE"] and done.warnings[0].hint


@pytest.mark.parametrize("comes", ["before", "as it is written anew"])
def test_while_another_program_reads_the_file_keeps_its_size_and_a_warning_says_so(
    s, home, monkeypatch, comes
):
    """What was written anew waits in the log until nobody reads the old file."""
    ran(s)
    filled(home, 1500)
    aged(home)
    monkeypatch.setattr("toft.core.catalog.BUSY_TIMEOUT_MS", 50)
    path = home / "tenants/acme/catalogs/runs.sqlite"
    was, execute = path.stat().st_size, RunCatalog.execute
    anew: list[str] = []
    with closing(sqlite3.connect(path, isolation_level=None)) as other:

        def reads() -> None:
            other.execute("BEGIN")
            other.execute("SELECT count(*) FROM runs").fetchone()

        def and_reads(cat: RunCatalog, sql: str, *args: Any, **given: Any) -> Any:
            if sql == "VACUUM":
                anew.append(sql)
                if not other.in_transaction:
                    reads()
            return execute(cat, sql, *args, **given)

        if comes == "before":
            reads()
        with monkeypatch.context() as meanwhile:
            meanwhile.setattr(RunCatalog, "execute", and_reads)
            done = s.dispatch("runs.gc")
        assert done.ok and done.report["removed"] == 1500 and path.stat().st_size >= was
        assert [w.code for w in done.warnings] == ["HISTORY_KEEPS_SIZE"] and done.warnings[0].hint
        assert done.report["size"] == done.report["size_was"]
        assert len(anew) == (comes != "before")  # else it would only be in the log, for nothing
    ran(s)
    assert s.dispatch("runs.gc").ok
    assert path.stat().st_size < was / 10


def test_a_long_history_that_stays_is_not_written_anew(s, home, monkeypatch):
    ran(s)
    filled(home, 1500)
    aged(home)
    monkeypatch.setattr(cleaning, "MOST_LEFT", 1)
    done = s.dispatch("runs.gc")
    assert [w.code for w in done.warnings] == ["HISTORY_KEEPS_SIZE"]


def test_other_programs_go_on_while_it_works(s, home):
    ran(s)
    filled(home, 3000, 100)
    aged(home)
    stop, wrote = threading.Event(), []

    def writes() -> None:
        path = home / "tenants/acme/catalogs/runs.sqlite"
        while not stop.is_set():
            with RunCatalog(path) as cat:
                cat.execute("UPDATE runs SET caller = caller WHERE id = '-'")
            wrote.append(1)

    other = threading.Thread(target=writes)
    other.start()
    try:
        assert gc(s)["removed"] == 3000
    finally:
        stop.set()
        other.join()
    assert wrote


def test_a_run_that_is_gone_is_said_to_be(s, home):
    old = "01JAAAAAAAAAAAAAAAAAAAAAAA"  # its id says when it was made
    gone, _ = ran(s), ran(s)
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        cat.execute("UPDATE runs SET id = ? WHERE id = ?", (old, gone))
    aged(home)
    assert "toft runs gc" not in err(s.dispatch("runs.show", run_id=old[:-1] + "B")).hint
    gc(s)
    why = err(s.dispatch("runs.show", run_id=old))
    assert why.code == "RUN_NOT_FOUND" and "deleted on" in why.hint and "toft runs gc" in why.hint
    assert "toft runs gc" not in err(s.dispatch("runs.show", run_id=new_id())).hint
    assert "toft runs gc" not in err(s.dispatch("runs.show", run_id="01JAAA")).hint


def deleted(s, read: str, **params: Any) -> str | None:
    return ok(s.read(read, **params)).get("deleted")


def test_a_list_that_ends_says_that_older_runs_were_deleted(s, home):
    ran(s), ran(s)
    aged(home)
    new = ran(s)
    assert deleted(s, "runs.list") is None and deleted(s, "runs.counts") is None
    assert gc(s)["removed"] == 2
    said = deleted(s, "runs.list")
    assert said is not None and "toft runs gc" in said
    (cleaned,) = rows(home, "SELECT * FROM runs WHERE operation = 'runs.gc'")
    before = json.loads(cleaned["result_json"])["report"]["before"]
    assert local_time(before) in said and local_time(cleaned["finished_at"]) in said
    for empty in ({"operation": "no.such"}, {"before": ids(home)[0]}, {"since": "200d"}):
        assert ok(s.read("runs.list", **empty)).keys() == {"runs", "deleted"}
        assert deleted(s, "runs.list", **empty) == said
    # a page that has older ones after it, a time that lies behind what went, and what never goes
    assert deleted(s, "runs.list", limit=1) is None
    assert deleted(s, "runs.list", since="1d") is None
    for read in ("runs.list", "runs.counts"):
        assert deleted(s, read, status="running") is None
    assert deleted(s, "runs.counts") == said and deleted(s, "runs.counts", since="1d") is None
    assert new in ids(home)


def test_of_two_clean_ups_the_one_that_reached_further_is_told(s, home):
    ran(s), ran(s)
    aged(home, 40)
    reached = gc(s, older_than="30d")
    ran(s), ran(s)
    aged(home, where="operation = 'probe.ok'")
    later = gc(s)
    assert (reached["removed"], later["removed"]) == (1, 2)
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        found = deleted_from(cat)
    assert found is not None and found.before == reached["before"] > later["before"]


def test_failures_of_a_time_whose_runs_were_deleted_say_so(s, home):
    failed = s.dispatch("probe.fail", token="x").run_id
    s.dispatch("probe.fail", token="x")
    aged(home)
    since = stamp(datetime.now(UTC) - timedelta(days=200))
    assert ok(s.read("runs.failures", since=since))["deleted"] is None
    gc(s)
    said = ok(s.read("runs.failures", since=since))
    assert said["total"] == 1 and "toft runs gc" in said["deleted"] and failed not in ids(home)
    later = stamp(datetime.now(UTC) - timedelta(days=30))
    assert deleted(s, "runs.failures", since=later) is None


@pytest.mark.parametrize("status", ["running", "cancelled"])
def test_after_a_clean_up_that_was_stopped_runs_may_be_gone(s, home, status):
    """It has no report. What it was to delete, its params say."""
    ran(s)
    stops = "UPDATE runs SET status = ?, result_json = NULL WHERE operation = 'runs.gc'"
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat:
        gc(s, dry_run=True)
        cat.execute(stops, (status,))
        assert deleted_from(cat) is None  # it would only have said what goes
        gone = ok(s.dispatch("runs.gc", older_than="30d"))
        assert gone["removed"] == 0 and deleted_from(cat) is None
        cat.execute(stops, (status,))
        found = deleted_from(cat)
        assert found is not None
        assert timedelta(0) <= parse_moment(gone["before"], "x") - parse_moment(
            found.before, "x"
        ) < timedelta(seconds=5)  # fmt: skip
        cat.execute("UPDATE runs SET status = 'failed'")  # it says that nothing went
        assert deleted_from(cat) is None


def test_the_global_view_does_not_know_a_day_whose_runs_were_deleted(s, home):
    today = datetime.now().astimezone().date()
    days = str(today - timedelta(days=101)), str(today)
    ran(s), ran(s)
    aged(home)
    ran(s)
    assert tally_of(s, "runs", *days)["daily"]["runs"].count(None) == 0
    gc(s)
    daily = tally_of(s, "runs", *days)["daily"]
    for name, numbers in daily.items():  # 90 days are known: those since then
        assert numbers[:12] == [None] * 12 and None not in numbers[12:], name
    assert daily["runs"][-1] == 2  # and the clean-up's own
    before = tally_of(s, "runs", days[0], str(today - timedelta(days=95)))["daily"]
    assert all(numbers == [None] * 7 for numbers in before.values())


def test_personal_is_not_cleaned_from_a_tenant(s):
    assert err(s.personal.dispatch("runs.gc")).code == "PERSONAL_READ_ONLY"
