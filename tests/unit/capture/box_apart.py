"""Starts the window as its shortcut does, with `pythonw` and no terminal, and prints what the box
of the system's says that comes instead; then it closes that box. Run by `apart.run_apart`:
the box shows on the desktop of whoever starts it, so it makes sure of that first."""

from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import time
from ctypes import wintypes as w
from pathlib import Path

from apart import is_apart

BOX, CLOSE, WORDS = "#32770", 0x10, 0xFFFF  # a dialog's class, WM_CLOSE, its text's number
user32 = ctypes.WinDLL("user32")
user32.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
user32.FindWindowExW.restype = user32.GetDlgItem.restype = w.HWND
user32.GetDlgItem.argtypes = [w.HWND, ctypes.c_int]
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]


def the_box() -> tuple[int, str] | None:
    """A box that shows, once it has its words: Windows makes them after it."""
    box = user32.FindWindowExW(None, None, BOX, None)
    said = text_of(user32.GetDlgItem(box, WORDS)) if box else ""
    return (box, said) if said else None


def text_of(window: int) -> str:
    said = ctypes.create_unicode_buffer(4096)
    user32.GetWindowTextW(window, said, len(said))
    return said.value


def main(args: list[str]) -> None:
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    ran = subprocess.Popen([pythonw, "-P", "-m", "toft.capture", *args])
    by = time.monotonic() + 40
    try:
        while (found := the_box()) is None:
            if ran.poll() is not None or time.monotonic() > by:
                print(json.dumps({"box": None, "code": ran.poll()}))
                return
            time.sleep(0.02)
        box, said = found
        title = text_of(box)
        user32.PostMessageW(box, CLOSE, 0, 0)
        print(json.dumps({"title": title, "box": said, "code": ran.wait(20)}))
    finally:
        if ran.poll() is None:
            ran.kill()


if __name__ == "__main__":
    assert is_apart(), "this desktop is the user's"
    main(sys.argv[1:])
