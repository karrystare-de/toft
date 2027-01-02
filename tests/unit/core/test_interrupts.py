"""What a Ctrl-C waits for (`finishes`, `unbroken`), and what it stops at once
(`interruptible`)."""

from __future__ import annotations

import _thread
import collections
import contextlib
import gc
import importlib
import io
import itertools
import os
import queue
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import weakref
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial

import pytest

from toft.core import interrupts
from toft.core.interrupts import (
    UnbrokenEvent,
    answers_a_press,
    committed,
    finishes,
    interruptible,
    is_done,
    last,
    lost_a_press,
    one_call,
    pressed_again,
    say_committed,
    start_thread,
    stop_if_told,
    stopped_by,
    surrounds,
    too_late,
    unbroken,
)
from toft.testing import ctrl_c, ctrl_c_at

from ..pressing import in_a_call, pressed_at_each_step


def press(times: int = 1, signum: int = signal.SIGINT) -> None:
    for _ in range(times):
        signal.raise_signal(signum)


@pytest.mark.parametrize("times", [1, 3])
def test_a_press_waits_until_what_finishes_is_over(times):
    done = []

    @finishes
    def record() -> None:
        press(times)
        done.append("recorded")

    with pytest.raises(KeyboardInterrupt):
        record()
        done.append("went on")
    assert done == ["recorded"]


def test_what_is_interruptible_in_it_stops_at_once_and_the_rest_still_finishes():
    done = []

    @interruptible
    def work() -> None:
        press()
        done.append("went on")

    @finishes
    def call() -> None:
        try:
            work()
        except KeyboardInterrupt:
            press(2)  # a person who gets no answer presses again
            done.append("recorded")
            raise

    with pytest.raises(KeyboardInterrupt):
        call()
    assert done == ["recorded"]
    finishes(done.clear)()  # the first press was answered: none is left over


def test_what_is_unbroken_is_over_before_a_press_is_answered_whatever_it_calls():
    """What must not be left half told: its own calls are interruptible, and stop for no press,
    neither one that waited already nor one that comes in them."""
    done = []

    @interruptible
    def write(what: str) -> None:
        press()
        done.append(what)

    @unbroken
    def tell() -> None:
        write("index")
        finishes(write)("link")

    @finishes
    def step() -> None:
        press()
        tell()
        done.append("told")

    with pytest.raises(KeyboardInterrupt):
        interruptible(step)()
        done.append("went on")
    assert done == ["index", "link", "told"]
    done.clear()
    with pytest.raises(KeyboardInterrupt):
        tell()  # with nothing around it
        done.append("went on")
    assert done == ["index", "link"]


def test_what_a_press_stopped_cleans_up_before_the_next_one_is_answered():
    """Its files, its connections: a person who presses three times leaves none of them."""
    done = []

    @interruptible
    def clean(what: str) -> None:  # a call of its own, as the removal of a temp scope is
        press()
        done.append(what)

    @interruptible
    def work() -> None:
        try:
            press()
        finally:
            press(2)
            try:
                raise OSError
            except OSError:  # raised in the clean-up, and handled there
                finishes(clean)("one")
            clean("two")

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == ["one", "two"]


def never() -> bool:
    return False


def broken() -> bool:
    raise OSError("the catalog is locked")


@pytest.mark.parametrize(("when", "why"), [(never, "never came in 0.2 s"), (broken, "is locked")])
def test_a_test_that_waits_for_what_never_comes_fails_and_does_not_hang(when, why):
    with pytest.raises(AssertionError, match=why), ctrl_c(when, for_s=0.2):
        for _ in range(3000):
            time.sleep(0.01)


def test_a_block_that_goes_on_after_ctrl_c_is_pressed_again_and_fails_the_test():
    """It says where the block was then: it may have dropped the press anywhere."""
    done = []

    def goes_on() -> None:
        with contextlib.suppress(KeyboardInterrupt):
            done.append("begun")
            for _ in range(500):  # 5 s, else one that is not pressed again would hang the test
                time.sleep(0.01)
        done.append("went on")
        for _ in range(500):
            time.sleep(0.01)
        done.append("ended by itself")

    why = r"did not stop the block in 0.2 s: it was at .*test_interrupts.py:\d+ in goes_on"
    with pytest.raises(AssertionError, match=why), ctrl_c(lambda: bool(done), for_s=0.2):
        goes_on()
    assert done == ["begun", "went on"]


def test_a_block_that_nothing_stops_ends_its_process_and_says_where_it_was():
    """In a process of its own, as it ends that, with the `faulthandler` that pytest has."""
    block = """if True:
        import signal, time
        from toft.testing import ctrl_c

        def never_stops():
            ends = time.monotonic() + 15  # else a block that is not ended would hang the test
            while time.monotonic() < ends:
                time.sleep(0.01)
            print("ended by itself")

        signal.signal(signal.SIGINT, lambda *_: None)
        with ctrl_c(lambda: True, for_s=0.2):
            never_stops()
    """
    python = [sys.executable, "-X", "faulthandler", "-c", block]
    ended = subprocess.run(python, capture_output=True, text=True)
    assert ended.returncode != 0 and "ended by itself" not in ended.stdout
    assert "in _abort_unless_ctrl_c_ends_it" in ended.stderr
    assert "in never_stops" in ended.stderr


def test_a_clean_up_that_waits_can_ask_whether_one_pressed_again():
    asked = []

    @interruptible
    def work() -> None:
        asked.append(pressed_again())
        try:
            press()
        finally:
            asked.append(pressed_again())
            press()
            asked.append(pressed_again())

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert asked == [False, False, True]
    assert not pressed_again()  # that call is over, and answered it


def test_a_clean_up_that_takes_too_long_is_stopped_by_one_more(monkeypatch):
    class Clock:
        now = 1000.0

        def perf_counter(self) -> float:
            self.now += 0.001
            return self.now

    clock, done = Clock(), []
    monkeypatch.setattr(importlib.import_module("toft.core.interrupts"), "time", clock)

    @interruptible
    def work() -> None:
        try:
            press()
        finally:
            clock.now += 9
            press()
            done.append("goes on")
            clock.now += 2
            press()
            done.append("goes on for ever")

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == ["goes on"]


def test_work_that_goes_on_after_a_press_is_stopped_by_the_next():
    done = []

    @interruptible
    def work() -> None:
        with contextlib.suppress(KeyboardInterrupt):
            press()
        done.append("went on")
        press()
        done.append("went on again")

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == ["went on"]


def test_a_press_that_an_earlier_call_answered_holds_up_none_in_the_next():
    """A script that makes a call in its own `except KeyboardInterrupt`."""
    done = []

    @interruptible
    def work() -> None:
        press()
        done.append("went on")

    with pytest.raises(KeyboardInterrupt):
        try:
            finishes(work)()
        except KeyboardInterrupt:
            finishes(work)()
    assert done == []


def test_a_press_before_the_work_stops_it_as_it_begins():
    done = []

    @finishes
    def call() -> None:
        press()
        done.append("started")
        try:
            interruptible(done.append)("worked")
        finally:
            done.append("ended")

    with pytest.raises(KeyboardInterrupt):
        call()
    assert done == ["started", "ended"]


def test_the_innermost_mark_holds():
    """A call made by another's work: its own record is finished, its work is not."""
    done = []

    @interruptible
    def outer_work() -> None:
        finishes(lambda: (press(), done.append("the inner one's record")))()
        done.append("went on")

    with pytest.raises(KeyboardInterrupt):
        finishes(outer_work)()
    assert done == ["the inner one's record"]


