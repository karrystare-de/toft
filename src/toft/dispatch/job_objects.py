"""Windows job objects, for `toft.storage.procs` and `toft.dispatch.outside_programs`:
a process is started inside one, so that no moment passes in which it runs, or waits to run,
outside it. Windows only.

- `create(name)`: a job object that ends every process in it once its last handle closes, as
  Windows closes them when the process that holds them dies, however it dies.
- `start_in(job, ...)`: a process created in the job (`PROC_THREAD_ATTRIBUTE_JOB_LIST`,
  Windows 10 and Server 2016 or later), and in any job this process runs in, unless `flags`
  say to break away from those.
- `give(job, process)`: a handle to the job in a process that runs in it, which then lasts as
  long as that process does.
- `around(process)`: a job object around a process that Python started and that has yet to run
  (`SUSPENDED`), to end it with what it starts, also when this process dies, however it dies.
  `leave(job)` closes it and ends nothing. `run(process)` lets the process run.

Python's own `CreateProcess` (`subprocess`) knows no job list, and a process that joins a job
after it was created is outside it until then: whoever created it can die in between.
"""

from __future__ import annotations

import contextlib
import ctypes
import sys
from collections.abc import Iterator, Mapping, Sequence
from ctypes import wintypes

from toft.core.processes import kernel32

SUSPENDED = 0x00000004  # CREATE_SUSPENDED: a process that runs nothing until it is let
_EXTENDED_LIMIT_INFORMATION = 9  # JobObjectExtendedLimitInformation
_KILL_ON_JOB_CLOSE = 0x00002000
_BREAKAWAY_OK = 0x00000800
_SAME_ACCESS = 0x00000002  # DUPLICATE_SAME_ACCESS
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_USE_STD_HANDLES = 0x00000100  # STARTF_USESTDHANDLES
_HANDLE_LIST = 0x00020002  # PROC_THREAD_ATTRIBUTE_HANDLE_LIST: all it inherits
_JOB_LIST = 0x0002000D  # PROC_THREAD_ATTRIBUTE_JOB_LIST: the jobs it is created in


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


class _StartupInfo(ctypes.Structure):  # STARTUPINFOEXW: STARTUPINFOW, then its attributes
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", wintypes.LPVOID),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
        ("lpAttributeList", wintypes.LPVOID),
    ]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


def create(name: str | None) -> int:
    """A handle to a new job object, `name`d or not, that ends every process in it once its
    last handle closes. OSError when Windows makes none."""
    return _made(name, _KILL_ON_JOB_CLOSE)


def around(process: int) -> int:
    """A handle to a new job object with `process` (a handle to it) in it: what it starts from
    now on is in it too, but what asks to break away, as a job's worker does. They end when the
    handle closes by itself, as it does when this process is killed: `leave` closes it otherwise.
    OSError when Windows refuses."""
    job = _made(None, _KILL_ON_JOB_CLOSE | _BREAKAWAY_OK)
    if not kernel32().AssignProcessToJobObject(job, process):
        error = _win_error()
        kernel32().CloseHandle(job)
        raise error
    return job


def leave(job: int) -> None:
    """Close `job` (`around`) and end nothing in it: what a program left running when it ended, a
    server say, goes on as in a terminal."""
    _limit(job, _BREAKAWAY_OK)
    kernel32().CloseHandle(job)


def run(process: int) -> None:
    """Let `process` run, which was created `SUSPENDED`. Python closes the handle to its thread,
    which `ResumeThread` would take; this is how a debugger lets a whole process go on. OSError
    when Windows refuses."""
    ntdll = ctypes.WinDLL("ntdll")  # type: ignore[attr-defined]
    status = ntdll.NtResumeProcess(wintypes.HANDLE(process))
    if status != 0:
        raise OSError(f"Windows did not let the process run (status {status & 0xFFFFFFFF:#010x})")


def _made(name: str | None, limits: int) -> int:
    job = kernel32().CreateJobObjectW(None, name)
    if not job:
        raise _win_error()
    if not _limit(job, limits):
        error = _win_error()
        kernel32().CloseHandle(job)
        raise error
    return int(job)


def _limit(job: int, limits: int) -> bool:
    info = _ExtendedLimit()
    info.BasicLimitInformation.LimitFlags = limits
    size = ctypes.sizeof(info)
    return bool(
        kernel32().SetInformationJobObject(
            job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), size
        )
    )


