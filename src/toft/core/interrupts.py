"""Ctrl-C (and SIGTERM) while something must reach its end: a run's record, say.

Python raises KeyboardInterrupt between any two steps of the main thread's code, in an `except`
or a `finally` too. So a person who presses three times can stop the very code that answers the
first press. `finishes` marks a function that a press waits for, from the moment it is called;
`interruptible` marks what it calls that a press stops at once, as ever:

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

A block that puts something on and takes it off again, such as a file that is open meanwhile, is
made with `surrounds`: a press waits for both.

A press waits for the whole of what is `unbroken`, also for what is `interruptible` in it: for a
few rows that say what was done, and that no later call would write.

A press may stop work that is done: code in C hears it only as it returns, its rows committed by
then. Whoever finds that out says that the press came `too_late`, and work that has committed says
that it `is_done`, for one that is still to come. So the call at hand ends as any other does, its
record too, and the press is raised after that: a caller with more to do stops there. One that has
only its answer left calls such work as its `last`, and the press waits for its end as well.

Which of them holds is read from the stack at the moment of the press, the innermost mark first,
and one that is `unbroken` before any. A flag, or a signal handler put in place and taken away
around each part, would leave a step before it is set in which a press still does harm.

Python runs some code of its own accord, between two steps of any other: a `__del__`, a weakref's
callback, one of the garbage collector's. It drops what is raised there, a press too, tells
`sys.unraisablehook` and goes on. So while the outermost call that `finishes` runs, that hook is
`_ignored`. It tells the hook that was there of all else, and has the press raised again:

- the same exception, so a handler of the person's own is asked once;
- once the code that Python broke into goes on. Before that, Python may run more of its own, such
  as the `__del__` of all that a list held. It would drop the press again, and each of them would
  lose its clean-up;
- after `STEP_S` in any case, as the step that the code is in may never end, or may hang in one of
  those. In code that dropped it before it waits twice as long each time, up to `LONGEST_S`.

Only `_pressed` can see whether that code goes on. To ask it at each step takes longer than a small
`__del__` does, so it is asked for `BURST_S` only. A thread ends the rest that follows: so the press
may come some tens of ms after that step. The thread's press also ends a `time.sleep` or a read
that has begun by then, as one from outside does, but not on Windows.

In a call two presses are still lost, and the person has to press again: one that a place in C
drops and tells nobody, such as the `close()` that Python calls for a file object which nobody
holds any more; and, once the work has put a hook of its own in place of `_ignored`, one that
comes while that hook runs, or that it does not tell the hook it found. Nobody presses again for a
job, so its worker does, but only where the first press was lost (`lost_a_press`).

Python's own `threading` knows none of this. Where the main thread waits for another one, it does
so with an `UnbrokenEvent`, and it starts one with `start_thread`.

A signal reaches the main thread alone. What another thread does is told to stop by an event
(`stopped_by`), for which whatever waits there looks itself (`stop_if_told`)."""

from __future__ import annotations

import _thread
import contextlib
import functools
import itertools
import operator
import signal
import sys
import threading
import time
import weakref
from collections.abc import Callable, Iterator, Mapping
from contextvars import ContextVar
from inspect import CO_ASYNC_GENERATOR, CO_COROUTINE, CO_GENERATOR
from types import CodeType, FrameType, TracebackType
from typing import Any, NamedTuple, cast

CLEAN_UP_S = 10.0  # how long after a press the next one waits for what it stopped
STEP_S = 0.1  # after this long a dropped press is raised though that step is not over
LONGEST_S = 1.0  # and after this long at most in code that dropped it before
BURST_S = 0.01  # how long `_pressed` is asked at each step whether that step is over
REST_S = 0.005  # how often a thread looks whether to ask it again
_SIGNALS = (signal.SIGTERM, signal.SIGINT)
_Answer = Callable[[int, FrameType | None], Any]
_Hook = Callable[["sys.UnraisableHookArgs"], Any]
_GENERATORS = CO_GENERATOR | CO_COROUTINE | CO_ASYNC_GENERATOR


