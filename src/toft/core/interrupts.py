"""Ctrl-C (and SIGTERM) while something must reach its end: a run's record, say.

Python raises KeyboardInterrupt between any two steps of the main thread's code, in an `except`
or a `finally` too. So a person who presses three times can stop the very code that answers the
first press. `finishes` marks a function that a press waits for; `interruptible` marks what it
calls that a press stops at once, as ever:

    @finishes
    def call(self): ...   # starts the record, calls work, ends the record

    @interruptible
    def work(self): ...

A press that waited is raised as soon as it may be: when an `interruptible` function begins, or
when the outermost one that `finishes` returns. One that ends in KeyboardInterrupt has answered
it already.

What a press stopped may clean up in its `finally`: a query's connection, the files of a run. The
next press waits for that too, but one that comes `CLEAN_UP_S` after the first stops it: nobody
is held by a clean-up that hangs. A clean-up that only waits for something, such as a worker that
was told to stop, asks `pressed_again` meanwhile, and waits no longer.

A press waits for the whole of what is `unbroken`, also for what is `interruptible` in it: for a
few rows that say what was done, and that no later call would write.

Which of them holds is read from the stack at the moment of the press, the innermost mark first,
and one that is `unbroken` before any. A flag, or a signal handler put in place and taken away
around each part, would leave a step before it is set in which a press still does harm.

Python runs some code of its own accord, between two steps of any other: a `__del__`, a weakref's
callback, one of the garbage collector's. It drops what is raised there, a press too, tells
`sys.unraisablehook` and goes on. So while the outermost call that `finishes` runs, that hook is
`_ignored`: it presses again for a press that was dropped, and nobody is told of it. The hook that
was there is told of all else, and is put back. The press is raised at the next step of the code
that Python broke into (after a call to C that comes first, as any press is). In the rest of the
same step it would be dropped again, and cost a `__del__` its clean-up each time. So it is raised
there only when the step takes longer than `DROPS_S`; dropped again, it waits as long again as it
did until then.

In a call two presses are still lost, and the person has to press again: one that a place in C
drops and tells nobody, such as the `close()` that Python calls for a file object which nobody
holds any more; and one that is dropped after the work has put a hook of its own in place of
`_ignored`, unless that tells the one it found.

Python's own `threading` knows none of this. Where the main thread waits for another one, it does
so with an `UnbrokenEvent`, and it starts one with `start_thread`."""

from __future__ import annotations

import _thread
import functools
import operator
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from types import FrameType
from typing import Any, NamedTuple

CLEAN_UP_S = 10.0  # how long after a press the next one waits for what it stopped
DROPS_S = 0.1  # how long one that Python dropped waits for the rest of that step, at first
_SIGNALS = (signal.SIGTERM, signal.SIGINT)
_Answer = Callable[[int, FrameType | None], Any]
_Hook = Callable[["sys.UnraisableHookArgs"], Any]


class _Answered(NamedTuple):
    """Which press an exception is the answer to: its `toft_answered`."""

    signum: int
    came: float
    raised: float  # the last time: Python may have dropped it since it came
    steps: Mapping[int, int]  # where that was: `_steps`


class _Dropped(NamedTuple):
    """A press that Python dropped, in what it ran at one `step` of a frame. It is put off for
    the rest of that step, `until` then at most."""

    press: BaseException
    frame_id: int
    step: int
    until: float


_answers: dict[int, _Answer] = {}  # what a signal does when nothing is finishing
_waiting: list[int] = []  # the signals that came meanwhile
_began = 0.0  # when the outermost call that now finishes did: a press answered before is not its
_dropped: dict[int, _Dropped] = {}  # by its signal, until it is raised again


