"""The console notes which level its pages are worked in, for the capture window (ticket 140)."""

from __future__ import annotations

import pytest

from toft.console.worked import PAGES_MAX, SILENT_S, Worked
from toft.core.tenant import last_worked, toft_home, worked_in


class Pages:
    """Pages that ask, and the levels that were noted."""

    def __init__(self) -> None:
        self.at = 100.0
        self.noted: list[str] = []
        self._worked = Worked(self.noted.append, lambda: self.at)

    def ask(self, page: str, level: str, *, opens: bool = True, after: float = 5.0) -> None:
        self.at += after
        self._worked.asked(page, level, opens=opens)


@pytest.fixture
def pages() -> Pages:
    return Pages()


def test_a_level_is_noted_as_a_page_comes_to_it_and_not_while_it_stays(pages):
    for level in ("acme", "acme", "beta", "beta"):
        pages.ask("1", level)
        pages.ask("1", level, opens=False)  # what the top bar asks
    assert pages.noted == ["acme", "beta"]


def test_a_page_that_is_left_open_says_nothing_of_another_that_is_worked_in(pages):
    pages.ask("1", "acme")
    pages.ask("2", "beta")
    for _ in range(5):
        pages.ask("1", "acme", opens=False)
        pages.ask("2", "beta", opens=False)
    assert pages.noted == ["acme", "beta"]


def test_a_page_that_is_seen_again_after_a_while_is_worked_in_again(pages):
    pages.ask("1", "acme")
    pages.ask("2", "beta")
    pages.ask("1", "acme", opens=False, after=SILENT_S + 1)
    assert pages.noted == ["acme", "beta", "acme"]


def test_global_which_counts_every_level_is_worked_in_none(pages):
    for _ in range(3):
        for level in ("acme", "beta", "personal"):
            pages.ask("1", level, opens=False, after=SILENT_S + 1)
    assert pages.noted == []


def test_it_forgets_the_pages_that_asked_longest_ago(pages):
    for n in range(PAGES_MAX + 1):
        pages.ask(str(n), "acme", after=0)
    pages.noted.clear()
    pages.ask("1", "acme")
    pages.ask("0", "acme")
    assert pages.noted == ["acme"]  # page 0 is a new one again


def test_a_request_of_a_page_notes_its_level_and_no_other_does(start):
    up = start({"runs.list": {"runs": []}}, worked=lambda level: worked_in(toft_home(), level))
    toft_home().mkdir(parents=True, exist_ok=True)
    up.browser.get("/api/levels/acme/runs")  # a script's: it names no page
    assert last_worked(toft_home()) == ()
    assert up.browser.get("/api/levels/acme/runs", toft_page="7.ab").status == 200
    assert last_worked(toft_home()) == ("acme",)
    assert up.browser.get("/api/levels/nowhere/runs", toft_page="7.ab").status != 200
    assert up.browser.get("/api/levels/beta/runs/counts", toft_page="8.ab").status == 200
    assert last_worked(toft_home()) == ("acme",)
