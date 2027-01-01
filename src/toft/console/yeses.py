"""The yes to production that holds for a while: the Scratch page's, and the one to the names that
an editor offers (the design, "Production asks first"). Everywhere else in the console each call
asks.

**There are two kinds.** The Scratch page's is for all that this page reads: its runs, and the names
of the profile's tables and columns. A page that asks before each run, a query's, has one for the
names alone: it opens no run (`names_only`).

**The console holds it, and not the page.** Each question gets an id as it is asked. A page answers
with that id, and from then on the yes is what is written here: for one level, for the profile as
the question showed it, and for the page that was asked, as no other one knows the id. A page that
says it was told yes is believed for no more than the question it names.

**It ends by itself.** `HOLDS_S` after the yes, however often it was used since: by two clocks, and
the one that says more time has gone counts. One is the computer's own since it was started, which
no change of its time moves and which goes on while it sleeps; the other is its time, for a
machine that stops the first one too (a virtual one that sleeps with its host). So no change of the
time makes a yes longer. It ends as well when anything of the profile is another than it was (it was
edited, archived, or is of another environment now), and when its page says so: it was left, or its
reader wants to be asked again. A page that turns to another profile is asked about that one, and
the yes to the first stays what it was: for that profile, to its own end.

**A page may go without a word**, as a browser that crashes does. Its yes is of no use to anybody
then: the id was in that page's memory alone, and in no address. A console that starts again holds
none.

A yes is asked for as a call begins (`left_s`). What began before it ended goes on."""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from toft.core import ages

HOLDS_S = 30 * 60.0
KEPT = 100  # questions and yeses at once; the oldest goes, and its page is asked again


def since_start() -> float:
    """Seconds since the computer was started, those it slept too. Linux has a clock of its own for
    that; the monotonic one of Windows is such a clock."""
    boot = getattr(time, "CLOCK_BOOTTIME", None)
    return time.monotonic() if boot is None else time.clock_gettime(boot)


@dataclass
class _Asked:
    """A question, and the yes to it: when it was said, by both clocks."""

    level: str
    profile: Mapping[str, Any]  # its row in the vault, as it was when it was asked about
    names_only: bool  # whether it is about the names of tables and columns alone, and no run
    said: tuple[float, float] | None = None


class Yeses:
    """Every question about production whose yes holds for a while, and every yes that does."""

    def __init__(
        self,
        clock: Callable[[], float] = since_start,
        wall: Callable[[], float] = lambda: ages.now().timestamp(),
    ) -> None:
        self._clock, self._wall = clock, wall
        self._lock = threading.Lock()
        self._asked: dict[str, _Asked] = {}

    def ask(self, level: str, profile: Mapping[str, Any], *, names_only: bool = False) -> str:
        """Ask whether `level` may read with `profile`, or read the names of its tables alone: the
        question's id."""
        id_ = secrets.token_urlsafe(16)
        with self._lock:
            self._asked[id_] = _Asked(level, dict(profile), names_only)
            for oldest in list(self._asked)[:-KEPT]:
                del self._asked[oldest]
        return id_

    def say(self, id_: str, level: str, profile: Mapping[str, Any]) -> None:
        """The person said yes to the question `id_`. Said again it holds no longer than it did, and
        it opens nothing when the question is not there, or was about another profile."""
        with self._lock:
            if (one := self._found(id_, level, profile)) is not None and one.said is None:
                one.said = self._clock(), self._wall()

    def left_s(
        self, id_: str, level: str, profile: Mapping[str, Any], *, names: bool = False
    ) -> float:
        """For how many seconds more the yes `id_` holds, for `profile` as it is now: 0 for one that
        ended, that was not said yet, or that was never asked for. One to the names alone holds for
        nothing else: `names` says that no more is read."""
        with self._lock:
            one = self._found(id_, level, profile)
            if one is None or one.said is None or (one.names_only and not names):
                return 0.0
            return HOLDS_S - self._gone(one.said)

    def end(self, id_: str, level: str) -> None:
        """Its page wants it no more, or was left: also a question that is not answered yet."""
        with self._lock:
            if (one := self._asked.get(id_)) is not None and one.level == level:
                del self._asked[id_]

    def _found(self, id_: str, level: str, profile: Mapping[str, Any]) -> _Asked | None:
        one = self._asked.get(id_)
        if one is None or one.level != level:
            return None
        if one.profile != profile or (one.said and self._gone(one.said) >= HOLDS_S):
            del self._asked[id_]
            return None
        return one

    def _gone(self, said: tuple[float, float]) -> float:
        clock, wall = said
        return max(self._clock() - clock, self._wall() - wall, 0.0)
