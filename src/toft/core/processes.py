"""Which process is which, from any process and after a restart: a process named by its pid
and the time it started (a pid is reused once its process is gone), and on Windows by the name
of the job object it runs in.

- `started_at(pid)`: when the running process `pid` started, as text this OS gives the same
  way every time (Windows: its creation time in 100 ns ticks; Linux: its start in clock ticks
  since boot, from `/proc`; macOS: `ps`'s start time). None when no process runs with that
  pid, one that has ended but is not reaped yet (a zombie) included.
- `alive(identity)`: whether that same process still runs.
- `end(identity)`: end it and everything it started. Windows: its job, opened by name (a
  job's name lasts while anything holds it: the worker holds a handle to its own job,
  `storage.procs`), else the process alone; POSIX: its process group when it leads one (a
  runtime's worker does: `storage.procs` starts it in a session of its own), else the process.
  Nothing is ended unless the process that runs with the pid is the one named.

A job's worker is named this way in its grant record (the `sessions` catalog), so any
session, or the CLI, can tell whether it still runs and cancel it.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
from dataclasses import dataclass

_PS_S = 10.0  # the longest `ps` may take to say when a process started (macOS)


@dataclass(frozen=True)
class ProcessIdentity:
    """A process as another process finds it again: its `pid`, the time it `started`
    (`started_at`; empty when it was not known), and on Windows the name of its `job` object."""

    pid: int
    started: str
    job: str | None = None

    def __str__(self) -> str:
        return f"process {self.pid}"


def identify(pid: int, job: str | None = None) -> ProcessIdentity | None:
    """The identity of the running process `pid` (in job `job`), or None when none runs."""
    started = started_at(pid)
    return None if started is None else ProcessIdentity(pid, started, job)


def started_at(pid: int) -> str | None:
    """When the running process `pid` started (see the module's docstring), or None."""
    if pid <= 0:
        return None
    if sys.platform == "win32":
        return _windows_started(pid)
    if sys.platform.startswith("linux"):
        return _linux_started(pid)
    return _ps_started(pid)


def alive(identity: ProcessIdentity) -> bool:
    """Whether the process `identity` names still runs: a process runs with its pid, and
    started when it did. One whose start time was not known counts as gone."""
    return bool(identity.started) and started_at(identity.pid) == identity.started


def end(identity: ProcessIdentity) -> bool:
    """End the process `identity` names and what it started; whether anything was ended."""
    if sys.platform == "win32":
        if identity.job and _end_job(identity.job):
            return True
        return alive(identity) and _windows_terminate(identity.pid)
    if not alive(identity):
        return False
    with contextlib.suppress(ProcessLookupError, PermissionError):
        if os.getpgid(identity.pid) == identity.pid:
            os.killpg(identity.pid, signal.SIGKILL)
        else:
            os.kill(identity.pid, signal.SIGKILL)
        return True
    return False


# -- POSIX ------------------------------------------------------------------------------------


def _linux_started(pid: int) -> str | None:
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            stat = f.read()
    except OSError:
        return None
    # the name, in parentheses, may hold anything: the fields after its last ")" are plain
    fields = stat[stat.rfind(")") + 2 :].split()
    if len(fields) < 20 or fields[0] in ("Z", "X"):  # ended: a zombie, or dead
        return None
    return fields[19]  # starttime, field 22 of proc(5)


def _ps_started(pid: int) -> str | None:
    try:
        done = subprocess.run(
            ["ps", "-o", "stat=", "-o", "lstart=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=_PS_S,
            env={**os.environ, "LC_ALL": "C"},
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    state, _, started = done.stdout.strip().partition(" ")
    if done.returncode != 0 or not state or state.startswith("Z"):
        return None
    return " ".join(started.split()) or None


# -- Windows ----------------------------------------------------------------------------------

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _QUERY = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
    _TERMINATE = 0x0001  # PROCESS_TERMINATE
    _JOB_ACCESS = 0x0004 | 0x0008  # JOB_OBJECT_QUERY | JOB_OBJECT_TERMINATE
    _STILL_ACTIVE = 259

    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    _k32.GetProcessTimes.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4)
    _k32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _k32.OpenJobObjectW.restype = wintypes.HANDLE
    _k32.OpenJobObjectW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    _k32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)

    def _windows_started(pid: int) -> str | None:
        handle = _k32.OpenProcess(_QUERY, False, pid)
        if not handle:
            return None
        try:
            code = wintypes.DWORD()
            if not _k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return None
            if code.value != _STILL_ACTIVE:  # ended, though a handle keeps it known
                return None
            times = [wintypes.FILETIME() for _ in range(4)]
            if not _k32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                return None
            created = times[0]
            return str((created.dwHighDateTime << 32) | created.dwLowDateTime)
        finally:
            _k32.CloseHandle(handle)

    def _end_job(name: str) -> bool:
        """End every process in the job named `name`; False when there is no such job."""
        job = _k32.OpenJobObjectW(_JOB_ACCESS, False, name)
        if not job:
            return False
        try:
            return bool(_k32.TerminateJobObject(job, 1))
        finally:
            _k32.CloseHandle(job)

    def _windows_terminate(pid: int) -> bool:
        handle = _k32.OpenProcess(_TERMINATE, False, pid)
        if not handle:
            return False
        try:
            return bool(_k32.TerminateProcess(handle, 1))
        finally:
            _k32.CloseHandle(handle)
