"""The window from its start to its end: see the package for why nothing of toft's operations is
imported here."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from toft.capture import one, windows
from toft.capture.levels import first_level, levels_of, why
from toft.capture.window import Window
from toft.capture.work import Home, Worker, bug
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import HOME_VARIABLE, toft_home

if TYPE_CHECKING:
    from toft.capture.drawn import Drawn
    from toft.dispatch import ModuleSpec

SOON_MS, IDLE_MS = 10, 150  # between two looks at what is done: while something is, and else
END_S = 10.0  # for toft to close its catalogs
WAS_OPEN = "It was open already, and is in front now."
HINT = "The same in a terminal needs no window: toft capture TEXT"


def no_window(why: str) -> HandlerError:
    return HandlerError(ErrorCategory.UNSUPPORTED, "NO_WINDOW", why, HINT)


def run_for(home: str | None, asked: str | None = None) -> bool:
    """`run`, as a shortcut asks for it, which names its home. One that is gone was moved: with no
    level in it, it would be taken for a new one."""
    if home is not None:
        if not Path(home).is_dir():
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "TOFT_HOME_NOT_FOUND",
                "the folder that this shortcut keeps your captures in is not there",
                "If it is on a drive, connect that. If you moved it, make the shortcut again: toft "
                "capture --shortcut",
            )
        os.environ[HOME_VARIABLE] = home
    return run(toft_home(), asked)


def run(home: Path, asked: str | None = None, specs: Sequence[ModuleSpec] | None = None) -> bool:
    """Show the window of `home`, and return once it is closed (True); at once when one is open
    already, which comes to the front (False), and goes to the level that was `asked` for. `specs`
    are the modules that it captures with, toft's own by default. Raises HandlerError when there is
    no level, or no screen."""
    first_level(home, levels_of(home), asked)  # a wrong one is said where it was typed
    try:
        alone = one.take(home, asked)
    except OSError as exc:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "WINDOW_NOT_OPENED",
            f"toft can't write in TOFT_HOME: {exc.strerror or type(exc).__name__}",
            f"Look whether {home} is there, and whether you may write in it.",
        ) from exc
    if alone is None:
        return False
    try:
        _show(Home(home, specs), home, asked, alone)
    finally:
        alone.end()
    return True


def _show(toft: Home, home: Path, asked: str | None, alone: one.One) -> None:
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
    worker = Worker(toft, close=toft.close)
    looks = _Looks(root, lambda: _look(worker, alone, again))

    def again(press: one.Press) -> None:
        levels = levels_of(home)
        there = next((level for level in levels if level.name == press.level), None)
        window.pressed_again(there or first_level(home, levels), levels, is_asked=bool(there))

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
        root.report_callback_exception = lambda _, exc, __: _failed(window, exc)
        screen.appear()
        root.update()
        if not screen.is_over:  # it was closed as it was drawn, and nothing was typed
            worker.start()
            looks.soon()
        _run_until_closed(screen, window)
    finally:
        with contextlib.suppress(tk.TclError):
            root.destroy()
        alone.end()  # all is kept by now: the next one needn't wait for the catalogs to close
        worker.stop(END_S)


def _run_until_closed(screen: Drawn, window: Window) -> None:
    root = screen.root
    while not screen.is_over:  # Tk forgets that it was told so before it began
        try:
            root.mainloop()
            return
        except KeyboardInterrupt:  # between two events; in one, `_failed` hears of it
            root.after(0, window.close)


def _look(worker: Worker, alone: one.One, again: Callable[[one.Press], None]) -> bool:
    """Tell the window what is new; whether more is on its way. Another press comes first: the
    answers may end the window, which that press was told is in front."""
    is_busy = worker.is_busy
    if (press := alone.pressed_again()) is not None:
        again(press)
    worker.answers()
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


def _failed(window: Window, exc: BaseException) -> None:
    """An error in what a key or an answer did: the window says it, and its text stays. Ctrl+C in
    the terminal that opened the window closes it."""
    if not isinstance(exc, Exception):
        window.close()
    elif isinstance(exc, HandlerError):
        window.cant_take(why(exc))
    else:
        window.cant_take(bug(exc))
