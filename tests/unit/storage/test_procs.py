"""`procs.start`: a runtime's process, which main can stop with everything it started. A
job's (`outlive_main=True`) outlives main and can be ended from any process by its identity
(`toft.core.processes`); a cursor's ends when main does (Windows: only main holds its job
object, which ends what is in it once nobody holds it).

These start real processes: `sys.executable`, which in this repository's venv is the
Windows venv launcher, so they check that `kill()` reaches the real Python behind it."""

from __future__ import annotations

import ctypes
import gc
import itertools
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from toft.core import processes
from toft.core.errors import HandlerError
from toft.core.interrupts import finishes, interruptible
from toft.dispatch import running
from toft.storage import procs, projects
from toft.testing import ctrl_c_at

from ..conftest import started_by

if sys.platform == "win32":
    import msvcrt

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

# as PARENT, but it ends by itself once main's end of its stdin is gone, and its child stays
LEAVER = PARENT.replace("time.sleep(600)", "sys.stdin.read()")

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


def _start(code: str, tmp_path: Path, *args: str) -> procs.RuntimeProcess:
    argv = [sys.executable, "-I", "-c", code, *args]
    return procs.start(argv, cwd=tmp_path, env=dict(os.environ))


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


# -- a start that Windows refuses part way, and what it leaves ---------------------------------

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows job objects")


def _refused(monkeypatch, call: str, error: int = 5) -> None:
    """Windows refuses kernel32's `call` with `error`."""

    def refuse(*args: object) -> int:
        ctypes.set_last_error(error)
        return 0

    monkeypatch.setattr(processes.kernel32(), call, refuse)


def _handles() -> int:
    """How many handles this process has open."""
    gc.collect()  # a process's own close as it is collected
    count = ctypes.c_uint32()
    k32 = ctypes.WinDLL("kernel32")
    assert k32.GetProcessHandleCount(ctypes.c_void_p(-1), ctypes.byref(count))  # -1: this one
    return count.value


def _keeps_no_handle(work: Callable[[], None]) -> None:
    """`work` lets go of every handle it opens. The test run's own threads open a few meanwhile,
    so the count may grow: by fewer than one each time."""
    work()  # what the first use of it loads stays
    before = _handles()
    for _ in range(5):
        work()
    assert _handles() < before + 5


@windows
@pytest.mark.parametrize(
    ("call", "outlive_main"),
    [
        ("CreateJobObjectW", False),
        ("SetInformationJobObject", False),
        ("InitializeProcThreadAttributeList", False),
        ("UpdateProcThreadAttribute", False),
        ("CreateProcessW", False),
        ("CreateProcessW", True),
        ("DuplicateHandle", True),  # only a job's process holds a handle to its job
    ],
)
def test_a_start_windows_refuses_is_an_oserror_and_leaves_nothing(
    call, outlive_main, tmp_path, monkeypatch, process_watch
):
    def refused() -> None:
        with pytest.raises(OSError) as caught:
            procs.start(
                [sys.executable, "-I", "-c", "import time; time.sleep(600)"],
                cwd=tmp_path,
                env=dict(os.environ),
                outlive_main=outlive_main,
            )
        assert caught.value.winerror == 1455

    others = set(started_by(os.getpid()))  # an earlier test's may still end
    _refused(monkeypatch, call, 1455)  # ERROR_COMMITMENT_LIMIT: no memory left
    _keeps_no_handle(refused)
    assert set(started_by(os.getpid())) <= others  # one that had started was ended, and is gone


@windows
def test_a_ctrl_c_just_as_windows_starts_it_leaves_nothing_though_the_error_is_kept(
    tmp_path, monkeypatch, process_watch
):
    """A notebook keeps the last error, and with it all that was at hand when it was raised:
    the process's job object is let go by the start itself, not once Python forgets it."""

    def then_ctrl_c(*args: Any) -> int:
        assert create(*args)
        started.append(process_watch(args[-1]._obj.dwProcessId))
        raise KeyboardInterrupt

    kernel32, started = processes.kernel32(), []
    create = kernel32.CreateProcessW
    monkeypatch.setattr(kernel32, "CreateProcessW", then_ctrl_c)
    with pytest.raises(KeyboardInterrupt) as kept:
        _start("import time; time.sleep(600)", tmp_path)
    (watch,) = started
    assert watch.gone_within(WAIT_S)
    assert kept.value.__traceback__ is not None  # held to here


