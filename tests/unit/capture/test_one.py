"""One window a home: the second press wakes the first."""

from __future__ import annotations

import subprocess
import sys
import threading

import pytest

from toft.capture.one import LOCK, NOTE, WAKE, take
from toft.core.errors import HandlerError


def test_the_second_one_wakes_the_first_and_lets_it_take_the_front(tmp_path):
    first = take(tmp_path)
    assert first is not None and not first.pressed_again()
    front, woken = [], []

    def lives() -> None:
        while not first.pressed_again():
            pass
        woken.append(True)

    thread = threading.Thread(target=lives, daemon=True)
    thread.start()
    assert take(tmp_path, 10, front.append) is None
    thread.join(10)
    assert (len(front), woken) == (1, [True])
    assert not first.pressed_again()  # one press is one
    first.end()
    assert list(tmp_path.iterdir()) == []


def test_one_that_does_not_answer_is_said_and_nothing_is_left_of_the_press(tmp_path):
    first = take(tmp_path)
    with pytest.raises(HandlerError) as refused:
        take(tmp_path, 0.1, lambda _: None)
    assert refused.value.code == "WINDOW_NOT_ANSWERING" and "process" in refused.value.hint
    assert not first.pressed_again()
    first.end()


def test_a_press_while_the_first_ends_opens_a_new_one(tmp_path):
    first = take(tmp_path)
    timer = threading.Timer(0.2, first.end)
    timer.start()
    second = take(tmp_path, 10, lambda _: None)
    timer.join()
    assert second is not None and not second.pressed_again()
    second.end()


def test_one_that_was_killed_holds_nothing(tmp_path):
    code = f"from toft.capture.one import take; take(__import__('pathlib').Path({str(tmp_path)!r}))"
    ends = "; __import__('os')._exit(1)"
    ended = subprocess.run([sys.executable, "-c", code + ends], timeout=60, check=False)
    assert ended.returncode == 1 and (tmp_path / LOCK).exists()
    again = take(tmp_path, 0.1, lambda _: None)
    assert again is not None
    again.end()


@pytest.mark.parametrize("held", [b"", b"[]", b'{"process": "x"}', b'{"process": -1}'])
def test_a_note_that_says_no_process_stops_nothing(tmp_path, held):
    first = take(tmp_path)
    (tmp_path / NOTE).write_bytes(held)
    front = []
    with pytest.raises(HandlerError):
        take(tmp_path, 0.05, front.append)
    assert front == [] and not (tmp_path / WAKE).exists()
    first.end()
