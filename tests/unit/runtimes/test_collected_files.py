"""The files of a job whose kernel was killed (ticket 104): the session that finishes the job
takes over its temp scope first, so what the job staged reaches the scope the call named,
judged as a live job's would have been, and the temp scope is gone after.

The first tests kill a real process, a whole session of its own, while its real worker runs
(`kernels.Kernel`). The rest leave a job as such a kernel does (`toft.testing.killed_mid_job`),
to change something before the next session finishes it (`finish_left_jobs`)."""

from __future__ import annotations

import os
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import toft_echo
from toft.contracts import ExecutionResult
from toft.core.paths import FILES
from toft.core.processes import Liveness, liveness
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.dispatch.jobs import LOG_FILE, RESULT_FILE
from toft.session import Session
from toft.sessions import MODULE as SESSIONS
from toft.sessions.catalog import JobRecord, SessionsCatalog
from toft.storage import MODULE as STORAGE
from toft.storage.catalog import StorageCatalog
from toft.storage.temp_folders import SCOPES
from toft.testing import finish_left_jobs, inline_session, killed_mid_job, ok, on_each_move

from ..storage.test_temp import RUNTIMES, by
from .executor_helpers import WAIT_S
from .kernels import Kernel, collector_killed_before, session


def tenant(name: str = "acme") -> TenantContext:
    return TenantContext.at(toft_home(), name)


def jobs(name: str = "acme") -> list[JobRecord]:
    """The jobs recorded as running."""
    catalog = SessionsCatalog.existing(tenant(name))
    if catalog is None:
        return []
    with catalog:
        return catalog.running_jobs()


def files(scope: str = "raw", name: str = "acme") -> dict[str, str]:
    """The scope's files: each one's path in it, and what it holds."""
    root = tenant(name).root / FILES / scope
    found = (p for p in root.rglob("*") if p.is_file())
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in found}


def left_in_temp(name: str = "acme") -> tuple[list[str], list[str]]:
    """The temp scopes there are, by folder and by row."""
    root = tenant(name).temp / SCOPES
    with StorageCatalog.for_tenant(tenant(name)) as catalog:
        return sorted(os.listdir(root)), [row.name for row in catalog.temps()]


NOTHING: tuple[list[str], list[str]] = ([], [])


def codes(run: dict[str, Any]) -> list[str]:
    return [e["code"] for e in run["result"]["errors"]]


def other_session() -> Dispatcher:
    """Another session's Dispatcher in acme, with a stand-in for the runtimes module."""
    d = Dispatcher(tenant(), {}, NullRunStore())
    for spec in (STORAGE, SESSIONS, RUNTIMES):
        d.register(spec)
    return d


def by_runtimes(d: Dispatcher, operation: str, **params: Any) -> ExecutionResult:
    """`operation` as the runtimes module's child call: one step of its work."""
    return ok(by(d, "runtimes", operation, **params))


# -- a real kernel, killed -----------------------------------------------------------------------


def until(done: Callable[[], Any], what: str) -> Any:
    deadline = time.monotonic() + WAIT_S
    while not (found := done()):
        assert time.monotonic() < deadline, what
        time.sleep(0.05)
    return found


@pytest.fixture
def half_way(create, process_watch) -> Callable[..., tuple[Kernel, JobRecord]]:
    """`half_way(tenant="acme", **params)`: a kernel in another process, and its `echo.stage`
    job with these params, which has staged its files and waits to be let go (`let_go`)."""
    create("acme")
    for name in ("acme", "personal"):
        with session(name) as s:
            ok(s.dispatch("storage.create", scope="raw", classification="internal"))

    def start(*, tenant: str = "acme", **params: Any) -> tuple[Kernel, JobRecord]:
        kernel = Kernel(process_watch, "echo.stage", tenant=tenant, seconds=WAIT_S, **params)

        def ready() -> list[JobRecord]:
            assert kernel.said is None, kernel.said
            return [j for j in jobs(tenant) if (Path(j.temp_folder) / "ready").exists()]

        (job,) = until(ready, "the job never got half way")
        process_watch(job.pid)
        return kernel, job

    return start


def let_go(job: JobRecord) -> None:
    (Path(job.temp_folder) / "go").touch()


def kill(kernel: Kernel, job: JobRecord) -> None:
    """Kill the kernel, then let the job it left run to its end."""
    kernel.kill()
    assert liveness(job.main) is Liveness.GONE
    assert liveness(job.worker) is Liveness.RUNNING  # it outlives its kernel
    let_go(job)
    until(lambda: liveness(job.worker) is Liveness.GONE, "the job never ended")