@windows
def test_a_python_that_creates_processes_another_way_is_refused_before_it_makes_one(
    tmp_path, monkeypatch
):
    """`procs` takes the place of a private method of `subprocess.Popen`. Should a later Python
    call it with other arguments, or not have it, no process may run outside its job, or with
    the wrong pipes: every start is refused, and says which Python it is."""

    def later(self, args, executable, new_argument, *others) -> None:
        raise AssertionError("not to be reached")

    others = set(started_by(os.getpid()))
    popen = procs.RuntimeProcess.__base__
    monkeypatch.setattr(popen, "_execute_child", later)
    with pytest.raises(HandlerError) as caught:
        _start("pass", tmp_path)
    e = caught.value
    assert e.code == "PYTHON_NOT_SUPPORTED" and platform.python_version() in e.message
    assert "Python 3.12" in (e.hint or "")
    monkeypatch.delattr(popen, "_execute_child")
    with pytest.raises(HandlerError, match="creates processes"):
        _start("pass", tmp_path)
    assert set(started_by(os.getpid())) <= others


@windows
def test_starts_leave_no_handle_open(tmp_path):
    def started(outlive_main: bool) -> None:
        proc = procs.start(
            [sys.executable, "-I", "-c", "pass"],
            cwd=tmp_path,
            env=dict(os.environ),
            outlive_main=outlive_main,
        )
        assert proc.wait(timeout=WAIT_S) == 0
        proc.close_pipes()

    _keeps_no_handle(lambda: started(True))
    _keeps_no_handle(lambda: started(False))


@windows
def test_a_job_that_ended_before_it_could_hold_its_job_still_says_how(tmp_path, monkeypatch):
    """Windows gives a process that has ended no handle: its exit code tells what happened, and
    the start is no failure."""

    def ended(*args: object) -> int:
        main_waits.append(kernel32.WaitForSingleObject(args[2], WAIT_S * 1000))
        return duplicate(*args)

    kernel32, main_waits = processes.kernel32(), []
    duplicate = kernel32.DuplicateHandle
    monkeypatch.setattr(kernel32, "DuplicateHandle", ended)
    argv = [sys.executable, "-I", "-c", "import sys; sys.exit(7)"]
    proc = procs.start(argv, cwd=tmp_path, env=dict(os.environ), outlive_main=True)
    assert main_waits == [0] and proc.wait(timeout=WAIT_S) == 7
    proc.close_pipes()


@windows
def test_a_process_gets_its_variables_and_its_folder_as_they_are(tmp_path):
    """Windows reads them as UTF-16 in one block, a name once whatever its case: so does the
    start, as Python's own does."""
    folder = tmp_path / "ünï 𝒳"
    folder.mkdir()
    code = (
        "import json, os; "
        "print(json.dumps([os.getcwd(), {k: v for k, v in os.environ.items() if 'T110' in k}]))"
    )
    env = {**os.environ, "T110_Z": "ø 𝒳 =;", "t110_A": "", "T110_a": "twice", "PYTHONUTF8": "1"}
    proc = procs.start([sys.executable, "-c", code], cwd=folder, env=env)
    out, _ = proc.communicate(timeout=WAIT_S)
    assert json.loads(out) == [str(folder), {"T110_Z": "ø 𝒳 =;", "T110_A": "twice"}]


@windows
@pytest.mark.parametrize(
    "env", [{"A\0B": "5ecret"}, {"A": "5ecret\0"}, {"A=B": "5ecret"}, {"": "1"}]
)
def test_a_variable_windows_can_not_hold_is_refused_unrepeated(env, tmp_path):
    with pytest.raises(ValueError) as caught:
        procs.start([sys.executable, "-c", "pass"], cwd=tmp_path, env={**os.environ, **env})
    assert "5ecret" not in str(caught.value)


