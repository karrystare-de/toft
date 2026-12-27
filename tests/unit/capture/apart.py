"""Runs a Python script on Windows where nobody sees it: on a desktop of its own, which gets no key
of the one who works at this computer and takes none of theirs. Windows are drawn there as anywhere.

With `own_clipboard` it is a window station of its own too: that has a clipboard of its own, but no
window can show there. **Whatever touches the clipboard runs so**: on a desktop alone it is the
user's.

A script that shows or takes anything asks `is_apart` first: so it does nothing when somebody runs
it by itself."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ALL_OF_STATION, ALL_OF_DESKTOP = 0x000F037F, 0x000F01FF
DESKTOP = "toft-test-"  # and the process that made it
NO_CONSOLE, OWN_OUTPUT = 0x08000000, 0x100  # CREATE_NO_WINDOW, STARTF_USESTDHANDLES


def run_apart(
    script: Path, *args: str, own_clipboard: bool = False, seconds: float = 90
) -> tuple[int | None, str]:
    """Its exit code (None when it was ended after `seconds`), and what it wrote. In a process of
    its own that makes the desktop, as a process has one window station for good."""
    how = ["station" if own_clipboard else "desktop", str(seconds)]
    ran = subprocess.run(
        [sys.executable, __file__, *how, sys.executable, str(script), *args],
        capture_output=True, encoding="utf-8", timeout=seconds + 30, check=False,
        creationflags=NO_CONSOLE, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )  # fmt: skip
    assert ran.returncode in (0, 1), ran.stderr
    code, _, wrote = ran.stdout.partition("\n")
    return (None if code == "None" else int(code)), wrote


def is_apart() -> bool:
    """Whether this process is on a desktop that a test made: not on the user's, where Windows has
    `Default`."""
    from ctypes import wintypes as w

    user32, name = ctypes.WinDLL("user32"), ctypes.create_unicode_buffer(256)
    user32.GetThreadDesktop.argtypes, user32.GetThreadDesktop.restype = [w.DWORD], w.HANDLE
    user32.GetUserObjectInformationW.argtypes = [
        w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, w.LPVOID,
    ]  # fmt: skip
    desktop = user32.GetThreadDesktop(ctypes.WinDLL("kernel32").GetCurrentThreadId())
    user32.GetUserObjectInformationW(desktop, 2, name, ctypes.sizeof(name), None)
    return name.value.startswith(DESKTOP)


def _main(where: str, seconds: float, command: list[str]) -> None:
    from ctypes import wintypes as w

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class Start(ctypes.Structure):  # STARTUPINFOW
        _fields_ = [
            ("size", w.DWORD), ("_1", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR),
            ("_2", w.DWORD * 7), ("flags", w.DWORD), ("_3", w.WORD * 2), ("_4", w.LPVOID),
            ("handles", w.HANDLE * 3),
        ]  # fmt: skip

    class Made(ctypes.Structure):  # PROCESS_INFORMATION
        _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("ids", w.DWORD * 2)]

    user32.CreateWindowStationW.restype = user32.CreateDesktopW.restype = w.HANDLE
    user32.CreateWindowStationW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID]
    user32.CreateDesktopW.argtypes = [
        w.LPCWSTR, w.LPCWSTR, w.LPVOID, w.DWORD, w.DWORD, w.LPVOID,
    ]  # fmt: skip
    user32.GetProcessWindowStation.restype = w.HANDLE
    user32.SetProcessWindowStation.argtypes = [w.HANDLE]
    user32.GetUserObjectInformationW.argtypes = [
        w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, w.LPVOID,
    ]  # fmt: skip

    def must(done: object) -> object:
        if not done:
            raise ctypes.WinError(ctypes.get_last_error())
        return done

    station = user32.GetProcessWindowStation()
    if where == "station":
        station = must(user32.CreateWindowStationW(None, 0, ALL_OF_STATION, None))
        must(user32.SetProcessWindowStation(station))
    name = ctypes.create_unicode_buffer(256)
    must(user32.GetUserObjectInformationW(station, 2, name, ctypes.sizeof(name), None))
    desktop = f"{DESKTOP}{os.getpid()}"
    must(user32.CreateDesktopW(desktop, None, None, 0, ALL_OF_DESKTOP, None))

    import msvcrt

    with tempfile.TemporaryFile() as out:
        handle = msvcrt.get_osfhandle(out.fileno())
        os.set_handle_inheritable(handle, True)
        start, made = Start(), Made()
        start.size, start.flags = ctypes.sizeof(start), OWN_OUTPUT
        start.desktop = f"{name.value}\\{desktop}"
        start.handles[1] = start.handles[2] = handle
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
        must(
            kernel32.CreateProcessW(
                None, line, None, None, True, NO_CONSOLE, None, None, ctypes.byref(start),
                ctypes.byref(made),
            )
        )  # fmt: skip
        process, code = w.HANDLE(made.process), w.DWORD()
        if kernel32.WaitForSingleObject(process, int(seconds * 1000)) == 0:
            kernel32.GetExitCodeProcess(process, ctypes.byref(code))
            said: int | None = code.value
        else:
            kernel32.TerminateProcess(process, 9)
            kernel32.WaitForSingleObject(process, 10_000)
            said = None
        out.seek(0)
        sys.stdout.buffer.write(f"{said}\n".encode() + out.read().replace(b"\r\n", b"\n"))


if __name__ == "__main__":
    _main(sys.argv[1], float(sys.argv[2]), sys.argv[3:])