def test_a_press_waits_for_the_outermost_that_finishes():
    done = []

    @finishes
    def call() -> None:
        finishes(press)()
        done.append("recorded")

    with pytest.raises(KeyboardInterrupt):
        call()
    assert done == ["recorded"]


def test_an_error_stays_what_it_was_and_a_press_with_it_is_not_lost():
    @finishes
    def fails(presses: int) -> None:
        press(presses)
        raise ValueError("its own")

    with pytest.raises(ValueError, match="its own"):
        fails(0)
    with pytest.raises(KeyboardInterrupt):
        fails(1)


def test_what_answers_the_signals_is_put_back(monkeypatch):
    """The CLI raises an error of its own at SIGTERM; a program may leave a signal alone."""

    class Terminated(BaseException):
        pass

    def end(_signum: int, _frame: object) -> None:
        raise Terminated

    before = signal.signal(signal.SIGTERM, end)
    ran = []
    try:
        with pytest.raises(Terminated):
            finishes(lambda: (press(signum=signal.SIGTERM), ran.append(1)))()
        assert ran == [1] and signal.getsignal(signal.SIGTERM) is end
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        answers = []
        finishes(lambda: answers.append(signal.getsignal(signal.SIGTERM)))()
        assert answers == [signal.SIG_IGN]
    finally:
        signal.signal(signal.SIGTERM, before)
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


def test_a_press_as_one_call_ends_does_not_stop_the_next():
    """A person who holds the keys down: what came as the marks themselves ended was answered
    by the one that ended the call."""
    for step in itertools.count():
        steps = itertools.count()
        with ctrl_c_at(lambda steps=steps, step=step: next(steps) >= step) as got:
            record([])
        if not got.pressed:
            break
        assert sys.exception() is None  # nor does the test leave one to the tests after it
        done: list[str] = []
        record(done)
        assert done == ["started", "finished"], got.pressed


def test_a_program_told_to_end_while_ctrl_c_stops_a_call_is_told_so(monkeypatch):
    """Ctrl-C may stop one call of a program that goes on; SIGTERM ends the program."""
    told = []
    before = signal.signal(signal.SIGTERM, lambda *_: told.append("end"))

    @interruptible
    def work() -> None:
        try:
            press()
        finally:
            press(signum=signal.SIGTERM)
            assert not told

    try:
        with pytest.raises(KeyboardInterrupt):
            finishes(work)()
    finally:
        signal.signal(signal.SIGTERM, before)
    assert told == ["end"]


def test_of_two_signals_that_waited_none_is_lost():
    told = []
    before = signal.signal(signal.SIGTERM, lambda *_: told.append("end"))

    @finishes
    def record() -> None:
        press(2)
        press(signum=signal.SIGTERM)
        assert not told

    try:
        with pytest.raises(KeyboardInterrupt):
            record()
    finally:
        signal.signal(signal.SIGTERM, before)
    assert told == ["end"]


def test_in_another_thread_both_just_run():
    """Python answers signals on the main thread only."""
    ran = []
    work = finishes(lambda: interruptible(ran.append)(threading.current_thread().name))
    thread = threading.Thread(target=work, name="another")
    thread.start()
    thread.join()
    assert ran == ["another"]


def test_what_waits_is_told_to_stop_by_the_event_of_the_block_it_is_in():
    """No signal reaches another thread. Of two blocks the inner one's event holds, and with none
    there is nothing to be told by."""
    mine, others = threading.Event(), threading.Event()
    others.set()
    stop_if_told()
    with stopped_by(others):
        with stopped_by(mine):
            stop_if_told()
            mine.set()
            with pytest.raises(KeyboardInterrupt):
                stop_if_told()
        with pytest.raises(KeyboardInterrupt):
            stop_if_told()
    stop_if_told()


def test_a_thread_that_is_told_to_stop_as_its_work_is_done_ends_well():
    """A write in the console, say: `too_late` for this call, and the thread still hears it."""
    told = threading.Event()
    said: list[object] = []

    def work() -> None:
        with stopped_by(told):
            said.append(too_late(KeyboardInterrupt()))  # one that nobody told it
            told.set()
            said.append(too_late(KeyboardInterrupt()))
            try:
                stop_if_told()
            except KeyboardInterrupt:
                said.append("told")

    _in_a_thread(work)
    assert said == [False, True, "told"]


def test_what_is_unbroken_is_not_told_to_stop():
    """As no press stops it: what follows it is stopped."""
    told, done = threading.Event(), []
    told.set()

    @unbroken
    def tell() -> None:
        for what in ("index", "link"):
            interruptible(stop_if_told)()
            done.append(what)

    with stopped_by(told):
        tell()
        with pytest.raises(KeyboardInterrupt):
            stop_if_told()
    assert done == ["index", "link"]


def record(done: list[str]) -> None:
    """A run as the Dispatcher keeps one, with nothing of what it takes but the marks."""

    @interruptible
    def work() -> None:
        for _ in range(3):
            len(done)

    @finishes
    def call() -> None:
        done.append("started")
        try:
            work()
        except BaseException:
            done.append("cancelled")
            raise
        done.append("finished")

    call()


def test_a_press_at_any_step_leaves_no_start_without_its_end():
    """One, then one at every step from there on: also in the marks' own code."""
    for again in (False, True):
        for step in itertools.count():
            done: list[str] = []
            steps = itertools.count()

            def at(steps=steps, step=step, again=again) -> bool:
                taken = next(steps)
                return taken >= step if again else taken == step

            with ctrl_c_at(at) as got:
                record(done)
            if not got.pressed:
                break
            assert got.stopped, got.pressed
            assert done in ([], ["started", "cancelled"], ["started", "finished"]), got.pressed
        assert step > 10  # it has that many, so they were tried


@pytest.mark.parametrize("mark", [finishes, unbroken])
def test_a_press_waits_for_what_finishes_from_the_moment_it_is_called(mark):
    """Not only once the mark's own code has begun: what would undo or keep the work before it is
    called once, and would never be."""
    done: list[str] = []
    called: list[bool] = []

    @mark
    def say() -> None:
        done.append("said")

    @finishes
    @interruptible
    def work() -> None:
        called.append(True)
        say()

    for step in itertools.count():
        left = itertools.count()
        called.clear()
        done.clear()
        with ctrl_c_at(lambda left=left, step=step: called and next(left) == step) as got:
            work()
        assert done == ["said"], got.pressed
        if not got.pressed:
            break
        assert got.stopped, got.pressed
    assert step > 5  # it has that many, so they were tried


# -- a block ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("again", [False, True])
@pytest.mark.parametrize("fails", [False, True])
def test_a_press_at_any_step_of_a_block_leaves_nothing_of_it(fails, again):
    """One, then one at each step from there on: what it puts on is off by then, once, and nothing
    of it is left for Python to end at some time of its own."""
    done: list[str] = []
    there: list[int] = []

    @surrounds
    def put_on() -> Iterator[str]:
        there.append(1)
        done.append("on")
        try:
            yield "it"
        finally:
            there.remove(1)
            done.append("off")

    def work() -> None:
        with contextlib.suppress(ValueError), put_on() as given:
            assert given == "it"
            if fails:
                raise ValueError

    for got in pressed_at_each_step(in_a_call(work), again=again):
        assert (done, there) in (([], []), (["on", "off"], [])), got.pressed
        done.clear()


def test_a_press_stops_what_runs_in_a_block_at_once():
    done: list[str] = []

    @surrounds
    def put_on() -> Iterator[None]:
        try:
            yield
        finally:
            done.append("off")

    @finishes
    @interruptible
    def work() -> None:
        with put_on():
            press()
            done.append("went on")

    with pytest.raises(KeyboardInterrupt):
        work()
    assert done == ["off"]


