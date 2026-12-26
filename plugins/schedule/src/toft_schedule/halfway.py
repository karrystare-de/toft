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
`schedule.doctor --repair` does (`stopped`)."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.undo_store import BegunRow
from toft_schedule import clock
from toft_schedule.catalog import Left, ScheduleCatalog
from toft_schedule.entries import REPAIR, Entries, left_halfway

LinkRow = dict[str, str]  # as artifacts keeps it, and reports one that was taken away

# why artifacts need not be asked again: someone else gave it a title, or it or a link is gone
OVER = ("ENTRY_RENAMED", "ARTIFACT_NOT_FOUND", "LINKS_CHANGED")


def busy() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "ENTRY_BUSY",
        "something else keeps changing the same entries, so nothing was changed",
        "Try it again in a moment.",
    )


@dataclass
class Making:
    """What the call `run_id` does in artifacts' catalog for a change: the entries it makes there,
    the titles it gives, those it removes, and the links it changes. All of it is taken back unless
    the change's rows are written."""

    its: Entries
    run_id: str
    ids: list[str] = field(default_factory=list)
    links: dict[str, list[Any]] = field(default_factory=dict)  # as they were changed
    begun: bool = False
    # a call that takes far too long looks like one that was killed, and repair took it back
    refused: bool = False
    stopped_making: bool = False  # Ctrl-C came while one was made: it may be there or not

    def begin(
        self,
        titles: Iterable[str] = (),
        renaming: Mapping[str, list[str]] | None = None,
        removing: Mapping[str, list[str]] | None = None,
        linking: Mapping[str, list[Any]] | None = None,
    ) -> None:
        """Say what is to come: new ones with these titles; per old one its title or its status
        from now on, and the one to give it back; and the links to be made (`wanted`) and taken
        away (`dropped`)."""
        self.begun = True
        left = Left(making=list(titles), titles=dict(renaming or {}), stages=dict(removing or {}),
                    links=dict(linking or {}))  # fmt: skip
        with self.its.to_write() as catalog, catalog.transaction():
            catalog.begin(self.run_id, stamp(clock.now()), left)

    def one(self, title: str) -> str:
        """The id of a new one's artifact."""
        return self._made(lambda: [self.its.register(title)])[0]

    def all(self, titles: Sequence[str]) -> list[str]:
        """The ids of the artifacts of several new ones."""
        return self._made(lambda: self.its.register_all(titles))

    def _made(self, make: Callable[[], list[str]]) -> list[str]:
        try:
            ids = make()
        except Exception:
            raise
        except BaseException:
            self.stopped_making = True
            raise
        self.ids += ids
        return ids

    def relink(self, wanted: Sequence[Mapping[str, str]], dropped: Sequence[LinkRow]) -> None:
        """Change links, all of them or none."""
        done = self.its.context.dispatch(
            "artifacts.relink", add=list(wanted), drop=[link["id"] for link in dropped]
        ).report
        self.links = {"added": done["added"], "dropped": done["dropped"]}

    def end(self, catalog: ScheduleCatalog) -> None:
        """The change is made, once the transaction that writes its rows ends: call it there."""
        if self.begun and not catalog.end(self.run_id):
            self.refused = True
            raise busy()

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


def put_links_back(its: Entries, links: Mapping[str, Any]) -> tuple[Issue, ...]:
    """Take away the links a change made, and make again those it took away; LINKS_CHANGED, as a
    warning, when one of them is not there to take or to make any more. The links are the `added`
    ones, or those that were `wanted` when nobody can say any more whether they were made."""
    added = {link["id"]: link["source_id"] for link in links.get("added", ())}
    wanted = {(link["source"], link["type"], link["target"]) for link in links.get("wanted", ())}
    if not (added or wanted or links.get("dropped")):
        return ()
    sources = {*added.values(), *(source for source, _, _ in wanted)}
    here = its.context.dispatch("artifacts.linked", ids=sorted(sources), direction="out").report
    there = [
        link["link_id"] for link in here["links"]
        if link["link_id"] in added or (link["of"], link["type"], link["id"]) in wanted
    ]  # fmt: skip
    done = its.context.dispatch(
        "artifacts.relink", check=False, drop=there, restore=links["dropped"]
    )
    if done.ok and added.keys() <= set(there):
        return ()
    if done.errors and done.errors[0].category is ErrorCategory.RESOURCE:
        return done.errors[:1]  # nobody changed them: the catalog is busy, and may not be later
    message = "its links were changed since, so not all are as they were"
    return (Issue("LINKS_CHANGED", message, "See them on its page, and link what is missing.",
                  ErrorCategory.CONFLICT),)  # fmt: skip


def settle(its: Entries, run_id: str, left: Left, *, all_: bool = True) -> tuple[Issue, ...]:
    """Do what is left to do with artifacts for `run_id`, whose rows say already how it ended; what
    could not be done. Its record is forgotten when nothing is (`all_`: that is known)."""
    issues = []
    for id_, (has, back) in left.titles.items():
        try:
            its.rename(id_, back, has, left.at.get(id_))
        except HandlerError as exc:
            issues.append(Issue.from_error(exc))
    about = its.about(left.stages)
    for id_, (has, back) in left.stages.items():
        if id_ in about and about[id_]["status"] == has:
            its.set_stage(id_, back, left.at.get(id_))
    issues += put_links_back(its, left.links)
    issues += its.unregister(left.gone)
    if all_ and all(issue.code in OVER for issue in issues):
        with its.to_write() as catalog, catalog.transaction():
            catalog.forget_begun(run_id)
    return tuple(issue for issue in issues if issue.code != "ARTIFACT_NOT_FOUND")


def end_undo(its: Entries, run_id: str, left: Left) -> tuple[Issue, ...]:
    """Do what an undo leaves to do with artifacts. Its rows are written, so it is made: what can't
    be done now is a warning, and repair does it."""
    try:
        issues = settle(its, run_id, left)
    except HandlerError as exc:
        issues = (Issue.from_error(exc),)
    return tuple(
        issue if issue.code in OVER else Issue(
            issue.code,
            f"it is undone, but for its title, its links or what was removed: {issue.message}",
            f"End it: {REPAIR}",
            issue.category,
        )
        for issue in issues
    )  # fmt: skip


@dataclass(frozen=True)
class Stopped:
    """A change that stopped halfway, and the artifacts it made that have no row. `all_`: there is
    no other that may be its own, or may be one that another call is just making: once that has its
    row, or is as old as these, the next repair can tell."""

    row: BegunRow[Left]
    ids: tuple[str, ...]
    all_: bool

    def put_right(self, its: Entries) -> None:
        with its.to_write() as catalog, catalog.transaction():
            row = catalog.take_back(self.row.run_id)
        if row is None:  # it was slow, not killed: its rows are written by now
            return
        gone = [*row.left.gone, *self.ids]
        left = settle(its, row.run_id, replace(row.left, gone=gone), all_=self.all_)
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
            making = set(row.left.making)
            made = [one for one in without_row
                    if one["name"] in making and one["created_at"] >= row.begun_at]  # fmt: skip
            its = tuple(one["id"] for one in made if left_halfway(one["created_at"]))
            yield Stopped(row, its, all_=len(its) == len(made))
