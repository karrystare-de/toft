"""A process named by its pid and start time (`toft.core.processes`): whether it still runs,
gone, or can't be told (unknown is never gone), and ending it with what it started."""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
from collections.abc import Iterator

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


@pytest.mark.skipif(sys.platform != "win32", reason="Windows: a process's own access list")
def test_a_process_this_one_may_not_open_is_unknown_never_gone(sleeper):
    """A process whose access list lets nobody query it (as a service's may): its start
    can't be told, so it is unknown, never gone, and nothing of it is ended."""
    proc, _ = sleeper
    identity = named(proc.pid)
    _deny_everyone(proc.pid)
    with _without_debug_privilege():
        with pytest.raises(processes.StartUnknown):
            processes.started_at(proc.pid)
        assert processes.liveness(identity) is Liveness.UNKNOWN
        assert processes.start_or_empty(proc.pid) == ""
        assert not processes.end(identity) and proc.poll() is None


@contextlib.contextmanager
def _without_debug_privilege() -> Iterator[None]:
    """This thread, without the debug privilege an elevated admin (a CI runner) may hold
    enabled, which opens a process whatever its access list says: it impersonates a copy of
    this process's token with the privilege disabled, until the block ends."""
    import ctypes
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentThread.restype = wintypes.HANDLE

    class Privilege(ctypes.Structure):  # TOKEN_PRIVILEGES with one LUID_AND_ATTRIBUTES
        _fields_ = (("count", wintypes.DWORD), ("luid", ctypes.c_int64), ("attrs", wintypes.DWORD))

    assert advapi.ImpersonateSelf(2), ctypes.get_last_error()  # SecurityImpersonation
    try:
        token = wintypes.HANDLE()
        adjust_and_query = 0x0020 | 0x0008  # TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY
        thread = wintypes.HANDLE(k32.GetCurrentThread())
        assert advapi.OpenThreadToken(thread, adjust_and_query, True, ctypes.byref(token))
        try:
            luid = ctypes.c_int64()
            assert advapi.LookupPrivilegeValueW(None, "SeDebugPrivilege", ctypes.byref(luid))
            off = Privilege(1, luid.value, 0)  # attributes 0: disabled
            assert advapi.AdjustTokenPrivileges(token, False, ctypes.byref(off), 0, None, None)
            yield
        finally:
            k32.CloseHandle(token)
    finally:
        assert advapi.RevertToSelf()


def _deny_everyone(pid: int) -> None:
    """Give process `pid` an empty access list: only its owner may change it again."""
    import ctypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = processes.kernel32()
    handle = k32.OpenProcess(0x00040000, False, pid)  # WRITE_DAC
    assert handle, ctypes.get_last_error()
    try:
        empty = ctypes.create_string_buffer(64)
        assert advapi.InitializeAcl(empty, len(empty), 2)  # ACL_REVISION
        kernel_object, dacl_only = 6, 4  # SE_KERNEL_OBJECT, DACL_SECURITY_INFORMATION
        set_info = advapi.SetSecurityInfo
        set_info.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32, *[ctypes.c_void_p] * 4)
        assert set_info(handle, kernel_object, dacl_only, None, None, empty, None) == 0
    finally:
        k32.CloseHandle(handle)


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
