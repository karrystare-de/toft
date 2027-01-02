"""`DayCatalog`: when the owner last looked at the day, which failures they said they had seen, and
which weeks they finished, and for an hour which runs a tick was made of, `catalogs/day.sqlite`.
Nothing else of the day or the week is here: it is all another module's.

So a level that lost this catalog, or has an older one back from a backup, shows failures again that
were seen, and never the other way round.

**A week is finished when it has a row in `weeks`**, and by nothing else: not by its document, which
may be in the trash or gone, and is none the less the review that was made. The row has ids and
times alone. What the notes of a week said stands in its draft until then, and in its document
afterwards."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any, Self

from toft.core.ages import parse_moment, stamp
from toft.core.catalog import Catalog
from toft_day import clock

SPAN = timedelta(days=3)  # failures of so long show, until they were seen
MARGIN = timedelta(minutes=1)  # one that ended as the list was read may have been written after it
SEEN_KEPT = timedelta(days=365)
# what these refuse is told where it is asked for, and changes nothing: no failure to look at. The
# columns of a table are asked for by a page itself, at its first dot, and the list says why not
OWN = [
    "day.seen", "day.tick", "day.undo", "day.week_finish", "db.load_columns", "runs.cancel",
]  # fmt: skip
# what `runs.failures` leaves out for the day and for a week: that, and what a person typed and was
# refused before anything ran
NO_FAILURE: dict[str, Any] = {"but_refused": OWN, "refusals": False}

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
    """
    CREATE TABLE weeks (
        monday TEXT NOT NULL PRIMARY KEY,
        finished_at TEXT NOT NULL,
        document_id TEXT NOT NULL,
        run_id TEXT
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
class WeekRow:
    """A week that was finished, by its Monday: when, the document its review is kept as, and the
    run that finished it, which its undo is asked for by; None once a restore ended that."""

    monday: str
    finished_at: str
    document_id: str
    run_id: str | None


@dataclass(frozen=True, kw_only=True)
class Window:
    """Which failures show at a moment: those that ended after `since`, which is `back_to` when
    that is longer ago than `SPAN`; but for `but`, which were seen, and for those that ran well
    since. `early`: where `SPAN` begins."""

    since: str
    early: str
    back_to: str | None = None
    but: tuple[str, ...] = ()

    def asks(self) -> dict[str, Any]:
        """What `runs.failures` is asked with for them."""
        return {"since": self.since, "but": list(self.but), "mended": False, **NO_FAILURE}

    def reaching(self, back_to: str | None) -> Window:
        """This one as a page has it whose look began with `back_to`, as its `back_to` said: that
        look ended the time away, and what it showed stays while the page does."""
        if back_to is None:
            return self
        back = stamp(parse_moment(back_to, "back_to"))
        if back >= (self.back_to or self.early):
            return self
        return replace(self, back_to=back, since=_before(back))


def window(looked: Looked | None, seen: tuple[str, ...], now: datetime) -> Window:
    """`seen`: the runs that were seen."""
    early = stamp(now - SPAN)
    back = looked and (looked.back_to or looked.at)
    if not back or back >= early:
        back = None
    since = early if back is None else _before(back)
    return Window(since=since, early=early, back_to=back, but=seen)


def _before(look: str) -> str:
    return stamp(datetime.fromisoformat(look) - MARGIN)


class DayCatalog(Catalog):
    NAME = "day"
    MIGRATIONS = MIGRATIONS

    def carry_over(self, today: Self | None) -> None:
        """No change made before a restore can be undone after it. A week that was finished stays
        so."""
        self.execute("DELETE FROM changes")
        self.execute("DELETE FROM ticks")
        self.execute("UPDATE weeks SET run_id = NULL")

    def looked(self) -> Looked | None:
        return self.one("SELECT at, back_to FROM looked", row=Looked)

    def window(self, now: datetime) -> Window:
        rows = self.query("SELECT run_id FROM seen")
        return window(self.looked(), tuple(row["run_id"] for row in rows), now)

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
        """Those that can still be undone, the newest first: not by the ids, which have the time in
        front, as the clock may have been put back."""
        sql = "SELECT * FROM changes WHERE made_at > ? ORDER BY rowid DESC"
        return self.query(sql, (_after(now),), row=ChangeRow)

    def unsee(self, change: ChangeRow) -> None:
        """Put back what `change` replaced. A look since then stays, and the window goes back as
        far as either says: to the look before a time away, when `change` ended one."""
        self.execute("DELETE FROM seen WHERE by_run = ?", (change.run_id,))
        self.execute("DELETE FROM changes WHERE run_id = ?", (change.run_id,))
        looked = self.looked()
        back = [one for one in (change.back_to, looked and looked.back_to) if one]
        away = stamp(datetime.fromisoformat(change.made_at) - SPAN)
        if change.at is not None and change.at < away and not back:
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
        sql = f"SELECT * FROM ticks WHERE {_DID} AND made_at > ? ORDER BY rowid DESC"
        return self.query(sql, (_after(now),), row=TickRow)

    def line_is_back(self, run_id: str) -> None:
        self.execute("UPDATE ticks SET line_run = NULL WHERE run_id = ?", (run_id,))

    def drop_tick(self, run_id: str) -> None:
        self.execute("DELETE FROM ticks WHERE run_id = ?", (run_id,))

    def finish_week(self, monday: date, document_id: str, run_id: str, now: datetime) -> None:
        self.execute(
            "INSERT INTO weeks (monday, finished_at, document_id, run_id) VALUES (?, ?, ?, ?)",
            (str(monday), stamp(now), document_id, run_id),
        )

    def week(self, monday: date) -> WeekRow | None:
        return self.one("SELECT * FROM weeks WHERE monday = ?", (str(monday),), row=WeekRow)

    def week_by(self, run_id: str, now: datetime) -> WeekRow | None:
        """The week that the run `run_id` finished, while that can still be undone."""
        sql = "SELECT * FROM weeks WHERE run_id = ? AND finished_at > ?"
        return self.one(sql, (run_id, _after(now)), row=WeekRow)

    def weeks_to_undo(self, now: datetime) -> list[WeekRow]:
        """Those that can still be taken back, the newest first."""
        sql = "SELECT * FROM weeks WHERE run_id IS NOT NULL AND finished_at > ? ORDER BY rowid DESC"
        return self.query(sql, (_after(now),), row=WeekRow)

    def reviews(self) -> list[str]:
        """The documents that the reviews of the weeks are kept as."""
        return [row["document_id"] for row in self.query("SELECT document_id FROM weeks")]

    def open_week(self, monday: str) -> None:
        self.execute("DELETE FROM weeks WHERE monday = ?", (monday,))


_DID = "coalesce(line_run, task_run) IS NOT NULL"  # one that was cut off is none to undo


def _after(now: datetime) -> str:
    return stamp(now - clock.UNDO_FOR)