def test_a_block_is_what_contextlib_makes_of_it_in_all_else():
    """What it gives, an error that it takes, one that it raises in its place, and its name."""

    @surrounds
    def takes(error: type[Exception], *, gives: str) -> Iterator[str]:
        """Takes one kind of error."""
        try:
            yield gives
        except error:
            return
        except KeyError as exc:
            raise LookupError("another") from exc

    with takes(ValueError, gives="this") as given:
        assert given == "this"
        raise ValueError
    with pytest.raises(LookupError, match="another"), takes(ValueError, gives=""):
        raise KeyError
    with pytest.raises(TypeError), takes(ValueError, gives=""):
        raise TypeError
    assert (takes.__name__, takes.__doc__) == ("takes", "Takes one kind of error.")

    @surrounds
    def begins_with_an_error() -> Iterator[None]:
        raise ValueError("as it began")
        yield

    with pytest.raises(ValueError, match="as it began"), begins_with_an_error():
        pytest.fail("the block ran")


def in_a_thread(work: Callable[[], object]) -> bool:
    """Whether `work` ends in a thread of its own, within 10 seconds: it may wait for ever."""
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(10)
    return not thread.is_alive()


def in_threading(places: list[str]) -> bool:
    """Whether a press came in Python's own `threading`, else the test proves nothing."""
    return any(place.startswith("threading.py:") for place in places)


@pytest.mark.parametrize("again", [False, True])
@pytest.mark.parametrize("does", ["wait", "set"])
def test_a_press_at_any_step_of_an_event_leaves_no_lock_of_it_taken(does, again):
    """Also in Python's own `threading`: a lock left taken there holds up whoever sets the event
    or waits for it next, for good."""
    places: list[str] = []
    for step in itertools.count():
        event, steps = UnbrokenEvent(), itertools.count()

        def at(steps=steps, step=step) -> bool:
            taken = next(steps)
            return taken >= step if again else taken == step

        with ctrl_c_at(at, threading) as got:
            event.wait(0) if does == "wait" else event.set()
        if not got.pressed:
            break
        assert got.stopped, got.pressed
        assert in_a_thread(event.set) and in_a_thread(lambda e=event: e.wait(5)), got.pressed
        places += got.pressed
    assert in_threading(places)


def test_a_press_at_any_step_of_a_threads_start_lets_it_run():
    """`Thread.start` waits for an event of its own. A thread that never began can't be waited
    for either: `join` raises a RuntimeError."""
    places: list[str] = []
    for step in itertools.count():
        steps, ran = itertools.count(), []
        thread = threading.Thread(target=ran.append, args=(1,), daemon=True)
        with ctrl_c_at(lambda steps=steps, step=step: next(steps) == step, threading) as got:
            start_thread(thread)
        if not got.pressed:
            break
        assert got.stopped, got.pressed
        if thread.ident is not None:  # else the press came before it was started
            thread.join(10)
            assert ran and not thread.is_alive(), got.pressed
        places += got.pressed
    assert in_threading(places)


# -- a press that Python drops: raised in code it runs of its own, whose exceptions it ignores


class OnDel:
    """Does it as it is dropped, in its `__del__`."""

    def __init__(self, does: Callable[[], object]) -> None:
        self.does = does

    def __del__(self) -> None:
        self.does()


class Pressed:
    """Is pressed as it is dropped, in its `__del__`."""

    def __del__(self) -> None:
        press()


def go_on(done: list[str]) -> None:
    """The work's next step: Python answers a press as a function of Python's begins, but one of
    C's, such as `append`, runs first."""
    done.append("went on")


def work_for(seconds: float) -> None:
    ends = time.perf_counter() + seconds
    while time.perf_counter() < ends:
        pass


class Broken:
    """Fails as it is dropped, for a reason of its own."""

    def __del__(self) -> None:
        raise OSError("no press")


def drops_nothing() -> None:
    pass


def drops_an_error() -> None:
    Broken()


def fails_after_a_press() -> None:
    class Fails:
        def __del__(self) -> None:
            try:
                press()
            finally:
                raise OSError("its clean-up failed")

    Fails()


def in_a_del() -> None:
    Pressed()


def in_a_weakref_callback() -> None:
    thing = threading.Event()  # anything that can be referred to
    watched = weakref.ref(thing, lambda _: press())
    del thing
    assert watched() is None


def in_a_callback_of_the_collector() -> None:
    def collects(phase: str, _info: object) -> None:
        if phase == "start":
            press()

    gc.callbacks.append(collects)
    try:
        gc.collect(0)
    finally:
        gc.callbacks.remove(collects)


def in_a_generator_nobody_reads_on() -> None:
    def rows() -> Iterator[int]:
        try:
            yield 1
        finally:
            press()

    assert next(rows()) == 1


def in_a_generator_that_another_one_reads() -> None:
    """Python closes the inner one first, and the outer one only then."""

    def rows() -> Iterator[int]:
        try:
            yield 1
        finally:
            press()

    def all_rows() -> Iterator[int]:
        yield from rows()

    assert next(all_rows()) == 1


def in_a_del_that_another_one_calls() -> None:
    class Outer:
        def __del__(self) -> None:
            Pressed()
            go_on([])  # raised here, and dropped again

    Outer()


def in_a_del_written_in_c() -> None:
    class Used:
        __del__ = staticmethod(partial(signal.raise_signal, signal.SIGINT))

    Used()


DROPPED = [
    in_a_del,
    in_a_weakref_callback,
    in_a_callback_of_the_collector,
    in_a_generator_nobody_reads_on,
    in_a_generator_that_another_one_reads,
    in_a_del_that_another_one_calls,
    in_a_del_written_in_c,
]


@pytest.fixture
def told(monkeypatch) -> list[str]:
    """The errors that the hook which was there is told of: those that Python dropped."""
    names: list[str] = []
    monkeypatch.setattr(sys, "unraisablehook", lambda what: names.append(what.exc_type.__name__))
    return names


@pytest.fixture(autouse=True)
def no_rest(monkeypatch) -> None:
    """A press that Python dropped is asked for at each step until that one is over, however slow
    the machine is. A test of what comes after such a time sets its own."""
    for how_long in ("BURST_S", "STEP_S", "LONGEST_S"):
        monkeypatch.setattr(f"toft.core.interrupts.{how_long}", 60.0)


@pytest.fixture
def press_later(monkeypatch) -> list[Callable[[], None]]:
    """The threads that would press after a rest: none runs but as the test calls it, or starts
    it."""
    threads: list[Callable[[], None]] = []
    monkeypatch.setattr(
        _thread, "start_new_thread", lambda does, args: threads.append(partial(does, *args))
    )
    return threads


@pytest.mark.parametrize("drop", DROPPED)
def test_a_press_that_python_drops_stops_the_call_and_nobody_is_told(drop, told):
    done = []

    @interruptible
    def work() -> None:
        drop()
        go_on(done)

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == [] and told == []


class Terminated(BaseException):
    """What the CLI answers SIGTERM with is such an exception of its own."""


def end(_signum: int, _frame: object) -> None:
    raise Terminated


@contextlib.contextmanager
def answered_by(signum: int, answer: Callable[[int, object], None]) -> Iterator[None]:
    before = signal.signal(signum, answer)
    try:
        yield
    finally:
        signal.signal(signum, before)


