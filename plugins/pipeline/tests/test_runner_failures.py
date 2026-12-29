"""A run that fails, is stopped or is killed: what its report says, what is left on disk, and
that the next run works. And what no result, run, log or error ever holds: a variable's value,
a literal of an expression, a row."""

from __future__ import annotations

import json
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import duckdb
import pyarrow.parquet as pq
import pytest

from toft.contracts import Status
from toft.core.dsl import Compiled
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch.values import temp_scope
from toft.testing import ctrl_c, ctrl_c_at
from toft_pipeline.types.duckdb import engine

from .conftest import ok, real_session, refused
from .running import Look, Numbers, chain, ids, lake_files, orders, run, temp_scopes

LAKE = ("lake", {"table": "sales.orders"})
UNIQUE = [{"type": "unique", "columns": ["id"]}]
MARKER = "MARKER-VALUE-3c51"


def write(table: str) -> tuple[str, dict[str, Any]]:
    return ("write", {"table": table})


def ok_json(res: Any) -> dict[str, Any]:
    """A report as its JSON gives it."""
    return json.loads(json.dumps(res.to_dict()["report"]))


def scope_folders() -> list[Path]:
    folder = TenantContext.at(toft_home(), "t").temp / "scopes"
    return list(folder.iterdir()) if folder.is_dir() else []


def nothing_left(s: Any) -> bool:
    return temp_scopes(s) == [] and scope_folders() == []


# -- a step fails ------------------------------------------------------------------------------


def test_the_second_of_three_writes_fails(lakes):
    """The first stays, and both the report and the error say so; the third never starts."""
    ok(run(lakes, LAKE, write("sales.b")))
    lakes.dispatch("dataset.contract", table="sales.b", rules=UNIQUE).raise_for_error()
    steps = (LAKE, write("sales.a"), write("sales.b"), write("sales.c"))
    res = run(lakes, *steps)
    error = refused(res, "CONTRACT_FAILED")
    assert error.message.startswith("step `s3` (write): 1 contract rule failed on sales.b")
    assert "Written before it, and kept: sales.a version 0." in error.hint
    report = res.report
    assert report["failed"] == "s3" and [s["id"] for s in report["steps"]] == ["s1", "s2", "s3"]
    assert [s["rows"] for s in report["steps"]] == [6, 6, None]
    assert report["steps"][2]["error"]["code"] == "CONTRACT_FAILED"
    assert [f["type"] for f in report["steps"][2]["findings"]] == ["unique"]
    assert report["writes"] == [{"step": "s2", "table": "sales.a", "version": 0, "rows": 6}]
    # what is there is what it says
    assert ids(lakes, "sales.a") == list(range(6)) == ids(lakes, "sales.b")
    assert lakes.dispatch("dataset.show", table="sales.c").errors[0].code == "TABLE_NOT_FOUND"
    # and run history says which step, and which write went through
    shown = ok(lakes.dispatch("runs.show", run_id=res.run_id))
    assert shown["result"]["report"]["failed"] == "s3" and shown["status"] == "failed"
    assert nothing_left(lakes)
    lakes.dispatch("dataset.contract", table="sales.b", clear=True).raise_for_error()
    ok(run(lakes, *steps))
    assert ids(lakes, "sales.a") == list(range(6)) * 2


def test_the_error_names_every_write_before_it(lakes):
    ok(run(lakes, LAKE, write("sales.a")))
    steps = (LAKE, write("sales.a"), write("sales.b"), ("filter", {"expr": "nothing > 1"}))
    error = refused(run(lakes, *steps), "EXPRESSION_INVALID")
    assert error.hint.startswith(
        "Written before it, and kept: sales.a version 1, sales.b version 0. "
    )


