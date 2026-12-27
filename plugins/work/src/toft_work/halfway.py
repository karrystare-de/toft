"""A change that is written in two catalogs, and what becomes of one that stops in between.

The title of a task or an initiative is its artifact's, in artifacts' catalog, and its row is in
the work catalog: no transaction covers both. So the work catalog says first what a change does in
the other one (`begun`), and only the rows say whether the change was made:

- one that makes some, gives one a title, or changes what belongs to an initiative, keeps that in
  `begun` before it does it, and ends the record in the transaction that writes its rows. While the
  record is there, nothing was made;
- an undo writes its rows first, and with them what is still to be done with their artifacts. Links
  have no rows, so the undo of those keeps what it does under the run that it takes back.

So there is one way to put right what stopped: what was not made is taken back, and what was undone
is ended. A call that fails, or that Ctrl-C ends, does it itself (`Making.take_back`). After a kill
`work.doctor --repair` does (`stopped`). How each is done is the core's (`toft.core.titled`), as the
schedule does it too."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from toft.contracts import Issue
from toft.core import titled
from toft.core.titled import Stopped, made_by, settle
from toft_work.catalog import Left
from toft_work.titled import Titled


class Making(titled.Making[Titled[Any]]):
    """What a call does in artifacts' catalog for a change of tasks or of initiatives."""

    def begin(
        self,
        titles: Iterable[str] = (),
        renaming: Mapping[str, list[str]] | None = None,
        linking: Mapping[str, list[Any]] | None = None,
        change: str = "",
    ) -> None:
        """Say what is to come: new ones with these titles; per old one its title from now on, and
        the one to give it back; and what is `to_relink`. `change`: the run another module names it
        by."""
        self.keep(Left(making=list(titles), titles=dict(renaming or {}), links=dict(linking or {}),
                       of=self.its.TYPE, change=change))  # fmt: skip

    def one(self, title: str, tags: str = "", *, unsorted: bool = False) -> str:
        """The id of a new one's artifact."""
        return self.make(lambda: [self.its.register(title, tags, unsorted=unsorted)])[0]


def end_undo(
    its: Titled[Any], run_id: str, left: Left, *, again: bool = False
) -> tuple[Issue, ...]:
    """Do what an undo leaves to do with artifacts; a warning of each that can't be done now.
    `again`: a link that is gone already is none."""
    return tuple(Issue.from_error(exc) for exc in settle(its, run_id, left, again=again))


def end_stopped(its: Titled[Any], change: str) -> None:
    """Take back what was made halfway for `change`, or was being taken back, by a call that its
    module knows is over: at once, where the doctor waits to see that."""
    with its.to_write() as catalog:
        begun = [row for row in catalog.begun() if row.left.change == change]
        rowed = set(catalog.ids(its.ROW)) if begun else set()
    if not begun:
        return
    without = [one for one in its.find(False, status="all", wide=True) if one["id"] not in rowed]
    for row in begun:
        Stopped(row, tuple(one["id"] for one in made_by(row, without))).put_right(its)