def stops_once(asked: list[str]) -> Callable[[int, object], None]:
    """An answer of the program's own, which is another one at the second press."""

    def stops(_signum: int, _frame: object) -> None:
        asked.append("stop")
        raise KeyboardInterrupt if len(asked) == 1 else TimeoutError

    return stops


def test_a_sigterm_that_python_drops_stops_the_call_too(told, press_later):
    """As a SIGTERM, and no Ctrl-C comes with it that was dropped just before, and answered."""
    done = []

    @interruptible
    def work() -> None:
        with contextlib.suppress(KeyboardInterrupt):
            in_a_del()
            go_on(done)
        # a list lets go of its last one first
        held = [OnDel(press_later[0]), OnDel(lambda: press(signum=signal.SIGTERM))]
        try:
            del held
            go_on(done)
        except BaseException as stop:
            done.append(type(stop))
            raise

    with answered_by(signal.SIGTERM, end), pytest.raises(Terminated):
        finishes(work)()
    assert done == [Terminated] and told == []


def test_an_error_raised_in_place_of_a_press_is_told_and_the_press_stops_the_call(told):
    done = []

    @interruptible
    def work() -> None:
        fails_after_a_press()
        go_on(done)

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == [] and told == ["OSError"]


def test_a_dropped_press_is_answered_once(told):
    """Also when the work goes on after it, and an error is dropped while it is handled."""
    done = []

    @interruptible
    def work() -> None:
        try:
            in_a_del()
            go_on(done)
        except KeyboardInterrupt:
            Broken()
            done.append("handled")
        for _ in range(3):
            done.append("worked")

    finishes(work)()
    assert done == ["handled", "worked", "worked", "worked"] and told == ["OSError"]
    assert not pressed_again()


def test_a_dropped_press_that_was_answered_does_not_come_again(told, press_later):
    done = []

    @interruptible
    def work() -> None:
        try:
            in_a_del()
            go_on(done)
        except KeyboardInterrupt:
            done.append("handled")
        press_later.pop()()
        done.append("worked")

    finishes(work)()
    assert done == ["handled", "worked"] and told == press_later == []


def test_a_dropped_press_does_not_come_after_the_call(told, press_later):
    """It is raised as the call ends. Later, it would stop what comes next."""
    with pytest.raises(KeyboardInterrupt):
        finishes(interruptible(in_a_del))()
    press_later.pop()()
    assert told == press_later == []


def test_a_call_that_ends_in_another_thread_leaves_a_dropped_press_alone(told):
    done, asked = [], []

    @interruptible
    def work() -> None:
        held = [OnDel(lambda: in_a_thread(finishes(drops_nothing))), Pressed()]
        del held
        go_on(done)

    with answered_by(signal.SIGINT, stops_once(asked)), pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == told == [] and asked == ["stop"]


def test_the_program_s_own_answer_to_a_dropped_press_is_asked_for_once(told):
    asked = []
    with answered_by(signal.SIGINT, stops_once(asked)), pytest.raises(KeyboardInterrupt):
        finishes(interruptible(lambda: (in_a_del(), go_on([]))))()
    assert asked == ["stop"] and told == []


class CaughtPress:
    """A press that the work caught, and the error that its clean-up raised after it."""

    def __init__(self) -> None:
        self.failed: list[OSError] = []

    def comes(self) -> None:
        try:
            press()
        except KeyboardInterrupt:
            try:
                raise OSError("rollback failed")
            except OSError as exc:
                self.failed.append(exc)

    def is_told(self) -> None:
        raise self.failed[0]

    def is_dropped(self) -> None:
        OnDel(self.is_told)


def before_it(caught: CaughtPress) -> None:
    caught.comes()
    caught.is_dropped()


def in_the_turn_of_a_loop_before(caught: CaughtPress) -> None:
    for does in (caught.comes, caught.is_dropped):
        does()


def in_a_del_in_the_turn_before(caught: CaughtPress) -> None:
    for does in (caught.comes, caught.is_told):
        OnDel(does)


def in_a_generator_in_the_turn_before(caught: CaughtPress) -> None:
    def closes(does: Callable[[], object]) -> Iterator[int]:
        try:
            yield 1
        finally:
            does()

    for does in (caught.comes, caught.is_told):
        next(closes(does))


def in_a_generator_that_went_on(_caught: CaughtPress) -> None:
    def rows() -> Iterator[int]:
        try:
            press()
        except KeyboardInterrupt:
            try:
                yield 1
            finally:
                raise OSError("close failed")

    read = rows()
    assert next(read) == 1
    del read


def as_code_written_in_c_cleaned_up(_caught: CaughtPress) -> None:
    class Closes:
        __del__ = staticmethod(partial(os.close, -1))

    try:
        press()
    except KeyboardInterrupt:
        Closes()


@pytest.mark.parametrize(
    "caught",
    [
        before_it,
        in_the_turn_of_a_loop_before,
        in_a_del_in_the_turn_before,
        in_a_generator_in_the_turn_before,
        in_a_generator_that_went_on,
        as_code_written_in_c_cleaned_up,
    ],
)
def test_a_press_that_the_work_caught_is_not_raised_again(caught, told):
    """Nor when Python drops an error later that was raised as the work cleaned up after it."""
    done = []

    @interruptible
    def work() -> None:
        caught(CaughtPress())
        go_on(done)

    finishes(work)()
    assert done == ["went on"] and told == ["OSError"]


def test_a_press_that_the_call_before_caught_is_not_raised_in_the_next(told):
    caught, done = CaughtPress(), []
    finishes(interruptible(caught.comes))()
    finishes(interruptible(lambda: (caught.is_dropped(), go_on(done))))()
    assert done == ["went on"] and told == ["OSError"]


def test_what_python_drops_a_second_time_is_no_second_press(told):
    """The exception that a press raised, kept, and raised again by what failed with it."""
    kept: list[BaseException] = []

    class Keeps:
        def __del__(self) -> None:
            try:
                press()
            except KeyboardInterrupt as exc:
                kept.append(exc)
                raise

    def fails_again() -> None:
        raise kept[0]

    done = []

    @interruptible
    def work() -> None:
        with contextlib.suppress(KeyboardInterrupt):
            Keeps()
            go_on(done)
        OnDel(fails_again)
        done.append("worked")

    finishes(work)()
    assert done == ["worked"] and told == ["KeyboardInterrupt"]


@pytest.mark.parametrize("does", [drops_nothing, finishes(drops_nothing)])
def test_a_dropped_press_cuts_short_nothing_that_python_runs_next(does, told):
    """What a list held is cleaned up in one step of the code that drops the list. Raised at
    once, the press would be dropped again and again, and cost each of them its clean-up."""
    begun, done = [], []

    class Kept:
        def __del__(self) -> None:
            begun.append(self)
            if len(begun) == 1:
                press()
            does()
            done.append(self)

    @interruptible
    def work() -> None:
        held = [Kept() for _ in range(100)]
        del held
        go_on(done)

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert len(begun) == 100 and done == begun[1:] and told == []


def test_a_dropped_press_cuts_short_little_of_a_step_that_goes_on(told, monkeypatch):
    """That it goes on may mean that it hangs, so after a while the press is raised in it. When
    Python drops it there too, it waits as long again, and then twice as long each time."""
    monkeypatch.setattr("toft.core.interrupts.STEP_S", 0.1)
    begun, done = [], []

    class Kept:
        def __del__(self) -> None:
            begun.append(self)
            work_for(0.01)
            done.append(self)

    @interruptible
    def work() -> None:
        held = [*(Kept() for _ in range(80)), Pressed()]  # a list lets go of its last one first
        del held
        go_on([])

    began = time.perf_counter()
    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    took = time.perf_counter() - began
    tries = sum(took > after for after in (0.1, 0.2, 0.4, 0.8, *(1.6 + n for n in range(60))))
    assert 1 <= len(begun) - len(done) <= tries and told == []