class _Answered(NamedTuple):
    """Which press an exception is the answer to: its `toft_answered`."""

    signum: int
    raised: float  # the last time: Python may have dropped it since it came
    steps: Mapping[int, int]  # where `_answer` was then: `_steps`
    waits: Mapping[CodeType, float]  # how long it waits in code that dropped it: ever longer


class _Done(NamedTuple):
    """The call whose work is done: the frame of its `_calling` (0: none), and since when."""

    call: int = 0
    since: float = 0.0


class _Dropped(NamedTuple):
    """A press that Python dropped, or would drop, and that is raised after the step at hand."""

    raises: BaseException | None  # what it raised as it came; None: nobody was asked as yet
    frame_id: int  # of the code that Python broke into
    step: int
    since: float
    waits: Mapping[CodeType, float]  # for that step to be over: as in `_Answered`
    asked: int = 0  # how often `_pressed` was, and put it off
    burst_ends: float = 0.0  # 0: none has begun, or it rests after one


class _Mark:
    """On what a press raised (its `toft_mark`): it goes when that does."""


class _Raised(NamedTuple):
    """The last press that was raised, for another thread: `lost_a_press`."""

    at: float
    steps: Mapping[int, int]  # where the main thread was then: `_steps`
    mark: Callable[[], _Mark | None]  # a weak reference


_raised = _Raised(0.0, {}, lambda: None)
_answers: dict[int, _Answer] = {}  # what a signal does when nothing is finishing
_waiting: dict[int, BaseException | None] = {}  # the signals that came meanwhile: `raises`
_dropped: dict[int, _Dropped] = {}
_done = _Done()
_began = 0.0  # when the outermost call that now finishes did: a press answered before is not its


def finishes[**P, R](work: Callable[P, R]) -> Callable[P, R]:
    """`work`, which a Ctrl-C does not stop but in what it calls that is `interruptible`. Keep
    the rest short: nothing else ends it."""

    @functools.wraps(work)
    def call(*args: P.args, **kwargs: P.kwargs) -> R:
        # keep to calls of these two: `_waits` tells by them which part of this a press comes in
        try:
            result = _finishing(work, args, kwargs)
        except BaseException as exc:
            _raise_what_waits(exc)
            raise
        _raise_what_waits()
        return result

    return call


_CALL = finishes(lambda: None).__code__  # what each function that `finishes` begins with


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


def surrounds[**P, T](
    steps: Callable[P, Iterator[T]],
) -> Callable[P, contextlib.AbstractContextManager[T]]:
    """`contextlib.contextmanager`, for a block around which `steps` puts something on and takes it
    off again. A press waits for each of the two, and stops what runs between them as ever. One that
    came as it was put on is raised once it is off again, and the block does not run.

    With `contextlib`'s own, a press in between its steps leaves `steps` where it is: what it put on
    stays, until Python drops the generator at some later time, and it is taken off in the middle of
    something else. Only in a call that `finishes`, as the work of every Dispatcher's call is:
    outside any, a press as the block ends may come before this does."""
    made = contextlib.contextmanager(steps)

    @functools.wraps(steps)
    def block(*args: P.args, **kwargs: P.kwargs) -> contextlib.AbstractContextManager[T]:
        return _Surrounds(made(*args, **kwargs))

    return block


class _Surrounds[T](contextlib.AbstractContextManager[T]):
    def __init__(self, steps: contextlib.AbstractContextManager[T]) -> None:
        self._steps = steps
        self._on = False

    def __enter__(self) -> T:
        try:
            return self._put_on()
        except BaseException as exc:
            if self._on:  # a press that waited for it: nobody else would take it off
                self.__exit__(type(exc), exc, exc.__traceback__)
            raise

    @finishes
    def _put_on(self) -> T:
        given = self._steps.__enter__()
        self._on = True
        return given

    @finishes  # itself, and nothing around it: a press would stop that before this is called
    def __exit__(
        self,
        kind: type[BaseException] | None,
        exc: BaseException | None,
        where: TracebackType | None,
    ) -> bool | None:
        return self._steps.__exit__(kind, exc, where)


