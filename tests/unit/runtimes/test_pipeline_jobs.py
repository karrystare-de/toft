"""A pipeline that reads a file and an API, run as the job it is: in a worker process of its own. It
is one run whatever becomes of its kernel and its worker, and what it had written by then is kept,
linked and told of. The API is a server in this process that answers once it is let go, so each
test stops the run at the same place: after its first write, in the middle of its second source."""

from __future__ import annotations

import contextlib
import datetime as dt
import http.server
import json
import os
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any

import psutil
import pytest

from toft.core.processes import Liveness, liveness
from toft.core.tenant import toft_home
from toft.dispatch.jobs import STOP_FILE, STOP_WAIT_S
from toft.dispatch.progress import read_progress
from toft.runs.handlers import Cancel
from toft.runtimes.configs import RuntimesConfig
from toft.runtimes.process import Worker
from toft.sessions.catalog import SessionsCatalog
from toft.testing import add_profile, ctrl_c, failed, finish_dead_sessions, ok, read_all
from toft_pipeline.catalog import PipelineCatalog
from toft_pipeline.document import PipelineDocument, digest

from ..conftest import started_by
from .conftest import ago, set_row
from .executor_helpers import WAIT_S
from .kernels import TELLING, Died, Kernel, session
from .test_collected_files import NOTHING, jobs, left_in_temp, run_of, tenant, until
from .test_stopped_writes import COMMITTED, at
from .test_updated_code import WATCHED

RUN = "pipeline.run"
MARKER = "MARKER-7f3a"
GIVEN = {"name": "p", "vars": {"branch": MARKER}}
ASKS = {"profile": "crm", "path": "{{branch}}/orders", "binds": {"branch": None}}
STEPS = [
    {"id": "rates", "op": "file", "args": {"scope": "raw", "path": "2026/rates.csv"}, "inputs": []},
    {"id": "kept", "op": "write", "args": {"table": "sales.rates"}, "inputs": ["rates"]},
    {"id": "asked", "op": "api", "args": ASKS, "inputs": []},
    {"id": "after", "op": "write", "args": {"table": "sales.orders"}, "inputs": ["asked"]},
]
DOCUMENT = {"schema_version": 1, "name": "p", "vars": {}, "steps": STEPS}


