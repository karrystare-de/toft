"""Keeps one text on this machine's clipboard for a while, then takes it off.

    python -I -S holder.py SECONDS

A program of its own, started by `system.py`: `toft vault copy` has ended long before the time
is up, and on Linux a text is on the clipboard only while the program that offers it runs. It
imports the standard library alone, so it starts at once and nothing of toft is loaded with a
secret in its memory. It writes no file, and says one word a line on stdout:

1. `ready`, or `unusable` when nobody could paste from here; then it ends.
2. It reads the text on stdin: its length in bytes, a line of its own, then the text. Less than
   that is no text: whoever started it gave up, and it ends, having touched nothing.
3. `copied`; or `busy` (another program holds the clipboard) or `failed`, and it ends, with
   nothing of the text left there; or `unsure`: it can't tell whether the text is there, and
   goes on trying to take it off.

It then waits, and its exit code says how that went: `CLEARED`, `CHANGED` or `LEFT`. If it is
killed first, Linux takes the text off with it, and Windows and macOS keep it until something
else is copied.

Each system's part is a `Board`: `WindowsBoard` calls user32, `MacBoard` runs `osascript`, and
`LinuxBoard` owns the X11 selection with the standard library's tkinter. Each marks the text as a
secret, in the way the programs there that keep a history look for.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from typing import IO, Any, Protocol

CLEARED, CHANGED, LEFT = 0, 3, 4  # it took the text off; something else is there; it could not
NOTHING_COPIED = 5

READY, UNUSABLE, COPIED, BUSY = "ready", "unusable", "copied", "busy"
FAILED, UNSURE = "failed", "unsure"  # nothing of the text is there; nobody can tell
CLEAR_TRIES = 40  # how often it tries to take the text off while another program is in the way


class Refused(Exception):
    """The clipboard can't take the text, or give it back: `word` is what stdout says of it."""

    def __init__(self, word: str) -> None:
        super().__init__(word)
        self.word = word


class Board(Protocol):
    """One system's clipboard."""

    step_s: float  # how long between two looks at whether the text is still there

    def open(self) -> None:
        """Make sure that somebody can paste from it; Refused(UNUSABLE) when nobody can."""
        ...

    def put(self, text: str) -> None:
        """Put the text there, marked; Refused when that can't be done, with none of it there,
        but for Refused(UNSURE): then it may be."""
        ...

    def ours(self) -> bool:
        """Whether it still seems to be there."""
        ...

    def clear(self) -> bool:
        """Take it off; False when something else is there. Refused(BUSY) to try again."""
        ...

    def wait(self, seconds: float) -> None: ...


# -- Windows ----------------------------------------------------------------------------------

CF_UNICODETEXT = 13
# What a program that keeps a clipboard history, or sends the clipboard to another machine,
# looks for: Windows' own three (learn.microsoft.com, "Clipboard formats", "Cloud Clipboard and
# Clipboard History Formats"), and the one older clipboard managers know.
_NO = (0).to_bytes(4, "little")  # a DWORD
WINDOWS_MARKS = {
    "ExcludeClipboardContentFromMonitorProcessing": _NO,  # its being there is what counts
    "CanIncludeInClipboardHistory": _NO,
    "CanUploadToCloudClipboard": _NO,
    "Clipboard Viewer Ignore": _NO,
}
OURS = "toft.vault.copy"  # the format that tells this text from any other: a random number


