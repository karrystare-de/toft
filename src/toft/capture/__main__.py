"""`python -m toft.capture [--home HOME] [--tenant NAME]`: the window, as the Start menu's shortcut
starts it, with no terminal. What goes wrong is said in a box of the system's then, also when toft's
own code can't be read: so that is read in here, once everything can be caught."""

from __future__ import annotations

import argparse
import os
import sys

ERROR_IN_FRONT = 0x10 | 0x10000  # MB_ICONERROR | MB_SETFOREGROUND


class _Wrong(Exception):
    """An argument that the window has not."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise _Wrong(message)


def main(argv: list[str]) -> int:
    has_terminal = sys.stderr is not None
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:  # pythonw has none
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115
    parser = _Parser(prog="python -m toft.capture", description="toft's capture window")
    parser.add_argument("--home", help="the TOFT_HOME to capture to")
    parser.add_argument("--tenant", help="the level to begin in")
    home = None
    try:
        given = parser.parse_args(argv)
        home = given.home
        from toft.capture.start import run_for

        run_for(home, given.tenant)
    except Exception as exc:  # the boundary: nobody else would hear of it
        known = isinstance(exc, _Wrong) or getattr(exc, "code", None) is not None
        if has_terminal and not known:
            raise
        said = _said(exc)
        if has_terminal:
            print(said, file=sys.stderr)
        else:
            _box("toft: Quick capture", f"{said}\n\n{_where(home)}")
        return 1
    return 0


def _said(exc: Exception) -> str:
    code, message, hint = (getattr(exc, name, None) for name in ("code", "message", "hint"))
    if message:
        return f"{code}: {message}\n{hint or ''}".strip()
    # what Python says of a file or of an import is safe to show; another text may be anything
    why = f": {exc}" if isinstance(exc, (_Wrong, OSError, ImportError, SyntaxError)) else ""
    return f"The window can't open: {type(exc).__name__.strip('_')}{why}"


def _where(home: str | None) -> str:
    home = home or os.environ.get("TOFT_HOME") or os.path.join(os.path.expanduser("~"), ".toft")
    return f"TOFT_HOME: {home}\nFor all that toft says of it, run in a terminal: " + (
        "toft capture --window"
    )


def _box(title: str, text: str) -> None:
    """The system's own box: only Windows starts the window with no terminal."""
    if sys.platform == "win32":
        import ctypes

        ctypes.WinDLL("user32").MessageBoxW(None, text, title, ERROR_IN_FRONT)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
