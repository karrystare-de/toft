"""Which process is which, from any process and after a restart: a process named by its pid
and the time it started (a pid is reused once its process is gone), and on Windows by the name
of the job object it runs in.

- `started_at(pid)`: when the running process `pid` started, as text this OS gives the same
  way every time (Windows: its creation time in 100 ns ticks; Linux: its start in clock ticks
  since boot, from `/proc`; macOS: its second, from the kernel's table of processes, in the
  words of `ps -o lstart` in UTC, which an older toft asked and kept). None when no process runs
  with that pid, one that has ended but is not reaped yet (a zombie) included. StartUnknown when
  this process can't tell (the system refuses to say): unknown is never gone.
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
  `storage.procs`, `dispatch.outside_programs` and `dispatch.job_objects`.

A job's worker is named this way in its grant record (the `sessions` catalog), so any
session, or the CLI, can tell whether it still runs and cancel it; and a run's process in run
history, so a run that never ended is told from one that still runs.
"""

from __future__ import annotations

import contextlib
import errno
import functools
import os
import signal
import struct
import sys
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, NamedTuple

CREATE_BREAKAWAY_FROM_JOB = 0x01000000  # Windows: not in the job object this process runs in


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
    return _macos_started(pid)


def own_start() -> str:
    """`start_or_empty` of this process: looked up once, as each run it starts keeps it."""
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
    pairs = _linux_parents() if sys.platform.startswith("linux") else _macos_parents()
    for one, parent in pairs:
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


# macOS: sysctl(3) gives the kernel's table of processes, of every user, as rows of one size.
_CTL_KERN, _KERN_PROC, _KERN_PROC_ALL, _KERN_PROC_PID = 1, 14, 0, 1
_ZOMBIE = 5  # SZOMB
_ROOM = 1024  # rows to have room for at first when all are asked for
_MOST = 100_000  # macOS gives no pid as high as this
# A row, `struct kinfo_proc` of <sys/sysctl.h>, alike on Intel and Apple silicon: the seconds of
# `kp_proc.p_starttime`, `kp_proc.p_stat`, `kp_proc.p_pid` and `kp_eproc.e_ppid`.
_ROW = struct.Struct("<q 28x b 3x i 516x i 84x")


class _Row(NamedTuple):
    started: int  # seconds since 1970
    state: int
    pid: int
    parent: int


@functools.cache
def _sysctl() -> Any:
    """The C library's `sysctl`, declared once (macOS only)."""
    import ctypes

    call = ctypes.CDLL(None, use_errno=True).sysctl
    call.restype = ctypes.c_int
    call.argtypes = (
        ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t,
    )  # fmt: skip
    return call


def _macos_rows(which: int, pid: int, room: int) -> list[_Row]:
    """The rows `which` names, `pid`'s or all (`pid` is 0 then), with `room` for so many at first.
    The OSError of a system that refuses them, or whose rows are not as toft knows them."""
    import ctypes

    name = (ctypes.c_int * 4)(_CTL_KERN, _KERN_PROC, which, pid)
    while True:
        rows = ctypes.create_string_buffer(room * _ROW.size)
        size = ctypes.c_size_t(len(rows))
        if _sysctl()(name, len(name), rows, ctypes.byref(size), None, 0) == 0:
            break
        code = ctypes.get_errno()
        if code != errno.ENOMEM or room > _MOST:
            raise OSError(code, os.strerror(code))
        room *= 2  # there are more than that
    if size.value % _ROW.size:
        raise OSError(errno.EPROTO, "rows of another size")
    return [_Row(*one) for one in _ROW.iter_unpack(rows.raw[: size.value])]


def _macos_parents() -> list[tuple[int, int]]:
    try:
        rows = _macos_rows(_KERN_PROC_ALL, 0, _ROOM)
    except OSError:
        return []
    return [(one.pid, one.parent) for one in rows if one.state != _ZOMBIE]


def _is_no_pid(pid: int) -> bool:
    """Whether nothing has the pid, not a zombie either. It needs no table, so what is gone is
    told where that may not be read, too."""
    try:
        os.kill(pid, 0)  # only looks
    except (ProcessLookupError, OverflowError):
        return True
    except PermissionError:
        pass  # another user's
    return False


def _macos_started(pid: int) -> str | None:
    if _is_no_pid(pid):
        return None
    try:
        rows = _macos_rows(_KERN_PROC_PID, pid, 1)
    except OSError as exc:  # it may run
        raise StartUnknown(f"process {pid}: sysctl: {exc.strerror}") from None
    if not rows and _is_no_pid(pid):  # it ended meanwhile
        return None
    if [one.pid for one in rows] != [pid]:
        raise StartUnknown(f"process {pid}: sysctl does not tell of it")
    if rows[0].state == _ZOMBIE:
        return None
    return " ".join(time.asctime(time.gmtime(rows[0].started)).split())  # noqa: TID251  # of then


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
