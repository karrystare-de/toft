"""Whether a person is at a terminal: what the CLI asks in, and what an operation asks itself
(`interactive`, `ask`: storage before a large copy in, runs before a re-run that deletes
something). Off a terminal (a pipe, a file, `< NUL`, CI, a notebook) nothing is asked. And
how a secret of one line or many is read there (`hidden_lines`)."""

from __future__ import annotations

import codecs
import getpass
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TextIO


def is_terminal(stream: TextIO) -> bool:
    """Whether `stream` is a terminal a person types at. On Windows `isatty()` is true for
    any character device, the null device (`< NUL`) too, so the handle must also be a
    console's. A stream with no handle (a stand-in, as in tests) is taken at its word."""
    if not stream.isatty():
        return False
    if sys.platform != "win32":
        return True
    try:
        fd = stream.fileno()
    except (OSError, ValueError):  # io.UnsupportedOperation is both
        return True
    return _is_console(fd)


_elsewhere: ContextVar[bool] = ContextVar("elsewhere", default=False)


@contextmanager
def unattended() -> Iterator[None]:
    """In this block (and thread) nobody is asked in the terminal: the calls it makes are for a
    person somewhere else, as the console's are for its page."""
    token = _elsewhere.set(True)
    try:
        yield
    finally:
        _elsewhere.reset(token)


def interactive() -> bool:
    """Whether a person is at a terminal to answer: stdin and stderr both are one
    (`is_terminal`: on Windows a console, never `< NUL`), and somebody can see it (`is_seen`). A
    pipe, most CI, a task that runs hidden or a notebook is never asked, so it never hangs; nor is
    a call made for somebody else (`unattended`)."""
    if _elsewhere.get():
        return False
    return is_terminal(sys.stdin) and is_terminal(sys.stderr) and is_seen()


def is_read() -> bool:
    """Whether a person typed a command and reads what it says of its errors: stderr is a terminal,
    somebody can see it (`is_seen`), and Task Scheduler didn't open it (`_opened_by_a_task`): its
    usual kind of task shows a window on the desktop, at night too. Its stdin may be a pipe, and
    its stdout a file. No reason to leave a question out: `interactive` says that."""
    if not (is_terminal(sys.stderr) and is_seen()):
        return False
    return sys.platform != "win32" or not _opened_by_a_task()


def is_seen() -> bool:
    """Whether somebody can see the terminal that `is_terminal` found. Windows gives a program a
    console also where nobody looks: for a service, a task that runs hidden, or a program that was
    started so. A terminal's own (Windows Terminal, VS Code, SSH) is hidden too, behind the
    terminal, and says so by its kind. winpty's is a hidden one of the old kind, so there the
    terminal says it, by its name. It is about the window alone, whoever opened it: a shell from
    Task Scheduler may be a person's, and what asks before it deletes has to ask there. True
    wherever that can't be told, and on Linux and macOS: what runs by itself has no terminal
    there."""
    if sys.platform != "win32":
        return True
    kind, is_shown = _console_window()
    if kind == _BEHIND_A_TERMINAL:
        return True
    return (is_shown or (kind == _OF_OLD and _has_winpty())) and _is_on_a_screen()


_BEHIND_A_TERMINAL = "PseudoConsoleWindow"
_OF_OLD = "ConsoleWindowClass"


def _has_winpty() -> bool:
    """Whether the terminal is one where a console program runs in winpty: Git Bash's own window
    (mintty), and that of JetBrains' programs."""
    emulator = os.environ.get("TERMINAL_EMULATOR", "")
    return os.environ.get("TERM_PROGRAM") == "mintty" or emulator.startswith("JetBrains")


def letters_of_pipe(stream: TextIO) -> str | None:
    """The encoding for a pipe on Windows: the console's code page, in which `more`, `findstr` and
    PowerShell read what a program writes, while Python writes in the system's other one. None
    where Python's own choice stands: a terminal or a file, a person who says one (PYTHONUTF8,
    PYTHONIOENCODING), any other system, and where a program reads the pipe and nobody sees the
    console (a kernel's cell, a task that runs hidden), as that reads what Python writes."""
    if sys.platform != "win32" or sys.flags.utf8_mode or os.environ.get("PYTHONIOENCODING"):
        return None
    if _pipe_of(stream) is None or _is_from_a_kernel() or not is_seen():
        return None
    import ctypes

    try:
        return codecs.lookup(f"cp{ctypes.WinDLL('kernel32').GetConsoleOutputCP()}").name
    except LookupError:  # one that Python does not know
        return None


def _is_from_a_kernel() -> bool:
    """Whether a cell started this process (`!toft ...`): Jupyter tells a kernel its own process by
    this variable. The kernel may have the console of the terminal that Jupyter was started in."""
    return "JPY_PARENT_PID" in os.environ


def leads_nowhere(stream: TextIO) -> bool:
    """Whether the program that read `stream`, a pipe, has gone, as `head -1` has after a line. If
    so, all that is still written there is dropped: Python would try it again at its end, and
    complain."""
    if not _is_unread(stream):
        return False
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, stream.fileno())
    os.close(nowhere)
    return True


def _is_unread(stream: TextIO) -> bool:
    if sys.platform != "win32":
        try:
            stream.flush()
        except BrokenPipeError:
            return True
        except (OSError, ValueError):
            pass
        return False
    import _winapi

    if (pipe := _pipe_of(stream)) is None:
        return False
    try:  # nothing at all is refused too; Python's own error is one that much else has (EINVAL)
        _winapi.WriteFile(pipe, b"")
    except BrokenPipeError:
        return True
    return False


