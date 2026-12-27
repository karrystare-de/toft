"""What the window asks of Windows beside what Tk does: how large things are on this screen, where
to open, and who may take the front. Elsewhere each says what is so without asking."""

from __future__ import annotations

import ctypes
import sys
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple

IS_WINDOWS = sys.platform == "win32"
DOTS = 96  # to an inch, of a screen at 100 %
_PER_MONITOR = -4  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
_NEAREST = 2  # MONITOR_DEFAULTTONEAREST
ICON = Path(__file__).with_name("toft.ico")
APP = "toft.capture"  # its own place in the taskbar, not among Python's windows


class Area(NamedTuple):
    """A part of the desktop, in dots."""

    left: int
    top: int
    right: int
    bottom: int


@cache
def _user32() -> Any:
    from ctypes import wintypes as w

    user32 = ctypes.WinDLL("user32")
    user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.GetForegroundWindow.restype = w.HWND
    user32.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
    user32.MonitorFromWindow.restype = w.HMONITOR
    user32.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.c_void_p]
    user32.GetDpiForWindow.argtypes = [w.HWND]
    user32.AllowSetForegroundWindow.argtypes = [w.DWORD]
    return user32


def begin() -> None:
    """Before the first window: have it drawn sharp at the screen's own size, and as toft's own."""
    if IS_WINDOWS:
        _user32().SetProcessDpiAwarenessContext(_PER_MONITOR)
        ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(APP))


def scale_at(window: int) -> float | None:
    """How large the screen that `window` is on wants things: 1.5 at 150 %. None when nothing says
    so: a window that is gone, or another system."""
    dots = _user32().GetDpiForWindow(window) if IS_WINDOWS else 0
    return dots / DOTS if dots else None


def area_at(window: int | None = None) -> Area | None:
    """The screen that `window` is on, without the taskbar; with none, the one on which its user
    works: that of the program in front."""
    if not IS_WINDOWS:
        return None
    from ctypes import wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("all", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]

    user32 = _user32()
    info = Info(size=ctypes.sizeof(Info))
    monitor = user32.MonitorFromWindow(window or user32.GetForegroundWindow(), _NEAREST)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return None
    return Area(info.work.left, info.work.top, info.work.right, info.work.bottom)


def let_to_front(process: int) -> None:
    """Let another process take the front, which this one may as its key was just pressed."""
    if IS_WINDOWS:
        _user32().AllowSetForegroundWindow(process)


def say(title: str, text: str) -> None:
    """Say something where there is no terminal and no window of Tk's: in the system's own box."""
    if IS_WINDOWS:
        icon_and_front = 0x10 | 0x10000  # MB_ICONERROR | MB_SETFOREGROUND
        ctypes.WinDLL("user32").MessageBoxW(None, text, title, icon_and_front)