def one_call[**P, R](work: Callable[P, R]) -> Callable[P, R]:
    """`work`, which is a call: a press that comes `too_late` for it waits until it ends."""

    @functools.wraps(work)
    def call(*args: P.args, **kwargs: P.kwargs) -> R:
        return _calling(work, args, kwargs)

    return call


def last[**P, R](work: Callable[P, R]) -> Callable[P, R]:
    """`work`, after which the call that makes it has only its answer to give: that call `is_done`
    as `work` returns. While `work` runs a press stops it as ever."""

    @functools.wraps(work)
    def call(*args: P.args, **kwargs: P.kwargs) -> R:
        return _last(work, args, kwargs)

    return call


def is_done() -> bool:
    """Say that the work of the call at hand is done, so that a press can't stop it any more: one
    that comes now waits for the call's end, `CLEAN_UP_S` at most. False where no call runs that a
    press waits for. In what such a call then makes it says so of that call again."""
    global _done
    if not _on_main_thread():
        return False
    calls = [id(at) for at in _stack(sys._getframe()) if at.f_code is _calling.__code__]
    call = _done.call if _done.call in calls else next(iter(calls), 0)
    _done = _Done(call, time.perf_counter())
    return _done.call != 0


def too_late(stop: BaseException) -> bool:
    """Have the press that raised `stop` wait for the end of the call at hand, whose work was done
    when it came; whether it does. Where nothing would raise it again it is False, and whoever
    caught it raises it. A thread that was told to stop (`stopped_by`) is still told so after."""
    if not _on_main_thread():
        told = _told.get()
        return told is not None and told.is_set()
    answered = stop.__dict__.get("toft_answered")
    if answered is None and not isinstance(stop, KeyboardInterrupt):
        return False
    signum = signal.SIGINT if answered is None else answered.signum
    if signal.getsignal(signum) is not _pressed or not is_done():
        return False
    stop.__traceback__ = None  # it would keep alive what the work holds
    # one that no press raised, but the work itself, is a new press then
    _waiting[signum] = _waiting.get(signum) or (stop if answered is not None else None)
    return True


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


def lost_a_press(since: float) -> bool:
    """Whether the press made at `since` (`time.perf_counter()`) was raised in the main thread and
    is lost: the call goes on as if none had come. For the thread that presses for somebody who is
    not there to press again.

    It was raised, or it would still come. It was dropped, by C code or by an `except`, so what it
    raised is gone; or a program keeps that, and the main thread has gone on to another step. While
    DuckDB, say, first ends the work at hand, neither is so. Nor is anything on its way out, nor
    what came `too_late`: it waits for the call's end."""
    last = _raised
    if last.at < since or _waiting or answers_a_press():
        return False
    frame = sys._current_frames().get(threading.main_thread().ident or 0)
    goes_on = frame is not None and last.steps.get(id(frame)) != frame.f_lasti
    return last.mark() is None or goes_on


def answers_a_press() -> bool:
    """Whether the main thread is on its way out after a press, in an `except`, a `finally` or an
    `__exit__`."""
    exc = sys._current_exceptions().get(threading.main_thread().ident or 0)
    seen: set[int] = set()  # a program may tie them into a ring
    while exc is not None and id(exc) not in seen:
        if _is_a_press(exc):
            return True
        seen.add(id(exc))
        exc = exc.__context__
    return False


def _is_a_press(exc: BaseException) -> bool:
    """Whether `exc` is what a press raised: DuckDB takes one in a query, and has this error of its
    own for it, with no KeyboardInterrupt behind it."""
    return isinstance(exc, KeyboardInterrupt) or (
        type(exc) is RuntimeError and str(exc) == "Query interrupted"
    )


def pressed_again() -> bool:
    """Whether a press waits by now for what this code does: a person who wants it over sooner."""
    return bool(_waiting)


_told: ContextVar[threading.Event | None] = ContextVar("toft-told-to-stop", default=None)


