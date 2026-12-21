"""`procs.start`: a runtime's process, which main can stop with everything it started. A
job's (`outlive_main=True`) outlives main and can be ended from any process by its identity
(`toft.core.processes`); a cursor's ends when main does (Windows: its job object kills on
close).

These start real processes: `sys.executable`, which in this repository's venv is the
Windows venv launcher, so they check that `kill()` reaches the real Python behind it."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from toft.core import processes
from toft.storage import procs

WAIT_S = 60  # how long a test waits on a real process before it fails

# the grandchild: prints its pid, then adds a line to the file `ticks` every 50 ms (so a test
# sees it still runs) until it is killed
GRANDCHILD = """
import os, time
print(os.getpid(), flush=True)
while True:
    with open("ticks", "a", encoding="utf-8") as ticks:
        ticks.write("t\\n")
    time.sleep(0.05)
"""
# prints its own pid and the grandchild's, then waits to be killed
PARENT = f"""
import os, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-I", "-c", {GRANDCHILD!r}], stdout=subprocess.PIPE)
print(os.getpid(), child.stdout.readline().decode().strip(), flush=True)
time.sleep(600)
"""

# a stand-in for main: starts PARENT as a runtime's process (a job's when argv[2] is "job",
# its stderr to the file worker.log), prints its pid, its job object's name, whether it ends
# with main anyway and what it printed, and waits to be killed without warning (it never stops
# what it started)
MAIN = (
    "import os, sys, time\n"
    "from pathlib import Path\n"
    "from toft.storage import procs\n"
    "job = sys.argv[2] == 'job'\n"
    "proc = procs.start([sys.executable, '-I', '-c', sys.argv[1]], cwd=Path.cwd(), "
    "env=dict(os.environ), log=Path('worker.log') if job else None, outlive_main=job)\n"
    "print(proc.pid, proc.identity().job_object or '-', int(proc.ends_with_main), "
    "proc.stdout.readline().decode().strip(), flush=True)\n"
    "time.sleep(600)\n"
)


def _start(code: str, tmp_path: Path) -> procs.RuntimeProcess:
    return procs.start([sys.executable, "-I", "-c", code], cwd=tmp_path, env=dict(os.environ))


def test_kill_ends_the_real_python_and_what_it_started(tmp_path, process_watch):
    proc = _start(PARENT, tmp_path)
    try:
        assert proc.stdout is not None
        real, grandchild = (int(p) for p in proc.stdout.readline().split())
        watches = [process_watch(real), process_watch(grandchild)]
        assert proc.poll() is None
        proc.kill()
        assert proc.wait(timeout=WAIT_S) is not None
        assert proc.poll() is not None
        assert [w.gone_within(WAIT_S) for w in watches] == [True, True]
    finally:
        proc.kill()
        proc.wait(timeout=WAIT_S)
        proc.close_pipes()


def test_kill_after_the_process_exited_is_harmless(tmp_path):
    proc = _start("import sys; sys.exit(7)", tmp_path)
    assert proc.wait(timeout=WAIT_S) == 7  # the real Python's exit code, through the launcher
    proc.kill()
    proc.kill()
    assert proc.poll() == 7
    proc.close_pipes()


def test_pipes_carry_stdin_stdout_and_stderr(tmp_path):
    code = "import sys; print(sys.stdin.read().upper()); print('oops', file=sys.stderr)"
    proc = _start(code, tmp_path)
    out, err = proc.communicate(b"hi", timeout=WAIT_S)
    assert out.strip() == b"HI" and err.strip() == b"oops"


def test_start_options_keep_ctrl_c_and_windows_away_from_the_worker():
    options = procs.start_options()
    if sys.platform == "win32":
        flags = options["creationflags"]
        assert flags & subprocess.CREATE_NEW_PROCESS_GROUP  # Ctrl-C reaches main only
        assert flags & subprocess.CREATE_NO_WINDOW  # no console window opens
        assert flags & procs.CREATE_SUSPENDED  # in the job before it runs any code
        assert not flags & procs.CREATE_BREAKAWAY_FROM_JOB  # a cursor's ends with main's job
        job = procs.start_options(outlive_main=True)["creationflags"]
        assert job & procs.CREATE_BREAKAWAY_FROM_JOB  # a job's leaves any job main is in
    else:
        assert options == {"start_new_session": True}  # its own session and process group
        assert procs.start_options(outlive_main=True) == options


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
def test_the_worker_leads_its_own_process_group(tmp_path):
    proc = _start("import time; time.sleep(600)", tmp_path)
    try:
        assert os.getpgid(proc.pid) == proc.pid != os.getpgid(0)
        assert os.getsid(proc.pid) == proc.pid
    finally:
        proc.kill()
        proc.wait(timeout=WAIT_S)
        proc.close_pipes()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows job objects")
def test_a_process_that_cannot_join_its_job_is_killed_and_refused(tmp_path, monkeypatch):
    started: list[procs.RuntimeProcess] = []

    def refuse(self) -> None:
        started.append(self)
        raise OSError(5, "Access is denied")

    monkeypatch.setattr(procs.RuntimeProcess, "_join_job", refuse)
    with pytest.raises(OSError):
        _start("import time; time.sleep(600)", tmp_path)
    (proc,) = started
    assert proc.returncode is not None  # killed while suspended, and reaped


@pytest.mark.skipif(sys.platform != "win32", reason="Windows job objects kill on close")
def test_when_main_is_killed_a_cursors_process_ends_with_what_it_started(tmp_path, process_watch):
    """A cursor's process (the default): main dies without warning, the job's handle closes
    with it, and the job kills what it held, the real Python and its child too."""
    main = _main(tmp_path, "cursor")
    try:
        launcher, job, _, real, grandchild = _said(main)
        assert job == "-"
        watches = [process_watch(int(p)) for p in (launcher, real, grandchild)]
        main.kill()
        main.wait(timeout=WAIT_S)
        assert [w.gone_within(WAIT_S) for w in watches] == [True, True, True]
    finally:
        main.kill()
        main.wait(timeout=WAIT_S)


def test_when_main_is_killed_a_jobs_process_runs_on_and_any_process_can_end_it(
    tmp_path, process_watch
):
    """A job's process outlives main, killed without warning, with what it started; any
    process finds it again by its identity (pid, start time, and on Windows its job's name)
    and ends it, with everything it started."""
    main = _main(tmp_path, "job")
    try:
        launcher, job, ends_with_main, real, grandchild = _said(main)
        assert ends_with_main == "0"
        watches = [process_watch(int(p)) for p in (launcher, real, grandchild)]
        main_watch = process_watch(main.pid)
        main.kill()
        main.wait(timeout=WAIT_S)
        assert main_watch.gone_within(WAIT_S)
        _ticks_after(tmp_path)  # main is gone, and the grandchild still runs
        assert [w.gone_within(0) for w in watches] == [False, False, False]
        found = processes.started_at(int(launcher))
        assert found is not None
        identity = processes.ProcessIdentity(int(launcher), found, None if job == "-" else job)
        assert processes.liveness(identity) is processes.Liveness.RUNNING
        if sys.platform == "win32":
            assert job.startswith(procs.JOB_PREFIX)
        else:
            assert job == "-"
        assert processes.end(identity)
        assert [w.gone_within(WAIT_S) for w in watches] == [True, True, True]
        assert processes.liveness(identity) is processes.Liveness.GONE
        assert not processes.end(identity)  # ended already: nothing more to end
    finally:
        main.kill()
        main.wait(timeout=WAIT_S)


def test_a_jobs_stderr_goes_to_its_log_file(tmp_path):
    log = tmp_path / "worker.log"
    log.write_bytes(b"before\n")
    code = "import sys; print('oops', file=sys.stderr); print('out')"
    proc = procs.start(
        [sys.executable, "-I", "-c", code], cwd=tmp_path, env=dict(os.environ), log=log
    )
    out, err = proc.communicate(timeout=WAIT_S)
    assert err is None and out.strip() == b"out"
    assert log.read_bytes().replace(b"\r\n", b"\n") == b"before\noops\n"  # appended


def test_a_process_names_itself_for_any_other(tmp_path):
    """Its identity is its pid and start time (and a job's job object): any process tells
    from it whether it runs (`toft.core.processes`)."""
    proc = _start("import time; time.sleep(600)", tmp_path)
    try:
        identity = proc.identity()
        assert identity.started and identity.job_object is None  # a cursor's: none to name
        assert processes.liveness(identity) is processes.Liveness.RUNNING
    finally:
        proc.kill()
        proc.wait(timeout=WAIT_S)
        proc.close_pipes()
    assert processes.liveness(identity) is processes.Liveness.GONE


@pytest.mark.skipif(sys.platform != "win32", reason="Windows job objects")
def test_a_job_started_where_no_breakaway_is_allowed_says_it_ends_with_main(
    tmp_path, process_watch
):
    """Main runs in a job object that allows no breakaway (here: a cursor's, which
    procs.start makes): the job's process starts inside it, and says it ends with main. Main
    is the base interpreter itself, as a venv's launcher lets its children break away."""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    base = getattr(sys, "_base_executable", sys.executable)
    main = procs.start([base, "-c", MAIN, PARENT, "job"], cwd=tmp_path, env=env)
    try:
        assert main.stdout is not None
        launcher, job, ends_with_main, real, grandchild = main.stdout.readline().decode().split()
        assert ends_with_main == "1" and job.startswith(procs.JOB_PREFIX)
        watches = [process_watch(int(p)) for p in (launcher, real, grandchild)]
        main.kill()  # its job object ends what it holds: the job's process too
        assert [w.gone_within(WAIT_S) for w in watches] == [True, True, True]
    finally:
        main.kill()
        main.wait(timeout=WAIT_S)
        main.close_pipes()


def _main(tmp_path: Path, kind: str) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, "-c", MAIN, PARENT, kind], stdout=subprocess.PIPE, cwd=tmp_path
    )


def _ticks_after(folder: Path) -> None:
    """Wait until the grandchild adds a line to `ticks` (PARENT): it still runs now."""
    ticks = folder / "ticks"
    before = ticks.stat().st_size if ticks.exists() else 0
    deadline = time.monotonic() + WAIT_S
    while not ticks.exists() or ticks.stat().st_size <= before:
        assert time.monotonic() < deadline, "the grandchild stopped"
        time.sleep(0.05)


def _said(main: subprocess.Popen[bytes]) -> list[str]:
    """What the stand-in for main printed: the process's pid, its job object's name ("-" for
    none), whether it ends with main anyway (0 or 1), then the real Python's pid and its
    child's."""
    assert main.stdout is not None
    return main.stdout.readline().decode().split()