class Win32:
    """The calls of user32 and kernel32 that `WindowsBoard` makes, each as Windows has it."""

    MESSAGE_ONLY = -3  # HWND_MESSAGE: a window nobody sees
    MOVEABLE = 0x0002  # GMEM_MOVEABLE, as the clipboard wants its memory
    STATION_FLAGS = 1  # UOI_FLAGS
    VISIBLE = 0x0001  # WSF_VISIBLE: the station with the screen, not a service's or ssh's

    def __init__(self, user32: Any = None) -> None:
        from ctypes import wintypes as w

        size, text = ctypes.c_size_t, w.LPCWSTR
        self.user32 = user32 or ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        four = [ctypes.c_int] * 4
        for dll, name, takes, gives in (
            (
                self.user32,
                "CreateWindowExW",
                [w.DWORD, text, text, w.DWORD, *four, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID],
                w.HWND,
            ),
            (self.user32, "DestroyWindow", [w.HWND], w.BOOL),
            (self.user32, "OpenClipboard", [w.HWND], w.BOOL),
            (self.user32, "CloseClipboard", [], w.BOOL),
            (self.user32, "EmptyClipboard", [], w.BOOL),
            (self.user32, "RegisterClipboardFormatW", [text], w.UINT),
            (self.user32, "IsClipboardFormatAvailable", [w.UINT], w.BOOL),
            (self.user32, "SetClipboardData", [w.UINT, w.HANDLE], w.HANDLE),
            (self.user32, "GetClipboardData", [w.UINT], w.HANDLE),
            (self.user32, "GetProcessWindowStation", [], w.HANDLE),
            (
                self.user32,
                "GetUserObjectInformationW",
                [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, w.LPDWORD],
                w.BOOL,
            ),
            (self.kernel32, "GlobalAlloc", [w.UINT, size], w.HGLOBAL),
            (self.kernel32, "GlobalLock", [w.HGLOBAL], w.LPVOID),
            (self.kernel32, "GlobalUnlock", [w.HGLOBAL], w.BOOL),
            (self.kernel32, "GlobalSize", [w.HGLOBAL], size),
            (self.kernel32, "GlobalFree", [w.HGLOBAL], w.HGLOBAL),
        ):
            function = getattr(dll, name)
            function.argtypes, function.restype = takes, gives

    def has_screen(self) -> bool:
        """Whether this process is in the session of somebody who can paste."""
        flags = (ctypes.c_uint32 * 3)()  # USEROBJECTFLAGS: fInherit, fReserved, dwFlags
        station = self.user32.GetProcessWindowStation()
        told = self.user32.GetUserObjectInformationW(
            station, self.STATION_FLAGS, flags, ctypes.sizeof(flags), None
        )
        return bool(told) and bool(flags[2] & self.VISIBLE)

    def window(self) -> int | None:
        """A window for the clipboard to belong to while it is filled: with none, Windows
        refuses the text."""
        return self.user32.CreateWindowExW(
            0, "STATIC", None, 0, 0, 0, 0, 0, self.MESSAGE_ONLY, None, None, None
        )

    def destroy(self, window: int) -> None:
        self.user32.DestroyWindow(window)

    def open(self, window: int | None) -> bool:
        return bool(self.user32.OpenClipboard(window))

    def close(self) -> None:
        self.user32.CloseClipboard()

    def empty(self) -> bool:
        return bool(self.user32.EmptyClipboard())

    def format(self, name: str) -> int:
        return int(self.user32.RegisterClipboardFormatW(name))

    def has(self, format: int) -> bool:
        return bool(self.user32.IsClipboardFormatAvailable(format))

    def set(self, format: int, data: bytes) -> bool:
        """Give Windows `data` under `format`: the memory is Windows' from then on, and this
        process's again only when it was refused."""
        memory = self.filled(data)
        if memory is None:
            return False
        if self.user32.SetClipboardData(format, memory):
            return True
        self.kernel32.GlobalFree(memory)
        return False

    def get(self, format: int) -> bytes | None:
        memory = self.user32.GetClipboardData(format)  # Windows' own: never freed here
        return self.read(memory) if memory else None

    def filled(self, data: bytes) -> int | None:
        """New memory holding `data`."""
        memory = self.kernel32.GlobalAlloc(self.MOVEABLE, len(data))
        if not memory:
            return None
        at = self.kernel32.GlobalLock(memory)
        if not at:
            self.kernel32.GlobalFree(memory)
            return None
        ctypes.memmove(at, data, len(data))
        self.kernel32.GlobalUnlock(memory)
        return memory

    def read(self, memory: int) -> bytes | None:
        """What `memory` holds, and after it what Windows rounded its size up by."""
        at = self.kernel32.GlobalLock(memory)
        if not at:
            return None
        try:
            return ctypes.string_at(at, self.kernel32.GlobalSize(memory))
        finally:
            self.kernel32.GlobalUnlock(memory)