def _pipe_of(stream: TextIO) -> int | None:
    """Windows' handle of `stream` if that is a pipe."""
    import _winapi
    import msvcrt

    try:
        handle = msvcrt.get_osfhandle(stream.fileno())
        return handle if _winapi.GetFileType(handle) == _winapi.FILE_TYPE_PIPE else None
    except (OSError, ValueError):  # a stand-in, with no handle
        return None


def ask(question: str) -> str:
    """Ask on stderr, read the answer from stdin: stdout stays the result's."""
    print(question, end="", file=sys.stderr, flush=True)
    return sys.stdin.readline()


@contextmanager
def hidden_lines() -> Iterator[Callable[[str], str]]:
    """What reads a line typed in the terminal (`read("password: ")`), shown nowhere, as often
    as the block asks: a paste is many lines. On Linux and macOS getpass throws away what was
    pasted after the line it read, so the terminal shows nothing for the whole block instead;
    what is left unread after it is thrown away, and never reaches the shell. Windows'
    getpass keeps the next line."""
    try:
        import termios
    except ImportError:  # Windows
        yield getpass.getpass
        return
    try:
        fd = sys.stdin.fileno()
        before = termios.tcgetattr(fd)
    except (OSError, ValueError, termios.error):  # a stand-in for the terminal
        yield getpass.getpass
        return

    def read(label: str) -> str:
        print(label, end="", file=sys.stderr, flush=True)
        line = sys.stdin.readline()
        print(file=sys.stderr)
        if not line:
            raise EOFError
        return line.rstrip("\n")

    hidden = [*before]
    hidden[3] &= ~termios.ECHO
    termios.tcsetattr(fd, termios.TCSAFLUSH, hidden)
    try:
        yield read
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, before)


def _console_window() -> tuple[str, bool]:
    """The kind of this process's console window, and whether it shows; `("", False)` when it was
    started without one (`CREATE_NO_WINDOW`)."""
    import ctypes

    kernel32, user32 = ctypes.WinDLL("kernel32"), ctypes.WinDLL("user32")
    kernel32.GetConsoleWindow.restype = ctypes.c_void_p
    window = ctypes.c_void_p(kernel32.GetConsoleWindow())
    if not window:
        return "", False
    name = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(window, name, len(name))
    return name.value, bool(user32.IsWindowVisible(window))


def _opened_by_a_task() -> bool:
    """Whether Task Scheduler opened this console: it started one of the programs in it, `toft`
    itself or the shell that runs a script. False when that can't be told."""
    scheduler = _process_of_service("Schedule")
    return scheduler != 0 and any(_starter_of(pid) == scheduler for pid in _on_this_console())


def _on_this_console() -> list[int]:
    """The programs that share this process's console, each by its pid; none when there are more
    than one looks at."""
    import ctypes

    found = (ctypes.c_uint32 * 64)()
    count = ctypes.WinDLL("kernel32").GetConsoleProcessList(found, len(found))
    return list(found[:count]) if count <= len(found) else []


def _starter_of(pid: int) -> int:
    """The process that started `pid`; 0 when this one may not look at it, or it is gone."""
    import ctypes

    kernel32, ntdll = ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll")
    kernel32.OpenProcess.restype = ctypes.c_void_p
    process = ctypes.c_void_p(kernel32.OpenProcess(0x1000, False, pid))  # LIMITED_INFORMATION
    if not process:
        return 0
    about = (ctypes.c_size_t * 6)()  # PROCESS_BASIC_INFORMATION, whose last is what started it
    size = ctypes.sizeof(about)
    refused = ntdll.NtQueryInformationProcess(process, 0, about, size, None)
    kernel32.CloseHandle(process)
    return 0 if refused else int(about[5])


def _process_of_service(name: str) -> int:
    """The process that the Windows service `name` runs in; 0 when it runs in none, or this one
    may not ask."""
    import ctypes

    advapi32 = ctypes.WinDLL("advapi32")
    advapi32.OpenSCManagerW.restype = advapi32.OpenServiceW.restype = ctypes.c_void_p
    manager = ctypes.c_void_p(advapi32.OpenSCManagerW(None, None, 1))  # SC_MANAGER_CONNECT
    service = ctypes.c_void_p(advapi32.OpenServiceW(manager, name, 4))  # SERVICE_QUERY_STATUS
    status, needed = (ctypes.c_uint32 * 9)(), ctypes.c_uint32()  # SERVICE_STATUS_PROCESS
    size = ctypes.sizeof(status)
    told = advapi32.QueryServiceStatusEx(service, 0, status, size, ctypes.byref(needed))
    for handle in (service, manager):
        if handle:
            advapi32.CloseServiceHandle(handle)
    return int(status[7]) if told else 0


def _is_on_a_screen() -> bool:
    """Whether this process's windows are on somebody's screen: a service's, and those of a task
    that runs whether its user is logged on or not, show on none."""
    import ctypes

    user32 = ctypes.WinDLL("user32")
    user32.GetProcessWindowStation.restype = ctypes.c_void_p
    flags = (ctypes.c_uint32 * 3)()  # fInherit, fReserved, dwFlags
    station = ctypes.c_void_p(user32.GetProcessWindowStation())
    if not user32.GetUserObjectInformationW(station, 1, flags, 12, None):  # UOI_FLAGS
        return True
    return bool(flags[2] & 1)  # WSF_VISIBLE


def _is_console(fd: int) -> bool:
    """Whether file descriptor `fd` is a Windows console: only a console has a mode."""
    import ctypes
    import msvcrt

    try:
        handle = msvcrt.get_osfhandle(fd)
    except OSError:
        return False
    mode = ctypes.c_uint32()
    return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))