@contextlib.contextmanager
def stopped_by(told: threading.Event) -> Iterator[None]:
    """Run the block so that `told`, once another thread sets it, ends what waits in it as a Ctrl-C
    would, where that looks for it (`stop_if_told`)."""
    before = _told.set(told)
    try:
        yield
    finally:
        _told.reset(before)


def stop_if_told() -> None:
    """Raise KeyboardInterrupt once this block's `stopped_by` was set: not in what is `unbroken`,
    which no Ctrl-C stops either."""
    told = _told.get()
    if told is None or not told.is_set():
        return
    if not any(at.f_code is _whole.__code__ for at in _stack(sys._getframe())):
        raise KeyboardInterrupt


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
                _waiting.pop(signum, None)
                _began = time.perf_counter()
                signal.signal(signum, _pressed)
                placed.append(signum)
        if placed:
            hook = functools.partial(_ignored, before)
            sys.unraisablehook = hook
        return work(*args, **kwargs)
    finally:
        if placed:
            _press_no_more()
            if sys.unraisablehook is hook:  # not one that `work` put in its place
                sys.unraisablehook = before
        for signum in placed:
            signal.signal(signum, _answers[signum])


def _open(work: Callable[..., Any], args: Any, kwargs: Any) -> Any:
    """Run `work`. While this is on the stack, with no `_finishing` inside it, a press is
    answered at once (but in the clean-up after one), so one that came before this began is the
    last to have waited. One that is too late for the call at hand waits on."""
    if not _ends_soon():
        _raise_what_waits()
    return work(*args, **kwargs)


def _whole(work: Callable[..., Any], args: Any, kwargs: Any) -> Any:
    """Run `work`. While this is on the stack, a press waits."""
    return work(*args, **kwargs)


def _last(work: Callable[..., Any], args: Any, kwargs: Any) -> Any:
    """Run `work`. While this is on the stack, with no `_open` inside it, a press waits."""
    result = work(*args, **kwargs)
    is_done()
    return result


def _calling(work: Callable[..., Any], args: Any, kwargs: Any) -> Any:
    """Run `work`, a call."""
    global _done
    try:
        return work(*args, **kwargs)
    finally:
        if _done.call and _on_main_thread() and _done.call == id(sys._getframe()):
            _done = _Done()


def _ends_soon() -> bool:
    """Whether the work of the call at hand is done, and was not long ago."""
    return _done.call != 0 and time.perf_counter() - _done.since < CLEAN_UP_S


def _pressed(signum: int, frame: FrameType | None) -> None:
    """Answer a press at `frame`: a person's, or one that is made again."""
    if _in_ignored(frame) or _would_drop_again(signum, frame):
        _put_off(signum)
    else:
        _answer(signum, frame, _dropped.pop(signum).raises if signum in _dropped else None)


def _answer(signum: int, frame: FrameType | None, again: BaseException | None) -> None:
    """Answer the press `signum` at `frame`: let it wait, or raise what it raised before
    (`again`). Else do what the signal did before `_pressed` was put in its place."""
    global _raised
    try:
        if _waits(frame):
            _waiting[signum] = _waiting.get(signum) or again
        elif again is not None:
            raise again
        else:
            _answers[signum](signum, frame)
    except BaseException as exc:
        waits = {} if again is None else _answered(again).waits
        answered = _Answered(signum, time.perf_counter(), _steps(sys._getframe()), waits)
        exc.toft_answered = answered  # type: ignore[attr-defined]
        exc.toft_mark = mark = _Mark()  # type: ignore[attr-defined]
        _raised = _Raised(answered.raised, _steps(frame), weakref.ref(mark))
        raise
    finally:
        del again  # its traceback holds this


def _answered(press: BaseException) -> _Answered:
    return press.toft_answered  # type: ignore[attr-defined]


