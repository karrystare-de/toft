"""A shortcut in Windows' Start menu that opens the window by a key, from any program. Windows
itself listens for the key (Explorer, which reads the shortcuts there): no program of toft's waits
for it.

toft makes none by itself: `toft capture --shortcut` does, and `--shortcut remove` takes away the
one that it made. A home has one: it is found again by the home that its command names, so one of
another toft on this computer is never touched."""

from __future__ import annotations

import ctypes
import os
import re
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from subprocess import list2cmdline
from typing import Any

from toft.capture.windows import ICON
from toft.capture.windows import folder as windows_folder
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id

KEY = "Ctrl+Alt+J"  # the one that is offered
REMOVE = "remove"
NAME = "toft Quick capture"
_KEY = re.compile(r"(?:ctrl\s*\+\s*alt\s*\+\s*)?([a-z0-9])", re.IGNORECASE)
_HAVE_KEYS = {
    "start menu": "**/*.lnk", "start menu of all": "**/*.lnk",
    "desktop": "*.lnk", "desktop of all": "*.lnk",
}  # fmt: skip
_CTRL_ALT = 0x600  # HOTKEYF_CONTROL | HOTKEYF_ALT, of a shortcut's key
_KEY_AT = 0x40  # where a shortcut's file has its key


@dataclass(frozen=True)
class Shortcut:
    """What was made, or taken away."""

    path: Path
    key: str
    command: str
    was: str | None = None  # the key of the one it takes the place of


def read_key(said: str) -> str:
    """`Ctrl+Alt+J` for that, `ctrl+alt+j` or `J`: Windows gives a shortcut a letter or a number
    with Ctrl and Alt, and no space bar."""
    if (found := _KEY.fullmatch(said.strip())) is None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "a shortcut's key is Ctrl+Alt and a letter or a number",
            f"Give it as {KEY}, or the letter alone. To take the shortcut away: "
            f"toft capture --shortcut {REMOVE}",
        )
    return f"Ctrl+Alt+{found[1].upper()}"


def command_of(home: Path) -> list[str]:
    """What opens the window of `home`: the Python of this toft, on Windows the one that opens no
    terminal."""
    python = Path(sys.executable)
    if sys.platform == "win32" and (quiet := python.with_name("pythonw.exe")).exists():
        python = quiet
    return [str(python), "-P", "-m", "toft.capture", "--home", str(home.absolute())]


def make(home: Path, said: str = KEY, *, dry_run: bool = False) -> Shortcut:
    """Have a shortcut for `home` by this key, in the place of the one there is."""
    key = read_key(said)
    folder = _folder(home)
    command = command_of(home)
    _refuse_variables(command)
    before = _ours(folder, home)
    _refuse_taken(key, before)
    path = before or next(one for one in _names(folder) if not one.exists())
    was = _key_in(path) if before else None
    if not dry_run:
        _write(path, command, home, key)
    return Shortcut(path, key, list2cmdline(command), was)


def remove(home: Path, *, dry_run: bool = False) -> Shortcut:
    path = _ours(_folder(home), home)
    if path is None:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "SHORTCUT_NOT_FOUND",
            "the Start menu has no shortcut of toft's for this TOFT_HOME",
            "Make one: toft capture --shortcut. One that you moved or made yourself is yours to "
            "take away.",
        )
    gone = Shortcut(path, _key_in(path) or "", list2cmdline(command_of(home)))
    if not dry_run:
        try:
            path.unlink()
        except OSError as exc:
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "SHORTCUT_NOT_REMOVED",
                f"Windows did not delete the shortcut: {_why(exc)}",
                f"Look whether it is read-only, or delete it yourself: {path}",
            ) from exc
        _tell(path, is_gone=True)
    return gone


def elsewhere(home: Path) -> HandlerError:
    """How the key is made where there is no such Start menu."""
    import shlex

    command = shlex.join(command_of(home))
    how = "In your desktop's settings for the keyboard, add a shortcut of your own that runs:"
    if sys.platform == "darwin":
        how = (
            "In the Shortcuts app, make a shortcut with “Run Shell Script”, and give it a keyboard "
            "shortcut. The script:"
        )
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "SHORTCUT_ON_WINDOWS_ONLY",
        "toft makes a shortcut in the Start menu of Windows alone",
        f"{how} {command}",
    )


def _folder(home: Path) -> Path:
    if sys.platform != "win32":
        raise elsewhere(home)
    folder = windows_folder("programs")
    if folder is None or not folder.is_dir():
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "START_MENU_NOT_FOUND",
            "your Start menu's folder is not where Windows has it",
            "Make the shortcut by hand: right-click the desktop, New, Shortcut. What it runs: "
            f"{list2cmdline(command_of(home))}",
        )
    return folder


def _refuse_variables(command: Sequence[str]) -> None:
    """Windows puts its own words in the place of `%TEMP%` in what a shortcut runs, and has no way
    to say that a name has it so: the shortcut would open the window of another home."""
    if found := re.search(r"%[^%]+%", " ".join(command)):
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "SHORTCUT_PATH_REFUSED",
            f"a shortcut can't lead to a folder with {found[0]} in its name, which Windows takes "
            "for one of its variables",
            "Give that folder another name: it is in the path of TOFT_HOME, or of toft itself.",
        )


def _names(folder: Path) -> Iterator[Path]:
    yield folder / f"{NAME}.lnk"
    for n in range(2, 100):
        yield folder / f"{NAME} ({n}).lnk"


