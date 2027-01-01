"""The toolkit's cache, which boxes and packages are made from: one call at a time holds it, of any
process, and what a killed one left half downloaded goes at the next. What comes into it, and how
far that is, is `getting.py`'s."""

from __future__ import annotations

import contextlib
import functools
import shutil
from collections.abc import Callable, Iterator
from typing import IO, TYPE_CHECKING, cast

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import interruptible, surrounds
from toft.core.locks import LockFolder, unlock, wait_for
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext
from toft_toolkit.kits import MODULE
from toft_toolkit.package import say

if TYPE_CHECKING:
    from toft.core.scoped_paths import ScopedPath

CACHE = "cache"  # in the toolkit's own scope
PART = "part"  # in it: what is on its way
MAKING = "making.json"  # and what the call that holds it says of its zip
WAIT_S = 3600.0  # for another call's downloads
LOOK_S = 0.2


def locks(context: HandlerContext) -> LockFolder:
    """The locks of the cache (its gate) and of the kept zips, in the level of the call."""
    return LockFolder.of(cast(TenantContext, context.tenant), MODULE, "zips")


@surrounds
def cache_held(
    context: HandlerContext, cache: ScopedPath, look: Callable[[], None] = lambda: None
) -> Iterator[None]:
    """`cache` is this call's alone in the block: another one, of any process, waits. `look` is
    called while this one does, and may raise. What is half done in it goes before and after."""

    def take() -> IO[bytes] | None:
        look()
        return locks(context).take_gate()

    waiting = functools.partial(say, "another call builds a zip: this one waits for it")
    wait = interruptible(wait_for)  # Ctrl-C stops the wait
    gate = wait(take, wait_s=WAIT_S, every_s=LOOK_S, waiting=waiting)
    if gate is None:
        raise cache_busy(
            "another call still builds a zip from the cache",
            "Try again when it is done. To stop it: Ctrl-C in its terminal, or Cancel in the "
            "console that it was started in.",
        )
    try:
        tidy(cache)
        try:
            yield
        finally:
            tidy(cache)
    finally:
        unlock(gate)


def tidy(cache: ScopedPath) -> None:
    """Delete what is on its way, and the word of it, which a killed process leaves; for who holds
    the cache. What can't go just now is in nobody's way: it counts only while the cache is held."""
    shutil.rmtree((cache / PART).os_path_to_write(), ignore_errors=True)
    with contextlib.suppress(OSError, HandlerError):
        (cache / MAKING).unlink(missing_ok=True)


def cache_busy(
    why: str,
    hint: str = "Something may have it open, such as a bundle being built: try again once it is "
    "done.",
) -> HandlerError:
    return HandlerError(ErrorCategory.RESOURCE, "CACHE_BUSY", why, hint)