def test_a_write_that_fails_once_it_is_committed_is_said_to_be_there(lakes):
    """`dataset.write` commits, and then registers a new table. When that fails, the rows are
    there: an owner told otherwise runs it again and has them twice."""
    steps = (LAKE, write("sales.a"), ("half", {"fails": True}), write("sales.c"))
    res = run(lakes, *steps)
    error = refused(res, "REGISTER_FAILED")
    assert error.message == "step `s3` (half): it was written, and not registered"
    assert error.hint.startswith(
        "This step's rows are in sales.half version 4 all the same: running the pipeline again "
        "writes them again. Written before it, and kept: sales.a version 0. Register it. "
        "(child run "
    )
    report = ok_json(res)
    assert report["writes"] == [
        {"step": "s2", "table": "sales.a", "version": 0, "rows": 6},
        {"step": "s3", "table": "sales.half", "version": 4, "rows": 3},
    ]
    assert report["failed"] == "s3" and [s["rows"] for s in report["steps"]] == [6, 6, 3]
    assert report["steps"][2]["error"]["code"] == "REGISTER_FAILED"
    assert "half-artifact" in res.artifacts and res.metrics["rows"] == 9
    assert lakes.dispatch("dataset.show", table="sales.c").errors[0].code == "TABLE_NOT_FOUND"
    assert nothing_left(lakes)


def test_a_failed_dry_run_says_of_no_write_that_it_was_kept(lakes):
    steps = (LAKE, write("sales.a"), ("filter", {"expr": "nothing > 1"}))
    res = run(lakes, *steps, dry_run=True)
    error = refused(res, "EXPRESSION_INVALID")
    assert len(res.report["writes"]) == 1  # what it would have written
    assert "kept" not in error.hint and "sales.a" not in error.hint


# -- hints a pipeline's owner can follow -------------------------------------------------------


def test_a_failed_contract_s_hint_fits_a_run(lakes):
    """It says where its verdicts are, and that this step alone wrote nothing."""
    ok(run(lakes, LAKE, write("sales.b")))
    lakes.dispatch("dataset.contract", table="sales.b", rules=UNIQUE).raise_for_error()
    res = run(lakes, LAKE, write("sales.a"), write("sales.b"))
    hint = refused(res, "CONTRACT_FAILED").hint
    assert hint.startswith(
        "Written before it, and kept: sales.a version 0. This step wrote nothing. The report's "
        "`verdicts` hold every rule's result"
    )
    assert "Nothing was written" not in hint
    (verdict,) = res.report["verdicts"]
    assert (verdict["step"], verdict["violations"], len(verdict["sample"])) == ("s3", 6, 6)
    alone = refused(run(lakes, LAKE, write("sales.b")), "CONTRACT_FAILED").hint
    assert alone.startswith("This step wrote nothing. The report's `verdicts` hold")


def test_a_blocked_level_s_hint_names_each_way_out(lakes):
    """The last is this run's alone to take: no saved step may."""
    steps = ({"id": "n", "op": "numbers", "args": {"n": 3, "level": "restricted"}}, write("hr.n"))
    error = refused(run(lakes, *steps), "CLASSIFICATION_BLOCKED")
    assert error.hint.startswith(
        "The rows are restricted because of step `n` (numbers). Write them to a lake that holds "
        "restricted data: toft storage create SCOPE --kind lake --classification restricted "
        "makes one. "
    )
    assert "scope 'work/hr'" in error.message
    assert "toft storage mark SCOPE --classification restricted" in error.hint
    assert error.hint.endswith(
        "Or let this one run write them there: --allow-classification restricted, or "
        "p.run(allow_classification='restricted')."
    )
    # and each works
    ok(run(lakes, *steps, allow_classification="restricted"))
    lakes.dispatch(
        "storage.create", scope="work/top", kind="lake", classification="restricted"
    ).raise_for_error()
    ok(run(lakes, steps[0], write("top.n")))


def test_a_hint_s_flag_is_said_as_the_step_s_arg(lakes):
    fewer = ("raw", {"sql": "SELECT id FROM {0}"})
    steps = (LAKE, fewer, write("sales.orders"))
    error = refused(run(lakes, *steps), "SCHEMA_MISMATCH")
    assert '`mode="overwrite"` in this step' in error.hint and "--mode" not in error.hint
    ok(run(lakes, *steps[:2], ("write", {"table": "sales.orders", "mode": "overwrite"})))


