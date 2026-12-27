"""A change that is written in two catalogs, and what becomes of one that stops in between.

The title of an entry is its artifact's, in artifacts' catalog, and whether it was removed too; its
row is in the schedule catalog: no transaction covers both. So the schedule catalog says first what
a change does in the other one (`begun`), and only the rows say whether the change was made:

- one that makes some, gives one a title, links or unlinks it, or removes it, keeps that in `begun`
  before it does it, and ends the record in the transaction that writes its rows. While the record
  is there, nothing was made;
- an undo writes its rows first, and with them what is still to be done with their artifacts.

So there is one way to put right what stopped: what was not made is taken back, and what was undone
is ended. A call that fails, or that Ctrl-C ends, does it itself (`Making.take_back`). After a kill
`schedule.doctor --repair` does (`stopped`). How each is done is the core's (`toft.core.titled`), as
work does it too."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from toft.contracts import Issue
from toft.core import titled
from toft.core.errors import HandlerError
from toft.core.titled import is_over, settle
from toft_schedule.catalog import Left
from toft_schedule.entries import REPAIR, Entries


class Making(titled.Making[Entries]):
    """What a call does in artifacts' catalog for a change of entries, also those it removes."""

    def begin(
        self,
        titles: Iterable[str] = (),
        renaming: Mapping[str, list[str]] | None = None,
        removing: Mapping[str, list[str]] | None = None,
        linking: Mapping[str, list[Any]] | None = None,
    ) -> None:
        """Say what is to come: new ones with these titles; per old one its title or its status
        from now on, and the one to give it back; and what is `to_relink`."""
        self.keep(Left(making=list(titles), titles=dict(renaming or {}),
                       stages=dict(removing or {}), links=dict(linking or {})))  # fmt: skip

    def one(self, title: str) -> str:
        """The id of a new one's artifact."""
        return self.make(lambda: [self.its.register(title)])[0]

    def all(self, titles: Sequence[str]) -> list[str]:
        """The ids of the artifacts of several new ones."""
        return self.make(lambda: self.its.register_all(titles))


def end_undo(its: Entries, run_id: str, left: Left) -> tuple[Issue, ...]:
    """Do what an undo leaves to do with artifacts. Its rows are written, so it is made: what can't
    be done now is a warning, and repair does it."""
    try:
        failed = settle(its, run_id, left)
    except HandlerError as exc:
        failed = (exc,)
    return tuple(
        Issue.from_error(exc) if is_over(its.words, exc.code) else Issue(
            exc.code,
            f"it is undone, but for its title, its links or what was removed: {exc.message}",
            f"End it: {REPAIR}",
            exc.category,
        )
        for exc in failed
    )  # fmt: skip