def finishes[**P, R](work: Callable[P, R]) -> Callable[P, R]:
    """`work`, which a Ctrl-C does not stop but in what it calls that is `interruptible`. Keep
    the rest short: nothing else ends it."""

    @functools.wraps(work)
    def call(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            result = _finishing(work, args, kwargs)
        except Exception:
            _raise_what_waits()
            raise
        except BaseException as exc:  # Ctrl-C ends it already, however often it was pressed
            if signal.SIGTERM in _what_waits() and isinstance(exc, KeyboardInterrupt):
                _pressed(signal.SIGTERM, sys._getframe())  # it ends more than this call
            raise
        _raise_what_waits()
        return result

    return call


def interruptible[**P, R](work: Callable[P, R]) -> Callable[P, R]:
    """`work`, which a Ctrl-C stops at once, also inside a function that `finishes`."""

    @functools.wraps(work)
    def call(*args: P.args, **kwargs: P.kwargs) -> R:
        return _open(work, args, kwargs)

    return call


def unbroken[**P, R](work: Callable[P, R]) -> Callable[P, R]:
    """`work`, which a Ctrl-C does not stop, nor anything it calls. Only for what is short."""

    @finishes
    @functools.wraps(work)
    def call(*args: P.args, **kwargs: P.kwargs) -> R:
        return _whole(work, args, kwargs)

    return call


class UnbrokenEvent(threading.Event):
    """An event that the main thread waits for or sets, where a press can come.

    `threading.Event` is Python code around a lock. A press raised in it can leave that lock
    taken for good: whoever sets the event or waits for it next hangs, and hears no Ctrl-C. Or it
    comes out as a RuntimeError. Here a press waits until the step is over, so wait in short
    ones, each with its `timeout`."""

    set = unbroken(threading.Event.set)
    clear = unbroken(threading.Event.clear)

    @unbroken
    def wait(self, timeout: float) -> bool:
        return threading.Event.wait(self, timeout)


@unbroken
def start_thread(thread: threading.Thread) -> None:
    """`thread.start()`, which waits for an event of its own: a press in it could leave a thread
    that never begins its work, and that `join` refuses."""
    thread.start()


def pressed_again() -> bool:
    """Whether a press waits by now for what this code does: a person who wants it over sooner."""
    return bool(_waiting)


def say_committed(stop: BaseException, **what: Any) -> None:
    """Say on `stop`, the Ctrl-C that ends a call, what the call had committed when it came: a
    version of a table. A stopped call has no result, so whoever called it could not know."""
    stop.toft_committed = what  # type: ignore[attr-defined]


def committed(stop: BaseException) -> Mapping[str, Any] | None:
    """What the call that `stop` ended had committed (`say_committed`); None: nothing."""
    return getattr(stop, "toft_committed", None)


def _finishing(work: Callable[..., Any], args: Any, kwargs: Any) -> Any:
    """Run `work`. While this is on the stack, with no `_open` inside it, a press waits."""
    global _began
    placed, hook, before = [], None, sys.unraisablehook
    try:
        for signum in _SIGNALS if _on_main_thread() else ():  # none is answered in another
            answer = signal.getsignal(signum)
            if callable(answer) and answer is not _pressed:  # not one that Python leaves alone
                _answers[signum] = answer
                # one is left when a press ended the last call as its marks ended: that is over
                _waiting[:] = [left for left in _waiting if left != signum]
                _dropped.pop(signum, None)
                _began = time.perf_counter()
                signal.signal(signum, _pressed)
                placed.append(signum)
        if placed:
            hook = functools.partial(_ignored, before)
            sys.unraisablehook = hook
        return work(*args, **kwargs)
    finally:
        if placed and sys.unraisablehook is hook:  # not one that `work` put in its place
            sys.unraisablehook = before
        for signum in placed:
            signal.signal(signum, _answers[signum])


def _open(work: Callable[..., Any], args: Any, kwargs: Any) -> Any:
    """Run `work`. While this is on the stack, with no `_finishing` inside it, a press is
    answered at once (but in the clean-up after one), so one that came before this began is the
    last to have waited."""
    _raise_what_waits()
    return work(*args, **kwargs)


def _whole(work: Callable[..., Any], args: Any, kwargs: Any) -> Any:
    """Run `work`. While this is on the stack, a press waits."""
    return work(*args, **kwargs)


def _pressed(signum: int, frame: FrameType | None) -> None:
    """Answer a press at `frame`: put it off, let it wait, or do what the signal did before this
    was put in its place."""
    if _would_drop(frame):  # first, and quick: it is asked again at each step until then
        _press_again(signum)
    elif _waits(frame):
        _waiting.append(signum)
    else:
        came = None
        try:
            if signum in _dropped:  # it was answered: who pressed once is not asked twice
                came = _dropped[signum].press.toft_answered.came  # type: ignore[attr-defined]
                raise _dropped.pop(signum).press
            _answers[signum](signum, frame)
        except BaseException as exc:
            now = time.perf_counter()
            answered = _Answered(signum, came or now, now, _steps(frame))
            exc.toft_answered = answered  # type: ignore[attr-defined]
            raise


def _waits(frame: FrameType | None) -> bool:
    """Whether a press at `frame` waits for something that is to reach its end."""
    if any(at.f_code is _whole.__code__ for at in _stack(frame)):
        return True
    for at in _stack(frame):
        if at.f_code is _finishing.__code__:
            return True
        if at.f_code is _open.__code__:
            return _cleans_up()
    return False


def _stack(frame: FrameType | None) -> Iterator[FrameType]:
    """`frame` and all that it was called by, the innermost first."""
    while frame is not None:
        yield frame
        frame = frame.f_back


def _steps(frame: FrameType | None) -> dict[int, int]:
    """The step that `frame` is at, and each that it was called by. By their ids: the frames
    themselves would keep alive what they hold."""
    return {id(at): at.f_lasti for at in _stack(frame)}


def _cleans_up() -> bool:
    """Whether the code at hand is on its way out after a press this call answered not long ago:
    in an `except`, a `finally` or an `__exit__`, or in what one of them calls."""
    press = _press_in(sys.exception())
    if press is None:
        return False
    raised = press.toft_answered.raised  # type: ignore[attr-defined]
    return time.perf_counter() - raised < CLEAN_UP_S


def _press_in(exc: BaseException | None) -> BaseException | None:
    """The press of this call that `exc` is, or that it was raised after: in its clean-up, or in
    its place."""
    seen: set[int] = set()  # a program may tie them into a ring
    while exc is not None and id(exc) not in seen:
        answered = exc.__dict__.get("toft_answered")  # one may have a `__getattr__` of its own
        if answered is not None:
            return exc if answered.raised > _began else None
        seen.add(id(exc))
        exc = exc.__context__
    return None


def _ignored(before: _Hook | None, what: sys.UnraisableHookArgs) -> None:
    """`sys.unraisablehook` while a call runs. It presses again for a press that Python dropped,
    and tells the hook that was there `before` of anything else. Python drops what a hook raises,
    too: while this is on the stack, with no `_tell_hook` inside it, a press is put off."""
    lost = _lost_with(what.exc_value)
    try:
        if lost is None or lost.press is not what.exc_value:  # an error, or one in its place
            _tell(before, what)
    except BaseException as exc:
        meanwhile = _lost_with(exc)
        if meanwhile is not None:
            _put_off(meanwhile)
        if meanwhile is None or meanwhile.press is not exc:
            raise
    finally:
        if lost is not None:
            _put_off(lost)


def _lost_with(exc: BaseException | None) -> _Dropped | None:
    """The press that is lost as Python drops `exc`: one that came while Python ran the code that
    `exc` has left, in the step that it broke into. The work caught any other, and it was
    answered then: `exc` is an error from the clean-up after it, which was kept until now."""
    press = _press_in(exc)
    if exc is None or press is None or exc.__traceback__ is None:
        return None
    answered: _Answered = press.toft_answered  # type: ignore[attr-defined]
    ran = exc.__traceback__.tb_frame  # the outermost one that it left
    broke_into = ran.f_back
    if broke_into is None or id(ran) not in answered.steps:
        return None
    if answered.steps.get(id(broke_into)) != broke_into.f_lasti:
        return None
    now = time.perf_counter()
    until = now + max(DROPS_S, now - answered.came)
    return _Dropped(press, id(broke_into), broke_into.f_lasti, until)


def _put_off(lost: _Dropped) -> None:
    """Raise it at the next step, or as soon after it as Python does not drop it again."""
    lost.press.__traceback__ = None  # it would keep alive what the work holds
    signum = lost.press.toft_answered.signum  # type: ignore[attr-defined]
    _dropped[signum] = lost
    _press_again(signum)


def _tell(before: _Hook | None, what: sys.UnraisableHookArgs) -> None:
    """Tell the hook that was there `before`, or Python's own."""
    if before is None or before is sys.__unraisablehook__:  # it drops what is raised as it prints
        sys.__unraisablehook__(what)
    else:
        _tell_hook(before, what)


def _tell_hook(before: _Hook, what: sys.UnraisableHookArgs) -> None:
    """While this is on the stack, a press is answered as ever: that hook may be what hangs."""
    before(what)


def _would_drop(frame: FrameType | None) -> bool:
    """Whether Python would drop what a press raises at `frame`, too."""
    return _in_the_step_that_dropped(frame) or _in_ignored(frame)


def _in_the_step_that_dropped(frame: FrameType | None) -> bool:
    """In the rest of what Python runs in the step in which it dropped a press, such as the
    `__del__` of all that a list held. A step may run other code, too, so only for a while."""
    if frame is None or not _dropped:
        return False
    now = time.perf_counter()
    places = {(one.frame_id, one.step) for one in _dropped.values() if now < one.until}
    return bool(places) and any((id(at), at.f_lasti) in places for at in _stack(frame.f_back))


def _in_ignored(frame: FrameType | None) -> bool:
    """In `_ignored`, but not in the hook that it tells."""
    for at in _stack(frame):
        if at.f_code is _tell_hook.__code__:
            return False
        if at.f_code is _ignored.__code__:
            return True
    return False


def _press_again(signum: int) -> None:
    """Press once more, for the code that comes next. Python looks for a press after each call,
    so one made by a call would be answered in here: a `map` that is spread out makes it without.
    For the same reason `_pressed` does nothing after this.

    An event loop was woken by the press itself. One that is put off is made again at each step,
    and would fill the socket on which Python tells the loop of it."""
    wakes = signal.set_wakeup_fd(-1)
    _ = [*map(operator.call, (_thread.interrupt_main, signal.set_wakeup_fd), (signum, wakes))]


def _raise_what_waits() -> None:
    """Raise it here, as if it was pressed now: it waits on where this is in a `_finishing`."""
    for signum in _what_waits():
        _pressed(signum, sys._getframe())


def _what_waits() -> list[int]:
    """The signals that came meanwhile, each once and SIGTERM first; they wait no more. They
    are the main thread's."""
    if not _waiting or not _on_main_thread():
        return []
    came = [signum for signum in _SIGNALS if signum in _waiting]
    _waiting.clear()
    return came


def _on_main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()
