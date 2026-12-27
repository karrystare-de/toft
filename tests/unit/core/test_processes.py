"""A process named by its pid and start time (`toft.core.processes`): whether it still runs,
gone, or can't be told (unknown is never gone), and ending it with what it started."""

from __future__ import annotations

import ctypes
import errno
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable

import pytest

from toft.core import processes
from toft.core.processes import Liveness, ProcessIdentity

SLEEP = [sys.executable, "-c", "import time; print('up', flush=True); time.sleep(120)"]


def named(pid: int) -> ProcessIdentity:
    started = processes.started_at(pid)
    assert started is not None
    return ProcessIdentity(pid, started)


@pytest.fixture
def sleeper(process_watch):
    proc = subprocess.Popen(SLEEP, stdout=subprocess.PIPE)
    watch = process_watch(proc.pid)
    yield proc, watch
    proc.kill()
    proc.communicate(timeout=60)


def test_a_process_runs_until_it_ends_then_is_gone(sleeper):
    proc, watch = sleeper
    identity = named(proc.pid)
    assert processes.liveness(identity) is Liveness.RUNNING
    proc.kill()
    proc.wait(60)
    assert watch.gone_within(60)
    assert processes.liveness(identity) is Liveness.GONE


def test_another_start_time_with_the_same_pid_is_another_process(sleeper):
    proc, _ = sleeper
    identity = named(proc.pid)
    other = ProcessIdentity(proc.pid, identity.started + "1")
    assert processes.liveness(other) is Liveness.GONE
    assert not processes.end(other)  # never the process that now has its pid
    assert proc.poll() is None


def test_a_start_is_told_the_same_wherever_the_clock_is_set(monkeypatch):
    """macOS keeps the time of day: a laptop that travels, or the end of summer time, must not
    make every process look like another."""
    set_clock = getattr(time, "tzset", lambda: None)  # not on Windows
    before = processes.started_at(os.getpid())
    try:
        for zone in ("Asia/Tokyo", "America/Lima"):
            with monkeypatch.context() as there:
                there.setenv("TZ", zone)
                set_clock()
                assert processes.started_at(os.getpid()) == before
    finally:
        set_clock()  # back to this computer's own


def test_this_process_s_start_is_looked_up_once(monkeypatch):
    """Each run keeps it. What couldn't be told is asked again."""
    monkeypatch.setattr(os, "getpid", lambda: 4_000_000_001)  # one not looked up before
    looked_up: list[int] = []

    def unknown_once(pid: int) -> str:
        looked_up.append(pid)
        if len(looked_up) == 1:
            raise processes.StartUnknown("refused just then")
        return "a start"

    monkeypatch.setattr(processes, "started_at", unknown_once)
    assert [processes.own_start() for _ in range(3)] == ["", "a start", "a start"]
    assert looked_up == [os.getpid()] * 2


def test_a_process_is_looked_up_without_starting_another(sleeper, monkeypatch):
    """Run history asks of every process that left a run behind, a call of every job that runs:
    macOS started `ps` for each."""
    proc, _ = sleeper
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait(60)

    def refused(*args: object, **kwargs: object) -> None:
        raise AssertionError("started a process to look")

    monkeypatch.setattr(subprocess, "Popen", refused)
    monkeypatch.setattr(os, "system", refused)
    assert processes.liveness(named(proc.pid)) is Liveness.RUNNING
    assert processes.started_at(gone.pid) is None
    assert processes.started_at(2**40) is None  # no pid of any process
    if sys.platform != "win32":
        assert named(proc.pid) in processes.started_by(os.getpid())


def test_no_process_runs_with_no_pid():
    assert processes.started_at(-1) is None and processes.started_at(0) is None
    assert processes.liveness(ProcessIdentity(-1, "a start")) is Liveness.GONE


def test_a_start_that_was_not_known_is_unknown_never_gone():
    """An identity recorded with no start time, while a process runs with its pid: it may be
    the one named, so it is neither collected nor ended."""
    me = ProcessIdentity(os.getpid(), "")
    assert processes.liveness(me) is Liveness.UNKNOWN
    assert not processes.end(me)  # this process still runs: it was never signalled
    assert processes.start_or_empty(os.getpid()) == named(os.getpid()).started


