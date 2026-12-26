"""`ScheduleCatalog`: a level's schedule (`catalogs/schedule.sqlite`), readable with any SQLite
tool.

An entry is kept under its artifact's id. Its title, tags and links are the artifact's and are not
repeated here. What is here: what it is (`kind`), when (`start`, `zone`, `fold`, `length`:
`toft_schedule.times`), whether it takes no time (`free`), how it repeats and the last day it does
(`last`), its description, and the event of a calendar file it was read from (`uid`).

`days` holds what is different on one day of a series, under the day's date in the series: that it
is `gone`, or its own title, kind, time, `free` and description, each NULL where it is as the series
says. `notes` says which document has the meeting notes of a day, by the same date.

`edit` is the run that last changed an entry or one of its days, so a change that was worked out
from what it held a moment ago is made only while it still holds that. An undo gives it back with
the rest. `changes` keeps what the last changes replaced, for `schedule.undo`
(`toft_schedule.undo`). `begun` says which are half done in artifacts' catalog
(`toft_schedule.halfway`)."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import asdict, dataclass, field, fields
from datetime import date, timedelta
from typing import Any, Literal, Self, get_args

from toft.core.ages import stamp
from toft.core.catalog import Catalog
from toft_schedule import clock
from toft_schedule.times import DAY, Time

Kind = Literal["meeting", "deadline", "time_block"]
KINDS: tuple[str, ...] = get_args(Kind)
CHANGES_KEPT = 100  # the last changes a level keeps, to undo
UNDO_FOR = timedelta(hours=1)  # and for how long: what one replaced may be a secret by mistake
# when a series is: its changed days are known by the dates these give it
WHEN = frozenset({"start", "zone", "repeat"})

# whole days, or minutes by a clock
_WHEN = """CHECK (
            CASE WHEN zone IS NULL THEN start IS date(start) AND length > 0 AND fold = 0
            ELSE start IS strftime('%Y-%m-%dT%H:%M', start) AND length >= 0 END)"""

MIGRATIONS = (
    f"""
    CREATE TABLE entries (
        id TEXT NOT NULL PRIMARY KEY,
        kind TEXT NOT NULL CHECK (kind IN {KINDS}),
        start TEXT NOT NULL,
        zone TEXT,
        fold INTEGER NOT NULL DEFAULT 0 CHECK (fold IN (0, 1)),
        length INTEGER NOT NULL,
        free INTEGER NOT NULL DEFAULT 0 CHECK (free IN (0, 1)),
        repeat TEXT,
        last TEXT CHECK (last IS date(last)),
        description TEXT NOT NULL DEFAULT '',
        uid TEXT UNIQUE,
        edit TEXT NOT NULL CHECK (edit != ''),
        CHECK (repeat IS NOT NULL OR last IS NOT NULL),
        {_WHEN}
    ) STRICT;
    CREATE INDEX entries_start ON entries (start);
    CREATE TABLE days (
        entry TEXT NOT NULL REFERENCES entries (id) ON UPDATE CASCADE ON DELETE CASCADE,
        day TEXT NOT NULL CHECK (day IS date(day)),
        gone INTEGER NOT NULL DEFAULT 0 CHECK (gone IN (0, 1)),
        title TEXT CHECK (title != ''),
        kind TEXT CHECK (kind IN {KINDS}),
        start TEXT,
        zone TEXT,
        fold INTEGER NOT NULL DEFAULT 0 CHECK (fold IN (0, 1)),
        length INTEGER,
        free INTEGER CHECK (free IN (0, 1)),
        description TEXT,
        PRIMARY KEY (entry, day),
        CHECK (gone = 0 OR coalesce(title, kind, start, free, description) IS NULL),
        CHECK ((start IS NULL) = (length IS NULL) AND (start IS NOT NULL OR zone IS NULL)),
        CHECK (start IS NULL OR
            CASE WHEN zone IS NULL THEN start IS date(start) AND length > 0 AND fold = 0
            ELSE start IS strftime('%Y-%m-%dT%H:%M', start) AND length >= 0 END)
    ) STRICT, WITHOUT ROWID;
    CREATE TABLE notes (
        document TEXT NOT NULL PRIMARY KEY,
        entry TEXT NOT NULL REFERENCES entries (id) ON UPDATE CASCADE ON DELETE CASCADE,
        day TEXT NOT NULL CHECK (day IS date(day)),
        UNIQUE (entry, day)
    ) STRICT;
    CREATE TABLE changes (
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
    ) STRICT;
    """,
)


@dataclass(frozen=True, kw_only=True)
class EntryRow:
    """An entry as the catalog keeps it. `last` is the last day it falls on by its own clock, but
    for changed ones (its only day when it doesn't repeat); None: it has no end."""

    id: str
    start: str
    length: int
    edit: str
    kind: str = "meeting"
    zone: str | None = None
    fold: int = 0
    free: int = 0
    repeat: str | None = None
    last: str | None = None
    description: str = ""
    uid: str | None = None

    @property
    def time(self) -> Time:
        return Time(start=self.start, length=self.length, zone=self.zone, fold=self.fold)


@dataclass(frozen=True, kw_only=True)
class DayRow:
    """What is different on one `day` of a series: a None is as the series has it. Its time is its
    own as a whole: when, how long, and by which clock."""

    entry: str
    day: str
    gone: int = 0
    title: str | None = None
    kind: str | None = None
    start: str | None = None
    zone: str | None = None
    fold: int = 0
    length: int | None = None
    free: int | None = None
    description: str | None = None

    @property
    def time(self) -> Time | None:
        if self.start is None or self.length is None:
            return None
        return Time(start=self.start, length=self.length, zone=self.zone, fold=self.fold)

    @property
    def own(self) -> dict[str, Any]:
        """What it has of its own, as `changes` keeps it."""
        return {name: value for name, value in asdict(self).items()
                if name not in ("entry", "day") and value is not None
                and (value != 0 or name in ("length", "free"))}  # fmt: skip


@dataclass(frozen=True, kw_only=True)
class NotesRow:
    """The `document` that has the meeting notes of the `day` of an entry, by its date in the
    series."""

    document: str
    entry: str
    day: str


def timed(time: Time) -> dict[str, Any]:
    """The columns of a time, of an entry's row and of a day's."""
    return asdict(time)


@dataclass
class Journal:
    """What a change replaced: per entry each column it set, with its value before and after
    (`rows`), and its `edit` before and after (`edits`); per entry each of its changed days it
    wrote, before and after, None for one that is as the series, or all of them when it changed
    when the series is (`days`); per entry the date that its meeting notes were by and are by now,
    each by its document (`notes`); each title, before and after, and when its artifact was last
    changed before and after that (`at`); the status its artifact had and has (`stages`); the links
    it made and took away, as `artifacts.relink` reports them (`links`); and those it made, each
    with what artifacts held on it then (`Entries.marks`)."""

    rows: dict[str, dict[str, list[Any]]] = field(default_factory=dict)
    edits: dict[str, list[str]] = field(default_factory=dict)
    days: dict[str, dict[str, list[Any]]] = field(default_factory=dict)
    notes: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    titles: dict[str, list[str]] = field(default_factory=dict)
    at: dict[str, list[str]] = field(default_factory=dict)
    stages: dict[str, list[str]] = field(default_factory=dict)
    links: dict[str, list[Any]] = field(default_factory=dict)
    made: dict[str, dict[str, Any]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.changed or self.made)

    @property
    def changed(self) -> list[str]:
        """The entries it changed, and did not make."""
        linked = (link["source_id"] for each in self.links.values() for link in each)
        return list(dict.fromkeys((*self.rows, *self.days, *self.titles, *self.stages, *linked)))


@dataclass(frozen=True)
class ChangeRow:
    """One of the last changes: the run that made it, and what it replaced (a `Journal`)."""

    run_id: str
    operation: str
    made_at: str
    what: str

    @property
    def journal(self) -> Journal:
        return Journal(**json.loads(self.what))


@dataclass(frozen=True)
class Left:
    """What there is to do with artifacts for a change whose rows are not written, or are taken
    back (`toft_schedule.halfway`): the titles of what it was making, the artifacts that go, per
    entry the title it may have now and the one it is to have, with when its artifact was last
    changed before and after the title that is taken back (`at`), and per entry the status it may
    have and the one it is to have (`stages`), and the links to put back (`links`)."""

    making: list[str] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)
    titles: dict[str, list[str]] = field(default_factory=dict)
    at: dict[str, list[str]] = field(default_factory=dict)
    stages: dict[str, list[str]] = field(default_factory=dict)
    links: dict[str, list[Any]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.making or self.gone or self.titles or self.stages or self.links)


