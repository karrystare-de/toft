"""`ParcelCatalog`: what the level's parcels are in the middle of, and what each take brought,
`catalogs/parcel.sqlite`. What was in a parcel is not here: a thing is its own module's.

- **An export** is there from before its file is begun until it has its name, so that one whose
  process died is found (`parcel.doctor`).
- **A take** is there from before its first thing until it is taken back, with each thing that it
  brings and a digest of it as it came: what one that died half way left is known by that, and so is
  what `parcel.undo` puts into the trash.

A level whose parcel catalog is gone has lost its undo and nothing else."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Self

from toft.core.ages import now, stamp
from toft.core.catalog import Catalog

TAKES_KEPT = 1000  # the last takes that can be undone

MIGRATIONS = (
    """
    CREATE TABLE exports (
        run_id TEXT NOT NULL PRIMARY KEY,
        folder TEXT NOT NULL,
        file TEXT NOT NULL,
        began_at TEXT NOT NULL
    );
    CREATE TABLE takes (
        run_id TEXT NOT NULL PRIMARY KEY,
        parcel TEXT NOT NULL,
        taken_at TEXT NOT NULL,
        state TEXT NOT NULL
    );
    CREATE TABLE taken (
        run_id TEXT NOT NULL REFERENCES takes (run_id) ON DELETE CASCADE,
        seq INTEGER NOT NULL,
        type TEXT NOT NULL,
        id TEXT NOT NULL,
        comes TEXT NOT NULL,
        digest TEXT NOT NULL,
        PRIMARY KEY (run_id, seq)
    );
    """,
)
BEGUN, DONE = "begun", "done"


@dataclass(frozen=True, kw_only=True)
class ExportRow:
    """A parcel that is being written: the staged `file` in `folder`."""

    run_id: str
    folder: str
    file: str
    began_at: str


@dataclass(frozen=True, kw_only=True)
class TakeRow:
    run_id: str
    parcel: str
    taken_at: str
    state: str


@dataclass(frozen=True, kw_only=True)
class TakenRow:
    """A thing that a take brings. `comes`: new, or back out of the trash."""

    type: str
    id: str
    comes: str
    digest: str


class ParcelCatalog(Catalog):
    NAME = "parcel"
    MIGRATIONS = MIGRATIONS

    def carry_over(self, today: Self | None) -> None:
        """What dead exports left lies where it lay before the restore, which is no matter of the
        backup's."""
        self.execute("DELETE FROM exports")
        for one in [] if today is None else today.exports():
            self.execute(
                "INSERT INTO exports (run_id, folder, file, began_at) VALUES (?, ?, ?, ?)",
                (one.run_id, one.folder, one.file, one.began_at),
            )

    # -- exports -------------------------------------------------------------------------------

    def begin_export(self, run_id: str, folder: str, file: str) -> None:
        self.execute(
            "INSERT INTO exports (run_id, folder, file, began_at) VALUES (?, ?, ?, ?)",
            (run_id, folder, file, stamp(now())),
        )

    def end_export(self, run_id: str) -> None:
        self.execute("DELETE FROM exports WHERE run_id = ?", (run_id,))

    def exports(self) -> list[ExportRow]:
        return self.query("SELECT * FROM exports ORDER BY rowid", row=ExportRow)

    # -- takes ---------------------------------------------------------------------------------

    def begin_take(self, run_id: str, parcel: str, things: Sequence[TakenRow]) -> None:
        with self.transaction():
            self.execute(
                "INSERT INTO takes (run_id, parcel, taken_at, state) VALUES (?, ?, ?, ?)",
                (run_id, parcel, stamp(now()), BEGUN),
            )
            for seq, one in enumerate(things):
                self.execute(
                    "INSERT INTO taken (run_id, seq, type, id, comes, digest) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (run_id, seq, one.type, one.id, one.comes, one.digest),
                )

    def end_take(self, run_id: str) -> None:
        """It is whole; the oldest takes go."""
        with self.transaction():
            self.execute("UPDATE takes SET state = ? WHERE run_id = ?", (DONE, run_id))
            self.execute(
                "DELETE FROM takes WHERE state = ? AND run_id NOT IN "
                "(SELECT run_id FROM takes ORDER BY rowid DESC LIMIT ?)",
                (DONE, TAKES_KEPT),
            )

    def forget_take(self, run_id: str, *, but: Collection[str] = ()) -> None:
        """`but`: the types of those things of it that are to be remembered."""
        if not but:
            self.execute("DELETE FROM takes WHERE run_id = ?", (run_id,))
            return
        types = ", ".join("?" * len(but))
        self.execute(
            f"DELETE FROM taken WHERE run_id = ? AND type NOT IN ({types})", (run_id, *but)
        )

    def take(self, run_id: str) -> TakeRow | None:
        return self.one("SELECT * FROM takes WHERE run_id = ?", (run_id,), row=TakeRow)

    def takes(self, state: str) -> list[TakeRow]:
        """The newest first."""
        sql = "SELECT * FROM takes WHERE state = ? ORDER BY rowid DESC"
        return self.query(sql, (state,), row=TakeRow)

    def taken(self, run_id: str) -> list[TakenRow]:
        """What it brings, in the order in which it does."""
        sql = "SELECT type, id, comes, digest FROM taken WHERE run_id = ? ORDER BY seq"
        return self.query(sql, (run_id,), row=TakenRow)

    def brought_since(self, run_id: str) -> set[str]:
        """The things that later takes brought, each out of the trash where the owner had put it."""
        rows = self.query(
            "SELECT DISTINCT taken.id FROM taken JOIN takes USING (run_id) "
            "WHERE takes.rowid > (SELECT rowid FROM takes WHERE run_id = ?)",
            (run_id,),
        )
        return {row["id"] for row in rows}
