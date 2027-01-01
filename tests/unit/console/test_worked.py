"""The console notes the level that its pages say their owner works in, for the capture window
(ticket 140). When they say it is the page's own matter (`console/tests/worked.test.ts`)."""

from __future__ import annotations

import queue
import threading
import time
from datetime import UTC, datetime

import pytest

from toft.console.worked import Worked
from toft.core.errors import HandlerError
from toft.core.tenant import last_worked, toft_home, worked_in
from toft.testing import clock_at


class Notes:
    """What was noted, at a clock of the test's."""

    def __init__(self) -> None:
        self.now, self.noted, self.can = 100.0, [], True
        self.worked = Worked(self._note, lambda: self.now)

    def _note(self, level: str) -> bool:
        if self.can:
            self.noted.append(level)
        return self.can

    def says(self, level: str, at: float) -> bool:
        return self.worked.says({"level": level, "at": round(at * 1000)})


def test_the_level_of_who_did_something_last_stays_whichever_page_is_heard_last():
    notes = Notes()
    assert notes.says("acme", 90)
    assert notes.says("beta", 92)
    assert notes.says("acme", 91)  # it was held up on its way
    assert notes.noted == ["acme", "beta"]
    assert notes.says("acme", 93)
    assert notes.noted == ["acme", "beta", "acme"]


def test_a_level_that_could_not_be_written_is_told_and_written_the_next_time():
    notes = Notes()
    notes.can = False
    assert not notes.says("acme", 90)
    notes.can = True
    assert notes.says("acme", 91)
    assert notes.noted == ["acme"]


def test_a_clock_that_was_set_back_holds_nobody_up():
    notes = Notes()
    notes.says("acme", 1e9)  # a page's own clock is no later than the console's
    notes.now = 101
    notes.says("beta", 101)
    notes.now = 50
    notes.says("acme", 50)
    assert notes.noted == ["acme", "beta", "acme"]


def test_it_goes_by_toft_s_one_clock():
    """Both are before it, in a year that the computer's own clock has not come to."""
    noted, nine = [], datetime(2031, 5, 6, 9, tzinfo=UTC).timestamp()
    with clock_at(datetime(2031, 5, 6, 10, tzinfo=UTC)):
        worked = Worked(lambda level: noted.append(level) is None)
        worked.says({"level": "acme", "at": round(nine * 1000)})
        worked.says({"level": "beta", "at": round(nine * 1000) - 1})
    assert noted == ["acme"]


def test_one_that_waits_for_the_file_gives_way_to_a_later_one():
    heard, go, noted = queue.SimpleQueue(), threading.Event(), []

    def note(level: str) -> bool:
        assert go.wait(30)
        noted.append(level)
        return True

    def now() -> float:
        heard.put(None)
        return 100.0

    worked = Worked(note, now)
    said = []
    for level, at in (("acme", 90_000), ("personal", 92_000), ("beta", 91_000)):
        said.append(threading.Thread(target=worked.says, args=({"level": level, "at": at},)))
        said[-1].start()
        heard.get(timeout=30)
    go.set()
    for one in said:
        one.join(30)
    assert noted[-1] == "personal"
    assert "beta" not in noted


@pytest.mark.parametrize(
    "given",
    [{}, {"level": "../acme", "at": 1}, {"level": 3, "at": 1}, {"level": "acme"}]
    + [{"level": "acme", "at": at} for at in ("1", 1.5, True, None)],
)
def test_anything_else_is_refused(given):
    notes = Notes()
    with pytest.raises(HandlerError) as refused:
        notes.worked.says(given)
    assert refused.value.code == "INVALID_REQUEST"
    assert notes.noted == []


def test_the_console_writes_what_a_page_says_and_nothing_of_what_it_asks(start):
    home = toft_home()
    home.mkdir(parents=True, exist_ok=True)
    up = start({"runs.list": {"runs": []}}, worked=lambda level: worked_in(home, level))
    at = int(time.time() * 1000)
    said = up.browser.post("/api/worked", {"level": "acme", "at": at})
    assert (said.status, said.json()) == (200, {"noted": True})
    assert last_worked(home) == ("acme",)
    # what a page asks by itself, as one that is only left open does
    for toft_page in ("7.ab", "8.ab"):
        for path in ("beta/runs", "beta/runs/counts", "personal/runs"):
            assert up.browser.get(f"/api/levels/{path}", toft_page=toft_page).status == 200
    assert last_worked(home) == ("acme",)
    assert up.browser.get("/api/worked").status == 405
    assert up.browser.post("/api/worked", {"level": "A B", "at": at}).status == 400
