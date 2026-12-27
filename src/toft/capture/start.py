"""The window from its start to its end: see the package for why nothing of toft's operations is
imported here."""

from __future__ import annotations

import contextlib
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from toft.capture import one, windows
from toft.capture.levels import first_level, levels_of
from toft.capture.window import Window
from toft.capture.words import Why
from toft.capture.work import Home, Worker, bug
from toft.core.errors import ErrorCategory, HandlerError

SOON_MS, IDLE_MS = 10, 150  # between two looks at what is done: while something is, and else
END_S = 10.0  # for toft to close its catalogs
HINT = "The same in a terminal needs no window: toft capture TEXT"


def no_window(why: str) -> HandlerError:
    return HandlerError(ErrorCategory.UNSUPPORTED, "NO_WINDOW", why, HINT)


def run(home: Path, asked: str | None = None) -> None:
    """Show the window of `home`, and return once it is closed; at once when one is open already,
    which comes to the front. Raises HandlerError when there is no level, or no screen."""
    first_level(home, levels_of(home), asked)  # a wrong one is said where it was typed
    alone = one.take(home)
    if alone is None:
        return
    try:
        _show(home, asked, alone)
    finally:
        alone.end()


def _show(home: Path, asked: str | None, alone: one.One) -> None:
    windows.begin()
    try:
        import tkinter as tk
    except ImportError as exc:  # some Linux distributions have it in a package of its own
        raise no_window("this Python has no Tk, which draws the window") from exc
    from toft.capture.drawn import Drawn, Root

    try:
        root = Root()
    except tk.TclError as exc:
        raise no_window("there is no screen here to show a window on") from exc
    toft = Home(home)
    worker = Worker(toft, close=toft.close)
    looks = _Looks(root, lambda: _look(worker, alone, lambda: window.pressed_again(*fresh())))

    def fresh() -> tuple[Any, Any]:
        levels = levels_of(home)
        return first_level(home, levels), levels

    def asks(*given: Any) -> None:
        worker.ask(*given)
        looks.soon()

    try:
        screen = Drawn(root)
        levels = levels_of(home)
        screen.window = window = Window(
            screen, asks, toft, first_level(home, levels, asked), levels
        )
        window.begin()
        root.report_callback_exception = lambda kind, exc, trace: window.cant_take(_why(exc))
        screen.appear()
        root.update()
        worker.start()
        looks.soon()
        root.mainloop()
    finally:
        with contextlib.suppress(tk.TclError):
            root.destroy()
        worker.stop(END_S)


def _look(worker: Worker, alone: one.One, again: Callable[[], None]) -> bool:
    """Tell the window what is new; whether more is on its way."""
    is_busy = worker.is_busy
    worker.answers()
    if alone.pressed_again():
        again()
    return is_busy


class _Looks:
    """Looks at what is done, by Tk's clock: often while something is on its way."""

    def __init__(self, root: Any, look: Callable[[], bool]) -> None:
        self._root, self._look = root, look
        self._timer: str | None = None

    def soon(self, ms: int = SOON_MS) -> None:
        if self._timer is not None:
            self._root.after_cancel(self._timer)
        self._timer = self._root.after(ms, self._now)

    def _now(self) -> None:
        self._timer = None
        is_busy = True
        try:
            is_busy = self._look()
        finally:  # an error in one answer is shown, and is not the last look
            if self._timer is None:
                self.soon(SOON_MS if is_busy else IDLE_MS)


def _why(exc: BaseException) -> Why:
    if isinstance(exc, HandlerError):
        return Why(exc.code, exc.message, exc.hint or "")
    return bug(exc)


def main(argv: list[str]) -> int:
    """`python -m toft.capture [--home HOME] [--tenant NAME]`, which the shortcut starts with no
    terminal: what is wrong is said in a box of the system's then."""
    has_terminal = sys.stderr is not None
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:  # pythonw has none
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115
    import argparse

    parser = argparse.ArgumentParser(prog="python -m toft.capture", description=__doc__)
    parser.add_argument("--home", help="the TOFT_HOME to capture to")
    parser.add_argument("--tenant", help="the level to begin in")
    given = parser.parse_args(argv)
    if given.home:
        os.environ["TOFT_HOME"] = given.home
    from toft.core.tenant import toft_home

    try:
        run(toft_home(), given.tenant)
    except HandlerError as exc:
        said = f"{exc.code}: {exc.message}\n{exc.hint or ''}".strip()
        if has_terminal:
            print(said, file=sys.stderr)
        else:
            windows.say("toft: Quick capture", said)
        return 1
    return 0
