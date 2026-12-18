"""What a terminal asks for: a missing required value, an optional one marked `ask`, a secret
typed hidden, a `confirm` field typed twice, whether to show a cursor's next batch; and a
secret passed as `-`, typed hidden in a terminal or read as one line of stdin. Off a terminal
nothing is asked."""

from __future__ import annotations

import getpass
import sys
from collections.abc import Callable
from typing import Any, TextIO

from toft.cli.complete import NameFinder, values
from toft.cli.flags import flag
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import FieldInfo, cli_mismatch

CONFIRM_TRIES = 3  # pairs a `confirm` field may be typed in before the command gives up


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


def interactive() -> bool:
    """Whether to ask for what is missing: stdin and stdout are both a terminal."""
    return is_terminal(sys.stdin) and is_terminal(sys.stdout)


def ask_for_more() -> bool:
    """Whether to show the next batch: yes only for `y` or `yes`; end of input is no."""
    try:
        return input("more? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def ask_missing(raw: dict[str, Any], fields: list[FieldInfo], finder: NameFinder) -> None:
    """Ask for each required field not given, and each optional one marked `ask`."""
    for f in fields:
        if (f.required or f.ask) and f.name not in raw:
            answer = _prompt(f, finder, raw)
            if answer is not None:
                raw[f.name] = answer


def _prompt(f: FieldInfo, finder: NameFinder, given: dict[str, Any]) -> str | None:
    """Ask for one missing value until it fits (twice for a `confirm` field); choices and
    known names are numbered. Enter (or end of input) skips: the operation then reports a
    required value missing, and an optional one (`ask`) is left out. A secret is typed
    hidden and never shown back."""
    options = values(f, finder, given)  # a project's tasks need the project given before
    for i, o in enumerate(options, 1):
        print(f"  {i}) {o}")
    label = f.name + (f" ({f.help.rstrip('.')})" if f.help else "")
    label += ("" if f.required else " [Enter for none]") + ": "

    def ask() -> str | None:
        while True:
            try:
                answer = _read(f, label)
            except EOFError:
                return None
            if not answer:
                return None
            if options and answer.isdigit() and 1 <= int(answer) <= len(options):
                return options[int(answer) - 1]
            if f.choices and answer not in options:
                print(f"  pick 1-{len(options)} or one of: {', '.join(options)}")
                continue
            problem = None if f.secret else cli_mismatch(answer, f.type)
            if problem is None:
                return answer
            print(f"  {problem}, got {answer!r}; try again")  # never for a secret

    return _confirmed(f, ask)


def _read(f: FieldInfo, label: str) -> str:
    """One answer from the terminal: hidden for a secret."""
    return getpass.getpass(label) if f.secret else input(label).strip()


def _confirmed(f: FieldInfo, ask: Callable[[], str | None]) -> str | None:
    """`ask()`'s answer; for a `confirm` field, typed again and compared (a typo in a
    passphrase that seals an export can't be undone). A mismatch asks for both again, at
    most CONFIRM_TRIES times, then CONFIRM_MISMATCH. No answer (Enter) needs no second."""
    for _ in range(CONFIRM_TRIES):
        answer = ask()
        if not f.confirm or not answer:
            return answer
        try:
            again = _read(f, f"{f.name} (again): ")
        except EOFError:
            again = None
        if again == answer:
            return answer
        print(f"  the two {f.name}s did not match; type it again")  # never the values
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "CONFIRM_MISMATCH",
        f"`{f.name}` and its second typing differed {CONFIRM_TRIES} times",
        f"Run the command again and type the same {f.name} twice; nothing was done.",
    )


def read_secrets(raw: dict[str, Any], fields: list[FieldInfo]) -> dict[str, Any]:
    """`--password -`: type the secret hidden (a terminal) or read one line from stdin."""
    used = False
    for f in fields:
        if not (f.secret and raw.get(f.name) == "-"):
            continue
        if is_terminal(sys.stdin):  # a pipe gives one line: only a terminal is asked twice
            raw[f.name] = _confirmed(f, lambda f=f: getpass.getpass(f"{f.name}: "))
            continue
        if used:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "STDIN_USED",
                f"`{flag(f)}`: stdin already gave another secret",
                "Read only one secret from stdin; type the others in a terminal.",
            )
        used = True
        line = _stdin_line(f)
        if not line:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "STDIN_EMPTY",
                f"`{flag(f)}`: nothing to read on stdin",
                f"Pipe the secret in, e.g. `... {flag(f)} - < file`.",
            )
        raw[f.name] = line.rstrip("\r\n")
    return raw


def _stdin_line(f: FieldInfo) -> str:
    """One line of stdin as UTF-8, whatever the console's code page: Windows reads a pipe in
    the locale's (cp1252), which would change every other character of a secret. A UTF-8
    BOM is dropped; bytes that are no UTF-8 are STDIN_NOT_UTF8, never shown."""
    buffer = getattr(sys.stdin, "buffer", None)
    if buffer is None:  # a text stream with no bytes under it (io.StringIO)
        return sys.stdin.readline()
    try:
        return buffer.readline().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "STDIN_NOT_UTF8",
            f"`{flag(f)}`: stdin is not UTF-8 text",
            "Save the secret as UTF-8 text, then pipe it in again.",
        ) from None