def _waits(frame: FrameType | None) -> bool:
    """Whether a press at `frame` waits for something that is to reach its end."""
    if any(at.f_code is _whole.__code__ for at in _stack(frame)):
        return True
    calls = None  # what `at` has called
    for at in _stack(frame):
        if at.f_code is _finishing.__code__ or at.f_code is _last.__code__:
            return True
        if at.f_code is _open.__code__:
            return _cleans_up() or _ends_soon()
        if at.f_code is _CALL and calls is not _raise_what_waits.__code__:
            return True  # it is called, and about to begin: not over yet, so not to be left out
        calls = at.f_code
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
    return time.perf_counter() - _answered(press).raised < CLEAN_UP_S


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
    """`sys.unraisablehook` while a call runs. It has a press that Python dropped raised again, and
    tells the hook that was there `before` of anything else. Python drops what a hook raises,
    too: while this is on the stack, with no `_tell_hook` inside it, a press is put off."""
    lost = _lost_with(what.exc_value)
    try:
        if lost is None or lost.raises is not what.exc_value:  # an error, or one in its place
            _tell(before, what)
    except BaseException as exc:
        meanwhile = _lost_with(exc)
        if meanwhile is not None:
            _raise_after_this_step(meanwhile)
        if meanwhile is None or meanwhile.raises is not exc:
            raise
    finally:
        if lost is not None:
            _raise_after_this_step(lost)


def _lost_with(exc: BaseException | None) -> _Dropped | None:
    """The press that is lost as Python drops `exc`, for `_ignored`: one that came while Python ran
    the code that `exc` has left, in the step that it broke into. The work caught any other, and it
    was answered then: `exc` is an error from the clean-up after it."""
    press = _press_in(exc)
    if exc is None or press is None or exc.__traceback__ is None:
        return None
    answered = _answered(press)
    if signal.getsignal(answered.signum) is not _pressed:
        return None  # no call runs: a hook that the work set tells this one still
    left = exc.__traceback__
    if left.tb_frame in _stack(sys._getframe(1).f_back):
        return None  # it has left none of Python's: C raised it
    broke_into = left.tb_frame.f_back
    if broke_into is None or answered.steps.get(id(broke_into)) != broke_into.f_lasti:
        return None
    while id(left.tb_frame) not in answered.steps:
        # one that reads another generator is closed after that: it did not run as the press came
        if left.tb_next is None or not left.tb_frame.f_code.co_flags & _GENERATORS:
            return None
        left = left.tb_next
    code = exc.__traceback__.tb_frame.f_code
    waited = answered.waits.get(code, STEP_S / 2)
    waits = {**answered.waits, code: min(2 * waited, LONGEST_S)}
    return _Dropped(press, id(broke_into), broke_into.f_lasti, time.perf_counter(), waits)


def _raise_after_this_step(lost: _Dropped) -> None:
    press = cast(BaseException, lost.raises)
    press.__traceback__ = None  # it would keep alive what the work holds
    press.__dict__.pop("toft_committed", None)  # it was a call in the dropped code that did
    answered = _answered(press)._replace(waits=lost.waits)
    press.toft_answered = answered  # type: ignore[attr-defined]
    _keep(answered.signum, lost)
    _press_at_the_next_step(answered.signum)


def _would_drop_again(signum: int, frame: FrameType | None) -> bool:
    """Whether Python would drop the press at `frame` too, as that is in the rest of what Python
    runs in the step in which it dropped it. A guess, so only for as long as the press waits."""
    dropped = _dropped.get(signum)
    if dropped is None or frame is None:
        return False
    ran = frame
    for at in _stack(frame.f_back):
        if id(at) == dropped.frame_id and at.f_lasti == dropped.step:
            return time.perf_counter() - dropped.since < dropped.waits.get(ran.f_code, STEP_S)
        ran = at
    return False


def _put_off(signum: int) -> None:
    """Have `_pressed` asked again: at the next step, or when the thread presses."""
    now = time.perf_counter()
    dropped = _dropped.get(signum)
    if dropped is None:  # it came while `_ignored` runs
        dropped = _Dropped(None, 0, 0, now, {})
        _keep(signum, dropped)
    burst_ends = dropped.burst_ends or now + BURST_S
    bursts = now < burst_ends
    _dropped[signum] = dropped._replace(
        asked=dropped.asked + 1, burst_ends=burst_ends if bursts else 0.0
    )
    if bursts:
        _press_at_the_next_step(signum)