class WindowsBoard:
    """Windows' clipboard. The marks, a number of this copy's own and the text go in while it is
    open once, so no other program can see the text without the marks. Whether it is still there
    is told by that number, read with the clipboard open: nothing can change it before it is
    emptied. (A sequence number would be read after the clipboard is closed, when another
    program may have changed it already.)"""

    step_s = 0.5
    TRIES, RETRY_S = 20, 0.05  # another program has it open for a moment at a time

    def __init__(self, win: Any = None, sleep: Callable[[float], None] = time.sleep) -> None:
        self.win = win or Win32()
        self.sleep = sleep
        self.number = os.urandom(16)

    def open(self) -> None:
        if not self.win.has_screen():
            raise Refused(UNUSABLE)

    def put(self, text: str) -> None:
        if "\0" in text:  # Windows ends a text there: half a password is worse than none
            raise Refused(FAILED)
        marks = {self.win.format(name): data for name, data in WINDOWS_MARKS.items()}
        whole = {
            **marks,
            self.win.format(OURS): self.number,
            CF_UNICODETEXT: (text + "\0").encode("utf-16-le"),
        }
        window = self.win.window()
        if not window:
            raise Refused(FAILED)
        try:
            with self._opened(window):
                self._fill(whole)
        finally:
            # not kept: a program that empties the clipboard waits for the window it belongs to
            self.win.destroy(window)

    def _fill(self, whole: dict[int, bytes]) -> None:
        """All of `whole`, or nothing: never the text without its marks."""
        done = False
        try:
            done = (
                0 not in whole  # a format Windows would not register
                and self.win.empty()
                and all(self.win.set(format, data) for format, data in whole.items())
            )
        finally:
            if not done:
                self.win.empty()
        if not done:
            raise Refused(FAILED)

    def ours(self) -> bool:
        return self.win.has(self.win.format(OURS))

    def clear(self) -> bool:
        with self._opened(None):
            found = self.win.get(self.win.format(OURS))
            if found is None or found[: len(self.number)] != self.number:
                return False
            if not self.win.empty():
                raise Refused(BUSY)
            return True

    def wait(self, seconds: float) -> None:
        self.sleep(seconds)

    @contextlib.contextmanager
    def _opened(self, window: int | None) -> Iterator[None]:
        for _ in range(self.TRIES):
            if self.win.open(window):
                break
            self.sleep(self.RETRY_S)
        else:
            raise Refused(BUSY)
        try:
            yield
        finally:
            self.win.close()


# -- macOS ------------------------------------------------------------------------------------