def start_in(
    job: int,
    command: str,
    *,
    cwd: str,
    env: Mapping[str, str],
    flags: int,
    std: tuple[int, int, int],
) -> tuple[int, int]:
    """Start `command` as a process that is in `job` from the first, with `env` for its
    variables and `std` for its stdin, stdout and stderr, the only handles it inherits (each
    must be inheritable): a handle to the process, which the caller closes, and its pid.
    OSError when Windows starts none; ValueError for text it can't be given."""
    _refuse_nul(command, cwd)
    variables = ctypes.create_string_buffer(_block(env))
    startup = _StartupInfo(cb=ctypes.sizeof(_StartupInfo), dwFlags=_USE_STD_HANDLES)
    startup.hStdInput, startup.hStdOutput, startup.hStdError = std
    made = _ProcessInformation()
    flags |= _EXTENDED_STARTUPINFO_PRESENT | _CREATE_UNICODE_ENVIRONMENT
    try:
        with _attributes({_HANDLE_LIST: std, _JOB_LIST: (job,)}) as attributes:
            startup.lpAttributeList = ctypes.addressof(attributes)
            sys.audit("subprocess.Popen", None, command, cwd, env)  # as Python's own start
            if not kernel32().CreateProcessW(
                None,
                ctypes.create_unicode_buffer(command),  # Windows may write in it
                None,
                None,
                True,
                flags,
                variables,
                cwd,
                ctypes.byref(startup),
                ctypes.byref(made),
            ):
                raise _win_error()
        return int(made.hProcess), int(made.dwProcessId)
    except BaseException:  # Ctrl-C too, right after it started
        if made.hProcess:
            kernel32().CloseHandle(made.hProcess)
        raise
    finally:
        if made.hThread:
            kernel32().CloseHandle(made.hThread)


def give(job: int, process: int) -> None:
    """Put a handle to `job` in process `process` (a handle to it): the job, and its name,
    then last as long as that process, whoever else held it. OSError when Windows refuses,
    as it does for a process that has ended."""
    held = wintypes.HANDLE()
    if not kernel32().DuplicateHandle(
        kernel32().GetCurrentProcess(), job, process, ctypes.byref(held), 0, False, _SAME_ACCESS
    ):
        raise _win_error()


@contextlib.contextmanager
def _attributes(handles: Mapping[int, Sequence[int]]) -> Iterator[ctypes.Array[ctypes.c_char]]:
    """The attribute list CreateProcess reads: each attribute with its handles."""
    k32, size = kernel32(), ctypes.c_size_t()
    k32.InitializeProcThreadAttributeList(None, len(handles), 0, ctypes.byref(size))  # its size
    listed = ctypes.create_string_buffer(size.value)
    if not k32.InitializeProcThreadAttributeList(listed, len(handles), 0, ctypes.byref(size)):
        raise _win_error()
    try:
        kept = []  # the list only points at them
        for attribute, values in handles.items():
            array = (wintypes.HANDLE * len(values))(*values)
            kept.append(array)
            if not k32.UpdateProcThreadAttribute(
                listed, 0, attribute, array, ctypes.sizeof(array), None, None
            ):
                raise _win_error()
        yield listed
    finally:
        k32.DeleteProcThreadAttributeList(listed)


def _block(env: Mapping[str, str]) -> bytes:
    """`env` as CreateProcess reads it: UTF-16, `name=value` and a NUL each, sorted by name
    without case, a name once (Windows tells no case apart: the last one counts), then one
    more NUL. ValueError for a name or value that can't be in it, never repeating it."""
    by_name = {}
    for name, value in env.items():
        _refuse_nul(name, value)
        if not name or "=" in name[1:]:  # a first "=" is Windows' own (its drives' folders)
            raise ValueError("illegal environment variable name")
        by_name[name.upper()] = f"{name}={value}\0"
    text = "".join(by_name[name] for name in sorted(by_name))
    return (text or "\0").encode("utf-16-le", "surrogatepass") + b"\0\0"


def _refuse_nul(*texts: str) -> None:
    if any("\0" in text for text in texts):  # Windows would read only what is before it
        raise ValueError("embedded null character")


def _win_error() -> OSError:
    return ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined]
