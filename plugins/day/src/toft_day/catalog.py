"""`DayCatalog`: when the owner last looked at the day, which failures they said they had seen, and
for an hour which runs a tick was made of, `catalogs/day.sqlite`. Nothing else of the day is here:
it is all another module's.

So a level that lost this catalog, or has an older one back from a backup, shows failures again that
were seen, and never the other way round."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Self

from toft.core.ages import stamp
from toft.core.catalog import Catalog
from toft_day import clock

SPAN = timedelta(days=3)  # failures of so long always show
MARGIN = timedelta(minutes=1)  # one that ended as the list was read may have been written after it
SEEN_KEPT = timedelta(days=365)
# what these refuse is told where it is asked for, and changes nothing: no failure to look at
OWN = ["day.seen", "day.tick", "day.undo"]

MIGRATIONS = (
    """
    CREATE TABLE looked (
        one INTEGER NOT NULL PRIMARY KEY CHECK (one = 1),
        at TEXT NOT NULL,
        back_to TEXT
    );
    CREATE TABLE seen (
        run_id TEXT NOT NULL PRIMARY KEY,
        ended_at TEXT NOT NULL,
        seen_at TEXT NOT NULL,
        by_run TEXT NOT NULL
    );
    CREATE INDEX seen_by ON seen (by_run);
    CREATE TABLE changes (
        run_id TEXT NOT NULL PRIMARY KEY,
        made_at TEXT NOT NULL,
        at TEXT,
        back_to TEXT
    );
    CREATE TABLE ticks (
        run_id TEXT NOT NULL PRIMARY KEY,
        made_at TEXT NOT NULL,
        document_id TEXT NOT NULL,
        line_run TEXT,
        task_id TEXT,
        task_run TEXT
    );
    """,
)


@dataclass(frozen=True, kw_only=True)
class Looked:
    """When the owner last looked (`at`), and the look before a time away that they have not said
    they caught up with (`back_to`)."""

    at: str
    back_to: str | None


@dataclass(frozen=True, kw_only=True)
class ChangeRow:
    """What `day.seen` replaced, for its undo."""

    run_id: str
    made_at: str
    at: str | None
    back_to: str | None


@dataclass(frozen=True, kw_only=True)
class TickRow:
    """The runs that a `day.tick` was made of, for its undo: the one that ticked the line of the
    log `document_id`, and the one that marked the task done. None of what it did not do, and of
    both until it is over."""

    run_id: str
    made_at: str
    document_id: str
    line_run: str | None
    task_id: str | None
    task_run: str | None


@dataclass(frozen=True, kw_only=True)
class Window:
    """Which failures show at a moment: those that ended after `since`, which is `back_to` when
    that is longer ago than `SPAN`; but for `but`, which were seen. `early`: where `SPAN` begins."""

    since: str
    early: str
    back_to: str | None = None
    but: tuple[str, ...] = ()

    def asks(self) -> dict[str, Any]:
        """What `runs.failures` is asked with for them."""
        return {"since": self.since, "but": list(self.but), "but_refused": OWN}


def window(looked: Looked | None, seen: Mapping[str, str], now: datetime) -> Window:
    """`seen`: the runs that were seen, each with when it ended."""
    early = stamp(now - SPAN)
    back = looked and (looked.back_to or looked.at)
    if not back or back >= early:
        back = None
    since = early if back is None else stamp(datetime.fromisoformat(back) - MARGIN)
    but = tuple(run_id for run_id, ended in seen.items() if ended < early)
    return Window(since=since, early=early, back_to=back, but=but)


class DayCatalog(Catalog):
    NAME = "day"
    MIGRATIONS = MIGRATIONS

    def carry_over(self, today: Self | None) -> None:
        """No change made before a restore can be undone after it."""
        self.execute("DELETE FROM changes")
        self.execute("DELETE FROM ticks")

    def looked(self) -> Looked | None:
        return self.one("SELECT at, back_to FROM looked", row=Looked)

    def window(self, now: datetime) -> Window:
        rows = self.query("SELECT run_id, ended_at FROM seen")
        return window(self.looked(), {row["run_id"]: row["ended_at"] for row in rows}, now)

    def look(self, at: str, back_to: str | None) -> None:
        """Keep that the owner looked then: never an earlier moment than the last one."""
        self.execute(
            "INSERT INTO looked (one, at, back_to) VALUES (1, ?, ?) ON CONFLICT (one) DO UPDATE "
            "SET at = max(at, excluded.at), back_to = excluded.back_to",
            (at, back_to),
        )

    def see(self, run_id: str, runs: Iterable[tuple[str, str]], now: datetime) -> None:
        """Keep that these runs were seen, each with when it ended, and what the run `run_id` that
        says so replaces."""
        looked = self.looked()
        self.execute("DELETE FROM changes WHERE made_at <= ?", (_after(now),))
        self.execute("DELETE FROM seen WHERE seen_at <= ?", (stamp(now - SEEN_KEPT),))
        self.execute(
            "INSERT INTO changes (run_id, made_at, at, back_to) VALUES (?, ?, ?, ?)",
            (run_id, stamp(now), looked and looked.at, looked and looked.back_to),
        )
        for id_, ended in runs:
            self.execute(
                "INSERT INTO seen (run_id, ended_at, seen_at, by_run) VALUES (?, ?, ?, ?) "
                "ON CONFLICT DO NOTHING",
                (id_, ended, stamp(now), run_id),
            )

    def change(self, run_id: str, now: datetime) -> ChangeRow | None:
        sql = "SELECT * FROM changes WHERE run_id = ? AND made_at > ?"
        return self.one(sql, (run_id, _after(now)), row=ChangeRow)

    def changes(self, now: datetime) -> list[ChangeRow]:
        """Those that can still be undone, the newest first."""
        sql = "SELECT * FROM changes WHERE made_at > ? ORDER BY run_id DESC"
        return self.query(sql, (_after(now),), row=ChangeRow)

    def unsee(self, change: ChangeRow) -> None:
        """Put back what `change` replaced. A look since then stays, and the window goes back as
        far as either says."""
        self.execute("DELETE FROM seen WHERE by_run = ?", (change.run_id,))
        self.execute("DELETE FROM changes WHERE run_id = ?", (change.run_id,))
        looked = self.looked()
        back = [one for one in (change.back_to, looked and looked.back_to) if one]
        if change.at is not None and not back:
            back = [change.at]
        self.execute("UPDATE looked SET back_to = ?", (min(back, default=None),))

    def keep_tick(self, run_id: str, now: datetime, document_id: str, task_id: str | None) -> None:
        """Keep what the run `run_id` is about to do, for its undo (`TickRow`)."""
        self.execute("DELETE FROM ticks WHERE made_at <= ?", (_after(now),))
        self.execute(
            "INSERT INTO ticks (run_id, made_at, document_id, task_id) VALUES (?, ?, ?, ?)",
            (run_id, stamp(now), document_id, task_id),
        )

    def tick_did(self, run_id: str, *, line_run: str | None, task_run: str | None) -> None:
        """Keep which runs did it."""
        self.execute(
            "UPDATE ticks SET line_run = ?, task_run = ? WHERE run_id = ?",
            (line_run, task_run, run_id),
        )

    def tick(self, run_id: str, now: datetime) -> TickRow | None:
        sql = f"SELECT * FROM ticks WHERE {_DID} AND run_id = ? AND made_at > ?"
        return self.one(sql, (run_id, _after(now)), row=TickRow)

    def ticks(self, now: datetime) -> list[TickRow]:
        """Those that can still be undone, the newest first."""
        sql = f"SELECT * FROM ticks WHERE {_DID} AND made_at > ? ORDER BY run_id DESC"
        return self.query(sql, (_after(now),), row=TickRow)

    def line_is_back(self, run_id: str) -> None:
        self.execute("UPDATE ticks SET line_run = NULL WHERE run_id = ?", (run_id,))

    def drop_tick(self, run_id: str) -> None:
        self.execute("DELETE FROM ticks WHERE run_id = ?", (run_id,))


_DID = "coalesce(line_run, task_run) IS NOT NULL"  # one that was cut off is none to undo


def _after(now: datetime) -> str:
    return stamp(now - clock.UNDO_FOR)