@pytest.mark.parametrize(
    ("steps", "failed", "code"),
    [
        ((LAKE, ("filter", {"expr": "nothing > 1"})), "s2", "EXPRESSION_INVALID"),
        ((LAKE, ("filter", {"expr": "cast(note, 'integer') > 1"})), "s2", "SQL_ERROR"),
        ((("numbers", {"n": 30, "fault": "expected"}),), "s1", "SOURCE_BROKE"),
        ((("numbers", {"n": 30, "fault": "bug"}),), "s1", "UNEXPECTED_ERROR"),
    ],
)
def test_a_failure_names_its_step_and_keeps_nothing(lakes, steps, failed, code):
    res = run(lakes, *steps)
    error = refused(res, code)
    assert error.message.startswith(f"step `{failed}` (") and error.hint
    assert res.report["failed"] == failed and nothing_left(lakes)
    assert "MARKER" not in json.dumps(res.to_dict())
    done = res.report["steps"][:-1]
    assert all(step["rows"] == 6 and step["error"] is None for step in done)
    ok(run(lakes, LAKE))


@pytest.mark.parametrize(
    ("steps", "step", "code"),
    [
        ((LAKE, write("sales.a"), ("lake", {"table": "sales.gone"})), "s3", "TABLE_NOT_FOUND"),
        ((LAKE, write("sales.a"), write("nolake.t")), "s3", "LAKE_NOT_FOUND"),
        (
            (LAKE, write("sales.a"), ("lake", {"table": "sales.orders@99"})),
            *("s3", "TABLE_VERSION_NOT_FOUND"),
        ),
    ],
)
def test_what_main_can_know_of_a_step_refuses_the_run_before_its_first(lakes, steps, step, code):
    """So a run writes nothing, where it would have stopped after its first write."""
    before = lake_files(lakes)
    res = run(lakes, *steps)
    error = refused(res, code)
    assert error.message.startswith(f"step `{step}` (") and error.hint
    assert res.report == {} and lake_files(lakes) == before and nothing_left(lakes)


def test_a_table_the_pipeline_makes_is_taken_from_the_step_that_does(lakes):
    """A run is planned before it writes, so its first run could not read the table."""
    steps = (LAKE, write("sales.new"), ("lake", {"table": "sales.new"}), write("sales.copy"))
    error = refused(run(lakes, *steps), "TABLE_NOT_FOUND")
    assert error.message.startswith("step `s3` (lake): ")
    assert "step `s2` (write) writes that table" in error.hint and "['s2']" in error.hint
    ok(run(lakes, *steps[:2], write("sales.copy")))
    steps = (LAKE, write("sales.new"), ("lake", {"table": "sales.new@1"}), write("sales.copy"))
    error = refused(run(lakes, *steps), "TABLE_VERSION_NOT_FOUND")  # the one it would make
    assert "step `s2` (write) writes that table" in error.hint


def test_the_columns_a_filter_can_t_find_are_named_with_the_close_one(lakes):
    error = refused(run(lakes, LAKE, ("filter", {"expr": "amunt > 1"})), "EXPRESSION_INVALID")
    assert "amount" in error.hint


# -- the machine runs out ----------------------------------------------------------------------


def limited(monkeypatch: pytest.MonkeyPatch, **config: Any) -> None:
    """Every DuckDB opened from here on has these limits, as a small machine would."""
    real, less = duckdb.connect, {name: str(value) for name, value in config.items()}
    monkeypatch.setattr(duckdb, "connect", lambda config: real(config={**config, **less}))


WIDE_SORT = ("raw", {"sql": "SELECT i, md5(i::VARCHAR) AS h FROM range(2000000) t(i) ORDER BY h"})


def test_duckdb_out_of_memory_and_disk(lakes, monkeypatch):
    with monkeypatch.context() as patched:
        limited(patched, memory_limit="40MB", threads=1, max_temp_directory_size="1MB")
        res = run(lakes, LAKE, write("sales.a"), WIDE_SORT, write("sales.b"))
    error = refused(res, "SQL_ERROR")
    assert error.message.startswith("step `s3` (raw)") and "OutOfMemory" in error.message
    assert "sales.a version 0" in error.hint and nothing_left(lakes)
    assert "toft.init(pipeline=PipelineConfig(memory_bytes=N, threads=M))" in error.hint
    assert "more memory or fewer threads" in error.hint
    ok(run(lakes, LAKE, WIDE_SORT, write("sales.b")))