def run_of(s: Session, job: JobRecord) -> dict[str, Any]:
    """The job's run, once a session finished the job (each call of `s` tries)."""

    def finished() -> dict[str, Any] | None:
        report = dict(ok(s.dispatch("runs.show", run_id=job.run_id)).report)
        return report if report["status"] not in ("running", "interrupted") else None

    return until(finished, "the job was never finished")


def test_a_killed_kernel_s_file_reaches_its_scope(half_way):
    kernel, job = half_way(to_scope="raw", to_dir="in", to_name="a.txt", text="kept")
    kill(kernel, job)
    with session() as s:
        run = run_of(s, job)
        assert (run["status"], codes(run)) == ("success", [])
        assert files() == {"in/a.txt": "kept"}
        assert left_in_temp() == NOTHING  # while the session is open: no sweep was needed
        live = ok(s.dispatch("echo.stage", to_scope="raw", to_dir="in", to_name="b.txt"))
        kept = dict(ok(s.dispatch("runs.show", run_id=live.run_id)).report)
        # what history keeps of it is what it keeps of a live job's run
        assert run["result"]["report"].keys() == kept["result"]["report"].keys()
        assert run["children"][-1]["operation"] == kept["children"][-1]["operation"]
        assert run["children"][-1]["operation"] == "storage.write_file"


def test_a_killed_kernel_s_folder_of_files_reaches_its_scope(half_way):
    """`storage.write_files`, one write of a staged folder."""
    kernel, job = half_way(to_scope="raw", to_name="a.txt", text="kept", folder=True)
    kill(kernel, job)
    with session() as s:
        run = run_of(s, job)
        assert (run["status"], codes(run)) == ("success", [])
        assert files() == {"a.txt": "kept", "second.txt": "kept"}
        assert left_in_temp() == NOTHING


def test_a_killed_kernel_of_personal_s_leaves_its_file_to_personal_s_next_session(half_way):
    kernel, job = half_way(tenant="personal", to_scope="raw", to_name="a.txt", text="kept")
    kill(kernel, job)
    with session() as s:  # a tenant's session, though it reads personal, never finishes it
        ok(s.personal.dispatch("storage.show", scope="raw"))
        assert files(name="personal") == {} and jobs("personal")
    with session("personal") as s:
        run = run_of(s, job)
        assert (run["status"], codes(run)) == ("success", [])
        assert files(name="personal") == {"a.txt": "kept"} and files() == {}
        assert left_in_temp("personal") == NOTHING


def test_a_live_kernel_s_job_and_temp_scope_are_never_taken(half_way):
    """Another session opens, calls and closes (it sweeps and collects) as the job runs and
    as it ends: the kernel takes its own job's result, and moves its file itself."""
    kernel, job = half_way(to_scope="raw", to_name="a.txt", text="kept")
    with session() as s:
        ok(s.dispatch("storage.show", scope="raw"))
        assert [j.ticket_id for j in jobs()] == [job.ticket_id]
        assert Path(job.temp_folder).is_dir() and files() == {}
        let_go(job)
        said = until(lambda: kernel.said, "the kernel never ended its call")
        assert '["success", []]' in said
        assert files() == {"a.txt": "kept"}


# -- judged as a live job's would have been --------------------------------------------------------


@pytest.fixture
def s() -> Iterator[Session]:
    """A session whose tenant has a scope for the job's files, `raw` (internal). The kernels
    killed, and the sessions that finish their jobs, are others in the same tenant."""
    with inline_session("acme", modules=(toft_echo.MODULE,)) as opened:
        ok(opened.dispatch("storage.create", scope="raw", classification="internal"))
        yield opened


def left(s: Session, **params: Any) -> str:
    params = {"to_scope": "raw", "to_name": "a.txt", "text": "the job's", **params}
    return killed_mid_job(s, "echo.stage", **params)


def folder_left() -> Path:
    """The temp scope of the one job left."""
    (job,) = jobs()
    return Path(job.temp_folder)


def shown(s: Session, run_id: str) -> dict[str, Any]:
    return dict(ok(s.dispatch("runs.show", run_id=run_id)).report)


def test_its_report_lists_the_file_as_a_live_job_s_does(s):
    run_id = left(s, to_dir="in")
    (collected,) = finish_left_jobs(s)
    live = ok(s.dispatch("echo.stage", to_scope="raw", to_dir="live", to_name="a.txt", text="b"))
    (row,), (other,) = collected["files"], live.report["files"]
    assert (collected["run_id"], collected["status"]) == (run_id, "success")
    assert row.keys() == other.keys()
    assert (row["to_scope"], row["to_dir"], row["to_name"], row["action"], row["size"]) == (
        "raw", "in", "a.txt", "written", len("the job's"),
    )  # fmt: skip
    assert files()["in/a.txt"] == "the job's"
    assert left_in_temp() == NOTHING and jobs() == []
    assert finish_left_jobs(s) == []  # once


