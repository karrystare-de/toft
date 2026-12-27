"""One window a home: the second press wakes the first."""

from __future__ import annotations

import errno
import os
import subprocess
import sys
import threading

import pytest

from toft.capture.one import LOCK, NOTE, WAKE, One, Press, take
from toft.core import locks
from toft.core.errors import HandlerError


@pytest.mark.parametrize("level", [None, "northwind"])
def test_the_second_one_wakes_the_first_and_lets_it_take_the_front(tmp_path, level):
    first = take(tmp_path)
    assert first is not None and first.pressed_again() is None
    front, woken = [], []

    def lives() -> None:
        while (press := first.pressed_again()) is None:
            pass
        woken.append(press)

    thread = threading.Thread(target=lives, daemon=True)
    thread.start()
    assert take(tmp_path, level, wait_s=10, to_front=front.append) is None
    thread.join(10)
    assert (front, woken) == ([os.getpid()], [Press(level)])
    assert first.pressed_again() is None  # one press is one
    first.end()
    assert list(tmp_path.iterdir()) == []


def test_one_that_does_not_answer_is_said_and_nothing_is_left_of_the_press(tmp_path):
    first = take(tmp_path)
    with pytest.raises(HandlerError) as refused:
        take(tmp_path, wait_s=0.1, to_front=lambda _: None)
    assert refused.value.code == "WINDOW_NOT_ANSWERING" and "process" in refused.value.hint
    assert first.pressed_again() is None
    first.end()


def test_a_press_while_the_first_ends_opens_a_new_one(tmp_path):
    first = take(tmp_path)
    timer = threading.Timer(0.2, first.end)
    timer.start()
    second = take(tmp_path, "acme", wait_s=10, to_front=lambda _: None)
    timer.join()
    assert second is not None and second.pressed_again() is None
    first.end()  # again, as its process ends: the files are the second one's by now
    assert (tmp_path / NOTE).exists() and take_no_other(tmp_path)
    second.end()


def take_no_other(home) -> bool:
    try:
        take(home, wait_s=0.05, to_front=lambda _: None)
    except HandlerError as exc:
        return exc.code == "WINDOW_NOT_ANSWERING"
    return False


def test_one_that_was_killed_holds_nothing(tmp_path):
    code = f"from toft.capture.one import take; take(__import__('pathlib').Path({str(tmp_path)!r}))"
    ends = "; __import__('os')._exit(1)"
    ended = subprocess.run([sys.executable, "-c", code + ends], timeout=60, check=False)
    assert ended.returncode == 1 and (tmp_path / LOCK).exists()
    again = take(tmp_path, wait_s=0.1, to_front=lambda _: None)
    assert again is not None
    again.end()


@pytest.mark.parametrize("held", [b"", b"[]", b'{"process": "x"}', b'{"process": -1}'])
def test_a_note_that_says_no_process_stops_nothing(tmp_path, held):
    first = take(tmp_path)
    (tmp_path / NOTE).write_bytes(held)
    front = []
    with pytest.raises(HandlerError):
        take(tmp_path, wait_s=0.05, to_front=front.append)
    assert front == [] and not (tmp_path / WAKE).exists()
    first.end()


@pytest.mark.parametrize("held", [b"", b"[]", b"{", b'{"level": 3}'])
def test_a_press_that_names_no_level_is_a_press(tmp_path, held):
    first = take(tmp_path)
    (tmp_path / WAKE).write_bytes(held)
    assert first.pressed_again() == Press()
    first.end()


def test_where_the_system_locks_no_file_there_may_be_two(tmp_path, monkeypatch):
    def none(path, *, denied_s):
        raise locks.NoLocks(errno.ENOLCK, "No locks available")

    monkeypatch.setattr("toft.capture.one.locks", _Locks(none))
    first, second = take(tmp_path), take(tmp_path)
    assert isinstance(first, One) and isinstance(second, One)
    first.end()
    second.end()


def test_a_lock_that_cannot_be_written_is_said_as_that(tmp_path):
    (tmp_path / LOCK).mkdir()
    with pytest.raises(HandlerError) as refused:
        take(tmp_path)
    assert refused.value.code == "WINDOW_LOCK_REFUSED" and LOCK in refused.value.message
    assert not (tmp_path / WAKE).exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows refuses a file that is being removed")
@pytest.mark.parametrize("times", [1, 10_000])
def test_a_lock_that_is_refused_for_a_moment_is_tried_again(tmp_path, monkeypatch, times):
    tried = []

    def soon(path, *, denied_s):
        tried.append(path)
        if len(tried) <= times:
            raise PermissionError(errno.EACCES, "Permission denied")
        return locks.lock_or_say(path, denied_s=denied_s)

    monkeypatch.setattr("toft.capture.one.locks", _Locks(soon))
    if times > 1:
        with pytest.raises(HandlerError) as refused:
            take(tmp_path, wait_s=0.1)
        assert refused.value.code == "WINDOW_LOCK_REFUSED"
        return
    first = take(tmp_path)
    assert first is not None
    first.end()


class _Locks:
    """`toft.core.locks`, but for how one is taken."""

    NoLocks, refused, drop = locks.NoLocks, staticmethod(locks.refused), staticmethod(locks.drop)

    def __init__(self, take) -> None:
        self.lock_or_say = take
