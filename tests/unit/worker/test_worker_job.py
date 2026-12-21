"""A job: a one-shot call, which outlives main (the design, "Sessions": jobs outlive the
kernel that started them). Its result is kept in its temp scope as well as sent; what it
prints goes to its log; told to stop, it is interrupted; and killing main mid-job leaves it
running to its end, on every OS."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from toft.contracts import BatchMessage, Call, DeferredGrant, RuntimeResult, Status
from toft.dispatch.channel import read_frame, write_frame
from toft.dispatch.jobs import LOG_FILE, RESULT_FILE, STOP_FILE, ask_to_stop, read_result
from toft.worker.__main__ import STDIN_GRACE_S

KEEP = Call("probe", "probe.keep", {"name": "kept"})


def _wait_for(path: Path, wait_s: float, *, alive=None) -> None:
    deadline = time.monotonic() + wait_s
    while not path.exists():
        assert time.monotonic() < deadline, f"{path.name} never came"
        assert alive is None or alive(), "the process ended first"
        time.sleep(0.05)


def test_a_jobs_result_is_kept_in_its_temp_scope_as_the_frame_says(worker, make_ticket):
    ticket = make_ticket("probe.job", {"wait": False}, deferred=(DeferredGrant(KEEP),))
    write_frame(worker.process.stdin, "ticket", ticket.to_bytes())
    kind, payload = read_frame(worker.process.stdout)
    assert worker.exit_code() == 0
    kept = Path(ticket.temp) / RESULT_FILE
    assert kind == "result" and kept.read_bytes() == payload  # the frame's very bytes
    result = read_result(ticket.temp)
    assert result is not None and result.ticket_id == ticket.ticket_id
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert [e.call for e in result.effects] == [KEEP]


def test_what_a_job_prints_is_scrubbed_of_its_secrets(worker, make_ticket):
    """A job's stderr is its run log, which a session may write after main is gone, so the
    worker scrubs it of the secrets the call met (a secret param here)."""
    secret = "tok-5ecret-value-91"
    ticket = make_ticket(
        "probe.job", {"wait": False, "token": secret}, deferred=(DeferredGrant(KEEP),)
    )
    worker.channel.send_ticket(ticket)
    result = worker.channel.receive()
    assert isinstance(result, RuntimeResult) and result.outcome.status is Status.SUCCESS
    assert worker.exit_code() == 0
    said = worker.stderr()
    assert "probe token " in said and secret not in said
    assert secret.encode() not in (Path(ticket.temp) / RESULT_FILE).read_bytes()


def test_what_a_job_writes_past_python_is_scrubbed_before_its_log(worker, make_ticket):
    """What reaches descriptors 1 and 2 directly (os.write, a driver's C code, a child
    process), a secret split over two writes too, is scrubbed before it reaches the log
    file: nothing unscrubbed is ever written to disk. After a restart main can't know the
    call's secrets, so this is the only scrub a resumed job's log gets."""
    marker = "MRKsecret-7Q4Z"
    ticket = make_ticket(
        "probe.job",
        {"wait": False, "token": marker, "leak": True},
        deferred=(DeferredGrant(KEEP),),
    )
    result = worker.run(ticket)
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert worker.exit_code() == 0
    on_disk = worker.err_path.read_bytes().decode("utf-8")
    for said in ("fd1-write <redacted>", "split-write <redacted> end", "child-write <redacted>"):
        assert said in on_disk, on_disk
    assert marker[:6] not in on_disk and marker[-6:] not in on_disk
    assert marker.encode() not in (Path(ticket.temp) / RESULT_FILE).read_bytes()


def test_a_cursor_keeps_no_result_file(worker, make_ticket):
    """A cursor is not a job: its result goes over the channel only."""
    ticket = make_ticket("echo.fetch_many", {"n": 1, "size": 5})
    worker.channel.send_ticket(ticket)
    first = worker.channel.receive()  # its one batch, the last
    result = worker.channel.receive()
    assert isinstance(first, BatchMessage) and first.done
    assert isinstance(result, RuntimeResult) and result.outcome.status is Status.SUCCESS
    assert worker.exit_code() == 0
    assert read_result(ticket.temp) is None


def test_a_job_told_to_stop_is_interrupted_and_still_answers(worker, make_ticket, wait_s):
    """`toft runs cancel` writes the stop file: the call is interrupted, as Ctrl-C would,
    and the worker still sends and keeps its (failed) result, its effects dropped."""
    ticket = make_ticket("probe.job", {}, deferred=(DeferredGrant(KEEP),))
    worker.channel.send_ticket(ticket)
    _wait_for(Path(ticket.temp) / "waiting", wait_s, alive=lambda: worker.process.poll() is None)
    assert ask_to_stop(ticket.temp) and (Path(ticket.temp) / STOP_FILE).exists()
    result = worker.channel.receive()
    assert isinstance(result, RuntimeResult)
    assert result.outcome.status is Status.FAILED
    assert "KeyboardInterrupt" in result.outcome.errors[0].message
    assert result.effects == ()
    assert worker.exit_code() == 0
    assert read_result(ticket.temp) == result
    assert "probe job interrupted" in worker.stderr()


def test_a_job_that_ends_with_main_keeps_no_result_file(start_worker, make_ticket):
    """`--ends-with-main` (a deferred write the call asks for holds a secret): its result
    goes over the channel only, as a cursor's does, so nothing secret is kept."""
    worker = start_worker(args=("-m", "toft.worker", "--ends-with-main"))
    ticket = make_ticket("probe.job", {"wait": False}, deferred=(DeferredGrant(KEEP),))
    result = worker.run(ticket)
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    worker.process.stdin.close()  # main is done with it: the worker exits
    assert worker.exit_code() == 0
    assert read_result(ticket.temp) is None and not (Path(ticket.temp) / RESULT_FILE).exists()