def test_a_check_that_does_not_fit_in_memory_says_how_to_give_it_more(lakes, monkeypatch):
    """As a query does: it is no fault of the rule."""
    many = ("raw", {"sql": "SELECT md5(i::VARCHAR) AS h FROM range(2000000) t(i)"})
    rules = [{"type": "row_count", "min": 1}, {"type": "unique", "columns": ["h"]}]
    with monkeypatch.context() as patched:
        limited(patched, memory_limit="40MB", threads=1, max_temp_directory_size="1MB")
        res = run(lakes, LAKE, many, ("check", {"rules": rules}), write("sales.b"))
    error = refused(res, "SQL_ERROR")
    assert error.message.startswith("step `s3` (check): rule 2 (unique) can't run on its rows: ")
    assert "OutOfMemory" in error.message and "more memory or fewer threads" in error.hint
    assert nothing_left(lakes)


def test_a_sort_that_does_not_fit_in_memory_spills_into_the_run_s_scope(lakes, monkeypatch):
    seen: list[set[str]] = []
    done = threading.Event()

    def watch() -> None:
        while not done.wait(0.01):
            for folder in scope_folders():
                seen.append({p.name for p in folder.glob("*/duckdb/*")})

    watcher = threading.Thread(target=watch)
    watcher.start()
    try:
        with monkeypatch.context() as patched:
            limited(patched, memory_limit="60MB", threads=1)
            ok(run(lakes, LAKE, WIDE_SORT))
    finally:
        done.set()
        watcher.join()
    assert any(any("duckdb_temp" in name for name in names) for names in seen)
    assert nothing_left(lakes)


class HeldSpill:
    """A DuckDB whose first `left` queries that begin with `query` fail as they do on Windows while
    another program, such as a virus scanner, holds one of its spill files open."""

    left = 0
    query = ""

    def __init__(self, real: Any) -> None:
        self.real = real

    def execute(self, sql: str, *more: Any) -> Any:
        if sql.startswith(HeldSpill.query) and HeldSpill.left:
            HeldSpill.left -= 1
            raise duckdb.IOException(
                f'IO Error: Failed to delete file "C:\\{MARKER}\\duckdb_temp_1.tmp": The process '
                "cannot access the file because it is being used by another process."
            )
        return self.real.execute(sql, *more)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.real, name)


@pytest.mark.parametrize("times", [2, 3])
@pytest.mark.parametrize(
    ("step", "query", "kept"),
    [
        (("filter", {"expr": "id > 1"}), "COPY", [2, 3, 4, 5]),
        (
            ("check", {"rules": [{"type": "unique", "columns": ["id"]}]}),
            "SELECT count(*) FROM (",
            [*range(6)],
        ),
    ],
    ids=["filter", "check"],
)
def test_a_spill_file_another_program_holds_open_is_tried_again(
    lakes, monkeypatch, step, query, kept, times
):
    """DuckDB fails the whole query when it can't delete one. The step only reads, so it is run
    again, twice at most."""
    real, HeldSpill.left, HeldSpill.query = duckdb.connect, times, query
    with monkeypatch.context() as patched:
        patched.setattr(duckdb, "connect", lambda config: HeldSpill(real(config=config)))
        res = run(lakes, LAKE, step, write("sales.a"))
    assert HeldSpill.left == 0 and nothing_left(lakes)
    if times == 2:
        ok(res)
        assert ids(lakes, "sales.a") == kept
        return
    error = refused(res, "SPILL_FILE_IN_USE")
    assert error.message.startswith(f"step `s2` ({step[0]})")
    assert "another program" in error.message and "Run the pipeline again" in error.hint
    assert MARKER not in json.dumps(res.to_dict())


def test_a_step_whose_file_cannot_be_written(lakes):
    """As a full disk would do: DuckDB's own words hold the path, and are not kept."""
    Look.act = lambda folder: (folder / "s3.parquet").mkdir()
    res = run(lakes, LAKE, ("look", {}), ("filter", {"expr": "id > 1"}))
    error = refused(res, "SQL_ERROR")
    assert "scopes" not in error.message and res.report["failed"] == "s3"
    assert nothing_left(lakes)


