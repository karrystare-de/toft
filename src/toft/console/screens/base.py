"""How a screen's server part is written: a `Route` for each thing its page asks, answered by a
function that makes dispatches in the level's session, and nothing else.

A GET route's function gets an `Asked`, which can only read, with recording off, so browsing is
no run: the operations whose handler says it changes nothing (`Handler.reads_only`). A POST
route's gets an `Action`, whose `do` makes a recorded run."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.console.levels import LevelSession
from toft.contracts import ExecutionResult, Issue

type Report = dict[str, Any]


@dataclass
class Asked:
    """One request to a level: the values its path names (`path`), what else it gives
    (`given`), and the level's session, to read from."""

    _session: LevelSession
    path: Mapping[str, str]
    given: Mapping[str, Any]
    warnings: list[Issue] = field(default_factory=list)

    def read(self, operation: str, /, **params: Any) -> Report:
        """The report of a read, recorded as no run; its error raised, with its hint, for the
        page to show. Text is read as the CLI reads it."""
        return self._report(self._session.read(operation, from_cli=True, **params))

    def _report(self, result: ExecutionResult) -> Report:
        self.warnings += result.raise_for_error().warnings
        return dict(result.report)


@dataclass
class Action(Asked):
    """A request that changes something, or starts a job."""

    def do(self, operation: str, /, **params: Any) -> Report:
        """The report of a change, a recorded run of the level."""
        return self._report(self._session.dispatch(operation, from_cli=True, **params))


@dataclass(frozen=True)
class Route:
    """What a page may ask of a level: `GET` or `POST` to `/api/levels/LEVEL/<path>`, whose
    `{name}` parts are the function's `path`, and the names it `takes` besides (a GET's query, a
    POST's JSON fields). Any other name is refused.

    A GET that `opens` nothing is answered without a session of the level's own while it has
    none: what Global asks of every level."""

    method: Literal["GET", "POST"]
    path: str
    answer: Callable[[Any], Report]
    takes: tuple[str, ...] = ()
    opens: bool = True

    def match(self, parts: list[str]) -> dict[str, str] | None:
        """The values of the path's `{name}` parts, when `parts` is this route's path."""
        wanted = self.path.split("/")
        if len(wanted) != len(parts):
            return None
        found = {}
        for want, part in zip(wanted, parts, strict=True):
            if want.startswith("{"):
                found[want.strip("{}")] = part
            elif want != part:
                return None
        return found