def test_a_dropped_press_is_raised_sooner_in_code_that_did_not_drop_it(told, monkeypatch):
    """What reads the rows here, in one step for good. In a clean-up it would be dropped again."""
    begun, done = [], []

    class Row:
        def __del__(self) -> None:
            begun.append(self)
            if len(begun) == 1:
                press()
            monkeypatch.setattr("toft.core.interrupts.STEP_S", 0.0)
            drops_nothing()
            done.append(self)

    def rows() -> Iterator[object]:
        yield [Row() for _ in range(10)]
        yield from goes_on(done)

    with pytest.raises(KeyboardInterrupt):
        finishes(interruptible(collections.deque))(rows(), maxlen=0)
    assert len(begun) == 10 and done == begun[1:] and told == []


def test_a_dropped_press_stops_one_clean_up_after_the_other_that_hangs(told, monkeypatch):
    """Such as that of connections to a server that is gone. No try waits too long for that."""
    monkeypatch.setattr("toft.core.interrupts.STEP_S", 0.01)
    monkeypatch.setattr("toft.core.interrupts.LONGEST_S", 0.05)
    done = []

    def hangs() -> None:
        work_for(10)
        done.append("went on")

    @interruptible
    def work() -> None:
        held = [*(OnDel(hangs) for _ in range(12)), Pressed()]
        del held
        go_on(done)

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == told == []


@pytest.mark.parametrize(
    ("signum", "stop"), [(signal.SIGINT, KeyboardInterrupt), (signal.SIGTERM, Terminated)]
)
def test_what_python_runs_next_is_slowed_only_in_bursts(
    signum, stop, told, press_later, monkeypatch
):
    """To ask at each step whether the press may be raised takes longer than a small clean-up
    does. So it rests, until a thread presses."""
    monkeypatch.setattr("toft.core.interrupts.BURST_S", 0.05)
    done = []

    @interruptible
    def work() -> None:
        held = [OnDel(lambda: work_for(0.1)), OnDel(lambda: press(signum=signum))]
        del held
        go_on(done)
        try:
            press_later.pop()()
        except BaseException as raised:
            done.append(type(raised))
            raise

    with answered_by(signal.SIGTERM, end), pytest.raises(stop):
        finishes(work)()
    assert done == ["went on", stop] and told == press_later == []


def test_a_burst_follows_each_rest_until_the_step_is_over(told, press_later, monkeypatch):
    monkeypatch.setattr("toft.core.interrupts.BURST_S", 0.05)
    done = []

    def rests() -> None:
        work_for(0.1)
        monkeypatch.setattr("toft.core.interrupts.BURST_S", 60.0)
        threading.Thread(target=press_later.pop()).start()
        work_for(0.5)

    @interruptible
    def work() -> None:
        held = [OnDel(rests), Pressed()]
        del held
        go_on(done)

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == told == press_later == []


def test_an_event_loop_hears_of_a_dropped_press_once(told, press_later):
    """Python writes each press to the loop's socket, in a notebook say. One for each step of what
    it runs next would fill that, and be said on the screen."""

    @interruptible
    def work() -> None:
        held = [*(OnDel(lambda: go_on([])) for _ in range(100)), Pressed()]
        del held
        go_on([])

    woken, wakes = socket.socketpair()
    with woken, wakes:
        wakes.setblocking(False)
        before = signal.set_wakeup_fd(wakes.fileno())
        try:
            with pytest.raises(KeyboardInterrupt):
                finishes(work)()
        finally:
            assert signal.set_wakeup_fd(before) == wakes.fileno()
        assert woken.recv(1000) == bytes([signal.SIGINT])
    assert told == []


def test_a_dropped_press_comes_also_after_clean_ups_that_wait(told, monkeypatch):
    """Longer than a burst and a rest, and with no step of Python's: nothing is asked then."""
    monkeypatch.setattr("toft.core.interrupts.BURST_S", 0.002)
    done = []

    @interruptible
    def work() -> None:
        held = [OnDel(lambda: time.sleep(0.03)) for _ in range(2)]
        held.append(Pressed())
        del held
        work_for(10)
        done.append("worked to its end")

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == told == []


def test_a_call_that_ends_as_a_press_rests_raises_it(told, press_later, monkeypatch):
    """And does not ask the person's own answer a second time."""
    monkeypatch.setattr("toft.core.interrupts.BURST_S", 0.05)
    done, asked = [], []

    @interruptible
    def work() -> None:
        held = [OnDel(lambda: work_for(0.1)), Pressed()]
        del held
        go_on(done)

    with answered_by(signal.SIGINT, stops_once(asked)), pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == ["went on"] and asked == ["stop"] and told == []


def test_a_press_that_rests_waits_for_an_answer_that_the_work_sets(told, press_later, monkeypatch):
    """That answer is for another press. This one comes once the marks answer again."""
    monkeypatch.setattr("toft.core.interrupts.BURST_S", 0.05)
    done, asked = [], []

    @interruptible
    def work() -> None:
        held = [OnDel(lambda: work_for(0.1)), Pressed()]
        del held
        with answered_by(signal.SIGINT, stops_once(asked)):
            threading.Thread(target=press_later.pop()).start()
            work_for(0.1)
        work_for(10)
        done.append("worked to its end")

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == asked == told == press_later == []


def test_a_press_that_rests_is_made_once_until_it_is_answered(told, press_later, monkeypatch):
    """A wait in C that begins anew after each signal would never end."""
    monkeypatch.setattr("toft.core.interrupts.BURST_S", 0.05)
    sent: list[int] = []

    @interruptible
    def work() -> None:
        held = [OnDel(lambda: work_for(0.1)), Pressed()]
        del held
        monkeypatch.setattr(_thread, "interrupt_main", sent.append)
        if sys.platform != "win32":
            monkeypatch.setattr(signal, "pthread_kill", lambda _main, signum: sent.append(signum))
        threading.Thread(target=press_later.pop()).start()
        ends = time.monotonic() + 10
        while not sent:
            assert time.monotonic() < ends
        work_for(0.1)

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert sent == [signal.SIGINT] and told == []


@pytest.mark.parametrize("kind", ["trace", "profile"])
def test_a_dropped_press_stops_the_call_under_a_debugger_too(kind, told):
    """Its own code runs between any two steps, those of the marks too."""
    done, traced = [], getattr(sys, f"set{kind}")
    before = getattr(sys, f"get{kind}")()

    def traces(_frame: object, _event: str, _arg: object) -> Callable[..., object]:
        go_on([])
        return traces

    @interruptible
    def work() -> None:
        held = [None, None, Pressed()]
        held[0], held[1] = Broken(), Broken()  # a list lets go of its last one first
        traced(traces)
        try:
            del held
            go_on(done)
        finally:
            traced(before)

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == [] and "KeyboardInterrupt" not in told


@pytest.mark.skipif(sys.platform == "win32", reason="a sleep that has begun ends first there")
@pytest.mark.parametrize("more", [0, 1])
def test_a_dropped_press_ends_a_wait_as_one_from_outside_does(more, told, monkeypatch):
    """The main thread may be in `time.sleep` or in a read by the time that it is made again: with
    `more` that Python ran in that step, it was asked for meanwhile."""
    monkeypatch.setattr("toft.core.interrupts.BURST_S", 0.002)

    @interruptible
    def work() -> None:
        held = [*(OnDel(drops_nothing) for _ in range(more)), Pressed()]
        del held
        time.sleep(20)

    began = time.monotonic()
    with pytest.raises(KeyboardInterrupt):  # also when it slept to its end
        finishes(work)()
    assert time.monotonic() - began < 10 and told == []


