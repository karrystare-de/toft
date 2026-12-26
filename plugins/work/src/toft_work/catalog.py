"""`WorkCatalog`: a level's tasks and initiatives (`catalogs/work.sqlite`), readable with any
SQLite tool.

A task is kept under its artifact's id. Its title and tags, its links and whether it waits in the
inbox are the artifact's and are not repeated here, so the two never disagree. What is here: its
status, its dates, its priority, how it repeats, what it waits for, its description, the task it is
part of (`parent_id`, one level deep) and the task that was made when it was done (`next_id`).

An initiative is kept in the same way: its name is its artifact's, and what belongs to it are
links, artifacts' too (`toft_work.belonging`). What is here: its goal, its status and its dates.

`edit` counts the changes to a row, so a change that was worked out from what a task held a moment
ago is made only while it still holds that. `changes` keeps what the last changes replaced, for
`work.undo` (`toft_work.undo`). `begun` says which changes are half done in artifacts' catalog
(`toft_work.halfway`)."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import asdict, dataclass, field, fields
from datetime import date, timedelta
from typing import Any, Literal, Self, get_args

from toft.core.ages import stamp
from toft.core.catalog import Catalog
from toft_work import clock

TaskStatus = Literal["open", "in_progress", "waiting", "done", "dropped"]
InitiativeStatus = Literal["active", "paused", "done", "dropped"]
Priority = Literal["high", "normal", "low"]
STATUSES: tuple[str, ...] = get_args(TaskStatus)
INITIATIVE_STATUSES: tuple[str, ...] = get_args(InitiativeStatus)
PRIORITIES: tuple[str, ...] = get_args(Priority)
CLOSED = ("done", "dropped")  # nothing is left to do: of a task, and of an initiative
CHANGES_KEPT = 100  # the last changes a level keeps, to undo
UNDO_FOR = timedelta(hours=1)  # and for how long: what one replaced may be a secret by mistake
# what another module had made, and takes back itself: neither the hour nor the owner's changes
# end it, as it keeps ids alone (`toft_work.many`)
CREATE_FOR = "work.create_for"

MIGRATIONS = (
    f"""
    CREATE TABLE tasks (
        id TEXT NOT NULL PRIMARY KEY,
        parent_id TEXT REFERENCES tasks (id) ON UPDATE CASCADE ON DELETE SET NULL,
        status TEXT NOT NULL DEFAULT 'open' CHECK (status IN {STATUSES}),
        due TEXT CHECK (due IS date(due)),
        priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN {PRIORITIES}),
        repeat TEXT,
        waiting_for TEXT,
        description TEXT NOT NULL DEFAULT '',
        closed_at TEXT,
        next_id TEXT REFERENCES tasks (id) ON UPDATE CASCADE ON DELETE SET NULL,
        edit INTEGER NOT NULL DEFAULT 1 CHECK (edit > 0),
        CHECK ((status IN {CLOSED}) = (closed_at IS NOT NULL)),
        CHECK (waiting_for IS NULL OR status = 'waiting'),
        CHECK (parent_id IS NULL OR parent_id != id)
    ) STRICT;
    CREATE INDEX tasks_status ON tasks (status, due);
    CREATE INDEX tasks_parent ON tasks (parent_id) WHERE parent_id IS NOT NULL;
    CREATE INDEX tasks_next ON tasks (next_id) WHERE next_id IS NOT NULL;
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
    f"""
    CREATE TABLE initiatives (
        id TEXT NOT NULL PRIMARY KEY,
        goal TEXT NOT NULL CHECK (goal != ''),
        status TEXT NOT NULL DEFAULT 'active' CHECK (status IN {INITIATIVE_STATUSES}),
        start TEXT CHECK (start IS date(start)),
        "end" TEXT CHECK ("end" IS date("end")),
        closed_at TEXT,
        edit INTEGER NOT NULL DEFAULT 1 CHECK (edit > 0),
        CHECK ((status IN {CLOSED}) = (closed_at IS NOT NULL)),
        CHECK (start IS NULL OR "end" IS NULL OR start <= "end")
    ) STRICT;
    """,
)


