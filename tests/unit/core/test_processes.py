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


@pytest.mark.skipif(sys.platform != "win32", reason="Windows: System refuses to be opened")
def test_a_process_this_one_may_not_open_is_unknown():
    with pytest.raises(processes.StartUnknown):
        processes.started_at(4)  # System: access denied
    assert processes.liveness(ProcessIdentity(4, "any")) is Liveness.UNKNOWN
    assert processes.start_or_empty(4) == ""


def test_end_ends_a_process_with_no_job_object_or_group_of_its_own(sleeper):
    """Windows: TerminateProcess, as it names no job object; POSIX: the process alone, as it
    leads no process group (os.kill, not killpg, which would reach this test's group)."""
    proc, watch = sleeper
    identity = named(proc.pid)
    assert processes.end(identity)
    assert watch.gone_within(60)
    proc.wait(60)
    assert processes.liveness(identity) is Liveness.GONE
    assert not processes.end(identity)  # gone: nothing more to end


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' bindings")
def test_kernel32_is_declared_once():
    assert processes.kernel32() is processes.kernel32()
    assert processes.kernel32().OpenProcess.argtypes is not None