def test_a_dropped_press_is_raised_as_that_step_ends(told):
    """Before the next one, such as a commit in C."""
    done = []

    @interruptible
    def work() -> None:
        repr([Pressed()])
        done.append("went on")

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == told == []


def drops_and_goes_on(done: list[str]) -> Iterator[Pressed | None]:
    yield Pressed()
    yield from goes_on(done)


def closes_and_goes_on(done: list[str]) -> Iterator[object]:
    """Python runs the same generator as it closes it, and drops the press, and as it reads it."""

    def rows(closes: bool) -> Iterator[object]:
        try:
            yield from [None] if closes else goes_on(done)
        finally:
            press()

    return itertools.chain.from_iterable(
        itertools.islice(rows(closes), 1 if closes else None) for closes in (True, False)
    )


def goes_on(done: list[str]) -> Iterator[None]:
    ends = time.monotonic() + 5  # else a press that is lost would hang the test
    while time.monotonic() < ends:
        yield None
    done.append("ended by itself")


@pytest.mark.parametrize("endless", [drops_and_goes_on, closes_and_goes_on])
def test_a_dropped_press_stops_a_step_that_never_ends(endless, told, monkeypatch):
    """One call in C that runs Python code for good, and drops what that gives."""
    monkeypatch.setattr("toft.core.interrupts.STEP_S", 0.1)
    done = []
    with pytest.raises(KeyboardInterrupt):
        finishes(interruptible(collections.deque))(endless(done), maxlen=0)
    assert done == told == []


def test_a_dropped_press_waits_for_what_finishes(told):
    done, asked = [], []
    held: list[weakref.ref] = []

    @finishes
    def record() -> None:
        connection = threading.Event()  # anything that can be referred to
        held.append(weakref.ref(connection))
        OnDel(finishes(interruptible(press)))
        ends = time.monotonic() + 10
        while not pressed_again():  # until it comes, and waits
            assert time.monotonic() < ends
        press()  # and waits with it
        done.append("recorded")

    with answered_by(signal.SIGINT, stops_once(asked)), pytest.raises(KeyboardInterrupt):
        finishes(interruptible(lambda: (record(), go_on(done))))()
    assert done == ["recorded"] and asked == ["stop"] and told == []
    assert held[0]() is None  # the marks let go of the code that the press broke into


def test_what_a_dropped_press_stopped_is_let_go_of_at_once(told):
    """A file that the marks held open could not be removed by who cleans up, on Windows."""
    held: list[weakref.ref] = []

    def reads() -> None:
        file = threading.Event()  # anything that can be referred to
        held.append(weakref.ref(file))
        Pressed()
        go_on([])

    @interruptible
    def work() -> None:
        with contextlib.suppress(KeyboardInterrupt):
            reads()
        held.append(held[0]())

    finishes(work)()
    assert held[1] is None


def test_what_a_press_stopped_that_a_call_s_end_raised_is_let_go_of_too(told, press_later):
    """Also while the thread that would have pressed again still sleeps."""
    held: list[weakref.ref] = []

    @finishes
    def record() -> None:
        OnDel(finishes(interruptible(press)))
        go_on([])  # here it comes, and waits

    def reads() -> None:
        file = threading.Event()  # anything that can be referred to
        held.append(weakref.ref(file))
        record()

    with contextlib.suppress(KeyboardInterrupt):
        finishes(interruptible(reads))()
    assert len(press_later) == 1 and held[0]() is None and told == []


def test_a_call_that_ends_before_the_dropped_press_is_raised_holds_nothing(told):
    held: list[weakref.ref] = []

    def gives_up() -> None:
        file = threading.Event()  # anything that can be referred to
        held.append(weakref.ref(file))
        OnDel(finishes(interruptible(press)))
        go_on([])  # here it comes, and waits
        raise SystemExit

    with contextlib.suppress(SystemExit):
        finishes(gives_up)()
    assert held[0]() is None and told == []

    def answers(_signum: int, _frame: object) -> None:
        raise TimeoutError  # not what the press of that call raised

    with answered_by(signal.SIGINT, answers), pytest.raises(TimeoutError):
        finishes(interruptible(press))()


def test_a_press_after_a_dropped_one_that_a_call_s_own_end_settled_is_a_new_one(told):
    asked = []

    @finishes
    def gives_up() -> None:
        OnDel(finishes(interruptible(press)))
        go_on([])  # here it comes, and waits
        raise SystemExit

    @interruptible
    def work() -> None:
        with contextlib.suppress(SystemExit):
            gives_up()
        press()

    with answered_by(signal.SIGINT, stops_once(asked)), pytest.raises(TimeoutError):
        finishes(work)()
    assert asked == ["stop", "stop"] and told == []


def test_what_a_call_in_the_dropped_code_committed_is_not_said_of_the_outer_one(told):
    """A pipeline's run would keep a table in its index that it did not write."""

    @interruptible
    def commits() -> None:
        try:
            press()
        except KeyboardInterrupt as stop:
            say_committed(stop, version=7)
            raise

    @interruptible
    def work() -> None:
        OnDel(finishes(commits))
        go_on([])

    with pytest.raises(KeyboardInterrupt) as stopped:
        finishes(work)()
    assert committed(stopped.value) is None and told == []


def test_what_another_thread_drops_is_no_press(told):
    """The exception that a press raised in the main thread, handed to one that waited for it."""
    done, kept = [], []

    def fails() -> None:
        raise kept[0]

    def waits() -> None:
        OnDel(fails)

    @interruptible
    def work() -> None:
        try:
            press()
        except KeyboardInterrupt as exc:
            kept.append(exc)
        thread = threading.Thread(target=waits)
        thread.start()
        thread.join()
        done.append("worked")

    finishes(work)()
    assert done == ["worked"] and told == ["KeyboardInterrupt"]


def test_a_press_while_the_program_s_own_answer_runs_is_answered_at_once():
    """One that asks whether to stop, say: who presses again there wants no question."""
    asked = []

    def asks(_signum: int, _frame: object) -> None:
        asked.append("stop?")
        if len(asked) == 2:
            raise KeyboardInterrupt
        press()
        asked.append("waited")

    with answered_by(signal.SIGINT, asks), pytest.raises(KeyboardInterrupt):
        finishes(interruptible(press))()
    assert asked == ["stop?", "stop?"]


def test_the_next_presses_wait_for_the_clean_up_after_a_dropped_one(told):
    done = []

    @interruptible
    def work() -> None:
        try:
            in_a_del()
            go_on(done)
        finally:
            press(2)
            in_a_del()
            done.append("cleaned up")

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == ["cleaned up"] and told == []


def test_the_hook_that_was_there_is_told_of_all_else_and_put_back(told):
    there = sys.unraisablehook

    @interruptible
    def work() -> None:
        assert sys.unraisablehook is not there
        Broken()
        thread = threading.Thread(target=drops_an_error)  # in another one, too
        thread.start()
        thread.join()

    finishes(work)()
    assert told == ["OSError", "OSError"] and sys.unraisablehook is there


