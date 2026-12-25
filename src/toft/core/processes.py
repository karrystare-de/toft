"""Which process is which, from any process and after a restart: a process named by its pid
and the time it started (a pid is reused once its process is gone), and on Windows by the name
of the job object it runs in.

- `started_at(pid)`: when the running process `pid` started, as text this OS gives the same
  way every time (Windows: its creation time in 100 ns ticks; Linux: its start in clock ticks
  since boot, from `/proc`; macOS: `ps`'s start time). None when no process runs with that
  pid, one that has ended but is not reaped yet (a zombie) included. StartUnknown when this
  process can't tell (access denied, `ps` too slow): unknown is never gone.
- `liveness(identity)`: whether that same process still runs (`RUNNING`), is gone (`GONE`),
  or can't be told (`UNKNOWN`: its start time was not known, or can't be read now).
- `end(identity)`: end it and everything it started. Windows: its job object, opened by name
  (a job object's name lasts while anything holds it: the worker holds a handle to its own,
  `storage.procs`), else the process alone; POSIX: its process group when it leads one (a
  runtime's worker does: `storage.procs` starts it in a session of its own), else the
  process (`kill_group`). Nothing is ended unless the process that runs with the pid is the
  one named.
- `started_by(pid)` (POSIX): what a process started and what that started, each by its
  identity, for one that ends them with it.
- `kernel32()` (Windows): toft's one set of kernel32 bindings, for this module,
  `storage.procs` and `storage.job_objects`.

A job's worker is named this way in its grant record (the `sessions` catalog), so any
session, or the CLI, can tell whether it still runs and cancel it; and a run's process in run
history, so a run that never ended is told from one that still runs.
"""

from __future__ import annotations

import contextlib
import functools
import os
import signal
import subprocess
import sys
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

CREATE_BREAKAWAY_FROM_JOB = 0x01000000  # Windows: not in the job object this process runs in
_PS_S = 10.0  # the longest `ps` may take to say when a process started (macOS)


class Liveness(StrEnum):
    """What can be told of a process named by its identity."""

    RUNNING = "running"
    GONE = "gone"
    UNKNOWN = "unknown"  # never counts as gone: nothing of it is ended or collected


class StartUnknown(OSError):
    """This process can't tell when a process started, or whether it runs."""


@dataclass(frozen=True)
class ProcessIdentity:
    """A process as another process finds it again: its `pid`, the time it `started`
    (`started_at`; empty when it was not known), and on Windows its `job_object`'s name."""

    pid: int
    started: str
    job_object: str | None = None


def started_at(pid: int) -> str | None:
    """When the running process `pid` started (see the module's docstring); None when none
    runs. StartUnknown when this process can't tell."""
    if pid <= 0:
        return None
    if sys.platform == "win32":
        return _windows_started(pid)
    if sys.platform.startswith("linux"):
        return _linux_started(pid)
    return _ps_started(pid)


def own_start() -> str:
    """`start_or_empty` of this process, for each run it starts: told once, as `ps` takes a
    while (macOS)."""
    try:
        return _start_of_this(os.getpid())
    except StartUnknown:  # asked again the next time
        return ""


@functools.cache  # by the pid: a forked child is a process of its own
def _start_of_this(pid: int) -> str:
    return started_at(pid) or ""


def start_or_empty(pid: int) -> str:
    """`started_at(pid)`, or "" when it is not known: the start of an identity whose
    liveness is then UNKNOWN while a process runs with the pid."""
    try:
        return started_at(pid) or ""
    except StartUnknown:
        return ""


def liveness(identity: ProcessIdentity) -> Liveness:
    """Whether the process `identity` names still runs: a process runs with its pid, and
    started when it did."""
    try:
        now = started_at(identity.pid)
    except StartUnknown:
        return Liveness.UNKNOWN
    if now is None:
        return Liveness.GONE
    if not identity.started:  # a process runs with the pid: it may be this one
        return Liveness.UNKNOWN
    return Liveness.RUNNING if now == identity.started else Liveness.GONE


