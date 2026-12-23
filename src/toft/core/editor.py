"""The person's own text editor: what `$VISUAL`, else `$EDITOR`, names, run in their terminal
until it ends."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.programs import find_in, find_on_path

EVERY_S = 2.0  # how often `run_editor` calls `meanwhile`
# editors that hand the file to a window and end at once, unless they are told to wait
WINDOWED = ("code", "code-insiders", "codium", "cursor", "subl", "zed")
_WAITS = ("--wait", "-w")


def find_editor() -> list[str]:
    """The words of the person's editor command, its program found on PATH; NO_EDITOR when
    neither variable names one. An editor known to end before its window does gets `--wait`."""
    given = (os.environ.get("VISUAL") or os.environ.get("EDITOR") or "").strip()
    program = _program(given)  # the whole of it, first: a path may have spaces and no quotes
    words = [given] if program else _words(given)
    program = program or (_program(words[0]) if words else None)
    if program is None:
        example = '$env:EDITOR = "code --wait"' if sys.platform == "win32" else "export EDITOR=vim"
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NO_EDITOR",
            "the variables VISUAL and EDITOR name no program that is there"
            if given
            else "no editor is set: the variables VISUAL and EDITOR are empty",
            f"Set one, e.g. {example}",
        )
    options = words[1:]
    if Path(program).stem.lower() in WINDOWED and not set(_WAITS) & set(options):
        options.append(_WAITS[0])
    return [program, *options]


def _words(given: str) -> list[str]:
    """The command's words: in a Windows path `\\` is no escape. Empty for
    a quote that never ends."""
    try:
        words = shlex.split(given, posix=sys.platform != "win32")
    except ValueError:
        return []
    return [w.strip('"') for w in words] if sys.platform == "win32" else words


def _program(name: str) -> str | None:
    """The program `name` is: on PATH, or in the folder it names."""
    folder, name = os.path.split(name.strip('"'))
    if not name:
        return None
    if not folder:
        return find_on_path(name, os.environ.get("PATH", ""))
    return find_in(folder, name) if os.path.isabs(folder) else None


def run_editor(
    command: list[str], file: str, folder: str | Path, meanwhile: Callable[[], None]
) -> int:
    """Run the editor on `file`, a plain name in `folder`, until it ends; its exit code. The
    file is named without its path: an editor's command may be a batch file, which could read a
    path as commands. `meanwhile` is called every EVERY_S seconds. EDITOR_FAILED when it can't
    start."""
    try:
        process = subprocess.Popen([*command, file], cwd=folder)
    except OSError as exc:
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "EDITOR_FAILED",
            f"your editor could not start ({type(exc).__name__})",
            "Check the command in VISUAL or EDITOR: it must run in this terminal.",
        ) from None
    try:
        while True:
            try:
                return process.wait(timeout=EVERY_S)
            except subprocess.TimeoutExpired:
                meanwhile()
    except KeyboardInterrupt:  # a window stays open, but nobody looks at the file any more
        meanwhile()
        raise