class MacBoard:
    """macOS' pasteboard, through `osascript`, which every Mac has. The script goes in on its
    stdin, the text in it, so no other program sees either. `prepareForNewContentsWithOptions(1)`
    (NSPasteboardContentsCurrentHostOnly) keeps the text off the owner's other devices, and the
    types of nspasteboard.org ask clipboard managers to keep none of it.

    Whether the text is still there is told by the pasteboard's change count, which `PUT` gives.
    One that was ended before it said so may have put the text there: a type that has a random
    number of this copy's in its name goes in before the text, so where it is not, the text is not
    either. It is looked for by its name: nothing of what is on the pasteboard is read."""

    step_s = 5.0  # each look starts a program
    PUT = """
ObjC.import('AppKit');
const text = %s;
const mark = %s;
const board = $.NSPasteboard.generalPasteboard;
board.prepareForNewContentsWithOptions(1);
const kept = board.setStringForType('', mark)
  && board.setStringForType('', 'org.nspasteboard.ConcealedType')
  && board.setStringForType('', 'org.nspasteboard.TransientType')
  && board.setStringForType(text, 'public.utf8-plain-text');
if (!kept) board.clearContents;
kept ? 'copied ' + board.changeCount : 'failed';
"""
    LOOK = """
ObjC.import('AppKit');
'count ' + $.NSPasteboard.generalPasteboard.changeCount;
"""
    CLEAR = """
ObjC.import('AppKit');
const [count, before, mark] = %s;
const board = $.NSPasteboard.generalPasteboard;
const now = String(board.changeCount);
const ours = count ? now === count
  : ObjC.unwrap(board.availableTypeFromArray($([mark]))) === mark;
if (ours) board.clearContents;
ours ? 'cleared' : now === before ? 'untouched' : 'changed';
"""

    def __init__(
        self,
        run: Callable[[str], str | None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.run = run or osascript
        self.sleep = sleep
        self.count = ""  # of what is on it, with this text; "" while that is not known
        self.before = ""  # as it was opened
        self.mark = f"{OURS}.{os.urandom(16).hex()}"

    def open(self) -> None:
        count = self._count()
        if count is None:
            raise Refused(UNUSABLE)
        self.before = count

    def put(self, text: str) -> None:
        script = self.PUT % (json.dumps(text), json.dumps(self.mark))
        said, _, count = (self.run(script) or "").partition(" ")
        if said == "copied" and count.isdigit():
            self.count = count
            return
        if said != "failed" and self._take_off() not in ("cleared", "untouched"):
            raise Refused(UNSURE)
        raise Refused(FAILED)

    def ours(self) -> bool:
        return self._count() in (None, self.count)  # None: not told, so `clear` finds out

    def clear(self) -> bool:
        said = self._take_off()
        if said not in ("cleared", "untouched", "changed"):
            raise Refused(BUSY)
        return said == "cleared"

    def wait(self, seconds: float) -> None:
        self.sleep(seconds)

    def _take_off(self) -> str | None:
        return self.run(self.CLEAR % json.dumps([self.count, self.before, self.mark]))

    def _count(self) -> str | None:
        """How often the pasteboard has changed: a number of its own for what is on it."""
        said, _, count = (self.run(self.LOOK) or "").partition(" ")
        return count if said == "count" and count.isdigit() else None


def osascript(script: str) -> str | None:
    """What `script` (JavaScript for Automation) gives; None when it fails. Neither it nor what
    `osascript` says of it is told to anyone: the script may hold the text."""
    try:
        done = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-"],
            input=script.encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.decode(errors="replace").strip() if done.returncode == 0 else None


# -- Linux ------------------------------------------------------------------------------------


class LinuxBoard:
    """The CLIPBOARD selection of X11, which XWayland gives a Wayland desktop too. Its owner
    hands the text to each program that pastes it, so the text is there for as long as this
    program runs, and nowhere else. (`wl-copy`, Wayland's own, first writes what it is given to a
    file.) KDE's clipboard history looks for `x-kde-passwordManagerHint`, and others with it."""

    step_s = 0.05  # a program that pastes waits for the answer
    TEXT = "STRING"  # Tk offers UTF8_STRING with it
    MARK = "x-kde-passwordManagerHint"

    def __init__(
        self, connect: Callable[[], Any] | None = None, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self.connect = connect or tk_window
        self.sleep = sleep
        self.held = False

    def open(self) -> None:
        self.window = self.connect()
        if self.window is None:
            raise Refused(UNUSABLE)
        self.window.withdraw()

    def put(self, text: str) -> None:
        for target, value in ((self.TEXT, text), (self.MARK, "secret")):
            self.window.selection_handle(_part_of(value), selection="CLIPBOARD", type=target)
        self.held = True  # before it is said: another program may take it at once
        self.window.selection_own(selection="CLIPBOARD", command=self._lost)
        self.window.update()

    def ours(self) -> bool:
        return self.held

    def clear(self) -> bool:
        self.window.update()  # what was copied last may not have been told yet
        if not self.held:
            return False
        self.window.selection_clear(selection="CLIPBOARD")
        self.window.destroy()
        return True

    def wait(self, seconds: float) -> None:
        self.sleep(seconds)
        self.window.update()  # answers who pastes, and hears who copies

    def _lost(self) -> None:
        self.held = False


def _part_of(value: str) -> Callable[[str, str], str]:
    """Gives X11 `value` in the parts it asks for."""
    return lambda start, most: value[int(start) : int(start) + int(most)]


def tk_window() -> Any:
    """A window on this machine's screen; None when there is none, or no tkinter."""
    try:
        import tkinter
    except ImportError:
        return None
    try:
        return tkinter.Tk(className="toft")
    except tkinter.TclError:
        return None


# -- the program ------------------------------------------------------------------------------


def board_of(platform: str) -> Board:
    if platform == "win32":
        return WindowsBoard()
    if platform == "darwin":
        return MacBoard()
    return LinuxBoard()


class Clock(Protocol):
    def time(self) -> float: ...

    def monotonic(self) -> float: ...


class Until:
    """The end of `seconds` from now, by the clock on the wall or the one that never goes back,
    whichever gets there first: the second one may stand still while the machine sleeps."""

    def __init__(self, seconds: float, clock: Clock) -> None:
        self.clock = clock
        self.wall, self.steady = clock.time() + seconds, clock.monotonic() + seconds

    def left(self) -> float:
        return max(0.0, min(self.wall - self.clock.time(), self.steady - self.clock.monotonic()))


def hold(board: Board, seconds: float, clock: Clock) -> int:
    """Wait until the text is no longer there, or its time is up, and then take it off."""
    until = Until(seconds, clock)
    while (left := until.left()) > 0:
        if not board.ours():
            return CHANGED
        board.wait(min(board.step_s, left))
    return take_off(board)


def take_off(board: Board) -> int:
    for _ in range(CLEAR_TRIES):
        with contextlib.suppress(Refused):
            return CLEARED if board.clear() else CHANGED
        board.wait(0.5)
    return LEFT


def read_text(stream: IO[bytes]) -> str | None:
    """The text whoever started this sent; None when they gave up before all of it was sent."""
    length = stream.readline().strip()
    if not length.isdigit():
        return None
    data = stream.read(int(length))
    return data.decode() if len(data) == int(length) else None


class Holder:
    """One text, from its coming in on `stdin` to its being taken off."""

    def __init__(self, board: Board, stdin: IO[bytes], stdout: IO[bytes], clock: Clock) -> None:
        self.board, self.stdin, self.stdout, self.clock = board, stdin, stdout, clock

    def run(self, seconds: float) -> int:
        try:
            self.board.open()
            self.say(READY)
            text = read_text(self.stdin)
            if text is None:
                return NOTHING_COPIED
            self.board.put(text)
        except Refused as exc:
            self.say(exc.word)
            return take_off(self.board) if exc.word == UNSURE else NOTHING_COPIED
        del text
        self.say(COPIED)
        return hold(self.board, seconds, self.clock)

    def say(self, word: str) -> None:
        # nobody listens any more: a text that is on the clipboard is still taken off
        with contextlib.suppress(OSError):
            self.stdout.write(word.encode() + b"\n")
            self.stdout.flush()


def main(argv: list[str], board: Board | None = None) -> int:
    seconds = float(argv[0])
    holder = Holder(board or board_of(sys.platform), sys.stdin.buffer, sys.stdout.buffer, time)
    return holder.run(seconds)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