def test_the_hook_that_was_there_is_told_of_a_thread_that_failed(monkeypatch):
    """One of C's own making: Python calls the hook with nothing of Python's below it."""
    told, over = [], threading.Event()
    monkeypatch.setattr(
        sys, "unraisablehook", lambda what: (told.append(what.exc_type.__name__), over.set())
    )

    def fails() -> None:
        raise OSError

    def work() -> None:
        _thread.start_new_thread(fails, ())
        assert over.wait(10)

    finishes(work)()
    assert told == ["OSError"]


def sets_a_hook(more: list[str]) -> None:
    """The work may set one, which tells the one it found: here the marks' own."""
    found = sys.unraisablehook

    def hook(what: sys.UnraisableHookArgs) -> None:
        more.append(what.exc_type.__name__)
        found(what)

    sys.unraisablehook = hook


def test_a_hook_that_the_work_sets_stays(told):
    more: list[str] = []
    finishes(interruptible(sets_a_hook))(more)
    drops_an_error()
    finishes(interruptible(drops_an_error))()
    assert more == ["OSError"] * 2 and told == ["OSError"] * 2
    with pytest.raises(KeyboardInterrupt):
        finishes(interruptible(in_a_del))()
    in_a_del_that_makes_a_call()  # outside any call it is told of, as ever
    finishes(interruptible(go_on))([])
    assert told[2:] == ["KeyboardInterrupt"]


def in_a_del_that_makes_a_call() -> None:
    OnDel(finishes(interruptible(press)))


def test_a_press_is_not_lost_when_a_hook_that_the_work_set_tells_the_one_it_found(told):
    more: list[str] = []
    with pytest.raises(KeyboardInterrupt):  # in the same call, and in the next one
        finishes(interruptible(lambda: (sets_a_hook(more), in_a_del(), go_on([]))))()
    with pytest.raises(KeyboardInterrupt):
        finishes(interruptible(lambda: (fails_after_a_press(), go_on([]))))()
    assert more == ["KeyboardInterrupt", "OSError"] and told == ["OSError"]


def test_an_error_that_is_unlike_others_is_told_of(told):
    """One of a ring of them, which has no end; one that has whatever it is asked for."""

    class Greedy(Exception):
        def __getattr__(self, name: str) -> str:
            return name

    class Fails:
        def __del__(self) -> None:
            first, second = OSError(), ValueError()
            first.__context__, second.__context__ = second, first
            raise first

    class FailsToo:
        def __del__(self) -> None:
            raise Greedy

    done = []

    @interruptible
    def work() -> None:
        Fails()
        FailsToo()
        go_on(done)

    finishes(work)()
    assert done == ["went on"] and told == ["OSError", "Greedy"]


@pytest.mark.parametrize("second", [signal.SIGINT, signal.SIGTERM])
def test_a_second_press_while_the_hook_that_was_there_is_told_of_the_first(
    second, monkeypatch, capsys
):
    """Neither is lost: a SIGTERM ends the program, and not only the call."""
    told = []

    def hook(what: sys.UnraisableHookArgs) -> None:
        told.append(what.exc_type.__name__)
        press(signum=second)

    monkeypatch.setattr(sys, "unraisablehook", hook)
    with (
        answered_by(signal.SIGTERM, end),
        pytest.raises(Terminated if second == signal.SIGTERM else KeyboardInterrupt),
    ):
        finishes(interruptible(lambda: (fails_after_a_press(), go_on([]))))()
    assert told == ["OSError"] and capsys.readouterr().err == ""


def test_a_press_while_python_itself_tells_of_an_error_stops_the_call(monkeypatch):
    """Python drops what is raised as it prints, and tells nobody."""

    class Screen(io.StringIO):
        def write(self, text: str) -> int:
            press()
            return super().write(text)

    monkeypatch.setattr(sys, "unraisablehook", sys.__unraisablehook__)
    monkeypatch.setattr(sys, "stderr", Screen())
    with pytest.raises(KeyboardInterrupt):
        finishes(interruptible(lambda: (drops_an_error(), go_on([]))))()
    assert "OSError: no press" in sys.stderr.getvalue()


def test_a_press_while_the_hook_that_was_there_is_told_stops_the_call(monkeypatch):
    """Python drops what a hook raises, too."""
    done = []
    monkeypatch.setattr(sys, "unraisablehook", lambda _what: (press(), done.append("told")))

    @interruptible
    def work() -> None:
        Broken()
        go_on(done)

    with pytest.raises(KeyboardInterrupt):
        finishes(work)()
    assert done == []


def test_without_a_hook_python_tells_of_an_error_itself(monkeypatch, capsys):
    monkeypatch.setattr(sys, "unraisablehook", None)
    finishes(interruptible(drops_an_error))()
    err = capsys.readouterr().err
    assert err.startswith("Exception ignored in: <function Broken.__del__")
    assert "OSError: no press" in err and sys.unraisablehook is None


def test_an_error_of_the_hook_that_was_there_is_not_swallowed(monkeypatch, capsys):
    def fails(_what: sys.UnraisableHookArgs) -> None:
        raise ValueError("the hook's own")

    monkeypatch.setattr(sys, "unraisablehook", fails)
    finishes(interruptible(drops_an_error))()
    assert "ValueError: the hook's own" in capsys.readouterr().err


def test_another_thread_sees_that_a_press_is_answered():
    """What presses for a person does it again only where the first one was lost."""

    def seen() -> bool:
        with ThreadPoolExecutor(1) as other:
            return other.submit(answers_a_press).result()

    assert not seen()
    try:
        raise KeyboardInterrupt
    except KeyboardInterrupt:
        assert seen()
        try:
            raise OSError("the clean-up failed")
        except OSError:
            assert seen()
    try:
        raise OSError("no press")
    except OSError:
        assert not seen()
    assert not seen()


@pytest.mark.parametrize(
    ("taken_by", "lost"),
    [("a clean-up", False), ("an except", True), ("an except that keeps it", True)],
)
def test_another_thread_sees_that_a_press_is_lost(taken_by, lost):
    """What presses for a person does it again only then."""
    kept: list[BaseException] = []

    def seen(since: float) -> bool:
        with ThreadPoolExecutor(1) as other:
            return other.submit(lost_a_press, since).result()

    @finishes
    @interruptible
    def works() -> bool:
        assert not seen(since)  # none has come
        try:
            _thread.interrupt_main()
            while True:
                time.sleep(0.001)
        except KeyboardInterrupt as press:
            if "keeps" in taken_by:
                kept.append(press)
            if taken_by == "a clean-up":
                return seen(since)
        return seen(since)

    since = time.perf_counter()
    assert works() is lost
    assert not seen(time.perf_counter())  # nor is one that is made now


def test_a_press_that_waits_for_the_call_s_end_is_not_lost():
    """It came as the work was done (`too_late`). The call goes on to its answer, as it should."""

    @one_call
    def call() -> None:
        try:
            _thread.interrupt_main()
            while True:
                time.sleep(0.001)
        except KeyboardInterrupt as press:
            assert too_late(press)
        with ThreadPoolExecutor(1) as other:
            looked.append(other.submit(lost_a_press, since).result())

    looked: list[bool] = []
    since = time.perf_counter()
    with pytest.raises(KeyboardInterrupt):
        finishes(interruptible(call))()
    assert looked == [False]