class Api:
    """An API on this computer whose one answer waits for `go`."""

    def __init__(self) -> None:
        self.asked, self.go = threading.Event(), threading.Event()
        api = self

        class Answer(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                api.asked.set()
                api.go.wait(WAIT_S)
                body = json.dumps([{"id": 7}, {"id": 8}]).encode()
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass  # who asked is gone

            def log_message(self, *_: Any) -> None:
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"


@pytest.fixture
def api() -> Iterator[Api]:
    made = Api()
    thread = threading.Thread(target=made.server.serve_forever, daemon=True)
    thread.start()
    yield made
    made.go.set()
    made.server.shutdown()
    made.server.server_close()
    thread.join(WAIT_S)


@pytest.fixture
def saved(create: Callable[..., Path], api: Api) -> Api:
    """Tenant acme with the lake `sales`, the file, the API's profile and the pipeline `p`."""
    create("acme")
    with session() as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
        ok(s.dispatch("storage.create", scope="raw"))
        folder = Path(ok(s.dispatch("storage.path", scope="raw", write=True)).report["path"])
        (folder / "2026").mkdir()
        (folder / "2026" / "rates.csv").write_text("id,rate\n1,0.5\n2,0.25\n", encoding="utf-8")
        add_profile(s, "crm", "http", settings={"base_url": api.url, "login": "none"})
        ok(s.dispatch("pipeline.save", document=DOCUMENT))
    return api


def never_ends(s: Any, folder: Path) -> dict[str, Any]:
    """The pipeline `p` with a query of a SQLite database in its API's place, which never ends."""
    sqlite3.connect(folder / "app.db").close()
    ever = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT count(*) FROM n"
    asks = {**STEPS[2], "op": "source", "args": {"profile": "app", "query": ever}}
    add_profile(s, "app", "sqlite", settings={"path": str(folder / "app.db")})
    return {**DOCUMENT, "steps": [*STEPS[:2], asks, STEPS[3]]}


def is_open(database: Path, workers: list[int]) -> bool:
    """Whether one of `workers` has `database` open. Not asked of psutil on Windows: it has a thread
    look there, and ends it when it is late. Ended as it starts, that thread keeps every later one
    of this process from starting, and the tests stand still."""
    if os.name == "nt":  # moved onto itself nothing changes, and SQLite's open file refuses it
        try:
            os.replace(database, database)
        except PermissionError:
            return True
        return False
    for pid in workers:
        with contextlib.suppress(psutil.Error):  # it may be gone by now
            if any(
                Path(file.path).name == database.name for file in psutil.Process(pid).open_files()
            ):
                return True
    return False


def deaf(folder: Path) -> Callable[[], list[Any]]:
    """The running job of `never_ends`, once its worker hears no Ctrl-C. Its last word is the step
    before: a press as it still reads the query's plugin ends it at once. It opens the database
    right before SQLite computes, so it is deaf when that has been open for a moment."""
    since: list[float] = []

    def job_of_it() -> list[Any]:
        told = in_the_api()
        workers = [pid for job in told for pid in (job.pid, *started_by(job.pid))]
        if is_open(folder / "app.db", workers):
            since.append(time.monotonic())
        return told if since and since[-1] - since[0] > 0.5 else []

    return job_of_it


def in_the_api() -> list[Any]:
    """The running job, once it says that its first write is done."""
    told = [(job, read_progress(job.temp_folder)) for job in jobs()]
    return [job for job, said in told if said is not None and len(said["steps"]) == 2]


def kept_nowhere() -> bool:
    """Whether no file under TOFT_HOME holds the value the run was given."""
    held = read_all(toft_home())
    assert any(path.name == "progress.json" for path in held) or jobs() == []
    return not any(MARKER.encode() in data for data in held.values())


def past(s: Any) -> dict[str, Any]:
    (run,) = ok(s.dispatch("pipeline.runs", name="p")).report["runs"]
    return dict(run)


def run_status(s: Any, run_id: str) -> str:
    return str(ok(s.dispatch("runs.show", run_id=run_id)).report["status"])


def untold() -> list[str]:
    """The runs of the jobs whose end is still to be told."""
    with SessionsCatalog.for_tenant(tenant()) as catalog:
        return [job.run_id for job in catalog.untold_jobs()]


def steps(run: dict[str, Any]) -> list[tuple[str, int | None]]:
    return [(step["id"], step["rows"]) for step in run["steps"]]


def linked(s: Any, table: str) -> list[str]:
    links = ok(s.dispatch("artifacts.related", id=table)).report["links"]
    return [link["id"] for link in links if link["type"] == "produced_by"]


def moves(s: Any, run_id: str, *tables: str) -> list[str]:
    """What an initiative of the pipelines and `tables` says was done by the run `run_id` and all
    that ran since: it reads that from run history, by what each run names as changed."""
    listed = ok(s.dispatch("work.initiatives")).report["initiatives"]
    if not listed:
        ok(s.dispatch("work.initiative_create", name="Billing", goal="All of it is loaded."))
    pipelines = [p["id"] for p in ok(s.dispatch("pipeline.list")).report["pipelines"]]
    of_tables = [ok(s.dispatch("artifacts.get", id=table)).report["id"] for table in tables]
    ok(s.dispatch("work.initiative_link", initiative="Billing", things=[*pipelines, *of_tables]))
    shown = ok(s.dispatch("work.initiative_show", initiative="Billing")).report["moves"]
    since = [move["what"] for move in shown if (move["run_id"] or "") >= run_id]
    return sorted(what for what in since if what != "Made")  # the initiative itself


def half_kept(s: Any, run_id: str) -> None:
    """The first write stands, is linked to the run and is told of; the second never was."""
    run = past(s)
    assert run["run_id"] == run_id and steps(run)[:2] == [("rates", 2), ("kept", 2)]
    assert run["writes"] == [{"step": "kept", "table": "sales.rates", "version": 0, "rows": 2}]
    assert linked(s, "sales.rates") == [f"run:{run_id}"]
    read = ok(s.dispatch("dataset.fetch_all", table="sales.rates"))
    assert read.value.to_pylist() == [{"id": 1, "rate": 0.5}, {"id": 2, "rate": 0.25}]
    failed(s.dispatch("dataset.show", table="sales.orders"), "TABLE_NOT_FOUND")
    listed = ok(s.dispatch("runs.list", operation=RUN)).report["runs"]
    assert [r["run_id"] for r in listed if r["operation"] == RUN] == [run_id]
    # its calls never came back, so main says itself what they wrote
    assert moves(s, run_id, "sales.rates").count("sales.rates was written") == 1


def test_its_runtime_is_made_ahead_and_follows_its_revisions(saved):
    """`pipeline.prepare` and the revisions a pipeline gets, over the real runtimes module."""

    def prepared(s: Any, **more: Any) -> dict[str, Any]:
        return dict(ok(s.dispatch("pipeline.prepare", name="p", **more)).report)

    def features(s: Any) -> set[str]:
        (own,) = ok(s.dispatch("runtimes.list")).report["runtimes"]
        assert (own["name"], own["made_for"]) == ("pipeline-p", "pipeline:p")
        return set(own["features"])

    reads_file, reads_both = DOCUMENT | {"steps": STEPS[:2]}, DOCUMENT
    with session() as s:
        told = prepared(s, dry_run=True)
        assert told["would"].startswith("create runtime pipeline-p for its pipeline alone with ")
        assert set(told["installed"]) <= set(told["features"])
        assert ok(s.dispatch("runtimes.list")).report["runtimes"] == []
        made = prepared(s)
        assert (made["runtime"], made["installed"]) == ("pipeline-p", told["installed"])
        assert features(s) == {"pipeline", "dataset", "files", "httpapi[http]"}
        assert prepared(s)["installed"] == []
        assert not ok(s.dispatch("pipeline.runs", name="p")).report["runs"]
        # one that asks no API needs less, and the revision before it only adds
        ok(s.dispatch("pipeline.save", document=reads_file))
        would = "remove httpapi from runtime pipeline-p, once no other run uses it"
        assert prepared(s, dry_run=True)["would"] == would
        assert prepared(s)["removed"] == ["httpapi"]
        assert features(s) == {"pipeline", "dataset", "files"}
        assert prepared(s, rev=1)["installed"] == ["httpapi[http]"]
        assert prepared(s, rev=1)["removed"] == [] and "httpapi[http]" in features(s)
        done = ok(s.dispatch(RUN, name="p"))  # and so does a run that has it to itself
        assert done.report["runtime"] == "pipeline-p"
        assert features(s) == {"pipeline", "dataset", "files"}
        # one whose steps all run in main leaves it
        lake = {"id": "l", "op": "lake", "args": {"table": "sales.rates"}, "inputs": []}
        ok(s.dispatch("pipeline.save", document=DOCUMENT | {"steps": [lake]}))
        told = prepared(s)
        assert (told["runs_in"], told["runtime"]) == ("main", None)
        assert "nothing to build" in told["note"]
        assert "toft runtimes remove pipeline-p" in told["note"]
        assert "note" not in prepared(s, rev=1)
        ok(s.dispatch("pipeline.save", document=reads_both))
        assert "note" not in prepared(s) and len(features(s)) >= 4
        # an earlier one that runs in main: the runtime is the latest one's
        assert "remove" not in prepared(s, rev=3)["note"]


def test_a_saved_pipeline_runs_in_the_runtime_its_draft_was_tried_in(saved):
    """Also when that has a number, as its name was taken."""
    saved.go.set()
    draft = DOCUMENT | {"name": "q", "steps": STEPS[:2]}

    def whose(s: Any) -> dict[str, str | None]:
        return {
            r["name"]: r["made_for"] for r in ok(s.dispatch("runtimes.list")).report["runtimes"]
        }

    with session() as s:
        ok(s.dispatch("runtimes.create", name="pipeline-q"))
        ok(s.dispatch(RUN, document=draft, dry_run=True))
        assert whose(s) == {"pipeline-q": None, "pipeline-q-2": "draft:q"}
        ok(s.dispatch("pipeline.save", document=draft))
        asked = {"operation": RUN, "params": {"name": "q"}}
        assert ok(s.dispatch("runtimes.explain", **asked)).report["runtime"] == "pipeline-q-2"
        told = ok(s.dispatch("pipeline.prepare", name="q", dry_run=True)).report
        assert (told["runtime"], told["installed"]) == ("pipeline-q-2", [])
        assert ok(s.dispatch(RUN, name="q")).report["runtime"] == "pipeline-q-2"
        assert whose(s) == {"pipeline-q": None, "pipeline-q-2": "pipeline:q"}


def test_a_runtime_its_document_names_has_what_it_needs_or_the_run_is_refused(saved):
    with session() as s:
        ok(s.dispatch("runtimes.create", name="mine", features=["files"]))
        ok(s.dispatch("pipeline.save", document=DOCUMENT | {"runtime": "mine"}))
        for operation, given in ((RUN, GIVEN), (RUN, GIVEN | {"dry_run": True})):
            lacks = failed(s.dispatch(operation, **given), "FEATURE_MISSING")
            assert "toft runtimes install mine" in lacks.hint and "httpapi" in lacks.hint
        failed(s.dispatch("pipeline.prepare", name="p"), "FEATURE_MISSING")
        assert [r["name"] for r in ok(s.dispatch("runtimes.list")).report["runtimes"]] == ["mine"]
        ok(
            s.dispatch(
                "runtimes.install", name="mine", features=["httpapi[http]", "dataset", "pipeline"]
            )
        )
        saved.go.set()
        assert ok(s.dispatch(RUN, **GIVEN)).report["runtime"] == "mine"


def test_gc_leaves_one_that_a_pipeline_s_document_names(saved):
    """Its expiry is the owner's to set, and the next run rebuilds it. gc took it from the nightly
    run, which would then be refused."""
    listed = {"dry_run": True}
    with session() as s:
        for name in ("mine", "other"):
            ok(s.dispatch("runtimes.create", name=name, expires_after=1))
            set_row(name, expires_at=ago(1))
        ok(s.dispatch("pipeline.save", document=DOCUMENT | {"runtime": "mine"}))
        doomed = ok(s.dispatch("runtimes.gc", **listed)).report["items"]
        assert [item["name"] for item in doomed if item["kind"] == "runtime"] == ["other"]
        found = ok(s.dispatch("runtimes.doctor")).report["findings"]
        fixes = {f["runtime"]: f["fix"] for f in found if f["code"] == "RUNTIME_EXPIRED"}
        assert "reset mine" in fixes["mine"] and "gc" not in fixes["mine"]
        assert "gc" in fixes["other"]
        ok(s.dispatch("pipeline.save", document=DOCUMENT))  # no document names it any more
        doomed = ok(s.dispatch("runtimes.gc", **listed)).report["items"]
        assert {i["name"] for i in doomed if i["kind"] == "runtime"} == {"mine", "other"}


def saved_before(document: dict[str, Any]) -> None:
    """The latest revision of `p` is `document`, as a toft saved it that had not every rule of
    this one."""
    text = PipelineDocument.from_dict(document).to_json()
    with PipelineCatalog.for_tenant(tenant()) as catalog:
        catalog.execute(
            "UPDATE revisions SET document = ?, sha256 = ? WHERE rev = "
            "(SELECT max(rev) FROM revisions)",
            (text, digest(text.encode())),
        )


def test_a_document_that_does_not_validate_any_more_keeps_its_runtime(saved):
    """It can't run, and may be mended: nothing is taken from its runtime meanwhile, gc leaves
    one it names alone, and its owner can remove either."""
    unknown = {"id": "few", "op": "filter", "args": {"expr": "id > :gone"}, "inputs": ["rates"]}
    old = {**DOCUMENT, "steps": [STEPS[0], unknown, {**STEPS[1], "inputs": ["few"]}]}
    with session() as s:
        ok(s.dispatch("pipeline.prepare", name="p"))
        ok(s.dispatch("runtimes.create", name="mine", expires_after=1))
        set_row("mine", expires_at=ago(1))
        for document in (old, old | {"runtime": "mine"}):
            ok(s.dispatch("pipeline.save", document=DOCUMENT | {"description": str(len(document))}))
            saved_before(document)
            assert ok(s.dispatch("pipeline.show", name="p")).report["runs_in"] == "runtime"
            failed(s.dispatch(RUN, name="p"), "INVALID_PIPELINE")
            gone = ok(s.dispatch("runtimes.gc", dry_run=True))
            assert gone.warnings == () and [i["name"] for i in gone.report["items"]] == (
                [] if "runtime" in document else ["mine"]
            )
            found = ok(s.dispatch("runtimes.doctor")).report["findings"]
            assert {f["runtime"]: f["code"] for f in found} == {"mine": "RUNTIME_EXPIRED"}
            if "runtime" not in document:
                done = ok(s.dispatch("pipeline.prepare", name="p"))
                assert [w.code for w in done.warnings] == ["INVALID_PIPELINE"]
                assert done.report["removed"] == []
        listed = {r["name"]: r for r in ok(s.dispatch("runtimes.list")).report["runtimes"]}
        assert "httpapi[http]" in listed["pipeline-p"]["features"]
        for name in ("pipeline-p", "mine"):
            ok(s.dispatch("runtimes.remove", name=name))


def test_an_initiative_moves_by_a_run_there_as_by_one_in_main(saved):
    """Also when the run made the table: its write had no artifact to name yet."""
    again = [
        {"id": "read", "op": "lake", "args": {"table": "sales.rates"}, "inputs": []},
        {"id": "kept", "op": "write", "args": {"table": "sales.again"}, "inputs": ["read"]},
    ]
    with session() as s:
        for name, its, table, runtime in (
            ("there", STEPS[:2], "sales.rates", "pipeline-there"),
            ("here", again, "sales.again", None),
        ):
            document = {**DOCUMENT, "name": name, "steps": its}
            ok(s.dispatch("pipeline.save", document=document))
            for _ in ("the table is new", "the table is there"):
                run = ok(s.dispatch(RUN, name=name))
                assert run.report.get("runtime") == runtime
                assert moves(s, run.run_id, table) == sorted(
                    [f"{name} ran", f"{table} was written"]
                )
            tried = ok(s.dispatch(RUN, name=name, dry_run=True))
            assert moves(s, tried.run_id, table) == []


def test_an_initiative_moves_by_a_table_that_a_stopped_run_had_written(saved, process_watch):
    """Its calls never come back, so nothing they name is in run history: main says it itself."""
    with session() as s:
        ok(s.dispatch("pipeline.save", document={**DOCUMENT, "name": "first", "steps": STEPS[:2]}))
        ok(s.dispatch(RUN, name="first"))  # the table is there, and has its artifact
    kernel = Kernel(process_watch, RUN, **GIVEN)
    (job,) = until(in_the_api, "the run never got to its API")
    process_watch(job.pid)
    with session() as s:
        ok(s.dispatch("runs.cancel", run_id=job.run_id))
        until(lambda: kernel.said is not None, "its kernel never ended")
        # said once, by its kernel or by the cancel: both tell of the end
        assert moves(s, job.run_id, "sales.rates") == ["sales.rates was written"]


def test_a_run_goes_on_when_its_kernel_is_killed_and_the_next_session_finishes_it(
    saved, process_watch
):
    kernel = Kernel(process_watch, RUN, **GIVEN)
    (job,) = until(in_the_api, "the run never got to its API")
    process_watch(job.pid)
    assert job.runtime == "pipeline-p"
    kernel.kill()
    with session() as s:
        now = past(s)
        (own,) = ok(s.dispatch("runtimes.list")).report["runtimes"]
        assert (own["name"], own["made_for"]) == ("pipeline-p", "pipeline:p")
        assert (now["status"], steps(now)) == ("running", [("rates", 2), ("kept", 2)])
        assert kept_nowhere()  # and it goes on with no kernel
        saved.go.set()
        assert run_of(s, job)["status"] == "success"
        run = past(s)
        assert (run["run_id"], run["status"]) == (job.run_id, "success")
        assert steps(run) == [("rates", 2), ("kept", 2), ("asked", 2), ("after", 2)]
        for table in ("sales.rates", "sales.orders"):
            assert linked(s, table) == [f"run:{job.run_id}"]
            assert "artifact_id" in ok(s.dispatch("dataset.show", table=table)).report
        wrote = ["sales.orders was written", "sales.rates was written"]
        assert moves(s, job.run_id, "sales.rates", "sales.orders") == ["p ran", *wrote]
    assert left_in_temp() == NOTHING and jobs() == [] and kept_nowhere()


def test_its_runtime_is_not_changed_under_a_run_whose_kernel_is_gone(saved, process_watch):
    """The next revision needs less: what the run that goes on imports is not taken from it. A run
    of that revision has what it needs, and goes on beside it."""
    kernel = Kernel(process_watch, RUN, **GIVEN)
    (job,) = until(in_the_api, "the run never got to its API")
    process_watch(job.pid)
    impatient = {"runtimes": RuntimesConfig(busy_wait_s=0.2)}
    with session(configs=impatient) as s:
        ok(s.dispatch("pipeline.save", document=DOCUMENT | {"steps": STEPS[:2]}))
        ok(s.dispatch(RUN, name="p"))
        failed(s.dispatch("pipeline.prepare", name="p"), "RUNTIME_BUSY")  # its kernel holds it
        kernel.kill()
        ok(s.dispatch(RUN, name="p"))
        for change in ("pipeline.prepare", "runtimes.remove"):
            name = "p" if change == "pipeline.prepare" else "pipeline-p"
            busy = failed(s.dispatch(change, name=name), "RUNTIME_BUSY")
            assert job.run_id in busy.message and f"toft runs cancel {job.run_id}" in busy.hint
        (own,) = ok(s.dispatch("runtimes.list")).report["runtimes"]
        assert "httpapi[http]" in own["features"]
        saved.go.set()
        assert run_of(s, job)["status"] == "success"
        ok(s.dispatch(RUN, name="p"))
        (own,) = ok(s.dispatch("runtimes.list")).report["runtimes"]
        assert "httpapi[http]" not in own["features"]


def test_a_pipeline_s_cancel_names_each_table_it_had_written_to(saved):
    with session() as s, session() as other:
        call = threading.Thread(target=lambda: s.dispatch(RUN, **GIVEN))
        call.start()
        (job,) = until(in_the_api, "the run never got to its API")
        said = ok(other.dispatch("runs.cancel", run_id=job.run_id))
        call.join(WAIT_S)
        assert said.report["status"] == "cancelled"
        (left,) = said.warnings
        assert left.code == "COMMITTED_BEFORE_STOP" and "version 0 of sales.rates" in left.message
        run = ok(other.dispatch("runs.show", run_id=job.run_id)).report
        assert run["result"]["warnings"] == [left.to_dict()]
        assert left.message in ok(other.dispatch("runs.log", run_id=job.run_id)).report["log"]


def test_a_pipeline_cancelled_as_its_last_step_commits_ended_well(saved):
    """The commit of a step before it lets the press stop the run there."""
    saved.go.set()
    ends = {}
    for name, steps in {"two": STEPS[:2], "four": STEPS}.items():
        with session(worker=COMMITTED) as s, session() as other:
            ok(s.dispatch("pipeline.save", document=DOCUMENT | {"name": name, "steps": steps}))
            given = {"vars": {"branch": MARKER}} if name == "four" else {}
            call = threading.Thread(target=partial(s.dispatch, RUN, name=name, **given))
            call.start()
            job = until(lambda: at("committed"), "the job never got there")
            said = ok(other.dispatch("runs.cancel", run_id=job.run_id))
            call.join(WAIT_S)
            ends[name] = said.report["status"], [w.code for w in said.warnings]
    assert ends == {
        "two": ("success", ["CANCEL_TOO_LATE"]),
        "four": ("cancelled", ["COMMITTED_BEFORE_STOP"]),
    }


def test_a_pipeline_s_job_imports_nothing_of_toft_s_once_it_has_begun(saved, tmp_path):
    """An update of toft that comes between two of its steps takes nothing from it."""
    saved.go.set()
    late = tmp_path / "late.json"
    with session(worker=WATCHED.format(late=str(late))) as s:
        ok(s.dispatch(RUN, **GIVEN))
    assert json.loads(late.read_text()) == []


def test_its_runtime_is_not_changed_while_a_cancelled_run_still_stops(
    saved, process_watch, tmp_path
):
    """The kernel is gone, and the worker is in a query that hears no stop: it runs on for up to
    5 s, until the cancel ends it."""
    impatient = {"runtimes": RuntimesConfig(busy_wait_s=0.2)}
    with session(configs=impatient) as s:
        ok(s.dispatch("pipeline.save", document=never_ends(s, tmp_path)))
        kernel = Kernel(process_watch, RUN, name="p")
        (job,) = until(deaf(tmp_path), "the run never got to its query")
        process_watch(job.pid)
        kernel.kill()
        done: list[Any] = []

        def cancel() -> None:
            with session() as another:
                done.append(another.dispatch("runs.cancel", run_id=job.run_id))

        cancelling = threading.Thread(target=cancel)
        cancelling.start()
        until((Path(job.temp_folder) / STOP_FILE).exists, "the job was never told to stop")
        busy = failed(s.dispatch("runtimes.remove", name="pipeline-p"), "RUNTIME_BUSY")
        assert liveness(job.worker) is Liveness.RUNNING and job.run_id in busy.message
        cancelling.join(WAIT_S)
        ok(done[0])
        assert liveness(job.worker) is Liveness.GONE
        ok(s.dispatch("runtimes.remove", name="pipeline-p"))


def test_a_run_that_can_t_be_told_of_is_freed_by_its_cancel(saved, process_watch):
    """After the computer went off: the worker's process number is another program's now, one this
    process can't look at."""
    kernel = Kernel(process_watch, RUN, **GIVEN)
    (job,) = until(in_the_api, "the run never got to its API")
    worker = process_watch(job.pid)
    kernel.kill()
    worker.end()
    with SessionsCatalog.for_tenant(tenant()) as catalog:
        catalog.execute(
            "UPDATE jobs SET pid = ?, process_started = '', job_object = NULL", (os.getpid(),)
        )
    impatient = {"runtimes": RuntimesConfig(busy_wait_s=0.2)}
    with session(configs=impatient) as s:
        busy = failed(s.dispatch("runtimes.remove", name="pipeline-p"), "RUNTIME_BUSY")
        assert "may still" in busy.message and f"toft runs cancel {job.run_id}" in busy.hint
        ok(s.dispatch("runs.cancel", run_id=job.run_id))
        ok(s.dispatch("runtimes.remove", name="pipeline-p"))


WRITES = [("sales.rates", 2), ("sales.orders", 2)]
# how the run ends as its kernel goes on telling of it: its status, and what it wrote by then
ENDS = {
    "done": ("success", WRITES),
    "stopped": ("cancelled", WRITES[:1]),
    "worker killed": ("failed", WRITES[:1]),
}


FEW = ("taken", "indexed", "linked")  # enough for an end with nothing to apply


@pytest.mark.parametrize(
    ("end", "step"),
    [
        *(("done", step) for step in TELLING),
        *((end, step) for end in list(ENDS)[1:] for step in FEW),
    ],
)
def test_a_kernel_killed_as_it_tells_how_a_run_ended_leaves_the_rest_to_the_next_session(
    end, step, saved, process_watch
):
    """Run history, the run index, the tables' artifacts and their links have one story, wherever
    the kernel was killed, and the next session has nothing left to do after it told that."""
    if end == "done":
        saved.go.set()
    kernel = Kernel(process_watch, RUN, halts=step, pressed=end == "stopped", **GIVEN)
    if end == "worker killed":
        (job,) = until(in_the_api, "the run never got to its API")
        process_watch(job.pid).end()
    kernel.workers()
    kernel.kill()
    status, wrote = ENDS[end]
    for _ in range(2):
        with session() as s:
            assert finish_dead_sessions(s) == []
            run = past(s)
            assert run["status"] == run_status(s, run["run_id"]) == status
            assert [(write["table"], write["rows"]) for write in run["writes"]] == wrote
            assert len(run["steps"]) >= 2 * len(wrote) and run["finished_at"]
            for table, _ in wrote:
                assert linked(s, table) == [f"run:{run['run_id']}"]
                shown = ok(s.dispatch("dataset.show", table=table)).report
                assert "artifact_id" in shown
                assert len(ok(s.dispatch("dataset.history", table=table)).report["versions"]) == 1
        assert left_in_temp() == NOTHING and untold() == [] and kept_nowhere()


def test_an_end_that_a_locked_index_could_not_take_is_written_before_the_next_call(
    saved, process_watch, capfd
):
    """Its steps, its tables' artifacts and their links wait for it; the run itself does not."""
    index, locked, free = tenant().root / "catalogs/pipeline.sqlite", [], threading.Event()

    def lock() -> None:
        until(in_the_api, "the run never got to its API")
        with contextlib.closing(sqlite3.connect(index, isolation_level=None, timeout=60)) as held:
            held.execute("BEGIN IMMEDIATE")
            locked.append(True)
            saved.go.set()
            free.wait(WAIT_S)
            held.execute("ROLLBACK")

    with session() as s:
        holder = threading.Thread(target=lock)
        holder.start()
        try:
            res = s.dispatch(RUN, **GIVEN)
        finally:
            free.set()
            holder.join()
        assert locked and res.status == "success"
        (warning,) = res.warnings
        assert warning.code == "END_NOT_RECORDED" and "next call" in warning.hint
        assert untold() == [res.run_id]
        capfd.readouterr()
        run = past(s)
        assert "how pipeline.run ended (success) is written now" in capfd.readouterr().err
        assert (run["run_id"], run["status"], run["finished_at"] is None) == (
            res.run_id,
            "success",
            False,
        )
        assert [(write["table"], write["rows"]) for write in run["writes"]] == WRITES
        for table, _ in WRITES:
            assert linked(s, table) == [f"run:{res.run_id}"]
        assert left_in_temp() == NOTHING and untold() == []


@pytest.mark.parametrize("kernel_lives", [True, False], ids=["kernel lives", "kernel gone"])
def test_a_cancel_killed_before_it_told_of_it_leaves_that_to_the_next_session(
    kernel_lives, saved, process_watch, monkeypatch
):
    kernel = Kernel(process_watch, RUN, **GIVEN)
    (job,) = until(in_the_api, "the run never got to its API")
    process_watch(job.pid)
    if not kernel_lives:
        kernel.kill()

    def dies(*_: Any) -> None:
        raise Died

    with session() as s:
        with monkeypatch.context() as patch, pytest.raises(Died):
            patch.setattr(Cancel, "_tell_cancelled", dies)
            s.dispatch("runs.cancel", run_id=job.run_id)
        until(lambda: not kernel_lives or kernel.said is not None, "its kernel never ended")
    with session() as s:
        assert run_status(s, job.run_id) == past(s)["status"] == "cancelled"
        half_kept(s, job.run_id)
        assert left_in_temp() == NOTHING and untold() == [] and kept_nowhere()


def test_a_run_whose_worker_is_killed_too_keeps_what_it_wrote_and_is_lost(saved, process_watch):
    kernel = Kernel(process_watch, RUN, **GIVEN)
    (job,) = until(in_the_api, "the run never got to its API")
    worker = process_watch(job.pid)
    kernel.kill()
    worker.end()
    until(lambda: liveness(job.worker) is Liveness.GONE, "the worker never ended")
    with session() as s:
        assert run_of(s, job)["status"] == "failed"
        run = past(s)
        assert (run["status"], run["error"]["code"]) == ("failed", "JOB_LOST")
        half_kept(s, job.run_id)
    assert left_in_temp() == NOTHING and jobs() == [] and kept_nowhere()


# -- slices and variables ----------------------------------------------------------------------

DAYS = [dt.date(2026, 3, 1), dt.date(2026, 3, 2)]
CUTS = [
    STEPS[0],
    {"id": "most", "op": "var", "args": {"name": "most", "value": None}, "inputs": []},
    {
        "id": "cut",
        "op": "slice",
        "args": {"name": "ids", "columns": ["id"], "where": "rate < :most"},
        "inputs": ["rates"],
    },
    {
        "id": "top",
        "op": "slice",
        "args": {"name": "least", "columns": ["id"], "length": 1, "scalar": True},
        "inputs": ["rates"],
    },
    {"id": "both", "op": "slice", "args": {"name": "big"}, "inputs": ["rates"]},
    {
        "id": "read",
        "op": "sql",
        "args": {
            "query": "select i.id, i.day in :days as seen, i.rate = b.rate as same from input i "
            "join big b using (id) where i.id in :ids and i.id > :least"
        },
        "inputs": ["dated"],
    },
    {
        "id": "dated",
        "op": "add",
        "args": {"columns": {"day": "cast('2026-03-02', 'date')"}},
        "inputs": ["rates"],
    },
    {"id": "kept", "op": "write", "args": {"table": "sales.rates"}, "inputs": ["read"]},
    *STEPS[2:],
]
CUTTING = {**DOCUMENT, "vars": {"days": []}, "steps": CUTS}


def test_slices_and_lists_are_read_in_its_runtime_and_a_dry_run_shows_them(saved):
    """The worker makes their files and the temporary table in the job's own temp folder. The days
    come to it as days; what a run was given is `<redacted>` in all a job answers."""
    saved.go.set()
    given = {"branch": MARKER, "days": DAYS, "most": 0.3}
    with session() as s:
        ok(s.dispatch("pipeline.save", document=CUTTING))
        assert ok(s.dispatch("pipeline.prepare", name="p")).warnings == ()
        res = ok(s.dispatch(RUN, name="p", vars=given, dry_run=True))
        assert res.report["runtime"] == "pipeline-p"
        shown = {line["name"]: line for line in res.report["variable_values"]}
        assert shown["ids"] == {"name": "ids", "kind": "list", "value": [2], "count": 1}
        assert shown["least"]["value"] == 1 and shown["days"]["count"] == 2
        assert res.report["samples"]["read"] == [{"id": 2, "seen": True, "same": True}]
        assert "big" not in shown and MARKER not in json.dumps(res.report["variable_values"])
        assert left_in_temp() == NOTHING and kept_nowhere()
        done = ok(s.dispatch(RUN, name="p", vars=given))
        assert done.report["variable_values"] == []
        read = ok(s.dispatch("dataset.fetch_all", table="sales.rates"))
        assert read.value.to_pylist() == [{"id": 2, "seen": True, "same": True}]
        for run in (res, done):
            kept = ok(s.dispatch("runs.show", run_id=run.run_id)).report["result"]["report"]
            assert "variable_values" not in kept and "samples" not in kept
    assert left_in_temp() == NOTHING and kept_nowhere()


@pytest.mark.parametrize("worker_lives", [True, False], ids=["worker lives", "worker gone"])
def test_a_killed_dry_run_leaves_no_value_of_a_variable(worker_lives, saved, process_watch):
    """While it goes, a list it was given is a file of its temp folder. Whoever finishes it is told
    of no value, and history has none."""
    with session() as s:
        ok(s.dispatch("pipeline.save", document=CUTTING))
    given = {"branch": f"{MARKER}-1", "days": [f"{MARKER}-2"], "most": 0.3}
    document = {**CUTTING, "steps": [step for step in CUTS if step["id"] not in ("read", "kept")]}
    kernel = Kernel(process_watch, RUN, document=document, vars=given, dry_run=True)
    until(saved.asked.is_set, "the run never got to its API")
    (job,) = jobs()
    worker = process_watch(job.pid)
    kernel.kill()
    held = read_all(toft_home()).items()
    elsewhere = [data for path, data in held if Path(job.temp_folder) not in path.parents]
    assert elsewhere and not any(MARKER.encode() in data for data in elsewhere)
    if worker_lives:
        saved.go.set()
    else:
        worker.end()
        until(lambda: liveness(job.worker) is Liveness.GONE, "the worker never ended")
    with session() as s:
        run = run_of(s, job)
        assert run["status"] == ("success" if worker_lives else "failed")
        assert "variable_values" not in json.dumps(run) and MARKER not in json.dumps(run)
        assert ok(s.dispatch("pipeline.runs", name="p")).report["runs"] == []
    assert left_in_temp() == NOTHING and jobs() == [] and kept_nowhere()


def test_ctrl_c_in_a_source_that_never_answers_ends_the_run_there(saved, process_watch):
    with session() as s:
        with ctrl_c(lambda: saved.asked.is_set() and bool(in_the_api())) as stop:
            s.dispatch(RUN, **GIVEN)
        assert stop.after < 20
        run = past(s)
        assert run["status"] == "cancelled"
        half_kept(s, run["run_id"])
        assert left_in_temp() == NOTHING and jobs() == [] and kept_nowhere()


@pytest.mark.parametrize("presses", [1, 2])
def test_ctrl_c_in_a_query_that_can_t_be_stopped_ends_its_worker(
    presses, saved, process_watch, tmp_path
):
    """SQLite computes in C, where Python hears no Ctrl-C: the worker has its 5 s, and is killed;
    at once when one presses again."""
    with session() as s:
        ok(s.dispatch("pipeline.save", document=never_ends(s, tmp_path)))
        is_deaf = deaf(tmp_path)
        with ctrl_c(lambda: bool(is_deaf()), presses=presses, apart=0.5) as stop:
            s.dispatch(RUN, name="p")
        soonest, latest = (0, STOP_WAIT_S) if presses == 2 else (STOP_WAIT_S, 20)
        assert soonest <= stop.after < latest
        run = past(s)
        assert run["status"] == "cancelled"
        half_kept(s, run["run_id"])
        assert left_in_temp() == NOTHING and jobs() == []


def test_a_stop_that_fails_leaves_no_worker(saved, process_watch, monkeypatch):
    """Whatever breaks the wait for it: a job nobody waits for would go on writing."""
    workers = []

    def broken(self: Worker, seconds: float) -> None:
        workers.append(process_watch(self.process.pid))
        raise KeyboardInterrupt

    monkeypatch.setattr(Worker, "wait_for_its_end", broken)
    with session() as s:
        with ctrl_c(lambda: saved.asked.is_set() and bool(in_the_api())):
            s.dispatch(RUN, **GIVEN)
        assert len(workers) == 1 and workers[0].gone_within(WAIT_S)


@pytest.mark.parametrize("kernel_lives", [True, False], ids=["kernel lives", "kernel gone"])
def test_a_run_is_cancelled_from_another_session(kernel_lives, saved, process_watch):
    kernel = Kernel(process_watch, RUN, **GIVEN)
    (job,) = until(in_the_api, "the run never got to its API")
    process_watch(job.pid)
    if not kernel_lives:
        kernel.kill()
    with session() as s:
        began = time.monotonic()
        res = s.dispatch("runs.cancel", run_id=job.run_id)
        assert res.ok, res.errors
        assert time.monotonic() - began < 30
        until(lambda: not kernel_lives or kernel.said is not None, "its kernel never ended")
        run = past(s)
        assert run["status"] == "cancelled"
        half_kept(s, job.run_id)
        assert jobs() == [] and kept_nowhere()
    with session():  # which sweeps what a kernel that is gone left
        assert left_in_temp() == NOTHING
