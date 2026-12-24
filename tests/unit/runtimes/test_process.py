"""One worker process, seen from main (`Worker`), where only the edge of a moment matters: the
calls it serves are tested through the Dispatcher (`test_executor.py`, `test_cursors.py`)."""

from __future__ import annotations

import itertools
import threading
import time

from toft.runtimes.process import Worker
from toft.testing import ctrl_c_at

from .executor_helpers import FakeProcess


def test_ctrl_c_at_any_step_of_a_wait_for_the_worker_stays_one_and_leaves_no_thread():
    """Also in Python's own `threading`, where a lock left taken holds up the helper thread for
    good, and where Ctrl-C can come out as a RuntimeError."""
    places: list[str] = []
    for step in itertools.count():
        process, steps = FakeProcess("until-killed"), itertools.count()
        worker = Worker(process, "default")
        with ctrl_c_at(lambda steps=steps, step=step: next(steps) == step, threading) as got:
            worker._wait_for(lambda: time.sleep(0.01))
        worker.stop()
        assert got.stopped == bool(got.pressed) and process.gone, got.pressed
        if not got.pressed:
            break
        places += got.pressed
    assert any(place.startswith("threading.py:") for place in places)