def test_a_source_whose_file_cannot_be_written(lakes, monkeypatch):
    def full(self: Any, *args: Any, **kwargs: Any) -> None:
        raise OSError(28, MARKER)

    monkeypatch.setattr(pq.ParquetWriter, "write_table", full)
    res = run(lakes, LAKE)
    assert refused(res, "VALUE_NOT_WRITTEN") and MARKER not in json.dumps(res.to_dict())
    assert Numbers.given == [] and nothing_left(lakes)


# -- it is stopped -----------------------------------------------------------------------------


@pytest.mark.parametrize("presses", [1, 3])
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT i FROM range(100000000000) t(i) WHERE i % 1000003 = 7",
        "SELECT i, md5(i::VARCHAR) AS h FROM range(3000000000) t(i) ORDER BY h",
    ],
)
def test_ctrl_c_in_a_query_cancels_the_run(lakes, monkeypatch, sql, presses):
    """DuckDB's own answer to Ctrl-C comes between two of its tasks, which may be never. The
    run is cancelled at once, what it wrote is under it in run history, and the next works."""
    limited(monkeypatch, memory_limit="500MB")
    forever = ("raw", {"sql": sql})

    def running() -> bool:
        return any("s3" in p.name for folder in scope_folders() for p in folder.iterdir())

    with ctrl_c(running, presses) as stopped:
        run(lakes, LAKE, write("sales.a"), forever, write("sales.b"))
    assert stopped.after < 15  # seconds, on a loaded machine
    assert not [t for t in threading.enumerate() if t.name == "toft-duckdb" and t.is_alive()]
    runs = ok(lakes.dispatch("runs.list", limit=20))["runs"]
    (run_,) = [r for r in runs if r["operation"] == "pipeline.run"]
    assert run_["status"] == "cancelled"
    shown = ok(lakes.dispatch("runs.show", run_id=run_["run_id"]))
    assert "dataset.write" in [child["operation"] for child in shown["children"]]
    assert ids(lakes, "sales.a") == list(range(6))
    assert nothing_left(lakes)
    ok(run(lakes, LAKE, write("sales.a")))


def test_ctrl_c_pressed_all_the_while_a_run_cleans_up_leaves_nothing(lakes):
    """At every step after the first: as DuckDB is closed, as the files are removed and as the
    run is recorded."""

    pressed: list[Path] = []

    def press(folder: Path) -> None:
        pressed.append(folder)
        signal.raise_signal(signal.SIGINT)

    Look.act = press
    with ctrl_c_at(lambda: bool(pressed)) as got:
        run(lakes, LAKE, write("sales.a"), ("look", {}), write("sales.b"))
    assert got.stopped and len(got.pressed) > 100
    assert nothing_left(lakes)
    assert not [t for t in threading.enumerate() if t.name == "toft-duckdb"]
    runs = {r["operation"]: r["status"] for r in ok(lakes.dispatch("runs.list", limit=20))["runs"]}
    assert runs["pipeline.run"] == "cancelled" and "running" not in {
        status for operation, status in runs.items() if operation != "runs.list"
    }


