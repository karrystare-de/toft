"""Puts things on a clipboard and reads each as the window does; prints what it took them for. Run
by `apart.run_apart(…, own_clipboard=True)` alone: anywhere else the clipboard is the user's. It
makes sure of that first."""

from __future__ import annotations

import ctypes
import json
import struct
import sys
import threading
from ctypes import wintypes as w
from datetime import datetime
from pathlib import Path

from toft.capture import clipboard

NOW = datetime(2026, 12, 24, 14, 5)
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GlobalAlloc.argtypes, kernel32.GlobalAlloc.restype = [w.UINT, ctypes.c_size_t], w.HGLOBAL
kernel32.GlobalLock.argtypes, kernel32.GlobalLock.restype = [w.HGLOBAL], w.LPVOID
kernel32.GlobalUnlock.argtypes = [w.HGLOBAL]
user32.SetClipboardData.argtypes, user32.SetClipboardData.restype = [w.UINT, w.HANDLE], w.HANDLE
user32.GetProcessWindowStation.restype = w.HANDLE
user32.CreateWindowExW.argtypes = [
    w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, w.HMENU, w.HANDLE,
    w.LPVOID,
]  # fmt: skip
user32.CreateWindowExW.restype = w.HWND
user32.OpenClipboard.argtypes = [w.HWND]
user32.GetUserObjectInformationW.argtypes = [
    w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, w.LPVOID,
]  # fmt: skip
DIB = 8


def is_own() -> bool:
    name = ctypes.create_unicode_buffer(256)
    user32.GetUserObjectInformationW(user32.GetProcessWindowStation(), 2, name, 512, None)
    return bool(name.value) and name.value.lower() != "winsta0"


def put(**things: bytes) -> None:
    named = {"html": "HTML Format", "png": "PNG"}
    numbers = {"text": clipboard.TEXT, "files": clipboard.FILES, "dib": DIB}
    assert user32.OpenClipboard(None)
    assert user32.EmptyClipboard()
    for name, data in things.items():
        number = numbers.get(name) or user32.RegisterClipboardFormatW(named[name])
        handle = kernel32.GlobalAlloc(2, len(data))
        ctypes.memmove(kernel32.GlobalLock(handle), data, len(data))
        kernel32.GlobalUnlock(handle)
        assert user32.SetClipboardData(number, handle), ctypes.get_last_error()
    user32.CloseClipboard()


def text(said: str) -> bytes:
    return (said + "\0").encode("utf-16-le")


def files(*paths: str) -> bytes:
    return struct.pack("<Iiiii", 20, 0, 0, 0, 1) + text("\0".join(paths) + "\0")


def dib(wide: int, high: int, dots: bytes) -> bytes:
    """24 bits a dot, the lowest row first, as most programs have it."""
    row = (wide * 3 + 3) // 4 * 4
    head = struct.pack("<IiiHHIIiiII", 40, wide, high, 1, 24, 0, 0, 0, 0, 0, 0)
    return head + b"".join(
        dots[at : at + wide * 3].ljust(row, b"\0") for at in range(0, len(dots), wide * 3)
    )


def seen() -> object:
    got = clipboard.read(None, NOW)
    if isinstance(got, str):
        return got
    if isinstance(got, clipboard.Files):
        one = got.files[0] if got.files else None
        return [[file.name, file.size, file.is_picture] for file in got.files] + [
            got.folders,
            one.data.hex() if one is not None and one.data else None,
        ]
    return got.code


if __name__ == "__main__":
    assert is_own(), "this clipboard is the user's"
    folder = Path(sys.argv[1])
    said = {}
    user32.OpenClipboard(None)
    user32.EmptyClipboard()
    user32.CloseClipboard()
    said["nothing"] = seen()
    put(text=text("Tiếng Việt 🙂\r\nhai"))
    said["text"] = seen()
    put(files=files(str(folder / "Báo cáo.csv"), str(folder)))
    said["files"] = seen()
    # two dots wide, two high: below red and green, above blue and white
    red, green, blue, white = (
        bytes(one) for one in ((0, 0, 255), (0, 255, 0), (255, 0, 0), (255,) * 3)
    )
    put(dib=dib(2, 2, red + green + blue + white))
    said["picture"] = seen()
    put(png=b"\x89PNG as it is", dib=dib(2, 2, red * 4))
    said["png"] = seen()
    put(text=text("a\tb"), html=b"<table>", dib=dib(2, 2, red * 4))
    said["cells"] = seen()
    put(text=text("words" * 300_000))
    said["long"] = seen()
    has_it, is_seen = threading.Event(), threading.Event()

    def holds() -> None:
        """As another program does: by a window of its own, which shows nowhere."""
        window = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
        if user32.OpenClipboard(window):
            has_it.set()
            is_seen.wait(20)
            user32.CloseClipboard()

    other = threading.Thread(target=holds)
    other.start()
    assert has_it.wait(20)
    said["busy"] = seen()
    is_seen.set()
    other.join()
    print(json.dumps(said))