def _ours(folder: Path, home: Path) -> Path | None:
    """toft's shortcut for `home`, whichever of its names it has."""
    wanted = os.path.normcase(home.absolute())
    for path in _names(folder):
        if path.exists() and _home_in(path) == wanted:
            return path
    return None


def _home_in(path: Path) -> str | None:
    """The home that a shortcut's command names; None when it is none of toft's window."""
    said = _arguments(path)
    found = re.search(r'-m toft\.capture --home (?:"([^"]+)"|(\S+))', said)
    return os.path.normcase(found[1] or found[2]) if found else None


def _refuse_taken(key: str, ours: Path | None) -> None:
    """One key opens one shortcut, and Windows doesn't say which: so not one that another has. It
    looks for keys in the Start menus, and on the desktops but not in folders there."""
    for name, pattern in _HAVE_KEYS.items():
        if (place := windows_folder(name)) is None:
            continue
        for path in place.glob(pattern):
            if path != ours and _key_in(path) == key:
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "KEY_TAKEN",
                    f"{key} is the key of another shortcut: {path.stem}",
                    "Give another letter: toft capture --shortcut Ctrl+Alt+K",
                )


def _key_in(path: Path) -> str | None:
    """The key of a shortcut, from its file: `Ctrl+Alt+J`. None for none, and for one with other
    keys than Ctrl and Alt."""
    try:
        with path.open("rb") as file:
            head = file.read(_KEY_AT + 2)
    except OSError:  # one of somebody else's
        return None
    number = int.from_bytes(head[_KEY_AT:], "little")
    letter = chr(number & 0xFF)
    is_ours = number & 0xFF00 == _CTRL_ALT and letter.isascii() and letter.isalnum()
    return f"Ctrl+Alt+{letter}" if is_ours else None


def _why(exc: OSError) -> str:
    return exc.strerror or type(exc).__name__


# -- Windows' own way of writing one ---------------------------------------------------------------

_LINK = "{00021401-0000-0000-C000-000000000046}"
_AS_LINK = "{000214F9-0000-0000-C000-000000000046}"
_AS_FILE = "{0000010B-0000-0000-C000-000000000046}"


class _Com:
    """One face of a Windows object: its functions by their place in it."""

    def __init__(self, at: ctypes.c_void_p) -> None:
        self.at = at

    def call(self, place: int, *given: Any, types: tuple[Any, ...] = ()) -> None:
        table = ctypes.cast(self.at, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        function = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *types)(table[place])
        function(self.at, *given)

    def release(self) -> None:
        self.call(2)


def _id(said: str) -> Any:
    held = (ctypes.c_ubyte * 16)()
    ctypes.OleDLL("ole32").CLSIDFromString(ctypes.c_wchar_p(said), held)
    return held


@contextmanager
def _link() -> Iterator[tuple[_Com, _Com]]:
    """A shortcut of Windows', and the same as a file."""
    ole32 = ctypes.OleDLL("ole32")
    ole32.CoInitialize(None)
    try:
        at = ctypes.c_void_p()
        ole32.CoCreateInstance(_id(_LINK), None, 1, _id(_AS_LINK), ctypes.byref(at))
        link = _Com(at)
        try:
            at = ctypes.c_void_p()
            link.call(0, _id(_AS_FILE), ctypes.byref(at), types=(ctypes.c_void_p, ctypes.c_void_p))
            file = _Com(at)
            try:
                yield link, file
            finally:
                file.release()
        finally:
            link.release()
    finally:
        ctypes.WinDLL("ole32").CoUninitialize()


def _write(path: Path, command: list[str], home: Path, key: str) -> None:
    text, number = (ctypes.c_wchar_p,), (ctypes.c_ushort,)
    # beside it first: a shortcut that is half written would still have the name
    new = path.with_name(f"{path.stem}.{new_id()}.lnk.tmp")
    try:
        with _link() as (link, file):
            link.call(20, command[0], types=text)  # SetPath
            link.call(11, list2cmdline(command[1:]), types=text)  # SetArguments
            link.call(9, str(home.absolute()), types=text)  # SetWorkingDirectory
            link.call(7, "Keep a thought in toft, from any program", types=text)  # SetDescription
            link.call(17, str(ICON), 0, types=(ctypes.c_wchar_p, ctypes.c_int))  # SetIconLocation
            link.call(13, _CTRL_ALT | ord(key[-1]), types=number)  # SetHotkey
            file.call(6, str(new), 1, types=(ctypes.c_wchar_p, ctypes.c_int))  # Save
        os.replace(new, path)
    except OSError as exc:
        new.unlink(missing_ok=True)
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "SHORTCUT_NOT_WRITTEN",
            f"Windows did not take the shortcut: {_why(exc)}",
            f"Look whether you may write in {path.parent}.",
        ) from exc
    _tell(path)


def _arguments(path: Path) -> str:
    said = ctypes.create_unicode_buffer(2048)
    try:
        with _link() as (link, file):
            file.call(5, str(path), 0, types=(ctypes.c_wchar_p, ctypes.c_ulong))  # Load
            link.call(10, said, len(said), types=(ctypes.c_void_p, ctypes.c_int))  # GetArguments
    except OSError:  # no shortcut at all
        return ""
    return said.value


def _tell(path: Path, is_gone: bool = False) -> None:
    """Have Explorer look: so the key works at once, or no more."""
    event = 0x4 if is_gone else 0x2  # SHCNE_DELETE, SHCNE_CREATE
    ctypes.WinDLL("shell32").SHChangeNotify(event, 0x1005, ctypes.c_wchar_p(str(path)), None)