@dataclass(frozen=True, kw_only=True)
class TaskRow:
    """A task as the work catalog keeps it: `due` a day (`2026-12-24`), `repeat` a rule in
    `toft.core.repeats`' form, `closed_at` when it was done or dropped."""

    id: str
    parent_id: str | None = None
    status: str = "open"
    due: str | None = None
    priority: str = "normal"
    repeat: str | None = None
    waiting_for: str | None = None
    description: str = ""
    closed_at: str | None = None
    next_id: str | None = None
    edit: int = 1

    @property
    def closed(self) -> bool:
        return self.status in CLOSED


@dataclass(frozen=True, kw_only=True)
class InitiativeRow:
    """An initiative as the work catalog keeps it: `start` and `end` are days (`2026-12-24`), as
    they are planned; `closed_at` when it was done or dropped."""

    id: str
    goal: str
    status: str = "active"
    start: str | None = None
    end: str | None = None
    closed_at: str | None = None
    edit: int = 1

    @property
    def closed(self) -> bool:
        return self.status in CLOSED


type Row = TaskRow | InitiativeRow
TABLES: dict[type, str] = {TaskRow: "tasks", InitiativeRow: "initiatives"}
COLUMNS = tuple(f.name for f in fields(TaskRow))
_OF = ", ".join(f"t.{column}" for column in COLUMNS)


@dataclass(frozen=True, kw_only=True)
class ListedTask:
    """A task as a list reads it: its row, and how many subtasks it has and how many are done."""

    row: TaskRow
    subtasks: int
    subtasks_done: int


@dataclass(frozen=True, kw_only=True)
class Wanted:
    """What a list keeps: tasks of these statuses, due on or `after` a day and on or `before`
    another (`dated` False: those with no due date), of a priority, among some ids, not among
    others nor part of one, closed since a moment and before another (those not closed always
    stay), and subtasks too or whole tasks alone; `parent` for one task's subtasks. Each None
    takes every task."""

    statuses: tuple[str, ...] = STATUSES
    after: date | None = None
    before: date | None = None
    dated: bool | None = None
    priority: str | None = None
    among: Collection[str] | None = None
    but: Collection[str] = ()
    closed_since: str | None = None
    closed_before: str | None = None
    subtasks: bool = False
    parent: str | None = None

    def where(self) -> tuple[str, tuple[Any, ...]]:
        """The SQL condition on `tasks AS t`, and its values: each part is fixed text."""
        among = None if self.among is None else json.dumps(list(self.among))
        but = json.dumps(list(self.but)) if self.but else None
        parts = [
            ("t.status IN (SELECT value FROM json_each(?))", json.dumps(self.statuses)),
            ("t.due >= ?", None if self.after is None else str(self.after)),
            ("t.due <= ?", None if self.before is None else str(self.before)),
            ("(t.due IS NOT NULL) = ?", None if self.dated is None else int(self.dated)),
            ("t.priority = ?", self.priority),
            ("t.id IN (SELECT value FROM json_each(?))", among),
            ("t.id NOT IN (SELECT value FROM json_each(?))", but),
            ("ifnull(t.parent_id, '') NOT IN (SELECT value FROM json_each(?))", but),
            ("(t.closed_at IS NULL OR t.closed_at >= ?)", self.closed_since),
            ("(t.closed_at IS NULL OR t.closed_at < ?)", self.closed_before),
            ("t.parent_id = ?", self.parent),
        ]  # fmt: skip
        kept = [(sql, value) for sql, value in parts if value is not None]
        sql = " AND ".join(sql for sql, _ in kept)
        if not self.subtasks and self.parent is None:
            sql += " AND t.parent_id IS NULL"
        return sql, tuple(value for _, value in kept)


# what is left to do first, the soonest due and then the most pressing first; then what was
# closed, the last one first
_ORDER = f"""ORDER BY t.closed_at IS NOT NULL, t.closed_at DESC, t.due IS NULL, t.due,
    CASE t.priority {" ".join(f"WHEN '{p}' THEN {at}" for at, p in enumerate(PRIORITIES))} END, t.id
"""