@pytest.mark.skipif(sys.platform != "win32", reason="Windows: OpenProcess refused")
def test_a_process_this_one_may_not_open_is_unknown_never_gone(sleeper, monkeypatch):
    """A process Windows refuses to open (a service's, whose access list lets nobody query
    it): its start can't be told, so it is unknown, never gone, and nothing of it is ended.
    Windows refuses it here, not by an access list: an elevated admin (a CI runner) opens a
    process whatever its access list says."""
    proc, _ = sleeper
    identity = named(proc.pid)
    refusing = _Refusing(proc.pid, processes.kernel32())
    monkeypatch.setattr(processes, "kernel32", lambda: refusing)
    with pytest.raises(processes.StartUnknown, match="Windows error 5"):
        processes.started_at(proc.pid)
    assert processes.liveness(identity) is Liveness.UNKNOWN
    assert processes.start_or_empty(proc.pid) == ""
    assert not processes.end(identity) and proc.poll() is None


class _Refusing:
    """kernel32, whose OpenProcess of process `pid` is refused: ERROR_ACCESS_DENIED."""

    def __init__(self, pid: int, real: object) -> None:
        self._pid = pid
        self._real = real

    def OpenProcess(self, access: int, inherit: bool, pid: int) -> int:  # noqa: N802
        if pid != self._pid:
            return self._real.OpenProcess(access, inherit, pid)
        import ctypes

        ctypes.set_last_error(5)  # ERROR_ACCESS_DENIED
        return 0

    def __getattr__(self, name: str) -> object:
        return getattr(self._real, name)


def test_end_ends_a_process_with_no_job_object_or_group_of_its_own(sleeper):
    """Windows: TerminateProcess, as it names no job object; POSIX: the process alone, as it
    leads no process group (os.kill, not killpg, which would reach this test's group)."""
    proc, watch = sleeper
    identity = named(proc.pid)
    assert processes.end(identity)
    proc.wait(60)  # reaped: POSIX keeps a child it killed as a zombie until then
    assert watch.gone_within(60)
    assert processes.liveness(identity) is Liveness.GONE
    assert not processes.end(identity)  # gone: nothing more to end


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' bindings")
def test_kernel32_is_declared_once():
    assert processes.kernel32() is processes.kernel32()
    assert processes.kernel32().OpenProcess.argtypes is not None


@pytest.mark.skipif(sys.platform == "win32", reason="a job object holds them on Windows")
def test_what_a_process_started_is_told_with_what_that_started():
    sleeps = "import time; print('up', flush=True); time.sleep(60)"
    starts = "import subprocess, sys; subprocess.call([sys.executable, '-c', sys.argv[1]])"
    argv = [sys.executable, "-c", starts.replace("sys.argv[1]", "*sys.argv[1:]"), starts, sleeps]
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE)
    try:
        assert proc.stdout is not None and proc.stdout.readline() == b"up\n"
        child, grandchild = processes.started_by(proc.pid)
        assert [processes.liveness(one) for one in (child, grandchild)] == [Liveness.RUNNING] * 2
        assert processes.started_by(child.pid) == [grandchild]
        assert processes.started_by(grandchild.pid) == []
        assert processes.end(grandchild)  # then each that waits for it ends too
        assert proc.wait(30) == 0
        assert processes.started_by(proc.pid) == []
    finally:
        proc.kill()
        proc.wait()
        proc.stdout.close()


# -- macOS: the kernel's table of processes, held to what `ps` says --------------------------------

on_macos = pytest.mark.skipif(sys.platform != "darwin", reason="macOS' table of processes")


def by_ps(pid: int) -> tuple[str, str]:
    """The state and the start of process `pid` as an older toft asked for them and kept them; both
    are empty for one that `ps` does not know."""
    done = subprocess.run(
        ["ps", "-o", "stat=", "-o", "lstart=", "-p", str(pid)],
        capture_output=True,
        text=True,
        env={**os.environ, "LC_ALL": "C", "TZ": "UTC"},
        check=False,
    )
    state, _, started = done.stdout.strip().partition(" ")
    return state, " ".join(started.split())


def stop(proc: subprocess.Popen[bytes]) -> None:
    """Stop a process that is up: macOS lost one in a hundred of the signals that were sent as soon
    as `Popen` was back, while the program was still being started, and none after that."""
    assert proc.stdout is not None and proc.stdout.readline() == b"up\n"
    proc.send_signal(signal.SIGSTOP)
    by = time.monotonic() + 30
    while not (state := by_ps(proc.pid)[0]).startswith("T"):
        assert state and time.monotonic() < by, f"it stops, and does not end: ps says {state!r}"
        time.sleep(0.01)


