"""toft.core.undo_store: how a module's catalog keeps its last changes for an undo, and which of
them stopped halfway.

Tasks, initiatives and entries have a row in their module's catalog, and a title and links in
artifacts' (`toft.core.titled`). So a change of one is written in two files that no transaction
covers, and two tables say what became of it. `changes` keeps what the last changes replaced, each
under its run's id, for the module's undo: the last `CHANGES_KEPT` of them, each once and for
`UNDO_FOR`, as what one replaced may be a secret typed by mistake. `begun` keeps what a change has
to do in the other catalog. A change writes that record before it does any of it, and the
transaction that writes its rows ends the record: while it is there, no row was written. A record
with `back` is of a change that is taken back, and stays until the other catalog is put back too: an
undo writes it in the transaction that puts the rows back.

Whether somebody changed a thing since is told by the **mark** of its artifact (`marked`): when it
was changed last, and by which change, as a clock goes in steps and two changes may have one time.

An `UndoStore` is a catalog with both. What a change replaces, what is left to do with artifacts
and how each is held against what is there now are the module's own: its `JOURNAL`, its `LEFT` and
its undo."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol, Self

from toft.core.ages import stamp
from toft.core.catalog import Catalog
from toft.core.errors import ErrorCategory, HandlerError

CHANGES_KEPT = 100  # the last changes a level keeps, to undo
UNDO_FOR = timedelta(hours=1)  # and for how long: what one replaced may be a secret by mistake

# The two tables, for the migration that a module's catalog begins with. Catalogs were made with
# this text, so it never changes: a new column is a migration of its own in each module.
UNDO_TABLES = """CREATE TABLE changes (
        run_id TEXT NOT NULL PRIMARY KEY,
        operation TEXT NOT NULL,
        made_at TEXT NOT NULL,
        what TEXT NOT NULL
    ) STRICT;
    CREATE TABLE begun (
        run_id TEXT NOT NULL PRIMARY KEY,
        begun_at TEXT NOT NULL,
        back INTEGER NOT NULL CHECK (back IN (0, 1)),
        what TEXT NOT NULL
    ) STRICT;"""


def marked(at: str, change: str) -> str:
    """The mark of an artifact that was changed last `at` that time, by the change with that id."""
    return f"{at} {change}" if change else at


def parts_of(mark: str) -> tuple[str, str]:
    """The time and the id that `marked` made a mark of. A mark from before changes had an id, which
    is what an older toft kept, is the time alone: its id is empty."""
    at, _, change = mark.partition(" ")
    return at, change


def is_as_seen(seen: str, mark: str) -> bool:
    """Whether a thing with this `mark` is as somebody saw it who says `seen` of it: its mark then.
    Its time does too, from a page that was open before things had a mark, and a script of then;
    that says nothing of two changes in one millisecond."""
    return seen in (mark, parts_of(mark)[0])


class Replaced(Protocol):
    """What a change replaced: a dataclass of what JSON holds, true when it holds anything. `at`:
    per thing, the mark of its artifact before the change and after it."""

    at: dict[str, list[str]]

    def __bool__(self) -> bool: ...


class Making(Protocol):
    """What a change makes in artifacts' catalog."""

    def end(self, catalog: Any, /) -> None:
        """The change is made, once the transaction that writes its rows ends."""


@dataclass(frozen=True)
class ChangeRow[J: Replaced]:
    """One of the last changes: the run that made it, and what it replaced."""

    run_id: str
    operation: str
    made_at: str
    journal: J

    def told(self, ids: Iterable[str]) -> dict[str, str | None]:
        """Its line in a module's `undoable`, with the first of the `ids` of what it changed or
        made."""
        return {
            "run_id": self.run_id,
            "operation": self.operation,
            "artifact": next(iter(ids), None),
            "made_at": self.made_at,
        }


@dataclass(frozen=True)
class BegunRow[L]:
    """A change that is under way in artifacts' catalog, or stopped there, and what is `left` to do
    if it did. `back`: it is being taken back, so its rows can't be written any more."""

    run_id: str
    begun_at: str
    back: int
    left: L


