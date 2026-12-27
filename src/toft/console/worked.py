"""Which level the owner works in, as the pages of the console show it (`Worked`): what starts with
no level at all begins there (`toft.core.tenant.worked_in`, `toft capture --window`).

A page of a level asks for things of it, and while it is seen, its top bar asks every five seconds
what runs there. So a level is worked in when a page comes to it, and when a page that said nothing
for a while asks again: somebody went to its tab. A page that is only left open says nothing new,
nor does Global, which asks every level for its counts (`Route.opens`)."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

SILENT_S = 20.0  # a page that nobody sees asks nothing; one that is seen rests 15 at most
PAGES_MAX = 100  # that are remembered


@dataclass
class _Page:
    level: str | None
    asked_at: float


class Worked:
    """Told of each request that names a level, it gives those that were worked in to `note`."""

    def __init__(
        self, note: Callable[[str], None], now: Callable[[], float] = time.monotonic
    ) -> None:
        self._note, self._now = note, now
        self._pages: dict[str, _Page] = {}  # by the page's own number, the last that asked last

    def asked(self, page: str, level: str, *, opens: bool) -> None:
        """`page` was answered of `level`; `opens` when that needs the level's own session, as
        nothing that Global asks does."""
        now = self._now()
        was = self._pages.pop(page, None) or _Page(None, now)
        comes = opens and level != was.level
        is_back = level == was.level and now - was.asked_at > SILENT_S
        self._pages[page] = _Page(level if opens else was.level, now)
        if len(self._pages) > PAGES_MAX:
            del self._pages[next(iter(self._pages))]
        if comes or is_back:
            self._note(level)