# what it runs, and where its process is killed: in a `look` step, as the run is planned, as its
# document is loaded, as run history is told of its end or of its first write's; or in a write,
# which calls the first of these before its commit, and the other after it for a new table; or once
# that is done: before the run index is told of it, or before the table is linked to the run
KILLED = """
import json, os, sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import running
from toft import modules
from toft.core.config import ModuleConfig
from toft.dispatch import HandlerContext
from toft.runs.catalog import RunHistory
from toft.runtimes.configs import RuntimesConfig
from toft.session import Session
from toft.testing import MemorySecrets
from toft.vault.configs import VaultConfig
from toft_pipeline import handlers, saved
from toft_pipeline.ops import register

modules.MODULES = (*modules.MODULES, running.PROBE)
for op in running.RUNNABLE:
    register(op)
def killed(*args, **kwargs):
    os._exit(9)

at = sys.argv[3] if len(sys.argv) > 3 else "look"
if at == "look":
    running.Look.act = killed
elif at in ("end", "written"):
    ends, real = "pipeline.run" if at == "end" else "dataset.write", RunHistory.finished
    def finished(self, result, **more):
        killed() if result.operation == ends else real(self, result, **more)
    RunHistory.finished = finished
elif at == "plan":
    running.Numbers.planned_classification = killed
elif at in ("dataset.contract_rules", "artifacts.ensure"):
    real, writes = HandlerContext.dispatch, []
    def dispatch(self, operation, *given, **more):
        killed() if writes and operation == at else None  # a plan asks for the first as well
        writes.append(1) if operation == "dataset.write" else None
        return real(self, operation, *given, **more)
    HandlerContext.dispatch = dispatch
elif at in ("_went_on", "_link"):
    real = getattr(handlers._Kept, at)
    def step_done(self, *told):
        killed() if told[-1] else None
        return real(self, *told)
    setattr(handlers._Kept, at, step_done)
configs = {
    "vault": VaultConfig(secret_store=MemorySecrets()),
    "runtimes": RuntimesConfig(auto_create=False, auto_install=False),
}
with Session("t", configs=configs) as s:
    s.dispatch("pipeline.save", document=json.loads(sys.argv[2])).raise_for_error()
    if at == "load":
        saved.SavedPipelines.load = killed
    s.dispatch("pipeline.run", name="p", dry_run=len(sys.argv) > 4)
"""


def run_and_be_killed(document: dict[str, Any], *at: str) -> None:
    """Save and run `document` in a process that is killed there, as `KILLED` says."""
    argv = [sys.executable, "-c", KILLED, str(Path(__file__).parent), json.dumps(document), *at]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=180)
    assert done.returncode == 9, done.stderr


def test_a_run_whose_process_is_killed_leaves_what_the_next_session_removes(lakes):
    run_and_be_killed(chain(LAKE, write("sales.a"), ("look", {}), write("sales.b")))
    (left,) = scope_folders()
    assert (left / "s1.parquet").is_file()  # its step files, until a session sweeps them
    with real_session() as s:
        assert nothing_left(s)
        assert ids(s, "sales.a") == list(range(6))  # written, and whole
        assert s.dispatch("dataset.show", table="sales.b").errors[0].code == "TABLE_NOT_FOUND"
        ok(run(s, LAKE, write("sales.a"), write("sales.b")))


# -- what is never kept ------------------------------------------------------------------------


def kept(s: Any, res: Any, capfd: Any) -> str:
    """All that is kept or shown of a call but its value: its result, run, log and stderr. A dry
    run's answer shows the variables' values in one place, which is left out here."""
    answer = res.to_dict()
    answer["report"].pop("variable_values")
    shown = s.dispatch("runs.show", run_id=res.run_id)
    log = s.dispatch("runs.log", run_id=res.run_id)
    return json.dumps([answer, shown.to_dict(), log.to_dict()]) + capfd.readouterr().err


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize(
    "expr",
    [
        "note == :v",
        "id == :v",
        "day > :v",
        "cast(:v, 'integer') == id",
        "date_trunc('month', :v) == day",
        "json_get(note, '$.[" + MARKER + "') == 'a'",
        "regexp_extract(note, '(" + MARKER + "') == :v",
        "note == '" + MARKER + "'",
        "id == '" + MARKER + "'",
        "parse_date(note, '%" + MARKER + "') == day",
    ],
)
def test_a_variable_and_a_literal_are_never_kept(lakes, capfd, expr, dry_run):
    """However the query takes them: used, or refused by DuckDB, which repeats what it
    refused."""
    res = run(lakes, LAKE, ("filter", {"expr": expr}), vars={"v": MARKER}, dry_run=dry_run)
    assert res.status in (Status.SUCCESS, Status.FAILED)
    value = {"name": "v", "kind": "scalar", "value": MARKER, "count": None}
    assert res.report["variable_values"] == ([value] if dry_run else [])
    assert MARKER not in kept(lakes, res, capfd)


