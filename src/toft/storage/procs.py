"""A runtime's process: started so that main can stop it, and everything it started, from
this process or any other, and so that a job's worker outlives main while a cursor's ends
with it (the design, "Sessions": jobs outlive the kernel that started them).

On Windows a venv's `python.exe` is a launcher: it starts the base interpreter as a child
and waits for it, so the pid `subprocess.Popen` knows is the launcher's, not the real
Python's. `RuntimeProcess` puts the launcher in a job object of its own before it runs any
code (it starts suspended), so the real Python and whatever it starts are in the job too:
`kill()` ends the whole job. `poll()` and `wait()` follow the launcher, which exits after the
real Python, with its exit code.

Chosen over killing the process tree (a pid can be reused between finding a child and
killing it, and a child started in between is missed) and over starting the base
interpreter that `pyvenv.cfg` names (that relies on how the launcher sets up `sys.path`,
which CPython does not document).

**A job's worker outlives main** (`outlive_main=True`). Windows: its job is named
(`toft-job-<id>`) and never kills on close, and a handle to it is put in the process itself,
so the job, and its name, last as long as the process does, whatever happens to main: any
process can then end it by name (`toft.core.processes.end`, which `toft runs cancel` uses).
It is started away from any job main runs in (CREATE_BREAKAWAY_FROM_JOB, where that job
allows it), so a launcher or kernel manager that ends main's job does not end it. POSIX: it
leads a session of its own, out of main's process group, so a kernel restart that signals
the kernel's group does not reach it.

**A cursor's worker ends with main** (the default). Windows: its job kills on close, so when
main's handle goes (this object is collected, or main dies, killed without warning) nothing
it held keeps running. POSIX has no job to close: the worker watches its stdin while a
cursor is open (`toft.worker`), and once main's end of the pipe closes it ends its group.

On POSIX `kill()` signals the whole group while the process is not yet reaped (after that,
the group's id may belong to another process).

Ctrl-C: on Windows the process is in a new process group, without a console window of its
own; on POSIX it is out of the terminal's foreground group. Either way Ctrl-C in main's
console reaches main only, and main decides what happens to the worker.

stdin and stdout are pipes. stderr goes to `log`, a file, when one is given (a job's: it
must outlive main, and main follows it), else to a pipe that the caller must read, or the
process blocks once it is full.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import weakref
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, Any

from toft.core.ids import new_id
from toft.core.processes import ProcessIdentity, started_at

CREATE_SUSPENDED = 0x00000004  # Windows: the process runs no code until it is resumed
CREATE_BREAKAWAY_FROM_JOB = 0x01000000  # Windows: not in the job main runs in
_ACCESS_DENIED = 5  # what CreateProcess says when main's job allows no breakaway
JOB_PREFIX = "toft-job-"  # a job's worker's job object is named this and an id


def start(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    log: Path | None = None,
    outlive_main: bool = False,
) -> RuntimeProcess:
    """Start `argv` in `cwd` with exactly `env`, stdin and stdout as pipes, stderr appended to
    `log` (else a pipe). `outlive_main` for a job's worker (see the module's docstring). OSError
    when it cannot start (nothing is left running then)."""
    return RuntimeProcess(argv, cwd=cwd, env=env, log=log, outlive_main=outlive_main)


def start_options(*, outlive_main: bool = False) -> dict[str, Any]:
    """The `subprocess.Popen` options that keep Ctrl-C and console windows away from it."""
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        flags |= CREATE_SUSPENDED
        if outlive_main:
            flags |= CREATE_BREAKAWAY_FROM_JOB
        return {"creationflags": flags}
    return {"start_new_session": True}


class RuntimeProcess(subprocess.Popen[bytes]):
    """A started runtime process. `kill()` ends it and every process it started; `identity()`
    names it for another process (`toft.core.processes`)."""

    def __init__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
        log: Path | None = None,
        outlive_main: bool = False,
    ) -> None:
        self._job: int | None = None
        # only Windows has job objects: elsewhere a job's worker is named by its pid and start
        self.job_name: str | None = (
            f"{JOB_PREFIX}{new_id()}" if outlive_main and sys.platform == "win32" else None
        )
        self.log_path = log
        options = start_options(outlive_main=outlive_main)
        with _stderr(log) as stderr:
            try:
                self._popen(argv, cwd, env, stderr, options)
            except PermissionError as exc:  # main's job allows no breakaway: start it in it
                flags = options.get("creationflags", 0)
                if getattr(exc, "winerror", None) != _ACCESS_DENIED or not flags & (
                    CREATE_BREAKAWAY_FROM_JOB
                ):
                    raise
                options["creationflags"] = flags & ~CREATE_BREAKAWAY_FROM_JOB
                self._popen(argv, cwd, env, stderr, options)
        if sys.platform == "win32":
            try:
                self._join_job()
                _resume(self.pid)
            except BaseException:  # never leave a suspended process behind
                self.kill()
                self.wait()
                self.close_pipes()
                raise

    def _popen(
        self,
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        stderr: IO[bytes] | int,
        options: dict[str, Any],
    ) -> None:
        super().__init__(
            list(argv),
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            **options,
        )

    def identity(self) -> ProcessIdentity:
        """The process as another process finds it again: its pid, when it started and, on
        Windows, its job's name (None for a job that kills on close: only main holds it)."""
        return ProcessIdentity(self.pid, started_at(self.pid) or "", self.job_name)

    def kill(self) -> None:
        """End the process and what it started (the real Python behind a venv launcher, a
        driver's helpers). Harmless once it has exited."""
        if self._job is not None:
            _k32.TerminateJobObject(self._job, 1)  # ends every process in the job
        elif sys.platform != "win32" and self.returncode is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.pid, signal.SIGKILL)
        super().kill()

    def close_pipes(self) -> None:
        """Close main's ends of the pipes. Call it only when no thread reads them any more:
        closing a stream another thread is reading blocks until that read returns."""
        for stream in (self.stdin, self.stdout, self.stderr):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()

    def _join_job(self) -> None:
        """Put the (still suspended) process in a new job: one that ends with main's handle,
        or, for a job's worker, a named one whose handle the process holds itself."""
        job = _k32.CreateJobObjectW(None, self.job_name)
        if not job:
            raise _win_error()
        try:
            if self.job_name is None:
                info = _ExtendedLimit()
                info.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
                if not _k32.SetInformationJobObject(
                    job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)
                ):
                    raise _win_error()
            process = int(self._handle)  # type: ignore[attr-defined]
            if not _k32.AssignProcessToJobObject(job, process):
                raise _win_error()
            if self.job_name is not None:
                _give_handle(job, process)
        except BaseException:
            _k32.CloseHandle(job)
            raise
        self._job = job
        weakref.finalize(self, _k32.CloseHandle, job)


