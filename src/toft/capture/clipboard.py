"""What is pasted into the window: a text, files, or a picture, by the rule of the console's box.
Tk knows a text alone, so Windows is asked itself; elsewhere a paste is a text."""

from __future__ import annotations

import contextlib
import ctypes
import struct
import sys
import time
import tkinter as tk
import zlib
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from toft.capture.thoughts import File
from toft.capture.words import Why, human_size, name_of_file

TEXT_MAX = 900_000  # bytes: a draft holds a little more, and what is in none can be lost
BUSY_S = 0.5  # another program may be at the clipboard, for a moment
TEXT, BITMAP, FILES = 13, 2, 15  # CF_UNICODETEXT, CF_BITMAP, CF_HDROP

type What = Literal["files", "picture", "text"]


@dataclass(frozen=True)
class Files:
    files: tuple[File, ...]
    folders: int = 0


def read(root: tk.Misc, now: datetime) -> str | Files | Why:
    """What Ctrl+V puts in; an empty text for a clipboard that has none of these."""
    if sys.platform == "win32":
        got = _read_windows(now)
    else:
        got = ""
        with contextlib.suppress(tk.TclError):
            got = root.clipboard_get()
    return as_typed(got) if isinstance(got, str) else got


def as_typed(text: str) -> str | Why:
    """A text with the ends of its lines as the box has them, and without the mark that some files
    begin with; refused when it is too long to be kept as one types."""
    size = len(text.encode("utf-8", "surrogatepass"))
    if size > TEXT_MAX:
        return Why(
            "TEXT_TOO_LONG",
            f"{human_size(size)} of text is more than a capture takes",
            "Save it as a file, and give that.",
        )
    text = text.removeprefix("\ufeff").replace("\0", "")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def file_at(path: Path) -> File:
    try:
        size = path.stat().st_size
    except OSError:  # it is gone, or another's: capturing it says so
        size = 0
    return File(path.name, size, path=path)


def files_at(paths: Collection[Path]) -> Files:
    folders = [one for one in paths if one.is_dir()]
    return Files(tuple(file_at(one) for one in paths if one not in folders), len(folders))


def what_is(there: Collection[str]) -> What | None:
    """What a clipboard with these is taken for. Cells of Excel and a part of a web page come as a
    text, as a page, and as a picture of it too: those are a text."""
    if "files" in there:
        return "files"
    if "picture" in there and not {"text", "page"} <= set(there):
        return "picture"
    return "text" if "text" in there else None


def png(wide: int, high: int, bgrx: bytes) -> bytes:
    """A picture of the clipboard, as a file: four bytes for a dot, as Windows has them."""
    rgb = bytearray(wide * high * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgrx[2::4], bgrx[1::4], bgrx[0::4]
    row = wide * 3
    rows = b"".join(b"\0" + rgb[at : at + row] for at in range(0, len(rgb), row))

    def chunk(kind: bytes, body: bytes) -> bytes:
        said = kind + body
        return struct.pack(">I", len(body)) + said + struct.pack(">I", zlib.crc32(said))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", wide, high, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows, 6))
        + chunk(b"IEND", b"")
    )


# -- Windows' own ---------------------------------------------------------------------------------


def _read_windows(now: datetime) -> str | Files | Why:
    user32, kernel32, _ = _dlls()
    with _opened(user32) as is_open:
        if not is_open:
            return Why(
                "CLIPBOARD_BUSY",
                "another program is at the clipboard just now",
                "Paste it once more.",
            )
        page, as_png = (user32.RegisterClipboardFormatW(one) for one in ("HTML Format", "PNG"))
        formats = {TEXT: "text", FILES: "files", page: "page", BITMAP: "picture", as_png: "picture"}
        there = {n: name for n, name in formats.items() if user32.IsClipboardFormatAvailable(n)}
        what = what_is(there.values())
        paths = _paths(user32.GetClipboardData(FILES)) if what == "files" else []
        if what == "text":
            held = _bytes(kernel32, user32.GetClipboardData(TEXT))
            return held.decode("utf-16-le", "replace").partition("\0")[0]
        if what is None:
            return ""
        # a program that knows better has the file itself there: what shows through stays so too
        has_png = what == "picture" and as_png in there
        data = _bytes(kernel32, user32.GetClipboardData(as_png)) if has_png else b""
        if what == "picture" and not data.startswith(b"\x89PNG"):
            bitmap = _bitmap(user32.GetClipboardData(BITMAP))
    if what == "files":  # one on a share may take long: no other program waits for it meanwhile
        return files_at(paths)
    if not data.startswith(b"\x89PNG"):
        if bitmap is None:
            return Why(
                "PICTURE_NOT_READ",
                "the clipboard says that it has a picture, and gives none",
                "Copy it again; or save it as a file, and give that.",
            )
        data = png(*bitmap)
    return Files((File(name_of_file("", True, now), len(data), is_picture=True, data=data),))