@dataclass(frozen=True)
class BegunRow:
    """A change that is under way in artifacts' catalog, or stopped there. `back`: it is being
    taken back, so its rows can't be written any more."""

    run_id: str
    begun_at: str
    back: int
    what: str

    @property
    def left(self) -> Left:
        return Left(**json.loads(self.what))


_AMONG = "(SELECT value FROM json_each(?))"
_DAY_COLUMNS = tuple(f.name for f in fields(DayRow))


def _undoable_after() -> str:
    return stamp(clock.now() - UNDO_FOR)


class ScheduleCatalog(Catalog):
    NAME = "schedule"
    MIGRATIONS = MIGRATIONS
    SECURE_DELETE = True  # a description that was replaced is gone from the file too
    # what the call replaces, while one keeps it (`toft_schedule.undo`)
    journal: Journal | None = None

    def carry_over(self, today: Self | None) -> None:
        """No change made before a restore can be undone after it: what one replaced may be a
        secret by mistake, which is kept for an hour and not for as long as a backup. A change that
        the backup caught halfway (`begun`) stays for the doctor to end: its other half is in the
        artifacts catalog of the same moment. Nothing is taken from `today`."""
        self.execute("DELETE FROM changes")

    # -- reads -------------------------------------------------------------------------------

    def entry(self, id_: str) -> EntryRow | None:
        return self.entries([id_]).get(id_)

    def entries(self, ids: Collection[str]) -> dict[str, EntryRow]:
        sql = f"SELECT * FROM entries WHERE id IN {_AMONG}"
        return {row.id: row for row in self.query(sql, (json.dumps(list(ids)),), row=EntryRow)}

    def of_events(self, uids: Collection[str]) -> dict[str, EntryRow]:
        """The entries that were read from the events `uids` of calendar files, by those."""
        sql = f"SELECT * FROM entries WHERE uid IN {_AMONG}"
        found = self.query(sql, (json.dumps(list(uids)),), row=EntryRow)
        return {row.uid: row for row in found if row.uid is not None}

    def days_alone(self) -> list[tuple[str, str, EntryRow]]:
        """The entries that a file had as one day of a series and no more: each with the series and
        the day, as the file names them."""
        found = self.query("SELECT * FROM entries WHERE instr(uid, char(10)) ORDER BY uid", (),
                           row=EntryRow)  # fmt: skip
        parts = [((row.uid or "").partition("\n"), row) for row in found]
        return [(series, day, row) for (series, _, day), row in parts]

    def between(self, start: date, end: date) -> list[EntryRow]:
        """The entries that may be on a day from `start` to `end`, by any clock: a changed day of
        theirs too. `toft_schedule.occurring` says which are."""
        entry, day = (
            f"(CASE WHEN {t}.zone IS NULL THEN {t}.length ELSE {t}.length / {DAY} + 3 END)||' days'"
            for t in ("e", "d")
        )
        return self.query(
            f"""SELECT * FROM entries e WHERE
                (start < ?2 AND (last IS NULL OR date(last, {entry}) >= ?1))
                OR EXISTS (SELECT 1 FROM days d WHERE d.entry = e.id AND d.gone = 0 AND
                    CASE WHEN d.start IS NULL THEN d.day < ?2 AND date(d.day, {entry}) >= ?1
                    ELSE d.start < ?2 AND date(substr(d.start, 1, 10), {day}) >= ?1 END)
            ORDER BY start, id""",
            (str(start), str(end + timedelta(days=3))),
            row=EntryRow,
        )

    def days(self, ids: Collection[str]) -> dict[str, list[DayRow]]:
        """The days of `ids` that are not as their series, by the entry and in the days' order."""
        sql = f"SELECT * FROM days WHERE entry IN {_AMONG} ORDER BY entry, day"
        found: dict[str, list[DayRow]] = {id_: [] for id_ in ids}
        for row in self.query(sql, (json.dumps(list(ids)),), row=DayRow):
            found[row.entry].append(row)
        return found

    def notes(self, ids: Collection[str]) -> list[NotesRow]:
        """Which document has the notes of which day, of the entries `ids`."""
        sql = f"SELECT * FROM notes WHERE entry IN {_AMONG} ORDER BY entry, day"
        return self.query(sql, (json.dumps(list(ids)),), row=NotesRow)

    def notes_in(self, document: str) -> NotesRow | None:
        """The day whose notes the document has."""
        return self.one("SELECT * FROM notes WHERE document = ?", (document,), row=NotesRow)

    def ids(self) -> list[str]:
        return [row["id"] for row in self.query("SELECT id FROM entries ORDER BY id")]

    def every(self) -> list[EntryRow]:
        return self.query("SELECT * FROM entries ORDER BY start, id", row=EntryRow)

    # -- writes: each in its caller's transaction ----------------------------------------------

    def add(self, row: EntryRow, days: Iterable[DayRow] = ()) -> None:
        self._insert("entries", asdict(row))
        for day in days:
            self._insert("days", asdict(day))
        if self.journal is not None:
            self.journal.edits[row.id] = ["", row.edit]

    def _insert(self, table: str, values: Mapping[str, Any]) -> None:
        marks = ", ".join("?" * len(values))
        sql = f"INSERT INTO {table} ({', '.join(values)}) VALUES ({marks})"
        self.execute(sql, tuple(values.values()))

    def change(self, row: EntryRow, edit: str, **changes: Any) -> bool:
        """Set `changes` (column: value) on the entry that is `row` now, for the run `edit`;
        whether any is new."""
        new = {name: value for name, value in changes.items() if getattr(row, name) != value}
        if new and self.journal is not None:
            kept = self.journal.rows.setdefault(row.id, {})
            kept.update({name: [getattr(row, name), value] for name, value in new.items()})
            if WHEN & new.keys():  # all its days, also those that stay as they are
                its = self.journal.days.setdefault(row.id, {})
                its.update({day.day: [day.own, day.own] for day in self.days([row.id])[row.id]})
        if new:
            self.mark(row, edit, **new)
        return bool(new)

    def mark(self, row: EntryRow, edit: str, **new: Any) -> None:
        """Say that the run `edit` changed the entry, with its `new` columns if it has any."""
        if self.journal is not None:
            before = self.journal.edits.get(row.id, [row.edit])[0]
            self.journal.edits[row.id] = [before, edit]
        sets = ", ".join(f"{column} = ?" for column in (*new, "edit"))
        self.execute(f"UPDATE entries SET {sets} WHERE id = ?", (*new.values(), edit, row.id))

    def set_days(
        self, row: EntryRow, edit: str, before: Iterable[DayRow], after: Iterable[DayRow]
    ) -> bool:
        """Put `after` in the place of `before`, days of the entry `row`; whether any is new."""
        was, now = ({one.day: one for one in each} for each in (before, after))
        new = {day: (was.get(day), now.get(day)) for day in {**was, **now}
               if was.get(day) != now.get(day)}  # fmt: skip
        if not new:
            return False
        for day in new:
            self.execute("DELETE FROM days WHERE entry = ? AND day = ?", (row.id, day))
        for _, one in new.values():
            if one is not None:
                self._insert("days", asdict(one))
        if self.journal is not None:
            kept = self.journal.days.setdefault(row.id, {})
            for day, (old, one) in new.items():
                kept[day] = [None if x is None else x.own for x in (old, one)]
        self.mark(row, edit)
        return True

    def keep_notes(self, row: NotesRow) -> None:
        """Say that the document has the notes of that day, and no other one."""
        self.execute("DELETE FROM notes WHERE entry = ? AND day = ?", (row.entry, row.day))
        self._insert("notes", asdict(row))

    def move_notes(self, entry: str, moves: Mapping[str, list[str]]) -> None:
        """Keep notes of an entry by another date, as its series was moved: per document the one it
        has them by and the one that is to be. A date that has other notes keeps those."""
        for document, (was, _) in moves.items():
            sql = "DELETE FROM notes WHERE document = ? AND entry = ? AND day = ?"
            self.execute(sql, (document, entry, was))
        for document, (_, now) in moves.items():
            sql = "INSERT OR IGNORE INTO notes (document, entry, day) VALUES (?, ?, ?)"
            self.execute(sql, (document, entry, now))
        if self.journal is not None and moves:
            self.journal.notes[entry] = dict(moves)

    def rekey(self, id_: str, to: str) -> None:
        """Keep an entry under another id, with its days."""
        self.execute("UPDATE entries SET id = ? WHERE id = ?", (to, id_))

    def delete(self, ids: Collection[str]) -> None:
        self.execute(f"DELETE FROM entries WHERE id IN {_AMONG}", (json.dumps(list(ids)),))

    # -- what is under way in artifacts' catalog too ---------------------------------------------

    def begin(self, run_id: str, at: str, left: Left, *, back: bool = False) -> None:
        self.execute(
            "INSERT OR REPLACE INTO begun (run_id, begun_at, back, what) VALUES (?, ?, ?, ?)",
            (run_id, at, int(back), json.dumps(asdict(left))),
        )

    def begun(self) -> list[BegunRow]:
        return self.query("SELECT * FROM begun ORDER BY run_id", row=BegunRow)

    def end(self, run_id: str) -> bool:
        """End what `run_id` began, as its rows are written now. False: it was taken back."""
        sql = "DELETE FROM begun WHERE run_id = ? AND back = 0 RETURNING run_id"
        return bool(self.execute(sql, (run_id,)))

    def take_back(self, run_id: str) -> BegunRow | None:
        """What `run_id` began, whose rows can't be written from now on; None once they are."""
        sql = "UPDATE begun SET back = 1 WHERE run_id = ? RETURNING *"
        found = self.query(sql, (run_id,), row=BegunRow)
        return found[0] if found else None

    def forget_begun(self, run_id: str) -> None:
        self.execute("DELETE FROM begun WHERE run_id = ?", (run_id,))

    # -- the last changes, for undo --------------------------------------------------------------

    def keep_change(self, run_id: str, operation: str, at: str, what: Journal) -> None:
        """Keep what a change replaced, and drop the oldest past `CHANGES_KEPT`."""
        self.execute(
            "INSERT INTO changes (run_id, operation, made_at, what) VALUES (?, ?, ?, ?)",
            (run_id, operation, at, json.dumps(asdict(what))),
        )
        self.execute(
            "DELETE FROM changes WHERE run_id NOT IN "
            "(SELECT run_id FROM changes ORDER BY run_id DESC LIMIT ?)",  # ids are in time's order
            (CHANGES_KEPT,),
        )

    def forget_changes(self) -> bool:
        """Erase the changes that can't be undone any more, as what they replaced is kept for
        nothing else; whether there were any. A change does it: a read writes nothing, and so waits
        for no writer."""
        sql = "DELETE FROM changes WHERE made_at <= ? RETURNING run_id"
        return bool(self.execute(sql, (_undoable_after(),)))

    def kept_change(self, run_id: str) -> ChangeRow | None:
        """What the run `run_id` replaced; None when it can't be undone any more, erased by now or
        not."""
        sql = "SELECT * FROM changes WHERE run_id = ? AND made_at > ?"
        return self.one(sql, (run_id, _undoable_after()), row=ChangeRow)

    def kept_changes(self) -> list[ChangeRow]:
        """Those that can still be undone, the newest first."""
        sql = "SELECT * FROM changes WHERE made_at > ? ORDER BY run_id DESC"
        return self.query(sql, (_undoable_after(),), row=ChangeRow)

    def keep_times(self, run_id: str, times: Mapping[str, list[str]]) -> None:
        """Keep with a change when the artifacts of what it changed were last changed, before it
        and by it: that is told once the change is made."""
        kept = self.kept_change(run_id)
        if kept is None:  # it changed nothing
            return
        what = kept.journal
        for id_, (before, after) in times.items():
            had = what.at.get(id_)  # it got another title first
            what.at[id_] = [had[0] if had and had[1] == before else before, after]
        sql = "UPDATE changes SET what = ? WHERE run_id = ?"
        self.execute(sql, (json.dumps(asdict(what)), run_id))

    def drop_change(self, run_id: str) -> None:
        self.execute("DELETE FROM changes WHERE run_id = ?", (run_id,))