@contextlib.contextmanager
def _stderr(log: Path | None) -> Any:
    """What the process's stderr is: `log`, opened to append (main's copy closes once the
    process has its own), else a pipe."""
    if log is None:
        yield subprocess.PIPE
        return
    with log.open("ab") as file:
        yield file


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _EXTENDED_LIMIT_INFORMATION = 9  # JobObjectExtendedLimitInformation
    _KILL_ON_JOB_CLOSE = 0x00002000
    _SNAP_THREADS = 0x00000004  # TH32CS_SNAPTHREAD
    _THREAD_SUSPEND_RESUME = 0x0002
    _SAME_ACCESS = 0x00000002  # DUPLICATE_SAME_ACCESS
    _INVALID_HANDLE = ctypes.c_void_p(-1).value

    class _BasicLimit(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IoCounters(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_uint64)
            for name in ("Reads", "Writes", "Others", "ReadBytes", "WriteBytes", "OtherBytes")
        ]

    class _ExtendedLimit(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimit),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _ThreadEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ThreadID", wintypes.DWORD),
            ("th32OwnerProcessID", wintypes.DWORD),
            ("tpBasePri", wintypes.LONG),
            ("tpDeltaPri", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
        ]

    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    _k32.SetInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    )
    _k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _k32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _k32.GetCurrentProcess.restype = wintypes.HANDLE
    _k32.DuplicateHandle.argtypes = (
        wintypes.HANDLE,
        wintypes.HANDLE,
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.DWORD,
        wintypes.BOOL,
        wintypes.DWORD,
    )
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    _k32.Thread32First.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ThreadEntry))
    _k32.Thread32Next.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ThreadEntry))
    _k32.OpenThread.restype = wintypes.HANDLE
    _k32.OpenThread.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.ResumeThread.restype = wintypes.DWORD
    _k32.ResumeThread.argtypes = (wintypes.HANDLE,)

    def _win_error() -> OSError:
        return ctypes.WinError(ctypes.get_last_error())

    def _give_handle(job: int, process: int) -> None:
        """Put a handle to `job` in `process`: a named job's name lasts while any handle to
        it is open, so it lasts as long as the process, after main's handle is gone."""
        held = wintypes.HANDLE()
        if not _k32.DuplicateHandle(
            _k32.GetCurrentProcess(), job, process, ctypes.byref(held), 0, False, _SAME_ACCESS
        ):
            raise _win_error()

    def _resume(pid: int) -> None:
        """Resume the threads of process `pid` (one: it was started suspended). Popen
        closes the thread handle CreateProcess gave it, so the thread is found again."""
        snap = _k32.CreateToolhelp32Snapshot(_SNAP_THREADS, 0)
        if not snap or snap == _INVALID_HANDLE:
            raise _win_error()
        resumed = 0
        try:
            entry = _ThreadEntry()
            entry.dwSize = ctypes.sizeof(entry)
            more = _k32.Thread32First(snap, ctypes.byref(entry))
            while more:
                if entry.th32OwnerProcessID == pid:
                    thread = _k32.OpenThread(_THREAD_SUSPEND_RESUME, False, entry.th32ThreadID)
                    if not thread:
                        raise _win_error()
                    try:
                        if _k32.ResumeThread(thread) == 0xFFFFFFFF:
                            raise _win_error()
                    finally:
                        _k32.CloseHandle(thread)
                    resumed += 1
                more = _k32.Thread32Next(snap, ctypes.byref(entry))
        finally:
            _k32.CloseHandle(snap)
        if not resumed:
            raise OSError(f"process {pid} has no thread to resume")
