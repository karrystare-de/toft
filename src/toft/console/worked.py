"""Which level the owner works in, as the pages of the console say it (`Worked`): what starts with
no level at all begins in the last one (`toft.core.tenant.worked_in`, `toft capture --window`).

A page says it by itself (`POST /api/worked`, `console/src/worked.ts`) as its owner does something
there: opens a page of a level, comes back to its tab or window, or changes something. What else a
page asks for tells nothing: one that is only left open asks as often as one that is read."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from toft.console.screens.fields import invalid
from toft.core import ages
from toft.core.names import is_tenant_name


class Worked:
    """Gives the levels that pages say to `note`, which says whether it noted one. Two pages may say
    theirs at the same moment, and one that is held up may come after a later one: the one whose
    owner did something last stays."""

    def __init__(
        self, note: Callable[[str], bool], now: Callable[[], float] = lambda: ages.now().timestamp()
    ) -> None:
        self._note, self._now = note, now
        self._asked, self._writes = threading.Lock(), threading.Lock()
        self._last = 0.0  # when somebody did something, of all that was said

    def says(self, given: dict[str, Any]) -> bool:
        """Note what a page says: the `level`, and `at`, when that was, in ms of the computer's
        clock. False when it could not be written: the page says it again with what is done next.
        It may wait for a moment."""
        level, at = given.get("level"), given.get("at")
        if not isinstance(level, str) or not is_tenant_name(level):
            raise invalid("`level` is no name of a level", "Reload the page.")
        if type(at) is not int:
            raise invalid("`at` is a time in milliseconds", "Reload the page.")
        with self._asked:
            now = self._now()
            did = min(at / 1000, now)
            if did < self._last <= now:  # not after `now`: the clock was set back since
                return True
            self._last = did
        with self._writes:
            return did < self._last or self._note(level)
