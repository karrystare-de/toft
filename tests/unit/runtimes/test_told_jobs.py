"""A job of an operation that keeps how its runs end (`Handler.ends_with`): that operation is told
once how each ended, whoever ends it, and how far it got when it left no result. Real workers,
and killed kernels as in test_killed_kernels.py. `echo.trip` is main's own operation whose plan
says that it is a job; what `echo.trip_ended` is told, it registers as an artifact."""

from __future__ import annotations

import json
import signal
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from toft.core import interrupts
from toft.core.processes import Liveness, liveness
from toft.dispatch.jobs import RESULT_FILE
from toft.dispatch.progress import read_progress
from toft.sessions.jobs import JobEnded
from toft.testing import ctrl_c, failed, finish_dead_sessions, ok

from .executor_helpers import WAIT_S
from .kernels import Kernel, session
from .test_collected_files import NOTHING, jobs, left_in_temp, run_of, until

TRIP = "echo.trip"


def told(s: Any, name: str = "t") -> dict[str, dict[str, Any]]:
    """What `echo.trip_ended` was told of trip `name`, by the status it was told. One who knew only
    that it is over may have told of it first; what the other knew is what counts."""
    found = ok(s.dispatch("artifacts.find", type="echo")).report["artifacts"]
    ends = {a["name"]: a["id"] for a in found if a["name"].startswith(f"{name}.")}
    shown = {n: ok(s.dispatch("artifacts.get", id=i)).report for n, i in ends.items()}
    said = {n.partition(".")[2]: json.loads(row["description"]) for n, row in shown.items()}
    over = {n.removesuffix(".over"): said.pop(n) for n in list(said) if n.endswith(".over")}
    return {**over, **said}


def on_its_way() -> list[Any]:
    """The running job, once it says that it is half way."""
    return [job for job in jobs() if read_progress(job.temp_folder) == {"at": "half"}]


def half_way(watch: Callable[[int], Any]) -> Any:
    (job,) = until(on_its_way, "the job never got half way")
    return watch(job.pid), job


BEGAN = {"running": {"at": None, "errors": []}}


def test_a_live_call_s_job_is_told_of_with_its_result(create, process_watch):
    create("acme")
    with session() as s:
        res = ok(s.dispatch(TRIP, name="t", seconds=0.0))
        assert res.report["at"] == "done"
        assert told(s) == {**BEGAN, "success": {"at": "done", "errors": []}}
        assert "t" in {
            a["name"] for a in s.dispatch("artifacts.find", type="echo").report["artifacts"]
        }
        shown = ok(s.dispatch("runs.show", run_id=res.run_id)).report
        assert shown["runs_in"] == "default" and "progress" not in shown


def test_one_whose_worker_dies_is_told_of_with_how_far_it_got(create, process_watch):
    create("acme")
    with session() as s:
        failed(s.dispatch(TRIP, name="t", seconds=0.0, dies=True), "RUNTIME_CRASHED")
        assert told(s) == {**BEGAN, "failed": {"at": "half", "errors": ["RUNTIME_CRASHED"]}}


def test_ctrl_c_has_its_job_stop_by_itself_and_say_how_far_it_got(create, process_watch):
    """So what the job commits as the stop comes is told of: `home` is written on its way out."""
    create("acme")
    with session() as s:
        with ctrl_c(lambda: bool(on_its_way())) as stop:
            s.dispatch(TRIP, name="t", seconds=WAIT_S)
        assert told(s) == {**BEGAN, "cancelled": {"at": "home", "errors": []}}
        assert stop.after < 20
        assert left_in_temp() == NOTHING and jobs() == []


@pytest.mark.parametrize(
    ("waits", "end"),
    [
        (interrupts.CLEAN_UP_S, {"success": {"at": "done", "errors": []}}),
        (0.0, {"cancelled": {"at": "home", "errors": []}}),
    ],
    ids=["it waits", "it takes too long"],
)
def test_ctrl_c_after_its_job_is_done_is_told_as_it_ended_or_how_far_it_got(
    create, process_watch, monkeypatch, waits, end
):
    """The press waits for the call; one that takes longer than that is cancelled."""
    create("acme")
    ended = JobEnded.on_handle

    def on_handle(self: Any, request: Any) -> Any:
        signal.raise_signal(signal.SIGINT)
        return ended(self, request)

    with session() as s:
        with monkeypatch.context() as m:
            m.setattr(JobEnded, "on_handle", on_handle)
            m.setattr(interrupts, "CLEAN_UP_S", waits)
            with pytest.raises(KeyboardInterrupt):
                s.dispatch(TRIP, name="t", seconds=0.0)
        assert told(s) == {**BEGAN, **end}
        assert left_in_temp() == NOTHING and jobs() == []


