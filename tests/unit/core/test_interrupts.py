"""What a Ctrl-C waits for (`finishes`), and what it stops at once (`interruptible`)."""

from __future__ import annotations

import itertools
import signal
import threading

import pytest

from toft.core.interrupts import finishes, interruptible
from toft.testing import ctrl_c_at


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
        done: list[str] = []
        record(done)
        assert done == ["started", "finished"], got.pressed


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
