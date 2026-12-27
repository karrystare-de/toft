"""A change that is written in two catalogs, and what becomes of one that stops in between.

The title of a task or an initiative is its artifact's, in artifacts' catalog, and its row is in
the work catalog: no transaction covers both. So the work catalog says first what a change does in
the other one (`begun`), and only the rows say whether the change was made:

- one that makes some, or gives one a title, keeps that in `begun` before it does it, and ends the
  record in the transaction that writes its rows. While the record is there, nothing was made;
- an undo writes its rows first, and with them what is still to be done with their artifacts.

So there is one way to put right what stopped: what was not made is taken back, and what was undone
is ended. A call that fails, or that Ctrl-C ends, does it itself (`Making.take_back`). After a kill
`work.doctor --repair` does (`stopped`)."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.titled import Words
from toft.core.undo_store import BegunRow
from toft_work import clock
from toft_work.catalog import Left, WorkCatalog
from toft_work.titled import REPAIR, Titled, left_halfway

# why artifacts need not be asked again: someone else gave it a title, or gave its old one to
# another, or it is gone
OVER = (
    "TASK_RENAMED", "INITIATIVE_RENAMED", "INITIATIVE_EXISTS", "ARTIFACT_EXISTS",
    "ARTIFACT_NOT_FOUND",
)  # fmt: skip


def busy(words: Words) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        f"{words.code}_BUSY",
        f"something else keeps changing the same {words.noun}s, so nothing was changed",
        "Try it again in a moment.",
    )


@dataclass
class Making:
    """What the call `run_id` does in artifacts' catalog for a change: the tasks or the initiatives
    it makes there, and the titles it gives. All of it is taken back unless the change's rows are
    written."""

    its: Titled[Any]
    run_id: str
    ids: list[str] = field(default_factory=list)
    begun: bool = False
    # a call that takes far too long looks like one that was killed, and repair took it back
    refused: bool = False
    stopped_making: bool = False  # Ctrl-C came while one was made: it may be there or not

    def begin(
        self,
        titles: Iterable[str] = (),
        renaming: Mapping[str, list[str]] | None = None,
        change: str = "",
    ) -> None:
        """Say what is to come: new ones with these titles, and per old one its title from now on,
        and the one to give it back. `change`: the run another module names it by."""
        self.begun = True
        left = Left(
            making=list(titles), titles=dict(renaming or {}), of=self.its.TYPE, change=change
        )
        with self.its.to_write() as catalog, catalog.transaction():
            catalog.begin(self.run_id, stamp(clock.now()), left)

    def one(self, title: str, tags: str = "", *, unsorted: bool = False) -> str:
        """The id of a new one's artifact."""
        try:
            id_ = self.its.register(title, tags, unsorted=unsorted)
        except Exception:
            raise
        except BaseException:
            self.stopped_making = True
            raise
        self.ids.append(id_)
        return id_

    def end(self, catalog: WorkCatalog) -> None:
        """The change is made, once the transaction that writes its rows ends: call it there."""
        if self.begun and not catalog.end(self.run_id):
            self.refused = True
            raise busy(self.its.words)

    def take_back(self) -> None:
        """Take back what was begun. Nothing when its rows are written by now: then the change is
        made, whatever ended the call."""
        ids, self.ids = self.ids, []
        if not self.begun:
            return
        with self.its.to_write() as catalog, catalog.transaction():
            row = catalog.take_back(self.run_id)
        if row is not None or self.refused:
            left = Left() if row is None else row.left
            settle(self.its, self.run_id, replace(left, gone=[*left.gone, *ids]),
                   all_=not self.stopped_making)  # fmt: skip


def settle(its: Titled[Any], run_id: str, left: Left, *, all_: bool = True) -> tuple[Issue, ...]:
    """Do what is left to do with artifacts for `run_id`, whose rows say already how it ended; what
    could not be done. Its record is forgotten when nothing is (`all_`: that is known)."""
    issues = []
    for id_, (has, back) in left.titles.items():
        try:
            its.rename(id_, back, has, left.at.get(id_))
        except HandlerError as exc:
            issues.append(Issue.from_error(exc))
    issues += its.unregister(left.gone)
    if all_ and all(issue.code in OVER for issue in issues):
        with its.to_write() as catalog, catalog.transaction():
            catalog.forget_begun(run_id)
    return tuple(issue for issue in issues if issue.code != "ARTIFACT_NOT_FOUND")


@dataclass(frozen=True)
class Stopped:
    """A change that stopped halfway, and the artifacts it made that have no row."""

    row: BegunRow[Left]
    ids: tuple[str, ...]

    def put_right(self, its: Titled[Any]) -> None:
        with its.to_write() as catalog, catalog.transaction():
            row = catalog.take_back(self.row.run_id)
        if row is None:  # it was slow, not killed: its rows are written by now
            return
        left = settle(its, row.run_id, replace(row.left, gone=[*row.left.gone, *self.ids]))
        for issue in left:
            if issue.code not in OVER:
                raise HandlerError(
                    issue.category or ErrorCategory.CONFLICT,
                    issue.code,
                    issue.message,
                    f"Run it again: {REPAIR}. {issue.hint or ''}".rstrip(),
                )


def stopped(
    begun: Iterable[BegunRow[Left]], without_row: Collection[Mapping[str, Any]]
) -> Iterator[Stopped]:
    """The changes that stopped halfway, of those `begun`, each with its own of the artifacts that
    have no row: of a title it was making, and made since it began."""
    for row in begun:
        if left_halfway(row.begun_at):
            yield stopped_one(row, without_row)


def stopped_one(row: BegunRow[Left], without_row: Collection[Mapping[str, Any]]) -> Stopped:
    its = (
        one["id"]
        for one in without_row
        if one["name"] in row.left.making and one["created_at"] >= row.begun_at
    )
    return Stopped(row, tuple(its))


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
        stopped_one(row, without).put_right(its)