def _keep(signum: int, dropped: _Dropped) -> None:
    _dropped[signum] = dropped
    # not a `threading.Thread`, whose `start` waits for an event: a press can come here too
    _thread.start_new_thread(_press_later, (signum, dropped.since, threading.get_ident()))


def _press_at_the_next_step(signum: int) -> None:
    """Python looks for a press after each call, so one made by a call would be answered in here,
    while `_ignored` runs. An iterator of C's that is spread out makes it without. For the same
    reason `_put_off` does nothing after this.

    Python also writes each press to a socket, for an event loop that waits. The first press has
    woken it, and one at each step would fill that: so this one is made without the socket."""
    taken: list[int] = []  # the socket, meanwhile
    does = (
        (taken.extend, map(signal.set_wakeup_fd, (-1,))),
        (_thread.interrupt_main, signum),
        (list, map(signal.set_wakeup_fd, taken)),
    )
    _ = [*itertools.starmap(operator.call, does)]


def _press_later(signum: int, since: float, main: int) -> None:
    """In a thread of its own: press for as long as `_dropped` keeps the press that was dropped at
    `since`. But not when the work answers the signal itself, and only once until `_pressed` is
    asked: a wait in C that begins anew after each signal would never end."""
    pressed = -1  # how often `_pressed` had been asked by the last press
    while True:
        time.sleep(REST_S)
        answer = signal.getsignal(signum)
        # Python goes on with another thread only after a call: `main` does nothing from here on
        if signum not in _dropped or _dropped[signum].since != since:
            return
        if answer is _pressed and _dropped[signum].asked != pressed:
            pressed = _dropped[signum].asked
            if sys.platform == "win32":
                # a real one would end the process when a person presses at that very moment:
                # Windows takes the handler away while it is called
                _thread.interrupt_main(signum)
            else:  # this one ends a `time.sleep` too
                signal.pthread_kill(main, signum)


def _press_no_more() -> None:
    """The call ends, so what was to be raised in it is raised as it does."""
    if _dropped:
        time.sleep(0)  # a signal that a thread has just sent comes by now, not after the call
    while _dropped:
        signum, dropped = _dropped.popitem()
        _waiting[signum] = dropped.raises


def _tell(before: _Hook | None, what: sys.UnraisableHookArgs) -> None:
    """Tell the hook that was there `before`, or Python's own."""
    if before is None or before is sys.__unraisablehook__:  # it drops what is raised as it prints
        sys.__unraisablehook__(what)
    else:
        _tell_hook(before, what)


def _tell_hook(before: _Hook, what: sys.UnraisableHookArgs) -> None:
    """While this is on the stack, a press is answered as ever: that hook may be what hangs."""
    before(what)


def _in_ignored(frame: FrameType | None) -> bool:
    """In `_ignored`, but not in the hook that it tells."""
    for at in _stack(frame):
        if at.f_code is _tell_hook.__code__:
            return False
        if at.f_code is _ignored.__code__:
            return True
    return False


def _raise_what_waits(ended_in: BaseException | None = None) -> None:
    """Raise it here, as if it was pressed now: it waits on where this is in a `_finishing`. Not
    after a call that `ended_in` Ctrl-C: that ends it already, however often it was pressed. But
    SIGTERM ends more than this call."""
    what = _what_waits()
    if ended_in is None or isinstance(ended_in, Exception):
        raised = list(what)
    else:
        raised = [signal.SIGTERM] if isinstance(ended_in, KeyboardInterrupt) else []
    for signum in raised:
        if signum in what:  # taken out: this is on the traceback of what is raised
            _answer(signum, sys._getframe(), what.pop(signum))


def _what_waits() -> dict[int, BaseException | None]:
    """The signals that came meanwhile, SIGTERM first; they wait no more. They are the main
    thread's."""
    if not _waiting or not _on_main_thread():
        return {}
    what = {signum: _waiting[signum] for signum in _SIGNALS if signum in _waiting}
    _waiting.clear()
    return what


def _on_main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()