@windows
@pytest.mark.parametrize("where", ["an argument", "the folder"])
def test_text_windows_would_read_a_part_of_is_refused_unrepeated(where, tmp_path):
    """Windows reads up to a NUL: the program would get half its arguments, or start in
    another folder than the one named."""
    argument, folder = ("5ecret\0rest", "") if where == "an argument" else ("", "\0-5ecret")
    argv = [sys.executable, "-I", "-c", "pass", argument]
    with pytest.raises(ValueError, match="null character") as caught:
        procs.start(argv, cwd=Path(f"{tmp_path}{folder}"), env=dict(os.environ))
    assert "5ecret" not in str(caught.value)


@windows
def test_only_its_pipes_are_inherited(tmp_path):
    """A handle main made inheritable for another process is not this one's too. That has files of
    its own open, one of which may have the same number: so it says which file it finds there."""
    with (tmp_path / "other").open("wb") as other:
        handle = msvcrt.get_osfhandle(other.fileno())
        os.set_handle_inheritable(handle, True)
        code = (
            "import msvcrt, os, sys\n"
            "try:\n"
            "    print(os.fstat(msvcrt.open_osfhandle(int(sys.argv[1]), os.O_RDONLY)).st_ino)\n"
            "except OSError:\n"
            "    print('none')\n"
        )
        proc = _start(code, tmp_path, str(handle))
        out, _ = proc.communicate(timeout=WAIT_S)
        assert out.decode().strip() not in ("", str(os.fstat(other.fileno()).st_ino))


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


@windows
def test_what_a_jobs_process_leaves_running_ends_with_it_though_main_is_gone(
    tmp_path, process_watch
):
    """As it does while main lives, which kills the job as each call ends: whether main died
    meanwhile makes no difference to what a call leaves."""
    main = _main(tmp_path, "job", LEAVER)
    try:
        launcher, _, ends_with_main, real, grandchild = _said(main)
        assert ends_with_main == "0"
        watches = [process_watch(int(p)) for p in (launcher, real, grandchild)]
    finally:
        main.kill()  # the process ends by itself then, with nobody to kill its job
        main.wait(timeout=WAIT_S)
    assert [w.gone_within(WAIT_S) for w in watches] == [True, True, True]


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


# A stand-in for main that halts at one step of a start: it starts a real worker (a job's when
# argv[1] is "job", else a cursor's) with a trace on, and at step argv[2], counted from the
# worker's creation, it says where it is and goes no further. A step is a line of storage's code,
# or of Python's own that creates a process. Past the last one it says "done" and how many there
# were. What it says begins with its pid (a venv's Python on Windows is a launcher's child).
HALTS = """
import os, sys, time
from pathlib import Path
from toft.dispatch.channel import worker_argv
from toft.storage import procs
job, at, steps = sys.argv[1] == 'job', int(sys.argv[2]), None
def said(*words):
    print(os.getpid(), *words, flush=True)
    time.sleep(600)
def step(frame, event, arg):
    global steps
    if event == 'line' and steps is not None:
        steps += 1
        if steps == at:
            said('at', Path(frame.f_code.co_filename).name, frame.f_lineno)
    return step
def traced(frame, event, arg):
    ours = Path(frame.f_code.co_filename).parent.name == 'storage'
    return step if ours or frame.f_code.co_name == '_execute_child' else None
def created(event, args):
    global steps
    if event == 'subprocess.Popen':
        steps = 0
sys.addaudithook(created)
sys.settrace(traced)
worker = procs.start(worker_argv(sys.executable), cwd=Path.cwd(), env=dict(os.environ),
                     log=Path('worker.log') if job else None, outlive_main=job)
sys.settrace(None)
said('done', steps)
"""