def end(identity: ProcessIdentity) -> bool:
    """End the process `identity` names and what it started; whether anything was ended."""
    if sys.platform == "win32" and identity.job_object and _end_job(identity.job_object):
        return True
    if liveness(identity) is not Liveness.RUNNING:
        return False
    if sys.platform == "win32":
        return _windows_terminate(identity.pid)
    return kill_group(identity.pid)


def kill_group(pid: int) -> bool:
    """POSIX: kill process `pid` and its process group when it leads one, else the process
    alone; whether a signal was sent. The caller knows `pid` is still the process it means."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        if os.getpgid(pid) == pid:
            os.killpg(pid, signal.SIGKILL)
        else:
            os.kill(pid, signal.SIGKILL)
        return True
    return False


# -- POSIX ------------------------------------------------------------------------------------


def started_by(pid: int) -> list[ProcessIdentity]:
    """POSIX: the processes that `pid` started and that still run, then those they started.
    None for a process that can't be looked at, or whose own parent ended before."""
    children: dict[int, list[int]] = {}
    for one, parent in _linux_parents() if sys.platform.startswith("linux") else _ps_parents():
        children.setdefault(parent, []).append(one)
    found = [pid]
    for one in found:  # it grows meanwhile
        found += children.get(one, [])
    return [ProcessIdentity(one, start_or_empty(one)) for one in found[1:]]


def _linux_parents() -> list[tuple[int, int]]:
    """Each process that runs, with the one that started it."""
    pairs = []
    for name in os.listdir("/proc"):
        with contextlib.suppress(StartUnknown):
            if name.isdecimal() and (fields := _linux_stat(int(name))) is not None:
                pairs.append((int(name), int(fields[1])))  # ppid, field 4 of proc(5)
    return pairs