def test_a_variable_that_free_sql_gives_duckdb_is_never_kept(tmp_path):
    """DuckDB binds a query again with its values, and then repeats one it can't use."""
    folder = temp_scope(str(tmp_path), writable=True)
    query = Compiled("SELECT struct_extract({'a': 1}, $v)", scalars=("v",))
    with (
        engine.opened(folder, memory_bytes=2**28, threads=1) as files,
        pytest.raises(HandlerError) as e,
    ):
        files.make(query, {"v": MARKER}, "s1.parquet", ())
    assert e.value.code == "SQL_ERROR" and "Could not find key" in e.value.message
    assert MARKER not in f"{e.value.message} {e.value.hint}"


def test_a_row_is_in_a_dry_run_s_report_and_nowhere_else(lakes, capfd):
    lakes.dispatch("dataset.write", orders(2, note=MARKER), table="hr.notes").raise_for_error()
    lakes.dispatch("dataset.write", orders(1), table="hr.kept").raise_for_error()
    lakes.dispatch("dataset.contract", table="hr.kept", rules=UNIQUE).raise_for_error()
    source = ("lake", {"table": "hr.notes"})
    capfd.readouterr()
    dry = run(lakes, source, ("write", {"table": "hr.kept"}), dry_run=True)
    assert [row["note"] for row in dry.report["samples"]["s1"]] == [MARKER] * 2
    assert dry.classification == "confidential"  # what the rows it shows are
    real = run(lakes, source, ("write", {"table": "hr.kept"}))
    for res in (dry, real):
        refused(res, "CONTRACT_FAILED")
        shown = s_json(lakes, res.run_id)
        assert MARKER not in shown + capfd.readouterr().err
    cast = run(lakes, source, ("filter", {"expr": "cast(note, 'integer') == 1"}))
    assert MARKER not in kept(lakes, cast, capfd)


def s_json(s: Any, run_id: str) -> str:
    """A call's run and log, as run history keeps them."""
    shown = s.dispatch("runs.show", run_id=run_id).raise_for_error()
    return json.dumps([shown.to_dict(), s.dispatch("runs.log", run_id=run_id).to_dict()])


def test_a_finding_is_as_strict_as_the_target_s_rows(lakes):
    """An append's contract reads the rows the table holds too: rows of a stricter lake shown
    by a contract that failed make the report as strict."""
    lakes.dispatch("dataset.write", orders(2), table="hr.kept").raise_for_error()
    lakes.dispatch("dataset.contract", table="hr.kept", rules=UNIQUE).raise_for_error()
    res = run(lakes, LAKE, ("write", {"table": "hr.kept"}))
    refused(res, "CONTRACT_FAILED")
    assert res.report["steps"][0]["rows"] == 6 and res.classification == "confidential"


def test_a_failed_run_changes_no_lake(lakes):
    before = lake_files(lakes)
    refused(
        run(lakes, LAKE, ("filter", {"expr": "nothing > 1"}), write("sales.a")),
        "EXPRESSION_INVALID",
    )
    assert lake_files(lakes) == before


@pytest.mark.parametrize("again", ["id", "ID"])
def test_a_step_that_makes_two_columns_of_one_name_is_refused(lakes, again):
    """DuckDB would call the second one `id_1` in the file, without a word; a lake takes `id`
    and `ID` as one."""
    twice = ("raw", {"sql": f'SELECT id, note, amount AS "{again}" FROM {{0}}'})
    res = run(lakes, LAKE, twice, write("sales.twice"))
    error = refused(res, "DUPLICATE_COLUMNS")
    assert f"`{again}`" in error.message and res.report["failed"] == "s2" and nothing_left(lakes)


def test_a_run_makes_no_new_lake_in_the_place_of_one_whose_folder_is_gone(lakes, tmp_path):
    ok(lakes.dispatch("storage.create", scope="work/out", kind="lake"))
    folder = toft_home() / "tenants/t/files/work/out"
    folder.rename(tmp_path / "away")
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("out.copy"))))
    refused(lakes.dispatch("pipeline.run", name="p"), "LAKE_FOLDER_MISSING")
    assert not folder.exists()