@pytest.mark.parametrize("folder", [False, True])
@pytest.mark.parametrize(
    ("if_exists", "status", "problem", "holds"),
    [
        ("fail", "partial", ["FILE_EXISTS"], "made meanwhile"),
        ("skip", "success", [], "made meanwhile"),
        ("overwrite", "success", [], "the job's"),
    ],
)
def test_a_file_made_meanwhile_is_ruled_by_if_exists_then(
    s, folder, if_exists, status, problem, holds
):
    run_id = left(s, if_exists=if_exists, folder=folder)
    ok(s.dispatch("storage.write_file", b"made meanwhile", scope="raw", path="a.txt"))
    (collected,) = finish_left_jobs(s)
    assert (collected["status"], codes(shown(s, run_id))) == (status, problem)
    assert files()["a.txt"] == holds
    assert left_in_temp() == NOTHING


def test_the_files_level_is_held_to_the_scope_s_then(s):
    """The level the plan gave the file still counts: the scope was brought below it
    meanwhile."""
    run_id = left(s, level="internal")
    ok(s.dispatch("storage.mark", scope="raw", classification="public"))
    (collected,) = finish_left_jobs(s)
    assert (collected["status"], codes(shown(s, run_id))) == ("partial", ["CLASSIFICATION_BLOCKED"])
    assert files() == {} and left_in_temp() == NOTHING


def test_a_write_the_plan_never_granted_is_still_refused(s):
    """What the worker keeps is held against the grant record: a result changed to write
    under another name than the plan's is NOT_GRANTED, though the file is staged."""
    run_id = left(s)
    kept = folder_left() / RESULT_FILE
    raw = kept.read_bytes()
    assert b'"raw"' in raw
    ok(s.dispatch("storage.create", scope="sec", classification="internal"))
    kept.write_bytes(raw.replace(b'"scope":"raw"', b'"scope":"sec"'))
    assert kept.read_bytes() != raw
    (collected,) = finish_left_jobs(s)
    assert (collected["status"], codes(shown(s, run_id))) == ("partial", ["NOT_GRANTED"])
    assert files() == {} and files("sec") == {} and left_in_temp() == NOTHING


# -- what a hostile or broken worker leaves -------------------------------------------------------


def staged_file(folder: Path) -> Path:
    (found,) = [p for p in folder.iterdir() if p.name not in (RESULT_FILE, LOG_FILE)]
    return found


@pytest.fixture
def outside(tmp_path) -> Path:
    """A folder outside the tenant, with a file named as the job's staged one is."""
    folder = tmp_path / "outside"
    folder.mkdir()
    return folder


def test_a_staged_file_swapped_for_a_hard_link_or_a_link_gets_no_further(s, outside, link):
    for swap, refused in (("hard link", "HARD_LINKED_FILE"), ("a link", "NOT_GRANTED")):
        run_id = left(s)
        staged = staged_file(folder_left())
        theirs = outside / staged.name
        theirs.write_bytes(b"not the job's")
        staged.unlink()
        if swap == "hard link":
            os.link(theirs, staged)
        else:
            link(staged, outside)
        (collected,) = finish_left_jobs(s)
        run = shown(s, run_id)
        assert (collected["status"], codes(run)) == ("partial", [refused])
        assert files() == {}
        assert theirs.read_bytes() == b"not the job's"  # and what it led to is untouched
        assert left_in_temp() == NOTHING


@pytest.mark.parametrize("where", ["outside", "another session's temp scope"])
def test_a_temp_scope_swapped_for_a_link_gets_no_further(s, outside, link, link_kind, where):
    """The scope's own folder leads elsewhere, to a copy of all it held: no file is moved out
    of there, and only the link goes."""
    run_id = left(s)
    folder = folder_left()
    with other_session() as other:
        there = outside
        if where != "outside":
            made = by_runtimes(
                other, "storage.temp_create", purpose="a call", session=other.session_id
            )
            there = Path(made.report["path"])
        for name in os.listdir(folder):
            shutil.copy2(folder / name, there / name)
        shutil.rmtree(folder)
        link(folder, there, link_kind)
        kept = sorted(os.listdir(there))
        (collected,) = finish_left_jobs(s)
        assert (collected["status"], codes(shown(s, run_id))) == ("partial", ["NOT_STAGED"])
        assert files() == {} and sorted(os.listdir(there)) == kept
        assert not os.path.lexists(folder)