@contextmanager
def _opened(user32: Any) -> Iterator[bool]:
    by = time.monotonic() + BUSY_S
    while not (is_open := bool(user32.OpenClipboard(None))) and time.monotonic() < by:
        time.sleep(0.02)
    try:
        yield is_open
    finally:
        if is_open:
            user32.CloseClipboard()


def _bytes(kernel32: Any, handle: int | None) -> bytes:
    at = kernel32.GlobalLock(handle) if handle else None
    if not at:
        return b""
    try:
        return ctypes.string_at(at, kernel32.GlobalSize(handle))
    finally:
        kernel32.GlobalUnlock(handle)


def _paths(handle: int | None) -> list[Path]:
    shell32 = ctypes.WinDLL("shell32")
    shell32.DragQueryFileW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_uint,
    ]
    if not handle:
        return []
    paths = []
    for n in range(shell32.DragQueryFileW(handle, 0xFFFFFFFF, None, 0)):
        room = shell32.DragQueryFileW(handle, n, None, 0) + 1
        said = ctypes.create_unicode_buffer(room)
        shell32.DragQueryFileW(handle, n, said, room)
        paths.append(Path(said.value))
    return paths


def _bitmap(handle: int | None) -> tuple[int, int, bytes] | None:
    """A picture's width, height and dots, whatever kind of a bitmap it is: Windows turns it."""
    _, _, gdi32 = _dlls()
    size = (ctypes.c_long * 8)()  # a BITMAP: its second and third are the width and the height
    if not handle or not gdi32.GetObjectW(handle, 32, size):
        return None
    wide, high = size[1], size[2]
    head = struct.pack("<IiiHHIIiiII", 40, wide, -high, 1, 32, 0, 0, 0, 0, 0, 0)
    info = ctypes.create_string_buffer(head, len(head) + 1024)
    dots = ctypes.create_string_buffer(wide * high * 4)
    screen = gdi32.CreateCompatibleDC(None)
    try:
        lines = gdi32.GetDIBits(screen, handle, 0, high, dots, info, 0)
    finally:
        gdi32.DeleteDC(screen)
    return (wide, high, dots.raw) if lines == high else None


def _dlls() -> tuple[Any, Any, Any]:
    from ctypes import wintypes as w

    user32, kernel32, gdi32 = (ctypes.WinDLL(one) for one in ("user32", "kernel32", "gdi32"))
    user32.OpenClipboard.argtypes = [w.HWND]
    user32.GetClipboardData.argtypes, user32.GetClipboardData.restype = [w.UINT], w.HANDLE
    user32.RegisterClipboardFormatW.argtypes = [w.LPCWSTR]
    kernel32.GlobalLock.argtypes, kernel32.GlobalLock.restype = [w.HGLOBAL], w.LPVOID
    kernel32.GlobalUnlock.argtypes = [w.HGLOBAL]
    kernel32.GlobalSize.argtypes, kernel32.GlobalSize.restype = [w.HGLOBAL], ctypes.c_size_t
    gdi32.GetObjectW.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID]
    gdi32.CreateCompatibleDC.argtypes, gdi32.CreateCompatibleDC.restype = [w.HDC], w.HDC
    gdi32.DeleteDC.argtypes = [w.HDC]
    gdi32.GetDIBits.argtypes = [
        w.HDC, w.HBITMAP, w.UINT, w.UINT, w.LPVOID, w.LPVOID, w.UINT,
    ]  # fmt: skip
    return user32, kernel32, gdi32
