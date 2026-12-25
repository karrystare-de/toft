"""The programs that calls in this process wait for (a project's tests, a debug run): one can be
stopped from another session of the same process, as the console's pages have, with `runs.cancel`.
A job's worker is stopped by the sessions module instead, from any process.

A handler says so with `HandlerContext.waits_for(stop)` around its wait."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(eq=False)
class _Wait:
    run_id: str  # the outermost recorded run of the call
    stop: Callable[[], None]
    cancelled: bool = False


_WAITS: list[_Wait] = []  # list steps are atomic, so no lock is needed (nor left taken by a Ctrl-C)


@contextmanager
def waits_for(run_id: str, stop: Callable[[], None]) -> Iterator[None]:
    """While the block waits for a program, `cancel(run_id)` ends it with `stop`, on the thread of
    the one who cancels. The block then ends as Ctrl-C ends one: with KeyboardInterrupt, so the
    run is recorded cancelled and nothing after the wait is done."""
    wait = _Wait(run_id, stop)
    _WAITS.append(wait)
    try:
        yield
    except Exception:
        if not wait.cancelled:  # else it is only what its program's end came out as
            raise
    finally:
        _WAITS.remove(wait)
    if wait.cancelled:
        raise KeyboardInterrupt


def waiting(run_id: str) -> bool:
    """Whether run `run_id` waits for a program that `cancel` can end."""
    return any(wait.run_id == run_id for wait in _WAITS)


def cancel(run_id: str) -> bool:
    """End the programs run `run_id` waits for; False when it waits for none here."""
    return _end([wait for wait in _WAITS if wait.run_id == run_id])


def cancel_all() -> bool:
    """End every program a call of this process waits for, as the process is about to end; False
    when there is none."""
    return _end([*_WAITS])


def _end(waits: list[_Wait]) -> bool:
    for wait in waits:
        wait.cancelled = True
        wait.stop()
    return bool(waits)