def test_a_running_job_s_run_shows_how_far_it_got_though_its_kernel_is_gone(create, process_watch):
    create("acme")
    kernel = Kernel(process_watch, TRIP, name="t", seconds=WAIT_S)
    _, job = half_way(process_watch)
    with session() as s:
        shown = ok(s.dispatch("runs.show", run_id=job.run_id)).report
        assert (shown["status"], shown["progress"]) == ("running", {"at": "half"})
        kernel.kill()
        shown = ok(s.dispatch("runs.show", run_id=job.run_id)).report
        assert (shown["status"], shown["progress"]) == ("running", {"at": "half"})
        ok(s.dispatch("runs.cancel", run_id=job.run_id))
        assert "progress" not in ok(s.dispatch("runs.show", run_id=job.run_id)).report


@pytest.mark.parametrize("kernel_lives", [True, False], ids=["kernel lives", "kernel gone"])
def test_a_cancelled_one_is_told_of_as_cancelled_once(kernel_lives, create, process_watch):
    create("acme")
    kernel = Kernel(process_watch, TRIP, name="t", seconds=WAIT_S)
    _, job = half_way(process_watch)
    if not kernel_lives:
        kernel.kill()
    with session() as s:
        res = ok(s.dispatch("runs.cancel", run_id=job.run_id))
        assert not res.warnings
        until(lambda: not kernel_lives or kernel.said is not None, "its kernel never ended")
        assert told(s) == {**BEGAN, "cancelled": {"at": "home", "errors": []}}
        assert run_of(s, job)["status"] == "cancelled"


def test_one_that_ends_after_its_kernel_is_told_of_by_the_session_that_finishes_it(
    create, process_watch
):
    create("acme")
    kernel = Kernel(process_watch, TRIP, name="t", seconds=3.0)
    _, job = half_way(process_watch)
    kernel.kill()
    until(lambda: liveness(job.worker) is Liveness.GONE, "the worker never ended")
    with session() as s:
        assert run_of(s, job)["status"] == "success"
        assert told(s) == {**BEGAN, "success": {"at": "done", "errors": []}}
        assert left_in_temp() == NOTHING


def test_what_is_told_of_a_job_left_is_scrubbed_by_who_tells_it(create, process_watch):
    """The worker scrubs what it keeps. Main trusts no file of it."""
    create("acme")
    kernel = Kernel(process_watch, TRIP, name="t", seconds=3.0)
    _, job = half_way(process_watch)
    kernel.kill()
    until(lambda: liveness(job.worker) is Liveness.GONE, "the worker never ended")
    kept = Path(job.temp_folder) / RESULT_FILE
    said = kept.read_text(encoding="utf-8")
    assert '"done"' in said
    kept.write_text(said.replace('"done"', '"postgres://a:hunter2-x9@db/p"'), encoding="utf-8")
    with session() as s:
        assert run_of(s, job)["status"] == "success"
        assert told(s)["success"] == {"at": "<connection string>", "errors": []}


def test_one_whose_worker_is_killed_after_its_kernel_is_told_of_as_lost(create, process_watch):
    create("acme")
    kernel = Kernel(process_watch, TRIP, name="t", seconds=WAIT_S)
    worker, job = half_way(process_watch)
    kernel.kill()
    worker.end()
    until(lambda: liveness(job.worker) is Liveness.GONE, "the worker never ended")
    with session() as s:
        assert run_of(s, job)["status"] == "failed"
        assert told(s) == {**BEGAN, "failed": {"at": "half", "errors": ["JOB_LOST"]}}


@pytest.mark.parametrize("step", ["unrecorded", "unsent"])
def test_one_whose_kernel_dies_before_its_worker_has_it_is_told_of_as_interrupted(
    step, create, process_watch
):
    create("acme")
    kernel = Kernel(process_watch, TRIP, halts=step, name="t")
    workers = kernel.workers()
    kernel.kill()
    assert all([w.gone_within(WAIT_S) for w in workers])
    with session() as s:
        assert told(s) == BEGAN
        finish_dead_sessions(s)  # one with no grant record ends with its session
        runs = ok(s.dispatch("runs.list", operation=TRIP)).report["runs"]
        assert [run["status"] for run in runs] == ["interrupted"]
        interrupted = told(s, runs[0]["run_id"].lower())  # it is told of its run alone
        assert interrupted == {"interrupted": {"at": None, "errors": []}}


def test_a_dry_run_s_job_is_told_of_nowhere(create, process_watch):
    create("acme")
    kernel = Kernel(process_watch, TRIP, name="t", seconds=2.0, dry_run=True)
    _, job = half_way(process_watch)
    kernel.kill()
    until(lambda: liveness(job.worker) is Liveness.GONE, "the worker never ended")
    with session() as s:
        assert run_of(s, job)["status"] == "success"
        assert told(s) == {}