def test_one_job_that_cannot_be_finished_whole_stops_no_other(s):
    broken = left(s, to_name="broken.txt")
    staged_file(folder_left()).unlink()
    fine = left(s, to_name="fine.txt")
    done = {row["run_id"]: row["status"] for row in finish_left_jobs(s)}
    assert done == {broken: "partial", fine: "success"}
    assert files() == {"fine.txt": "the job's"} and left_in_temp() == NOTHING


# -- one session finishes it, whole or not at all --------------------------------------------------


def test_sessions_that_finish_it_at_the_same_time_write_it_once(s, monkeypatch):
    """Each of four sessions finds the job; one has it, and writes its file once."""
    moved: list[str] = []
    on_each_move(monkeypatch, lambda name, _: moved.append(name))
    runs = [left(s, to_name=f"{n}.txt") for n in range(3)]
    start, done = threading.Barrier(4), []

    def finish() -> None:
        start.wait()
        done.extend(row["run_id"] for row in finish_left_jobs(s))

    threads = [threading.Thread(target=finish) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(WAIT_S)
    done.extend(row["run_id"] for row in finish_left_jobs(s))  # one a session left to another
    assert sorted(done) == sorted(runs)
    assert files() == {f"{n}.txt": "the job's" for n in range(3)}
    assert left_in_temp() == NOTHING and jobs() == []


def test_calls_on_threads_of_one_session_finish_it_once(create, monkeypatch):
    """Each call collects first, and a temp scope the session took over is its own on every
    thread: one of them finishes the job, and no call fails for it."""
    moved: list[str] = []
    on_each_move(monkeypatch, lambda _, name: moved.append(name))
    create("acme")
    with inline_session("acme", modules=(toft_echo.MODULE,)) as kernels, session() as s:
        ok(s.dispatch("storage.create", scope="raw", classification="internal"))
        run_id = left(kernels)
        start = threading.Barrier(4)
        results: list[ExecutionResult] = []

        def call() -> None:
            start.wait()
            results.append(s.dispatch("storage.show", scope="raw"))

        threads = [threading.Thread(target=call) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(WAIT_S)
        assert [r.status.value for r in results] == ["success"] * 4
        assert shown(s, run_id)["status"] == "success"
        assert files() == {"a.txt": "the job's"} and moved.count("a.txt") == 1
        assert left_in_temp() == NOTHING


def test_a_sweep_as_the_file_is_moved_keeps_the_temp_scope(s, monkeypatch):
    """The job's end is taken by then, so no sweep keeps its temp scope as a running job's:
    it stays as an open session's."""
    left(s)
    swept: list[dict[str, Any]] = []

    def sweep(_: str, name: str) -> None:
        if name == "a.txt" and not swept:
            assert jobs() == []
            with other_session() as other:
                swept.append(a_sweep(other))

    on_each_move(monkeypatch, sweep)
    (collected,) = finish_left_jobs(s)
    assert [(w["discarded"], w["left"]) for w in swept] == [([], [])]
    assert collected["status"] == "success" and files() == {"a.txt": "the job's"}


def a_sweep(d: Dispatcher) -> dict[str, Any]:
    done = d.session_call("storage.temp_sweep", session=d.session_id, closing=True)
    return dict(ok(done).report)


def test_a_session_that_dies_before_it_takes_the_end_leaves_the_job_to_the_next(s):
    """It had the temp scope already: while it is open no other session finishes the job, or
    ends its run without its files; then the next one takes the scope over in turn, and a
    sweep between the two keeps it, as the job still counts as running."""
    run_id = left(s)
    with other_session() as dies:
        taken = by_runtimes(dies, "storage.temp_take_over", scope=folder_left().name)
        assert taken.report["taken"] is True
        assert finish_left_jobs(s) == []
        assert [j.run_id for j in jobs()] == [run_id] and files() == {}
    with other_session() as other:
        assert a_sweep(other)["discarded"] == []
    (collected,) = finish_left_jobs(s)
    assert collected["status"] == "success" and files() == {"a.txt": "the job's"}
    assert left_in_temp() == NOTHING


def test_a_session_killed_as_it_moves_the_files_leaves_what_a_sweep_removes(s, process_watch):
    """A real process, killed after the first of two files: what it moved is there once, the
    other is never moved later, and the next session sweeps the temp scope."""
    left(s, folder=True)
    collector_killed_before("second.txt", process_watch)
    assert files() == {"a.txt": "the job's"} and jobs() == []
    assert left_in_temp() != NOTHING
    ok(s.dispatch("storage.write_file", b"", scope="raw", path="a.txt", if_exists="overwrite"))
    with session():
        assert left_in_temp() == NOTHING
        assert files() == {"a.txt": ""}  # not written again
