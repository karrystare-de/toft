"""The programs that calls in this process wait for, one after the other (a project's sync, then
its tests): such a call can be cancelled from another session of the same process, as the console's
pages have, with `runs.cancel`. A job's worker is stopped by the sessions module instead, from any
process.

A handler says so with `HandlerContext.waits_for(stop)` around its wait, and why its program can't
be ended where that would leave something half changed (`keeps`). A cancel that was asked for holds
for the whole call: one that comes between two programs lets no second one start."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field


class CantCancel(Exception):
    """The program that the call waits for goes on to its end: `why`, as a sentence."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


@dataclass(eq=False)
class _Wait:
    stop: Callable[[], None]
    keeps: str | None
    ended: bool = False  # a cancel ended its program


@dataclass(eq=False)
class _Call:
    """A call in progress, by its outermost recorded run."""

    waits: list[_Wait] = field(default_factory=list)
    latest: _Wait | None = None  # the program it waits for, or waited for last
    cancelled: bool = False
    over: threading.Event = field(default_factory=threading.Event)


# list and dict steps are atomic, so no lock is needed (nor left taken by a Ctrl-C)
_CALLS: dict[str, _Call] = {}


@contextmanager
def call(run_id: str) -> Iterator[None]:
    """The block is the call whose outermost recorded run is `run_id`, until history has its end."""
    mine = _CALLS[run_id] = _Call()
    try:
        yield
    finally:
        _CALLS.pop(run_id, None)
        mine.over.set()


@contextmanager
def waits_for(run_id: str, stop: Callable[[], None], keeps: str | None = None) -> Iterator[None]:
    """While the block starts a program and waits for it, `cancel(run_id)` ends it with `stop`, on
    the thread of the one who cancels, unless `keeps` says why it can't. The block then ends as
    Ctrl-C ends one: with KeyboardInterrupt, so the run is recorded cancelled and nothing after the
    wait is done. One whose call was cancelled before it does not begin."""
    call, wait = _CALLS.get(run_id) or _Call(), _Wait(stop, keeps)
    call.latest = wait
    call.waits.append(wait)
    try:
        if call.cancelled:
            raise KeyboardInterrupt
        yield
    except Exception:
        if not wait.ended:  # else it is only what its program's end came out as
            raise
    finally:
        call.waits.remove(wait)
    if wait.ended:
        raise KeyboardInterrupt


def waiting(run_id: str) -> bool:
    """Whether `cancel` would end run `run_id`: its call has begun to wait for programs, and the
    latest can be ended."""
    call = _CALLS.get(run_id)
    return call is not None and call.latest is not None and call.latest.keeps is None


def cancel(run_id: str) -> threading.Event | None:
    """End the program that run `run_id` waits for, and let it start no other: what is set once
    history has the run's end. None when no call here has that run, or it waited for none so far;
    CantCancel when its program goes on to its end."""
    call = _CALLS.get(run_id)
    if call is None or call.latest is None:
        return None
    if call.latest.keeps is not None:
        raise CantCancel(call.latest.keeps)
    _end(call, whatever=False)
    return call.over


def cancel_all() -> bool:
    """End every program a call of this process waits for, as the process is about to end, and let
    none start another; False when none waits for programs."""
    calls = [*_CALLS.values()]
    for call in calls:
        _end(call, whatever=True)
    return any(call.latest is not None for call in calls)


def _end(call: _Call, *, whatever: bool) -> None:
    """End the call's programs, those that would leave something half changed too if `whatever`."""
    call.cancelled = True  # first: a wait that begins now sees it, or is among those below
    for wait in [*call.waits]:
        if whatever or wait.keeps is None:
            wait.ended = True
            wait.stop()
