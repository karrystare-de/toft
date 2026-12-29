"""`InboxCatalog`: what the Inbox's last changes did, `catalogs/inbox.sqlite`, for `inbox.undo`.

What was captured is not here: a note is a document, a task is a task and a file is a library
file, each in its own module's catalog, and `unsorted` is its artifact's. So a level whose inbox
catalog is gone has lost its undo and nothing else. A change is kept as steps of ids, and of the
title, the kind and the tags that sorting took away; after the hour it goes with the next change.
Beside them is what each capture made that a program may send again, by the word that program gave
it (`once`): no word of the owner's."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Self

from toft.core.ages import stamp
from toft.core.catalog import Catalog
from toft_inbox import clock

CHANGES_KEPT = 100  # the last changes a level keeps, to undo
ONCE_KEPT = 1000  # the last captures that are found again by their caller's word

MIGRATIONS = (
    """
    CREATE TABLE changes (
        run_id TEXT NOT NULL PRIMARY KEY,
        operation TEXT NOT NULL,
        made_at TEXT NOT NULL,
        artifact TEXT,
        steps TEXT NOT NULL,
        times TEXT NOT NULL
    )
    """,
    # 2: the captures that a program may send again, each by the word it gave (`once`)
    """
    CREATE TABLE once (
        word TEXT NOT NULL UNIQUE,
        made TEXT NOT NULL
    )
    """,
)

type Step = dict[str, Any]


@dataclass(frozen=True, kw_only=True)
class ChangeRow:
    """What the run `run_id` did, step by step, in order; the artifact it is of, the first one of
    several; and `times`: when each was last changed before it and once it was done."""

    run_id: str
    operation: str
    made_at: str
    artifact: str | None
    steps: str
    times: str

    @property
    def did(self) -> list[Step]:
        return list(json.loads(self.steps))

    @property
    def changed(self) -> dict[str, list[str]]:
        return dict(json.loads(self.times))


class InboxCatalog(Catalog):
    NAME = "inbox"
    MIGRATIONS = MIGRATIONS

    def carry_over(self, today: Self | None) -> None:
        """No change made before a restore can be undone after it."""
        self.execute("DELETE FROM changes")

    def keep(
        self,
        run_id: str,
        operation: str,
        artifact: str | None,
        steps: Sequence[Step],
        times: Mapping[str, Sequence[str]],
    ) -> None:
        """Keep what a run did so far, in place of what it had done before; the oldest go."""
        with self.transaction():
            self.execute(
                "INSERT INTO changes (run_id, operation, made_at, artifact, steps, times) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (run_id) DO UPDATE SET "
                "artifact = excluded.artifact, steps = excluded.steps, times = excluded.times",
                (run_id, operation, stamp(clock.now()), artifact, json.dumps(steps),
                 json.dumps(times)),
            )  # fmt: skip
            self.execute(
                "DELETE FROM changes WHERE made_at <= ? OR run_id NOT IN "
                # not by the ids: the clock may have been put back
                "(SELECT run_id FROM changes ORDER BY rowid DESC LIMIT ?)",
                (_after(), CHANGES_KEPT),
            )

    def remember(self, word: str, made: Mapping[str, Any]) -> None:
        """Keep what the capture made that its caller calls `word`; the oldest go."""
        with self.transaction():
            self.execute(
                "INSERT OR IGNORE INTO once (word, made) VALUES (?, ?)", (word, json.dumps(made))
            )
            self.execute(
                "DELETE FROM once WHERE rowid <= (SELECT max(rowid) FROM once) - ?", (ONCE_KEPT,)
            )

    def made_by(self, word: str) -> dict[str, Any] | None:
        """What the capture made that was called `word`; None when there was none."""
        found = self.query("SELECT made FROM once WHERE word = ?", (word,))
        return dict(json.loads(found[0]["made"])) if found else None

    def stopped(self, word: str) -> ChangeRow | None:
        """The capture that was called `word`, of which nobody wrote down what it made."""
        sql = "SELECT * FROM changes WHERE json_extract(steps, '$[0].once') = ? AND made_at > ? "
        return self.one(sql + "ORDER BY rowid DESC", (word, _after()), row=ChangeRow)

    def last_of(self, id_: str) -> list[ChangeRow]:
        """The changes whose last step was of the capture `id_`."""
        sql = "SELECT * FROM changes WHERE json_extract(steps, '$[#-1].of') = ? AND made_at > ?"
        return self.query(sql, (id_, _after()), row=ChangeRow)

    def forget(self, run_id: str) -> None:
        self.execute("DELETE FROM changes WHERE run_id = ?", (run_id,))

    def change(self, run_id: str) -> ChangeRow | None:
        """What `run_id` did; None when it can't be undone any more."""
        sql = "SELECT * FROM changes WHERE run_id = ? AND made_at > ?"
        return self.one(sql, (run_id, _after()), row=ChangeRow)

    def kept(self) -> list[ChangeRow]:
        """Those that can still be undone, the newest first."""
        sql = "SELECT * FROM changes WHERE made_at > ? ORDER BY rowid DESC"
        return self.query(sql, (_after(),), row=ChangeRow)


def _after() -> str:
    return stamp(clock.now() - clock.UNDO_FOR)
