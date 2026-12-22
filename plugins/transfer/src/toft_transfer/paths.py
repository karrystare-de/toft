"""Where a call's `dir` and `name` lead on the server (light: no driver). A path there is text
joined with `/`: it never becomes a path here. A name there is bytes, and most are UTF-8 text;
a byte that is none is `\\xe9` to the caller (`toft.dispatch.downloads.shown` writes it so, and
`on_server` reads it) and a lone surrogate in here (Python's `surrogateescape`)."""

from __future__ import annotations

import re

from toft.core.errors import ErrorCategory, HandlerError

DRIVE = re.compile(r"[A-Za-z]:[\\/]")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_SURROGATE = re.compile("[\ud800-\udfff]")
_BYTE = re.compile(r"\\x([89a-fA-F][0-9a-fA-F])")


def validate_dir(folder: str) -> None:
    """INVALID_PARAMS for a `dir` no server has: a drive (Git Bash makes one of a leading
    `/`), or a control character."""
    if DRIVE.match(folder):
        raise _invalid(
            "`dir` begins with a drive, and it names a folder on the server",
            "Give it as the server does, e.g. /out/daily. Git Bash rewrites a leading /: write "
            "it //out/daily there, or set MSYS_NO_PATHCONV=1.",
        )
    if _CONTROL.search(folder):
        raise _invalid("`dir` holds a control character", "Give the folder's name as it is.")
    _validate_text("dir", folder)


def validate_name(name: str) -> None:
    """INVALID_PARAMS for a `name` that is empty or holds a folder."""
    if not name.strip():
        raise _invalid("`name` is empty", "Give a file's name, or a pattern: orders_*.csv.")
    if "/" in name:
        raise _invalid(
            "`name` holds a folder",
            "Put the folder in dir= and keep name= a file name or a pattern (on the CLI, one "
            "DIR/NAME argument is split for you).",
        )
    if name in (".", "..") or _CONTROL.search(name):
        raise _invalid("`name` is no file's name", "Give a file's name, or a pattern: *.csv.")
    _validate_text("name", name)


def _validate_text(param: str, text: str) -> None:
    if _SURROGATE.search(text):  # it can be in no JSON, so in no run's params
        raise _invalid(
            f"`{param}` holds a byte that is no UTF-8 text",
            r"Write the byte as \x and its two digits, as `toft transfer list` shows it: "
            r"caf\xe9.csv. Or leave it to a pattern: caf?.csv.",
        )


def on_server(text: str) -> str:
    """A caller's `dir`, `name` or `base_dir` as the server has it: `\\xe9` is that byte, and
    bytes that make a character together are the character."""
    held = _BYTE.sub(lambda digits: chr(0xDC00 + int(digits[1], 16)), text)
    return held.encode("utf-8", "surrogateescape").decode("utf-8", "surrogateescape")


def folder_path(base_dir: str, folder: str) -> str:
    """The folder a call means, as `on_server`: `dir` from the profile's `base_dir`, or by
    itself when it begins with `/`; `.` is the login's own folder."""
    path = folder if folder.startswith("/") or not base_dir else f"{base_dir}/{folder}"
    path = re.sub(r"/{2,}", "/", on_server(path))
    return (path.rstrip("/") or "/") if path else "."


def file_path(folder: str, name: str) -> str:
    """A name (as `on_server`) in a `folder_path`."""
    if folder == ".":
        return name
    return f"{folder.rstrip('/')}/{name}"


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)
