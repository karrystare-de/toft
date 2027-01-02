"""Ctrl-C at each step of a piece of work that a press stops, as it stops a handler.

It comes at toft's steps and at those of `contextlib`'s own code, which toft's asks for: most blocks
are made with it, and a press there leaves them half entered."""

from __future__ import annotations

import contextlib
import gc
import itertools
from collections.abc import Callable, Iterator

from toft.core.interrupts import finishes, interruptible
from toft.testing import Steps, ctrl_c_at

AT_WORK: list[bool] = []  # one while `pressed` work runs: a press comes only then


def pressed[**P, T](work: Callable[P, T]) -> Callable[P, T]:
    """`work`, at whose steps `pressed_at_each_step` presses."""

    def at_work(*args: P.args, **kwargs: P.kwargs) -> T:
        AT_WORK.append(True)
        try:
            return work(*args, **kwargs)
        finally:
            AT_WORK.clear()

    return at_work


def pressed_at_each_step(call: Callable[[], object], *, again: bool = False) -> Iterator[Steps]:
    """Do `call` once for each step of the work in it that is `pressed`, with Ctrl-C pressed at that
    one, or (`again`) at it and at each that follows. Python collects nothing meanwhile: what is
    left half done stays so until then."""
    gc.collect()
    gc.disable()
    try:
        for step in itertools.count():
            steps = itertools.count()

            def at(steps=steps, step=step) -> bool:
                if not AT_WORK:
                    return False
                taken = next(steps)
                return taken >= step if again else taken == step

            with ctrl_c_at(at, contextlib) as got:
                call()
            if not got.pressed:
                break
            assert got.stopped, got.pressed
            yield got
    finally:
        gc.enable()
    assert step > 10  # it has that many, so they were tried


def in_a_call(work: Callable[[], object]) -> Callable[[], object]:
    """`work` as a call runs a handler, `pressed`."""
    return finishes(pressed(interruptible(work)))