@dataclass
class Journal:
    """What a change replaced: per task or initiative each column it set, with its value before
    and after, and its `edit` before and after (`edits`); each title, before and after, and when
    its artifact was last changed before and after that (`at`); those it made, each with what
    artifacts held on it then (`Titled.marks`); and the links it made and took away, with what
    left the inbox, as `artifacts.relink` reports them."""

    rows: dict[str, dict[str, list[Any]]] = field(default_factory=dict)
    edits: dict[str, list[int]] = field(default_factory=dict)
    titles: dict[str, list[str]] = field(default_factory=dict)
    at: dict[str, list[str]] = field(default_factory=dict)
    made: dict[str, dict[str, Any]] = field(default_factory=dict)
    links: dict[str, list[Any]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.rows or self.titles or self.made or any(self.links.values()))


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
    back (`toft_work.halfway`): the titles of what it was making, the artifacts that go, and per
    task or initiative the title it may have now and the one it is to have, with when its artifact
    was last changed before and after the title that is taken back (`at`); and the type of all
    these, as one change is of tasks or of initiatives. `change`: the run another module named it
    by (`work.create_for`, `work.undo_for`)."""

    making: list[str] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)
    titles: dict[str, list[str]] = field(default_factory=dict)
    at: dict[str, list[str]] = field(default_factory=dict)
    of: str = "task"
    change: str = ""

    def __bool__(self) -> bool:
        return bool(self.making or self.gone or self.titles)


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


def _named(columns: Iterable[str]) -> str:
    return ", ".join(f'"{column}"' for column in columns)  # `end` is a word of SQL's


def _undoable_after() -> str:
    return stamp(clock.now() - UNDO_FOR)


def _listed(found: Mapping[str, Any]) -> ListedTask:
    counted = {name: found[name] for name in ("subtasks", "subtasks_done")}
    return ListedTask(row=TaskRow(**{c: found[c] for c in COLUMNS}), **counted)


class WorkCatalog(Catalog):
    NAME = "work"
    MIGRATIONS = MIGRATIONS
    SECURE_DELETE = True  # a description that was replaced is gone from the file too
    # what the call replaces, while one keeps it (`toft_work.undo`): `change` adds to it
    journal: Journal | None = None

    def carry_over(self, today: Self | None) -> None:
        """No change made before a restore can be undone after it: what one replaced may be a
        secret by mistake, which is kept for an hour and not for as long as a backup. Those that
        another module takes back stay: they hold ids alone (`CREATE_FOR`). A change
        that the backup caught halfway (`begun`) stays for the doctor to end: its other half is in
        the artifacts catalog of the same moment. Nothing is taken from `today`, whose half-done
        changes are in the level as it was."""
        self.execute("DELETE FROM changes WHERE operation != ?", (CREATE_FOR,))

    # -- reads -------------------------------------------------------------------------------

    def task(self, id_: str) -> TaskRow | None:
        return self.tasks([id_]).get(id_)

    def tasks(self, ids: Collection[str]) -> dict[str, TaskRow]:
        return self.rows(TaskRow, ids)

    def initiative(self, id_: str) -> InitiativeRow | None:
        return self.rows(InitiativeRow, [id_]).get(id_)

    def rows[R: (TaskRow, InitiativeRow)](self, of: type[R], ids: Collection[str]) -> dict[str, R]:
        """Those of `ids` there are in one of the two tables, by their id."""
        sql = f"SELECT * FROM {TABLES[of]} WHERE id IN (SELECT value FROM json_each(?))"
        return {row.id: row for row in self.query(sql, (json.dumps(list(ids)),), row=of)}

    def either(self, ids: Collection[str]) -> dict[str, Row]:
        """The tasks and the initiatives there are of `ids`: an id is one artifact's."""
        return {**self.rows(TaskRow, ids), **self.rows(InitiativeRow, ids)}

    def initiatives(self, status: str | None = None) -> list[InitiativeRow]:
        """The initiatives, or those of one status, in the order they were made."""
        sql = "SELECT * FROM initiatives WHERE ifnull(status = ?, 1) ORDER BY id"
        return self.query(sql, (status,), row=InitiativeRow)

    def listed(self, wanted: Wanted, limit: int) -> tuple[list[ListedTask], int]:
        """At most `limit` of the tasks `wanted` keeps, what is left to do first, and how many it
        keeps: one statement, so both are of one moment. No subtask among `wanted.but` is
        counted."""
        where, values = wanted.where()
        subtasks = """SELECT count(*) FROM tasks s
            WHERE s.parent_id = t.id AND s.id NOT IN (SELECT value FROM json_each(?))"""
        but = json.dumps(list(wanted.but))
        rows = self.query(
            f"""SELECT {_OF}, ({subtasks}) AS subtasks,
                ({subtasks} AND s.status = 'done') AS subtasks_done,
                (SELECT count(*) FROM tasks t WHERE {where}) AS total
            FROM tasks t WHERE {where} {_ORDER} LIMIT ?""",
            (but, but, *values, *values, limit),
        )
        return [_listed(row) for row in rows], rows[0]["total"] if rows else 0

    def described(self, *, closed: bool, but: Collection[str]) -> list[tuple[str, str]]:
        """Every task that is left to do, or that is `closed`, and none of `but`: its id and its
        description, in the order of a list."""
        rows = self.query(
            f"""SELECT t.id, ifnull(t.description, '') AS said FROM tasks t
            WHERE (t.closed_at IS NOT NULL) = ? AND t.id NOT IN (SELECT value FROM json_each(?))
            {_ORDER}""",
            (closed, json.dumps(list(but))),
        )
        return [(row["id"], row["said"]) for row in rows]

    def count(self, wanted: Wanted) -> dict[str, int]:
        """How many of the tasks `wanted` keeps have each status."""
        where, values = wanted.where()
        rows = self.query(
            f"SELECT t.status, count(*) AS n FROM tasks t WHERE {where} GROUP BY t.status", values
        )
        return dict.fromkeys(STATUSES, 0) | {row["status"]: row["n"] for row in rows}

    def subtasks(self, parent: str) -> list[TaskRow]:
        """A task's subtasks, in the order they were made."""
        sql = f"SELECT {_OF} FROM tasks t WHERE t.parent_id = ? ORDER BY t.id"
        return self.query(sql, (parent,), row=TaskRow)

    def parts(self, parents: Collection[str]) -> list[tuple[str, str]]:
        """The subtasks of several tasks: each task's id and its subtask's."""
        rows = self.query(
            "SELECT parent_id, id FROM tasks WHERE parent_id IN (SELECT value FROM json_each(?)) "
            "ORDER BY id",
            (json.dumps(list(parents)),),
        )
        return [(row["parent_id"], row["id"]) for row in rows]

    def made_by(self, id_: str) -> TaskRow | None:
        """The task that made this one when it was done."""
        sql = f"SELECT {_OF} FROM tasks t WHERE t.next_id = ? ORDER BY t.id DESC LIMIT 1"
        return self.one(sql, (id_,), row=TaskRow)

    def ids(self, of: type = TaskRow) -> list[str]:
        return [row["id"] for row in self.query(f"SELECT id FROM {TABLES[of]} ORDER BY id")]

    def rules(self) -> dict[str, str]:
        """Each task's repeat rule, as it is kept."""
        sql = "SELECT id, repeat FROM tasks WHERE repeat IS NOT NULL ORDER BY id"
        return {row["id"]: row["repeat"] for row in self.query(sql)}

    # -- writes: each in its caller's transaction ----------------------------------------------

    def add(self, row: Row) -> None:
        values = asdict(row)
        marks = ", ".join("?" * len(values))
        self.execute(
            f"INSERT INTO {TABLES[type(row)]} ({_named(values)}) VALUES ({marks})",
            tuple(values.values()),
        )
        if self.journal is not None:
            self.journal.edits[row.id] = [0, row.edit]

    def change(self, row: Row, **changes: Any) -> bool:
        """Set `changes` (column: value) on what is `row` now; whether any is new."""
        new = {name: value for name, value in changes.items() if getattr(row, name) != value}
        if not new:
            return False
        if self.journal is not None:
            kept = self.journal.rows.setdefault(row.id, {})
            kept.update({name: [getattr(row, name), value] for name, value in new.items()})
            before, after = self.journal.edits.get(row.id, [row.edit, row.edit])
            self.journal.edits[row.id] = [before, after + 1]
        sets = ", ".join(f'"{column}" = ?' for column in new)
        self.execute(
            f"UPDATE {TABLES[type(row)]} SET {sets}, edit = edit + 1 WHERE id = ?",
            (*new.values(), row.id),
        )
        return True

    def rekey(self, of: type, id_: str, to: str) -> None:
        """Keep one under another id; a task's subtasks and the task before it follow."""
        self.execute(f"UPDATE {TABLES[of]} SET id = ? WHERE id = ?", (to, id_))

    def delete(self, ids: Collection[str]) -> None:
        for table in TABLES.values():
            sql = f"DELETE FROM {table} WHERE id IN (SELECT value FROM json_each(?))"
            self.execute(sql, (json.dumps(list(ids)),))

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
        """Keep what a change replaced, and drop the oldest past `CHANGES_KEPT`, of the owner's
        and of the modules' each."""
        self.execute(
            "INSERT INTO changes (run_id, operation, made_at, what) VALUES (?, ?, ?, ?)",
            (run_id, operation, at, json.dumps(asdict(what))),
        )
        theirs = int(operation == CREATE_FOR)
        self.execute(
            "DELETE FROM changes WHERE (operation = ?1) = ?2 AND run_id NOT IN "
            "(SELECT run_id FROM changes WHERE (operation = ?1) = ?2 "
            "ORDER BY run_id DESC LIMIT ?3)",  # ids are in time's order
            (CREATE_FOR, theirs, CHANGES_KEPT),
        )

    def forget_changes(self) -> bool:
        """Erase the owner's changes that can't be undone any more, as what they replaced is kept
        for nothing else; whether there were any. A change does it: a read writes nothing, and so
        waits for no writer."""
        sql = "DELETE FROM changes WHERE made_at <= ? AND operation != ? RETURNING run_id"
        return bool(self.execute(sql, (_undoable_after(), CREATE_FOR)))

    def kept_change(self, run_id: str) -> ChangeRow | None:
        """What the owner's run `run_id` replaced; None when it can't be undone any more, erased
        by now or not."""
        sql = "SELECT * FROM changes WHERE run_id = ? AND made_at > ? AND operation != ?"
        return self.one(sql, (run_id, _undoable_after(), CREATE_FOR), row=ChangeRow)

    def made_for(self, change: str) -> Journal | None:
        """The tasks that `work.create_for` made for another module's run `change`, in their
        order, each with what artifacts held on it then (`made`); None when it made none."""
        sql = "SELECT * FROM changes WHERE run_id = ? AND operation = ?"
        found = self.one(sql, (change, CREATE_FOR), row=ChangeRow)
        return None if found is None else found.journal

    def kept_changes(self) -> list[ChangeRow]:
        """The owner's that can still be undone, the newest first."""
        sql = "SELECT * FROM changes WHERE made_at > ? AND operation != ? ORDER BY run_id DESC"
        return self.query(sql, (_undoable_after(), CREATE_FOR), row=ChangeRow)

    def same_again(self, id_: str, edit: int, now: int) -> None:
        """An undo put one back as it was at `edit`, and that is its edit `now`: the change that
        left it so finds it as it left it, and can be undone next: the owner's, or the one of
        another module that made it."""
        for kept in self.query("SELECT * FROM changes", row=ChangeRow):
            what = kept.journal
            if id_ in what.edits and what.edits[id_][1] == edit:
                what.edits[id_][1] = now
                self._keep_again(kept.run_id, what)

    def keep_times(self, run_id: str, times: Mapping[str, list[str]]) -> None:
        """Keep with a change when the artifacts of what it changed were last changed, before it
        and by it: that is told once the change is made."""
        kept = self.kept_change(run_id)
        if kept is None:  # it changed nothing, or no owner made it
            return
        what = kept.journal
        for id_, (before, after) in times.items():
            had = what.at.get(id_)  # it got another title first
            what.at[id_] = [had[0] if had and had[1] == before else before, after]
        self._keep_again(run_id, what)

    def _keep_again(self, run_id: str, what: Journal) -> None:
        sql = "UPDATE changes SET what = ? WHERE run_id = ?"
        self.execute(sql, (json.dumps(asdict(what)), run_id))

    def drop_change(self, run_id: str) -> None:
        self.execute("DELETE FROM changes WHERE run_id = ?", (run_id,))