@on_macos
@pytest.mark.parametrize("which", ["this", "a child", "a stopped child", "another user's"])
def test_a_start_is_the_one_ps_says(sleeper, which):
    """So a job that an older toft started, which kept what `ps` said, is still known as running."""
    proc, _ = sleeper
    pid = {"this": os.getpid(), "another user's": 1}.get(which, proc.pid)
    if which == "a stopped child":
        stop(proc)
    if which == "another user's":
        with pytest.raises(PermissionError):
            os.kill(pid, 0)
    state, started = by_ps(pid)
    assert state and started
    assert processes.started_at(pid) == started
    assert processes.liveness(ProcessIdentity(pid, started)) is Liveness.RUNNING


@on_macos
def test_a_process_that_ended_is_gone_before_and_after_it_is_reaped():
    proc = subprocess.Popen(SLEEP)
    identity = named(proc.pid)
    proc.kill()
    while not (state := by_ps(proc.pid)[0]).startswith("Z"):
        assert state, "this test alone reaps it"
        time.sleep(0.01)
    os.kill(proc.pid, 0)  # its pid is still its own
    assert processes.started_at(proc.pid) is None
    assert processes.liveness(identity) is Liveness.GONE
    assert proc.pid not in [one.pid for one in processes.started_by(os.getpid())]
    proc.wait(60)
    assert by_ps(proc.pid) == ("", "")
    assert processes.liveness(identity) is Liveness.GONE


@on_macos
@pytest.mark.parametrize("room", [1, None], ids=["too little room at first", "as it is"])
def test_each_process_has_the_parent_ps_says(monkeypatch, room):
    """Those that ran before and after are held to it: others come and go."""

    def pairs_by_ps() -> set[tuple[int, int]]:
        argv = ["ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "stat="]
        listed = subprocess.run(argv, capture_output=True, text=True, check=True)
        rows = [line.split() for line in listed.stdout.splitlines()]
        return {(int(pid), int(parent)) for pid, parent, state in rows if state[0] != "Z"}

    if room is not None:
        monkeypatch.setattr(processes, "_ROOM", room)
    before = pairs_by_ps()
    told = set(processes._macos_parents())
    stayed = before & pairs_by_ps()
    assert (os.getpid(), os.getppid()) in stayed and len(stayed) > 20
    assert stayed <= told


def answering(row: bytes = b"", refused: int = 0) -> Callable[[], Callable[..., int]]:
    """`processes._sysctl` of a system that tells of each process what `row` holds, or refuses with
    the error `refused`."""

    def call(name: object, length: int, rows: object, size: object, *_: object) -> int:
        if refused:
            ctypes.set_errno(refused)
            return -1
        ctypes.memmove(rows, row, len(row))
        ctypes.cast(size, ctypes.POINTER(ctypes.c_size_t))[0] = len(row)
        return 0

    return lambda: call


@on_macos
@pytest.mark.parametrize("why", ["refused", "a row of another size", "another's row", "no row"])
def test_a_process_the_kernel_says_nothing_of_is_unknown_never_gone(sleeper, monkeypatch, why):
    """A sandbox may keep the table from a program, and a later macOS may lay it out in another
    way. A process that is gone is still told, by its pid."""
    proc, _ = sleeper
    identity = named(proc.pid)
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait(60)
    other = processes._ROW.pack(1_764_998_103, 2, proc.pid + 1, 1)
    said = {
        "refused": answering(refused=errno.EPERM),
        "a row of another size": answering(other[:-4]),
        "another's row": answering(other),
        "no row": answering(),
    }
    monkeypatch.setattr(processes, "_sysctl", said[why])
    with pytest.raises(processes.StartUnknown, match=f"process {proc.pid}: sysctl"):
        processes.started_at(proc.pid)
    assert processes.liveness(identity) is Liveness.UNKNOWN
    assert processes.start_or_empty(proc.pid) == ""
    assert not processes.end(identity) and proc.poll() is None
    assert processes.started_at(gone.pid) is None
    if why != "another's row":
        assert processes.started_by(os.getpid()) == []


@on_macos
def test_a_start_on_a_day_of_one_digit_has_one_blank_as_an_older_toft_kept_it(monkeypatch):
    row = processes._ROW.pack(1_764_998_103, 2, os.getpid(), 1)
    monkeypatch.setattr(processes, "_sysctl", answering(row))
    assert processes.started_at(os.getpid()) == "Sat Dec 6 05:15:03 2025"