class UndoStore[J: Replaced, L](Catalog):
    """A catalog with the two `UNDO_TABLES`. A subclass names what it keeps of a change
    (`JOURNAL`, `J`) and of what is left to do (`LEFT`, `L`), both dataclasses of what JSON holds,
    says what its changes are made to (`OF`) and tells the time (`now`)."""

    SECURE_DELETE = True  # what was replaced is gone from the file too
    JOURNAL: type[J]
    LEFT: type[L]
    OF: str  # as a refusal says it: "the schedule"
    # an operation whose changes the module takes back in its own way: no undo by a run finds them,
    # and neither the hour, nor the other changes, nor a restore erases them. So who sets it keeps
    # no word of the owner's in such a change, only ids and times: a word may be a secret by mistake
    KEPT_APART: str = ""
    # what the call replaces, while one keeps it (`changing`): the catalog's writes add to it
    journal: J | None = None

    def now(self) -> datetime:
        """The time by the module's own clock, which its tests move."""
        raise NotImplementedError

    def carry_over(self, today: Self | None) -> None:
        """No change made before a restore can be undone after it, but for those `KEPT_APART`: what
        one replaced may be a secret by mistake, which is kept for an hour and not for as long as a
        backup. Those kept apart stay, as they hold no word of the owner's. A change that the backup
        caught halfway (`begun`) stays for the doctor to end: its other half is in the artifacts
        catalog of the same moment. Nothing is taken from `today`, whose half-done changes are in
        the level as it was."""
        self.execute("DELETE FROM changes WHERE operation != ?", (self.KEPT_APART,))

    # -- a change ----------------------------------------------------------------------------

    @contextmanager
    def changing(
        self, run_id: str | None, operation: str, making: Making | None = None
    ) -> Iterator[J]:
        """One transaction of `operation`'s, with what it replaces kept for an undo as the change
        of `run_id` (None: nobody undoes it by a run); what it was `making` is made with it.
        Dispatch nothing in it: it holds the catalog's lock."""
        now = self.now()
        with self.transaction():
            erased = self._forget_changes()
            self.journal = journal = self.JOURNAL()
            try:
                yield journal
            finally:
                self.journal = None
            if making is not None:
                making.end(self)
            if journal and run_id is not None:
                self._keep_change(run_id, operation, stamp(now), journal)
        if erased:
            self.empty_log()

    # -- what is under way in artifacts' catalog too: each in its caller's transaction ---------

    def begin(self, run_id: str, at: str, left: L, *, back: bool = False) -> None:
        self.execute(
            "INSERT OR REPLACE INTO begun (run_id, begun_at, back, what) VALUES (?, ?, ?, ?)",
            (run_id, at, int(back), _json(left)),
        )

    def begun(self) -> list[BegunRow[L]]:
        return self.query("SELECT * FROM begun ORDER BY run_id", row=self._begun)

    def end(self, run_id: str) -> bool:
        """End what `run_id` began, as its rows are written now. False: it was taken back."""
        sql = "DELETE FROM begun WHERE run_id = ? AND back = 0 RETURNING run_id"
        return bool(self.execute(sql, (run_id,)))

    def take_back(self, run_id: str) -> BegunRow[L] | None:
        """What `run_id` began, whose rows can't be written from now on; None once they are."""
        sql = "UPDATE begun SET back = 1 WHERE run_id = ? RETURNING *"
        found = self.query(sql, (run_id,), row=self._begun)
        return found[0] if found else None

    def forget_begun(self, run_id: str) -> None:
        self.execute("DELETE FROM begun WHERE run_id = ?", (run_id,))

    def _begun(self, run_id: str, begun_at: str, back: int, what: str) -> BegunRow[L]:
        return BegunRow(run_id, begun_at, back, self.LEFT(**json.loads(what)))

    # -- the last changes, for undo: each in its caller's transaction ----------------------------

    def _keep_change(self, run_id: str, operation: str, at: str, what: J) -> None:
        """Keep what a change replaced, and drop the oldest past `CHANGES_KEPT`: of those that are
        `KEPT_APART`, and of the others, each."""
        self.execute(
            "INSERT INTO changes (run_id, operation, made_at, what) VALUES (?, ?, ?, ?)",
            (run_id, operation, at, _json(what)),
        )
        apart = int(operation == self.KEPT_APART)
        self.execute(
            "DELETE FROM changes WHERE (operation = ?1) = ?2 AND run_id NOT IN "
            "(SELECT run_id FROM changes WHERE (operation = ?1) = ?2 "
            "ORDER BY rowid DESC LIMIT ?3)",  # not by the ids: the clock may have been put back
            (self.KEPT_APART, apart, CHANGES_KEPT),
        )

    def _forget_changes(self) -> bool:
        """Erase the changes that can't be undone any more, as what they replaced is kept for
        nothing else; whether there were any. A change does it: a read writes nothing, and so waits
        for no writer."""
        sql = "DELETE FROM changes WHERE made_at <= ? AND operation != ? RETURNING run_id"
        return bool(self.execute(sql, self._undoable()))

    def changes(self, where: str = "1", args: Sequence[Any] = ()) -> list[ChangeRow[J]]:
        """The changes that `where` picks, the newest first."""
        sql = f"SELECT * FROM changes WHERE {where} ORDER BY rowid DESC"
        return self.query(sql, args, row=self._change)

    def _kept_change(self, run_id: str) -> ChangeRow[J] | None:
        """What the run `run_id` replaced; None when it can't be undone any more, erased by now or
        not."""
        where = "run_id = ? AND made_at > ? AND operation != ?"
        return next(iter(self.changes(where, (run_id, *self._undoable()))), None)

    def change_to_undo(self, run_id: str) -> ChangeRow[J]:
        """What the run `run_id` replaced; `no_change` when it can't be undone any more."""
        if (kept := self._kept_change(run_id)) is None:
            raise no_change(self.OF)
        return kept

    def kept_changes(self) -> list[ChangeRow[J]]:
        """Those that can still be undone, the newest first."""
        return self.changes("made_at > ? AND operation != ?", self._undoable())

    def keep_marks(self, run_id: str, marks: Mapping[str, list[str]]) -> None:
        """Keep with a change the marks of the artifacts of what it changed, before it and after
        it: they are told once the change is made."""
        kept = self._kept_change(run_id)
        if kept is None:  # it changed nothing, or can't be undone
            return
        what = kept.journal
        for id_, (before, after) in marks.items():
            had = what.at.get(id_)  # it got another title first
            what.at[id_] = [had[0] if had and had[1] == before else before, after]
        self.keep_again(run_id, what)

    def keep_again(self, run_id: str, what: J) -> None:
        """Keep something else of a change that is kept."""
        self.execute("UPDATE changes SET what = ? WHERE run_id = ?", (_json(what), run_id))

    def drop_change(self, run_id: str) -> None:
        self.execute("DELETE FROM changes WHERE run_id = ?", (run_id,))

    def _undoable(self) -> tuple[str, str]:
        """What a change that can be undone was made after, and the operation that it is not of."""
        return stamp(self.now() - UNDO_FOR), self.KEPT_APART

    def _change(self, run_id: str, operation: str, made_at: str, what: str) -> ChangeRow[J]:
        return ChangeRow(run_id, operation, made_at, self.JOURNAL(**json.loads(what)))


def _json(what: Any) -> str:
    return json.dumps(asdict(what))


def no_change(of: str) -> HandlerError:
    """CHANGE_NOT_FOUND: no change by the run that was named can be undone. `of`: what the module's
    changes are made to."""
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CHANGE_NOT_FOUND",
        "no change to undo by that run here",
        f"The last {CHANGES_KEPT} changes made to {of} can be undone, each once and for an hour. "
        "A link's or a tag's is undone with toft artifacts undo RUN_ID.",
    )


def changed_since(why: str, hint: str | None = None) -> HandlerError:
    """CHANGED_SINCE: an undo would take back what was changed later too, so nothing is."""
    return HandlerError(
        ErrorCategory.CONFLICT,
        "CHANGED_SINCE",
        f"it can't be undone any more: {why}",
        hint
        or "Undo takes back one change and no later one, so nothing was changed. Change it as you "
        "want it now.",
    )
