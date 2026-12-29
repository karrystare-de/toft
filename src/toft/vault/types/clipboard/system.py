"""toft's side of this machine's clipboard: it starts `holder.py`, gives it the text over its
stdin, and later tells from its exit code what became of it."""

from __future__ import annotations

import contextlib
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from typing import IO

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.programs import start_script
from toft.vault.clipboard import CopyState
from toft.vault.types.clipboard import holder

# How long the holder may take to say a word: macOS' gets ten seconds to put the text there, and as
# many to take it off again when that did not answer.
ANSWER_S = 25.0
_ENDS = {holder.CLEARED: CopyState.CLEARED, holder.CHANGED: CopyState.CHANGED}
_NEEDS = {
    "win32": "Run it in a session of your own on this computer: a service, and ssh, have no "
    "clipboard that you could paste from.",
    "darwin": "Run it in a terminal on this Mac's own screen: ssh has no pasteboard that you could "
    "paste from.",
}
_NEEDS_X11 = (
    "Run it in a terminal of your desktop: toft reaches the clipboard over X11, which a Wayland "
    "desktop has as XWayland (DISPLAY names it), and ssh and a container do not."
)


class SystemClipboard:
    """This machine's clipboard. `script` is the holder that is started: a test's own, or
    `holder.py`."""

    def __init__(self, script: str | None = None, answer_s: float = ANSWER_S) -> None:
        self.script = script or str(holder.__file__)
        self.answer_s = answer_s

    def hold(self, read: Callable[[], str], seconds: float) -> HeldByProgram:
        try:
            started = start_script(self.script, str(seconds))
        except OSError as exc:
            raise _unavailable(type(exc).__name__) from None
        process = started.process
        assert process.stdin is not None and process.stdout is not None
        try:
            if _word(process.stdout, self.answer_s) != holder.READY:
                process.kill()  # it holds nothing: one that says nothing must not stay
                raise _unavailable(None)
            text = read().encode()
            given = False
            with contextlib.suppress(OSError):  # it ended before it had the whole text
                process.stdin.write(b"%d\n%b" % (len(text), text))
                process.stdin.flush()
                given = True
            del text
            word = _word(process.stdout, self.answer_s) if given else holder.FAILED
            _refuse_when_not_copied(word)
        finally:
            with contextlib.suppress(OSError):  # closed without a whole text: it touches nothing
                process.stdin.close()
        # It had the text: one that says anything else, or nothing (it ended, or it is slow), may
        # have put it there. It still takes it off, as soon as it can, if it runs.
        sure = word == holder.COPIED
        return HeldByProgram(process, time.monotonic() + seconds, sure, started.ends_with_main)


class HeldByProgram:
    """A text that a holder keeps on the clipboard, or may keep there (not `sure`)."""

    def __init__(
        self,
        process: subprocess.Popen[bytes],
        until: float,
        sure: bool = True,
        ends_with_main: bool = False,
    ) -> None:
        self.process, self.until = process, until
        self.sure, self.ends_with_main = sure, ends_with_main

    def state(self) -> CopyState:
        code = self.process.poll()
        if not self.sure and code != holder.CLEARED:
            return CopyState.UNKNOWN
        return CopyState.ON if code is None else _ENDS.get(code, CopyState.UNKNOWN)

    def left_s(self) -> float:
        # the holder counts from when it copied, some ms before this heard of it: it ends first
        if not self.sure or self.process.poll() is not None:
            return 0.0
        return max(0.0, self.until - time.monotonic())


def _word(stream: IO[bytes], within_s: float) -> str | None:
    """The next word a holder says; "" when it has ended, None when it says nothing in time. What
    it says is one of a few words, never the text."""
    said: list[str] = []

    def listen() -> None:
        said.append(stream.readline().decode(errors="replace").strip())

    listener = threading.Thread(target=listen, daemon=True)
    listener.start()
    listener.join(within_s)
    return said[0] if said else None


def _unavailable(why: str | None) -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "CLIPBOARD_UNAVAILABLE",
        "this machine has no clipboard that toft can use here" + (f" ({why})" if why else ""),
        _NEEDS.get(sys.platform, _NEEDS_X11),
    )


def _refuse_when_not_copied(word: str | None) -> None:
    """The holder's refusal, when it says that nothing of the text is there."""
    if word == holder.BUSY:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "CLIPBOARD_BUSY",
            "another program holds the clipboard, so the secret was not copied",
            "Try again. If it stays so, close the program that watches the clipboard (a clipboard "
            "manager, a remote desktop).",
        )
    if word == holder.FAILED:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "CLIPBOARD_FAILED",
            "the clipboard did not take the secret, and nothing of it is there",
            "Try again. If it stays so, give the secret where it is asked for from the program "
            "that keeps it, or set a new one: toft vault edit NAME --secret -",
        )