def _few_variables() -> dict[str, str]:
    """What a main and its worker need of this process's variables. On POSIX, Python copies each
    one in a loop, before there is a worker: with the 118 of a CI runner a start had 519 steps,
    and with these 59, over the same 48 lines."""
    needed = {"PATH", "HOME", "SYSTEMROOT", "USERPROFILE", "TEMP", "TMP", "TMPDIR"}
    return {
        name: value
        for name, value in os.environ.items()
        if name in needed or name.startswith(("TOFT_", "PYTHON"))
    }


def _killed_at(
    step: int, kind: str, folder: Path, process_watch
) -> tuple[list[str], bool, list[int]]:
    """Kill a main that halts at `step` of starting a worker of `kind`: what it said, whether
    it had a worker by then, and the processes it left that didn't end."""
    folder.mkdir()
    argv = [sys.executable, "-c", HALTS, kind, str(step)]
    main = subprocess.Popen(argv, stdout=subprocess.PIPE, cwd=folder, env=_few_variables())
    try:
        assert main.stdout is not None
        pid, *said = main.stdout.readline().decode().split()
        process_watch(int(pid))
        workers = [process_watch(worker) for worker in started_by(int(pid))]
        assert not any(w.gone_within(0) for w in workers)  # main is only slow: they wait
    finally:
        main.kill()
        main.wait(timeout=WAIT_S)
    return said, bool(workers), [w.pid for w in workers if not w.gone_within(WAIT_S)]


@pytest.mark.parametrize("kind", ["job", "cursor"])
def test_a_main_killed_at_any_step_of_a_start_leaves_no_process(kind, tmp_path, process_watch):
    """Killed without warning anywhere between its worker's creation and the ticket, main
    leaves nothing: Windows ends the worker with it, or the worker ends itself as no ticket
    comes. No later session has a process to look for."""
    (done, steps), worked, left = _killed_at(0, kind, tmp_path / "0", process_watch)
    assert (done, worked, left) == ("done", True, [])
    assert int(steps) < 100  # a loop is in them again: each step starts a Python, and most two
    with ThreadPoolExecutor(4) as pool:
        killed = list(
            pool.map(
                lambda at: _killed_at(at, kind, tmp_path / str(at), process_watch),
                range(1, int(steps) + 1),
            )
        )
    assert [said for said, _, left in killed if left] == []
    had = [worked for _, worked, _ in killed]
    assert had == sorted(had) and had.count(True) >= 5  # from its creation on, a worker was seen


def _main(tmp_path: Path, kind: str, code: str = PARENT) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, "-c", MAIN, code, kind], stdout=subprocess.PIPE, cwd=tmp_path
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


# -- a program of a project ------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows has job objects")
def test_a_program_runs_nothing_before_it_is_in_its_job(monkeypatch):
    """What it started before would be in no job, and outlive a cancel."""
    let_run = running.job_objects.run
    held: list[int] = []
    monkeypatch.setattr(running.job_objects, "run", held.append)
    process = running.Together().start([sys.executable, "-I", "-c", "pass"])
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(1)
        let_run(held[0])
        assert process.wait(WAIT_S) == 0
    finally:
        process.kill()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows has job objects")
def test_a_program_that_can_not_be_let_run_is_no_process_left(monkeypatch):
    started = []
    popen = subprocess.Popen

    def starts(*args: Any, **options: Any) -> Any:
        started.append(popen(*args, **options))
        return started[0]

    def refuses(process: int) -> None:
        raise OSError("Windows refused")

    monkeypatch.setattr(procs.subprocess, "Popen", starts)
    monkeypatch.setattr(running.job_objects, "run", refuses)
    with pytest.raises(OSError, match="refused"):
        running.Together().start([sys.executable, "-I", "-c", "pass"])
    assert started[0].wait(WAIT_S) != 0


