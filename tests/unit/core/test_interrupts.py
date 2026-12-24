"""What a Ctrl-C waits for (`finishes`, `unbroken`), and what it stops at once
(`interruptible`)."""

from __future__ import annotations

import contextlib
import importlib
import itertools
import signal
import sys
import threading
import time
from collections.abc import Callable

import pytest

from toft.core.interrupts import (
    UnbrokenEvent,
    finishes,
    interruptible,
    pressed_again,
    start_thread,
    unbroken,
)
from toft.testing import ctrl_c, ctrl_c_at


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
