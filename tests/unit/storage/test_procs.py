"""`procs.start`: a runtime's process, which main can stop with everything it started, and
which ends when main does (Windows: its job object kills on close).

These start real processes: `sys.executable`, which in this repository's venv is the
Windows venv launcher, so they check that `kill()` reaches the real Python behind it."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from toft.storage import procs

WAIT_S = 60  # how long a test waits on a real process before it fails

# prints its own pid and a grandchild's, then waits to be killed
PARENT = (
    "import subprocess, sys, time\n"
    "child = subprocess.Popen([sys.executable, '-I', '-c', "
    "'import os, time; print(os.getpid(), flush=True); time.sleep(600)'], stdout=subprocess.PIPE)\n"
    "import os\n"
    "print(os.getpid(), child.stdout.readline().decode().strip(), flush=True)\n"
    "time.sleep(600)\n"
)

# a stand-in for main: starts PARENT as a runtime's process, prints what it printed, and
# waits to be killed without warning (it never stops what it started)
MAIN = (
    "import os, sys, time\n"
    "from pathlib import Path\n"
    "from toft.storage import procs\n"
    "proc = procs.start([sys.executable, '-I', '-c', sys.argv[1]], cwd=Path.cwd(), "
    "env=dict(os.environ))\n"
    "print(proc.pid, proc.stdout.readline().decode().strip(), flush=True)\n"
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
    else:
        assert options == {"start_new_session": True}  # its own session and process group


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
def test_when_main_is_killed_its_runtime_process_ends_with_what_it_started(tmp_path, process_watch):
    """Main dies without warning (killed, or the machine's kernel ends it): the job's handle
    closes with it, and the job kills what it held, the real Python and its child too."""
    main = subprocess.Popen(
        [sys.executable, "-c", MAIN, PARENT], stdout=subprocess.PIPE, cwd=tmp_path
    )
    try:
        assert main.stdout is not None
        launcher, real, grandchild = (int(p) for p in main.stdout.readline().split())
        watches = [process_watch(launcher), process_watch(real), process_watch(grandchild)]
        main.kill()
        main.wait(timeout=WAIT_S)
        assert [w.gone_within(WAIT_S) for w in watches] == [True, True, True]
    finally:
        main.kill()
        main.wait(timeout=WAIT_S)
