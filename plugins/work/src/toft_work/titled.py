"""What tasks and initiatives share: each is an artifact with a title, and a row in the work catalog
(`toft.core.titled`; `toft_work.tasks` and `toft_work.initiatives` say which row, and how each is
named)."""

from __future__ import annotations

import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

from toft.contracts import Issue
from toft.core import titled
from toft.core.errors import ErrorCategory
from toft.core.titled import HeldRow, Words
from toft.dispatch import HandlerContext
from toft_work import clock
from toft_work.catalog import InitiativeRow, TaskRow, WorkCatalog

UPGRADE = "toft --tenant personal work list"
REPAIR = "toft work doctor --repair"


def key_of(name: str) -> str:
    """What a name is compared by, as artifacts does (`name_key`): in any case, and with a letter
    and its accent in one or apart."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


@dataclass(frozen=True)
class Held[Row: (TaskRow, InitiativeRow)](HeldRow[Row]):
    """A task or an initiative."""

    def refuse_away(self) -> None:
        refuse_archived(self.about, self.words)


def refuse_archived(about: Mapping[str, Any], words: Words) -> None:
    """TASK_ARCHIVED (or INITIATIVE_) for one its owner put away, which no list shows: a change of
    it would be seen by nobody."""
    if about["status"] != "active":
        raise words.error(
            ErrorCategory.CONFLICT,
            "ARCHIVED",
            f"the {words.noun} {about['id']} is {about['status']}, so it takes no change",
            f"Make it active again first: toft artifacts set-status {about['id']} active",
        )


class Titled[One: Held[Any]](titled.Titled[One, WorkCatalog]):
    """The tasks, or the initiatives, a call reaches."""

    CATALOG = WorkCatalog
    HELD: type[One]
    ROW: ClassVar[type]
    context: HandlerContext

    @property
    def words(self) -> Words:
        return self.HELD.words

    def rows(self, ids: Collection[str], *, personal: bool = False) -> dict[str, Any]:
        """Those of `ids` that have a row, by their id."""
        catalog = self.catalog(personal=personal)
        if catalog is None:
            return {}
        with catalog:
            return catalog.rows(self.ROW, ids)

    def by_id(self, id_: str, *, personal: bool = False) -> One | None:
        got = self.got(id_, personal=personal)
        row = self.rows([id_], personal=personal).get(id_)
        about = self.said(got, id_, lambda: row is not None)
        return None if about is None else self.HELD(about, personal, row)

    def to_change(self, given: str, operation: str) -> One:
        """The one that `given` names, whole and not put away, for `operation` to change:
        PERSONAL_READ_ONLY for one of personal's, before anything is looked up."""
        self.refuse_personal(given, operation)
        return self.named(given).to_change

    def register(self, title: str, tags: str = "", *, unsorted: bool = False) -> str:
        """Make an artifact, with one text of tags, in the inbox or not; its id."""
        return super().register(title, tags=[tags] if tags else None, unsorted=unsorted)

    def unregister(self, ids: Iterable[str]) -> list[Issue]:
        """Remove the artifacts of those that have no row (any more); why one can't be."""
        gone = [self.context.dispatch("artifacts.remove", check=False, id=id_) for id_ in ids]
        words = self.words
        return [
            Issue(e.code, f"{words.a} that was taken away still has its {words.called}: "
                  f"{e.message}", f"Take that away too: {REPAIR}", e.category)
            for one in gone for e in one.errors
        ]  # fmt: skip

    def tell(
        self, ids: Sequence[str], run_id: str, takes_back: Mapping[str, list[str]] | None = None
    ) -> tuple[Issue, ...]:
        """Say that the run changed these, so each is the first of a list by its last change; or
        that it took back the change of the times `takes_back`, so each is where it was, when
        nothing else changed it since. They are changed already: a failure is a warning."""
        if not ids:
            return ()
        told = self.context.dispatch(
            "artifacts.touch", check=False, ids=list(ids), takes_back=dict(takes_back or {})
        )
        if takes_back is None and told.report.get("times"):
            with self.to_write() as catalog, catalog.transaction():
                catalog.keep_times(run_id, told.report["times"])
        return tuple(
            Issue(e.code, f"it is changed, but lists show its old time: {e.message}", e.hint,
                  e.category)
            for e in told.errors
        )  # fmt: skip


def left_halfway(created_at: str) -> bool:
    """`toft.core.titled.left_halfway` by this module's clock."""
    return titled.left_halfway(created_at, clock.now())