def test_ask_to_stop_a_job_whose_temp_scope_is_gone_says_so(tmp_path):
    assert not ask_to_stop(str(tmp_path / "gone"))
    assert read_result(str(tmp_path / "gone")) is None


# A stand-in for main as the runtime executor starts a job's worker: through `procs.start`,
# its stderr to the job's log. A job's outlives main (`outlive_main`), unless argv[1] is
# "tied": then it ends with main (`--ends-with-main`, as for a deferred write that holds a
# secret), as a cursor's does. It hands the worker the ticket frame it reads on its stdin,
# prints the worker's pid and waits to be killed, never reading the worker's output.
JOB_MAIN = """
import os, sys, time
from pathlib import Path
from toft.contracts import Ticket
from toft.dispatch.channel import WorkerChannel, read_frame, worker_argv
from toft.dispatch.jobs import LOG_FILE
from toft.storage import procs
tied = sys.argv[1:] == ["tied"]
ticket = Ticket.from_bytes(read_frame(sys.stdin.buffer)[1])
temp = Path(ticket.temp)
worker = procs.start(
    worker_argv(sys.executable, ends_with_main=tied), cwd=temp, env=dict(os.environ),
    log=temp / LOG_FILE, outlive_main=not tied,
)
WorkerChannel(worker).send_ticket(ticket)
print(worker.pid, flush=True)
time.sleep(600)
"""


def _job_main(kind: str, ticket, runtime_variables, tmp_path) -> subprocess.Popen[bytes]:
    main = subprocess.Popen(
        [sys.executable, "-c", JOB_MAIN, kind],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=runtime_variables,
        cwd=tmp_path,
    )
    write_frame(main.stdin, "ticket", ticket.to_bytes())
    main.stdin.close()
    return main


def test_killing_main_mid_job_leaves_the_job_running_to_its_end(
    runtime_variables, tmp_path, make_ticket, wait_s, process_watch
):
    """Main is killed without warning while the job runs: the job runs on to its end,
    keeps its result in its temp scope, and what it printed is in its log."""
    ticket = make_ticket("probe.job", {"say": "job says hi"}, deferred=(DeferredGrant(KEEP),))
    main = _job_main("job", ticket, runtime_variables, tmp_path)
    main_watch = process_watch(main.pid)
    worker = process_watch(int(main.stdout.readline()))
    temp = Path(ticket.temp)
    _wait_for(temp / "waiting", wait_s, alive=lambda: main.poll() is None)
    main.kill()  # without warning: nothing of main's runs again
    main.wait(timeout=wait_s)
    assert main_watch.gone_within(wait_s)
    assert not worker.gone_within(1.0), "the job ended with main"
    (temp / "go").touch()
    assert worker.gone_within(wait_s), "the job never ended"
    result = read_result(ticket.temp)
    assert result is not None and result.ticket_id == ticket.ticket_id
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert [e.call for e in result.effects] == [KEEP]
    assert "job says hi" in (temp / LOG_FILE).read_text(encoding="utf-8")
    assert os.environ.get("TOFT_HOME")  # the conftest's: nothing of the test's escaped it


def test_killing_main_mid_job_ends_a_job_that_ends_with_main(
    runtime_variables, tmp_path, make_ticket, wait_s, process_watch
):
    """A job started `--ends-with-main` closes with its kernel, as a cursor does: main
    killed without warning, its worker ends too (Windows: its job object kills on close;
    POSIX: it ends itself once stdin hangs up), and nothing of its result is kept."""
    ticket = make_ticket("probe.job", {}, deferred=(DeferredGrant(KEEP),))
    main = _job_main("tied", ticket, runtime_variables, tmp_path)
    main_watch = process_watch(main.pid)
    worker = process_watch(int(main.stdout.readline()))
    _wait_for(Path(ticket.temp) / "waiting", wait_s, alive=lambda: main.poll() is None)
    main.kill()
    main.wait(timeout=wait_s)
    assert main_watch.gone_within(wait_s)
    assert worker.gone_within(STDIN_GRACE_S + wait_s), "the job outlived main"
    assert read_result(ticket.temp) is None
