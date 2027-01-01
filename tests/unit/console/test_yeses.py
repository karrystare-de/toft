"""The yes to production that the console holds (`toft.console.yeses`): what it is for, and what
ends it."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from toft.console.yeses import HOLDS_S, KEPT, Yeses, since_start
from toft.testing import clock_at

ERP = {"name": "erp-prod", "platform": "oracle", "environment": "prod", "updated_at": "2026-12-26"}


@dataclass
class Clocks:
    """A computer that was on for a while, and its time."""

    on: float = 5000.0
    time: float = 1_800_000_000.0
    yeses: Yeses = field(init=False)

    def __post_init__(self) -> None:
        self.yeses = Yeses(lambda: self.on, lambda: self.time)

    def later(self, seconds: float) -> None:
        self.on += seconds
        self.time += seconds

    def said(self, level: str = "acme") -> str:
        id_ = self.yeses.ask(level, ERP)
        self.yeses.say(id_, level, ERP)
        return id_

    def left(self, id_: str, level: str = "acme", **changed: object) -> float:
        return self.yeses.left_s(id_, level, {**ERP, **changed})


@pytest.fixture
def now() -> Clocks:
    return Clocks()


def test_a_question_that_nobody_answered_is_no_yes(now):
    id_ = now.yeses.ask("acme", ERP)
    assert now.left(id_) == 0
    now.yeses.say(id_, "acme", ERP)
    assert now.left(id_) == HOLDS_S == 30 * 60


@pytest.mark.parametrize("made_up", ["", "yes", "x" * 22])
def test_a_yes_to_a_question_the_console_did_not_ask_is_none(now, made_up):
    now.yeses.say(made_up, "acme", ERP)
    assert now.left(made_up) == 0


def test_no_two_questions_have_one_id(now):
    ids = {now.yeses.ask("acme", ERP) for _ in range(50)}
    assert len(ids) == 50 and all(len(id_) >= 20 for id_ in ids)
    now.yeses.say(ids.pop(), "acme", ERP)  # the yes of one page
    assert not any(now.left(id_) for id_ in ids)


def test_one_that_has_ended_comes_back_by_no_clock(now):
    """A computer whose time was an hour ahead, until it was put right."""
    id_ = now.said()
    now.time += 3600
    assert now.left(id_) == 0
    now.time -= 3600
    assert now.left(id_) == 0
    now.yeses.say(id_, "acme", ERP)
    assert now.left(id_) == 0


def test_the_computer_s_time_is_toft_s_one_clock():
    with clock_at(datetime(2031, 5, 6, 9, tzinfo=UTC)) as clock:
        yeses = Yeses()
        yeses.say(id_ := yeses.ask("acme", ERP), "acme", ERP)
        clock.move(minutes=29)
        assert yeses.left_s(id_, "acme", ERP) == 60
        clock.move(minutes=1)
        assert yeses.left_s(id_, "acme", ERP) == 0


def test_it_ends_30_minutes_after_the_yes_and_not_after_its_last_use(now):
    id_ = now.said()
    for _ in range(29):
        now.later(60)
        assert now.left(id_) > 0
    now.later(59.9)
    assert 0 < now.left(id_) < 0.2
    now.later(0.2)
    assert now.left(id_) == 0


def test_a_second_yes_makes_it_no_longer_and_none_brings_it_back(now):
    id_ = now.said()
    now.later(20 * 60)
    now.yeses.say(id_, "acme", ERP)
    assert now.left(id_) == pytest.approx(10 * 60)
    now.later(10 * 60)
    now.yeses.say(id_, "acme", ERP)
    assert now.left(id_) == 0


def test_the_question_may_wait_and_the_time_counts_from_the_yes(now):
    id_ = now.yeses.ask("acme", ERP)
    now.later(3 * 3600)
    now.yeses.say(id_, "acme", ERP)
    assert now.left(id_) == HOLDS_S


def test_no_change_of_the_computer_s_time_makes_it_longer(now):
    id_ = now.said()
    now.time -= 86400
    now.on += 1000
    assert now.left(id_) == pytest.approx(HOLDS_S - 1000)
    now.on += 900
    assert now.left(id_) == 0


def test_the_time_a_computer_slept_counts_also_where_its_first_clock_slept_too(now):
    id_ = now.said()
    now.time += 31 * 60
    assert now.left(id_) == 0


@pytest.mark.skipif(sys.platform != "win32", reason="Linux says itself what its clock counts")
def test_windows_clock_counts_the_time_it_slept():
    import ctypes

    counted = ctypes.c_ulonglong()
    ctypes.WinDLL("kernelbase").QueryInterruptTime(ctypes.byref(counted))  # sleep is in it
    assert since_start() == pytest.approx(counted.value / 1e7, abs=5)


@pytest.mark.skipif(not hasattr(time, "CLOCK_BOOTTIME"), reason="Linux alone has the clock")
def test_linux_clock_is_the_one_that_counts_sleep():
    assert since_start() == pytest.approx(time.clock_gettime(time.CLOCK_BOOTTIME), abs=5)


@pytest.mark.parametrize(
    "changed",
    [
        {"updated_at": "2026-12-27"},  # edited, or archived and added again
        {"environment": "dev"},
        {"platform": "postgres"},
        {"name": "erp-prod2"},
    ],
)
def test_it_is_for_the_profile_as_it_was_shown(now, changed):
    id_ = now.said()
    assert now.left(id_, **changed) == 0
    assert now.left(id_) == 0  # nor for the one it was, from then on
    asked = now.yeses.ask("acme", ERP)
    now.yeses.say(asked, "acme", {**ERP, **changed})
    assert now.left(asked) == 0


def test_it_is_for_one_level(now):
    id_ = now.said()
    assert now.left(id_, "beta") == 0
    now.yeses.end(id_, "beta")
    assert now.left(id_) > 0


def test_a_page_that_is_left_ends_it_also_before_its_answer_comes(now):
    id_ = now.said()
    now.yeses.end(id_, "acme")
    assert now.left(id_) == 0
    asked = now.yeses.ask("acme", ERP)
    now.yeses.end(asked, "acme")
    now.yeses.say(asked, "acme", ERP)  # a request that came late
    assert now.left(asked) == 0
    now.yeses.end("gone", "acme")


def test_it_keeps_so_many_and_the_oldest_goes(now):
    first = now.said()
    others = [now.said() for _ in range(KEPT)]
    assert now.left(first) == 0 and all(now.left(id_) for id_ in others)
