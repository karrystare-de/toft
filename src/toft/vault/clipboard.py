"""Where `vault.copy` puts a secret: this machine's clipboard, for `CLEAR_AFTER_S` seconds.

`copy` puts one there and keeps what became of it (`latest`), which the vault's screen shows: a
machine's clipboard holds one text at a time, so the last copy is the only one there is to tell
of. What reaches the machine's own clipboard is in `types/clipboard/`, loaded when the first
secret is copied; a test gives the vault a `toft.testing.MemoryClipboard`.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable
from weakref import WeakKeyDictionary

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id

CLEAR_AFTER_S = 30


class CopyState(StrEnum):
    """What became of a secret that was copied."""

    ON = "on"  # it is on the clipboard
    CLEARED = "cleared"  # toft took it off
    CHANGED = "changed"  # something else was copied since, which toft left alone
    UNKNOWN = "unknown"  # what was to take it off was ended, or could not, or never said it is on


class Held(Protocol):
    """One text on the clipboard. Not `sure`: nobody can tell whether it is there, or ever was.
    `ends_with_main`: what takes it off ends with the terminal that toft runs in."""

    sure: bool
    ends_with_main: bool

    def state(self) -> CopyState: ...

    def left_s(self) -> float:
        """The seconds until it is taken off; 0 once it is, or should be."""
        ...


@dataclass(frozen=True, kw_only=True)
class Copy:
    """A secret that was copied: whose, and what became of it. Never the secret."""

    id: str
    tenant: str
    profile: str
    field: str
    held: Held


@runtime_checkable
class Clipboard(Protocol):
    """A clipboard. Its errors are HandlerErrors that never hold the text."""

    def hold(self, read: Callable[[], str], seconds: float) -> Held:
        """Keep what `read()` gives on the clipboard for `seconds`, marked to stay out of its
        history and off other machines, then take it off, unless something else was copied
        meanwhile. That goes on when this process ends.

        `read` is called once the clipboard is known to work: a secret that can go nowhere is
        never read. CLIPBOARD_UNAVAILABLE, CLIPBOARD_BUSY or CLIPBOARD_FAILED when it can't: then
        nothing of the text is there. One that can't tell gives a `Held` that is not `sure`."""
        ...


_LATEST: WeakKeyDictionary[Clipboard, Copy] = WeakKeyDictionary()


def copy(
    clipboard: Clipboard, read: Callable[[], str], *, tenant: str, profile: str, field: str
) -> Copy:
    """Put the secret that `read()` gives on `clipboard`, and see that it is taken off again.
    CLIPBOARD_UNSURE when nobody can tell whether it is there; that is told as the latest too."""
    held = clipboard.hold(read, CLEAR_AFTER_S)
    made = Copy(id=new_id(), tenant=tenant, profile=profile, field=field, held=held)
    _LATEST[clipboard] = made
    if not held.sure:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "CLIPBOARD_UNSURE",
            f"toft can't tell whether the secret of {profile} is on the clipboard: what puts it "
            "there gave no word of it",
            "Copy something else now, so that it is not. Then try again.",
        )
    return made


def latest(clipboard: Clipboard) -> Copy | None:
    """The last secret that this process put on `clipboard`."""
    return _LATEST.get(clipboard)


@functools.cache  # one a process, as the machine has one: every session's copies are its own
def system_clipboard() -> Clipboard:
    """This machine's clipboard."""
    from toft.vault.types.clipboard.system import SystemClipboard

    return SystemClipboard()