# starts `LEFT` with the flags it is given, and ends at once
LEAVES = """
import subprocess, sys
flags = int(sys.argv[1])
nothing = subprocess.DEVNULL
subprocess.Popen([sys.executable, "-I", "-c", sys.argv[2], sys.argv[3]], stdin=nothing,
                 stdout=nothing, stderr=nothing, creationflags=flags)
"""
LEFT = """
import sys, time
from pathlib import Path
folder, until = Path(sys.argv[1]), time.monotonic() + 60
while not (folder / "asks").exists() and time.monotonic() < until:
    time.sleep(0.02)
(folder / "answer").write_text("here")
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows has job objects")
@pytest.mark.parametrize("flag", ["", "CREATE_BREAKAWAY_FROM_JOB"])
def test_what_a_program_leaves_running_goes_on_as_in_a_terminal(tmp_path, flag):
    """A server a task started, say; and one that asks to leave the job object may."""
    base = getattr(sys, "_base_executable", sys.executable)  # a venv's one has a job of its own
    flags = str(getattr(subprocess, flag) if flag else 0)
    program = running.Together()
    process = program.start([base, "-I", "-c", LEAVES, flags, LEFT, str(tmp_path)])
    assert process.wait(WAIT_S) == 0
    del program, process  # and the handle of its job object
    gc.collect()
    (tmp_path / "asks").touch()
    until = time.monotonic() + WAIT_S
    while not (tmp_path / "answer").exists():
        assert time.monotonic() < until, "it ended with the program"
        time.sleep(0.02)


# a stand-in for main: runs PARENT as a program of a project, says what it printed, and is gone
# without warning once it is told to be
RUNS = """
import os, signal, sys
from toft.dispatch import running
program = running.Together()
process = program.start([sys.executable, "-I", "-c", sys.argv[1]], stdout=-1)
print(process.stdout.readline().decode().strip(), flush=True)
sys.stdin.readline()
os.kill(os.getpid(), signal.SIGTERM)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows has job objects")
def test_a_program_ends_with_a_main_that_is_killed(tmp_path, process_watch):
    """A kernel that crashes, say. History says that its call was interrupted, and to run it again:
    the program must not still be at it, with no window to see it in."""
    main = subprocess.Popen(
        [sys.executable, "-c", RUNS, PARENT],
        cwd=tmp_path, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )  # fmt: skip
    try:
        assert main.stdout is not None
        watches = [process_watch(int(pid)) for pid in main.stdout.readline().split()]
        _ticks_after(tmp_path)
        assert [w.gone_within(0) for w in watches] == [False, False]
        main.communicate(b"now\n", timeout=WAIT_S)
        assert main.returncode != 0
        assert [w.gone_within(WAIT_S) for w in watches] == [True, True]
    finally:
        main.kill()


def test_a_program_that_was_to_end_before_it_started_ends():
    program = running.Together()
    program.end()
    process = program.start([sys.executable, "-I", "-c", "import time; time.sleep(600)"])
    try:
        assert process.wait(WAIT_S) != 0
    finally:
        process.kill()


def test_ctrl_c_wherever_it_comes_leaves_no_program(tmp_path):
    """On Windows one that is not let run yet waits for good, and holds its own .exe: a press came
    as `Popen` had made it, and toft had no hold of it."""
    python = getattr(sys, "_base_executable", sys.executable)  # one process, not a venv's two
    waits = [python, "-I", "-S", "-c", "print(1, flush=True); import time; time.sleep(600)"]
    before = set(started_by(os.getpid()))
    looked_at = {module.__file__ for module in (procs, running, projects, subprocess)}
    for step in itertools.count():
        steps, said = itertools.count(), []

        def at(steps=steps, said=said, step=step) -> bool:
            code = sys._getframe(3).f_code  # which has some 200 steps for the letters of a command
            if code.co_filename not in looked_at or code is subprocess.list2cmdline.__code__:
                return False
            return next(steps) == step or bool(said and not got.pressed)

        with ctrl_c_at(at, subprocess) as got:
            finishes(interruptible(projects.spawn))(  # as a call does it
                waits, cwd=tmp_path, env=dict(os.environ), show=said.append
            )
        assert got.stopped, got.pressed
        until = time.monotonic() + WAIT_S
        while left_over := set(started_by(os.getpid())) - before:
            assert time.monotonic() < until, (got.pressed, left_over)
            time.sleep(0.02)
        if said:
            break  # it runs by now, and there are no more steps to its start
    assert step > 20