def test_a_press_is_lost_in_a_loop_that_is_at_the_same_step_ever_again():
    """`while True: con.execute(...)`: where the call is says nothing of whether it went on."""
    steps: queue.SimpleQueue[bool] = queue.SimpleQueue()  # its `get` is C: no frame of its own
    begun: list[bool] = []
    taken: list[str] = []

    def looks() -> bool | None:
        """`lost_a_press`, once the main thread is at the step again that it was pressed at."""
        try:
            while not begun:
                time.sleep(0.001)
            for _ in range(10):  # one may come at another step than `get`
                since = time.perf_counter()
                _thread.interrupt_main()
                steps.put(True)
                while time.perf_counter() - since < 1:
                    at = sys._current_frames()[main]
                    if taken and interrupts._raised.steps.get(id(at)) == at.f_lasti:
                        return lost_a_press(since)
                    time.sleep(0.005)
            return None
        finally:
            steps.put(False)

    @finishes
    @interruptible
    def works() -> None:
        while True:
            try:
                begun.append(True)
                if not steps.get():
                    return
            except KeyboardInterrupt:
                taken.append("for one file's error")

    main = threading.get_ident()
    with ThreadPoolExecutor(1) as other:
        looked = other.submit(looks)
        works()
        assert looked.result() is True


def test_a_press_that_duckdb_has_heard_is_not_lost():
    """It ends the work at hand before it says so: another one would come in the clean-up."""
    import duckdb

    con = duckdb.connect()
    con.execute("SET threads = 2")
    looked: list[bool] = []
    over = threading.Event()

    def presses() -> None:
        time.sleep(0.02)
        since = time.perf_counter()
        _thread.interrupt_main()
        while not over.wait(0.01):
            lost = lost_a_press(since)
            if not over.is_set():  # else the call may have been over as this looked
                looked.append(lost)

    query = """SELECT count(*) FROM (
        SELECT a.range r FROM range(60000) a, range(800) b WHERE (a.range * b.range) % 7 = 3
    ) WHERE r % 11 = 3"""

    @finishes
    @interruptible
    def works() -> None:
        try:
            watch.start()
            con.execute(query).fetchall()
        finally:
            over.set()

    watch = threading.Thread(target=presses)
    try:
        with pytest.raises((RuntimeError, KeyboardInterrupt)):
            works()
    finally:
        over.set()
        watch.join()
        con.close()
    assert not any(looked)


def test_duckdb_answers_a_press_with_an_error_of_its_own():
    """A plugin's own connection does; one of toft's raises KeyboardInterrupt (`Stoppable`)."""
    import duckdb

    con = duckdb.connect()
    con.execute("SET threads = 1")  # with more, this one only waits for them and hears no press
    press = threading.Timer(0.3, _thread.interrupt_main)
    press.start()
    try:
        with pytest.raises(RuntimeError) as stopped:
            con.execute("SELECT sum(range % 7) FROM range(100_000_000_000)").fetchall()
    finally:
        press.join()
        con.close()
    with ThreadPoolExecutor(1) as other:
        try:
            raise stopped.value
        except RuntimeError:
            assert other.submit(answers_a_press).result()
        assert not other.submit(answers_a_press).result()  # it was swallowed, and the call goes on
        try:
            raise RuntimeError("another")
        except RuntimeError:
            assert not other.submit(answers_a_press).result()


def test_errors_that_a_program_tied_into_a_ring_hold_up_nobody():
    first, second = OSError("first"), OSError("second")
    first.__context__, second.__context__ = second, first
    asked: Future[bool] = Future()
    asks = threading.Thread(target=lambda: asked.set_result(answers_a_press()), daemon=True)
    try:
        raise first
    except OSError as raised:
        assert raised.__context__ is second and second.__context__ is first
        asks.start()
        assert asked.result(timeout=30) is False


@pytest.mark.parametrize("again", [None, 1, 7, 40])
def test_a_press_at_any_step_of_what_python_drops_stops_the_call(again, told):
    """In a `__del__`, in a weakref's callback, and in the marks' own code for them. So does one
    that is followed by another, `again` steps later."""
    dropping: list[int] = []

    class Closes:
        def __del__(self) -> None:
            len(dropping)
            raise OSError("no press")

    @interruptible
    def work() -> None:
        thing = Closes()
        watched = weakref.ref(thing, lambda _: len(dropping))
        dropping.append(1)
        del thing
        dropping.clear()
        go_on([])
        assert watched() is None

    places: list[str] = []
    for step in itertools.count():
        steps = itertools.count()
        dropping.clear()

        def at(steps=steps, step=step) -> bool:
            if not dropping:
                return False
            return next(steps) in (step, again and step + again)

        with ctrl_c_at(at, sys.modules[__name__]) as got:
            finishes(work)()
        if not got.pressed:
            break
        assert got.stopped, got.pressed
        places += got.pressed
    assert "KeyboardInterrupt" not in told
    assert any(place.endswith("in __del__") for place in places)
    assert any(place.endswith("in _ignored") for place in places)


# -- a press that comes too late ------------------------------------------------------------------


@finishes
@one_call
def a_call(work: Callable[[], object], done: list[object]) -> None:
    """Runs `work` as the Dispatcher runs a handler, and records how it ended."""
    done.append(interruptible(work)())


def test_a_press_after_the_work_is_done_waits_for_the_end_of_the_call():
    done: list[object] = []

    def commits() -> str:
        assert is_done()
        press(3)
        interruptible(press)()  # nor does what is interruptible in the rest of it raise one
        return "answered"

    with pytest.raises(KeyboardInterrupt):
        a_call(commits, done)
    assert done == ["answered"]
    with pytest.raises(KeyboardInterrupt):  # the next call is stopped as ever
        a_call(press, done)
    assert done == ["answered"]


def test_what_a_press_stopped_can_say_that_it_came_too_late():
    done: list[object] = []

    def hears_it_once_it_committed() -> str:
        try:
            press()
        except KeyboardInterrupt as stop:
            assert too_late(stop)
        return "answered"

    with pytest.raises(KeyboardInterrupt) as raised:
        a_call(hears_it_once_it_committed, done)
    assert done == ["answered"]
    names = {frame.f_code.co_name for frame, _ in traceback.walk_tb(raised.value.__traceback__)}
    assert "hears_it_once_it_committed" not in names  # it would keep what that holds alive


def test_a_caller_with_more_to_do_stops_there_and_one_with_none_ends():
    def child() -> None:
        a_call(lambda: is_done() and press(), [])

    def goes_on(done: list[str]) -> None:
        child()
        done.append("went on")

    def ends(done: list[str]) -> None:
        last(child)()
        done.append("ended")

    ran: list[str] = []
    for work in (goes_on, ends):
        with pytest.raises(KeyboardInterrupt):
            a_call(partial(work, ran), [])
    assert ran == ["ended"]


def test_a_call_that_is_done_stays_so_when_one_it_makes_is_done_too():
    done: list[object] = []
    with pytest.raises(KeyboardInterrupt):
        a_call(lambda: [is_done(), a_call(is_done, []), press(), "told of it"], done)
    assert done == [[True, None, None, "told of it"]]


def test_the_rest_of_a_call_is_stopped_all_the_same_when_it_takes_long(monkeypatch):
    monkeypatch.setattr(interrupts, "CLEAN_UP_S", 0.0)
    done: list[object] = []
    with pytest.raises(KeyboardInterrupt):
        a_call(lambda: [is_done(), press(), "went on"], done)
    assert done == []


def test_no_press_waits_where_nothing_would_raise_it_again():
    """Outside a call, for what is no press, or in a thread that nobody told to stop."""
    stop = KeyboardInterrupt()
    assert not is_done() and not too_late(stop)
    asked: list[object] = []
    a_call(lambda: asked.append(too_late(SystemExit())), [])
    a_call(lambda: _in_a_thread(lambda: asked.append(is_done() or too_late(stop))), [])
    assert asked == [False, False]


def _in_a_thread(work: Callable[[], object]) -> None:
    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