def _ps_parents() -> list[tuple[int, int]]:
    try:
        done = subprocess.run(
            ["ps", "-A", "-o", "pid=", "-o", "ppid="],
            capture_output=True,
            text=True,
            timeout=_PS_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [(int(one), int(parent)) for one, parent in map(str.split, done.stdout.splitlines())]


def _linux_stat(pid: int) -> list[str] | None:
    """The fields of `pid`'s stat from its state (field 3 of proc(5)) on; None once it ended."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            stat = f.read()
    except (FileNotFoundError, ProcessLookupError):
        return None
    except OSError as exc:  # denied, or /proc not readable: it may run
        raise StartUnknown(f"process {pid}: {type(exc).__name__}") from None
    # the name, in parentheses, may hold anything: the fields after its last ")" are plain
    fields = stat[stat.rfind(")") + 2 :].split()
    if len(fields) < 20:
        raise StartUnknown(f"process {pid}: its /proc stat can't be read")
    return None if fields[0] in ("Z", "X") else fields  # ended: a zombie, or dead


def _linux_started(pid: int) -> str | None:
    fields = _linux_stat(pid)
    return None if fields is None else fields[19]  # starttime, field 22 of proc(5)


def _ps_started(pid: int) -> str | None:
    try:
        os.kill(pid, 0)  # only looks: `ps` is a process each time, and most asked for are gone
    except (ProcessLookupError, OverflowError):
        return None
    except PermissionError:  # another user's
        pass
    try:
        done = subprocess.run(
            ["ps", "-o", "stat=", "-o", "lstart=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=_PS_S,
            env={**os.environ, "LC_ALL": "C", "TZ": "UTC"},  # the same text wherever it is read
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StartUnknown(f"process {pid}: ps: {type(exc).__name__}") from None
    state, _, started = done.stdout.strip().partition(" ")
    if not state or state.startswith("Z"):  # no such process (ps says nothing), or a zombie
        return None
    return " ".join(started.split()) or None


# -- Windows ----------------------------------------------------------------------------------

_QUERY = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
_TERMINATE = 0x0001  # PROCESS_TERMINATE
_JOB_ACCESS = 0x0004 | 0x0008  # JOB_OBJECT_QUERY | JOB_OBJECT_TERMINATE
_STILL_ACTIVE = 259
_NO_SUCH_PROCESS = 87  # ERROR_INVALID_PARAMETER: OpenProcess of a pid nothing runs with


@functools.cache
def kernel32() -> Any:
    """kernel32, every function toft calls declared once (Windows only)."""
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    handle, dword, flag = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
    pointer, wide = wintypes.LPVOID, wintypes.LPCWSTR
    declared: dict[str, tuple[Any, tuple[Any, ...]]] = {
        "OpenProcess": (handle, (dword, flag, dword)),
        "GetExitCodeProcess": (flag, (handle, ctypes.POINTER(dword))),
        "GetProcessTimes": (flag, (handle, *[ctypes.POINTER(wintypes.FILETIME)] * 4)),
        "TerminateProcess": (flag, (handle, wintypes.UINT)),
        "WaitForSingleObject": (dword, (handle, dword)),
        "OpenJobObjectW": (handle, (dword, flag, wide)),
        "CreateJobObjectW": (handle, (pointer, wide)),
        "SetInformationJobObject": (flag, (handle, ctypes.c_int, pointer, dword)),
        "AssignProcessToJobObject": (flag, (handle, handle)),
        "TerminateJobObject": (flag, (handle, wintypes.UINT)),
        "CloseHandle": (flag, (handle,)),
        "GetCurrentProcess": (handle, ()),
        "DuplicateHandle": (
            flag,
            (handle, handle, handle, ctypes.POINTER(handle), dword, flag, dword),
        ),
        "InitializeProcThreadAttributeList": (
            flag,
            (pointer, dword, dword, ctypes.POINTER(ctypes.c_size_t)),
        ),
        "UpdateProcThreadAttribute": (
            flag,
            (pointer, dword, ctypes.c_size_t, pointer, ctypes.c_size_t, pointer, pointer),
        ),
        "DeleteProcThreadAttributeList": (None, (pointer,)),
        "CreateProcessW": (
            flag,
            (wide, wintypes.LPWSTR, pointer, pointer, flag, dword, pointer, wide, pointer, pointer),
        ),
    }
    for name, (restype, argtypes) in declared.items():
        function = getattr(k32, name)
        function.restype = restype
        function.argtypes = argtypes
    return k32


def _windows_started(pid: int) -> str | None:
    import ctypes
    from ctypes import wintypes

    k32 = kernel32()
    handle = k32.OpenProcess(_QUERY, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == _NO_SUCH_PROCESS:
            return None
        raise StartUnknown(f"process {pid}: Windows error {error}")
    try:
        code = wintypes.DWORD()
        if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
            raise StartUnknown(f"process {pid}: Windows error {ctypes.get_last_error()}")
        if code.value != _STILL_ACTIVE:  # ended, though a handle keeps it known
            return None
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            raise StartUnknown(f"process {pid}: Windows error {ctypes.get_last_error()}")
        created = times[0]
        return str((created.dwHighDateTime << 32) | created.dwLowDateTime)
    finally:
        k32.CloseHandle(handle)


def _end_job(name: str) -> bool:
    """End every process in the job object named `name`; False when there is none."""
    k32 = kernel32()
    job = k32.OpenJobObjectW(_JOB_ACCESS, False, name)
    if not job:
        return False
    try:
        return bool(k32.TerminateJobObject(job, 1))
    finally:
        k32.CloseHandle(job)


def _windows_terminate(pid: int) -> bool:
    k32 = kernel32()
    handle = k32.OpenProcess(_TERMINATE, False, pid)
    if not handle:
        return False
    try:
        return bool(k32.TerminateProcess(handle, 1))
    finally:
        k32.CloseHandle(handle)
