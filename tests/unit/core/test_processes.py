"""A process named by its pid and start time (`toft.core.processes`): whether it still runs,
gone, or can't be told (unknown is never gone), and ending it with what it started."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from toft.core import processes
from toft.core.processes import Liveness, ProcessIdentity

SLEEP = [sys.executable, "-c", "import time; time.sleep(120)"]


def named(pid: int) -> ProcessIdentity:
    started = processes.started_at(pid)
    assert started is not None
    return ProcessIdentity(pid, started)


@pytest.fixture
def sleeper(process_watch):
    proc = subprocess.Popen(SLEEP)
    watch = process_watch(proc.pid)
    yield proc, watch
    proc.kill()
    proc.wait(60)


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
    """macOS' `ps` says it in local time: a laptop that travels, or the end of summer time,
    must not make every process look like another."""
    before = processes.started_at(os.getpid())
    for zone in ("Asia/Tokyo", "America/Lima"):
        monkeypatch.setenv("TZ", zone)
        assert processes.started_at(os.getpid()) == before


def test_this_process_s_start_is_looked_up_once(monkeypatch):
    """Each run keeps it, and macOS starts `ps` to tell it. What couldn't be told is asked
    again."""
    monkeypatch.setattr(os, "getpid", lambda: 4_000_000_001)  # one not looked up before
    looked_up: list[int] = []

    def unknown_once(pid: int) -> str:
        looked_up.append(pid)
        if len(looked_up) == 1:
            raise processes.StartUnknown("ps was too slow")
        return "a start"

    monkeypatch.setattr(processes, "started_at", unknown_once)
    assert [processes.own_start() for _ in range(3)] == ["", "a start", "a start"]
    assert looked_up == [os.getpid()] * 2


def test_a_process_that_is_gone_is_told_without_starting_another(monkeypatch):
    """Run history asks of every process that left a run behind, and macOS' `ps` is a process
    each time."""
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait(60)

    def refused(*args: object, **kwargs: object) -> None:
        raise AssertionError("started a process to look")

    monkeypatch.setattr(subprocess, "run", refused)
    assert processes.started_at(gone.pid) is None
    assert processes.started_at(2**40) is None  # no pid of any process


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
