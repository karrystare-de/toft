"""What the docs catalog keeps of the projects that are started from designs (`toft_docs.starts`):
per start the run that asked for it, how far it is, what was asked for (`Plan`) and what was made of
it (`Made`), each part known by its id. A start is

- `making` until all of it is made. One at a time per design: a second one is refused;
- `made` then, for as long as Undo can take it back;
- `back` while it is being taken back, as it failed;
- `undoing` while it is being taken back as the owner asked for it.

`held_by` is the run that is at it, in the process `pid` that started at `process`, and `held_at`
when it last did something. Once that is over, another run may take the start over: the first finds
that out before its next step."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

from toft.core.catalog import Catalog

MIGRATION = """
    CREATE TABLE starts (
        run_id TEXT NOT NULL PRIMARY KEY,
        document_id TEXT NOT NULL REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        state TEXT NOT NULL CHECK (state IN ('making', 'made', 'back', 'undoing')),
        held_by TEXT NOT NULL,
        held_at TEXT NOT NULL,
        pid INTEGER NOT NULL,
        process TEXT NOT NULL,
        plan TEXT NOT NULL CHECK (json_valid(plan)),
        made TEXT NOT NULL CHECK (json_valid(made))
    ) STRICT, WITHOUT ROWID;
    CREATE UNIQUE INDEX starts_open ON starts (document_id) WHERE state != 'made';
    """


@dataclass(frozen=True, kw_only=True)
class Plan:
    """What a start is to make: the project's name and kind, and its id, chosen before it is there;
    a task for each of `tasks` (the line of the question, its title and its description); the
    initiatives all of these belong to, as the design does; which of personal's things its context
    package has (`bring`); and, when it `moves` the design, from which stage."""

    name: str
    kind: str
    project_id: str
    tasks: tuple[Mapping[str, Any], ...] = ()
    initiatives: tuple[str, ...] = ()
    bring: tuple[str, ...] = ()
    stage_was: str | None = None
    moves: bool = False


@dataclass(frozen=True, kw_only=True)
class Made:
    """What is made of it, written down as it is: a part that is not here may be there all the same,
    when the start was killed in between, and asking for it again finds that out."""

    project: bool = False
    link: bool = False
    # "asked" before the design is moved, and then "moved"; "kept" when its owner moved it since
    stage: str = ""
    task_ids: tuple[str, ...] | None = None
    package: bool = False
    trashed: bool = False  # the project, as the start is taken back


@dataclass(frozen=True, kw_only=True)
class StartRow:
    run_id: str
    document_id: str
    state: str
    held_by: str
    held_at: str
    pid: int
    process: str
    plan: Plan
    made: Made = Made()

    @property
    def is_back(self) -> bool:
        """Whether it is being taken back."""
        return self.state in ("back", "undoing")


def _start(row: Mapping[str, Any]) -> StartRow:
    plan, made = json.loads(row["plan"]), json.loads(row["made"])
    lists = {name: tuple(plan[name]) for name in ("tasks", "initiatives", "bring")}
    ids = made["task_ids"]
    return StartRow(
        **{
            **row,
            "plan": Plan(**{**plan, **lists}),
            "made": Made(**{**made, "task_ids": None if ids is None else tuple(ids)}),
        }
    )


class StartsTable(Catalog):
    """The part of `DocsCatalog` that has them."""

    def start(self, run_id: str) -> StartRow | None:
        return self._starts("run_id = ?", run_id).get(run_id)

    def open_start(self, id_: str) -> StartRow | None:
        """The start from the design `id_` that is not at its end."""
        return next(iter(self._starts("document_id = ? AND state != 'made'", id_).values()), None)

    def starts(self) -> list[StartRow]:
        return list(self._starts("true").values())

    def open_starts(self) -> list[StartRow]:
        return list(self._starts("state != 'made'").values())

    def _starts(self, where: str, *args: Any) -> dict[str, StartRow]:
        found = self.query(f"SELECT * FROM starts WHERE {where} ORDER BY run_id", args)
        return {row["run_id"]: _start(row) for row in found}

    # -- writes: each in its caller's transaction ----------------------------------------------

    def begin_start(self, row: StartRow) -> None:
        self.execute(
            "INSERT INTO starts (run_id, document_id, state, held_by, held_at, pid, process, "
            "plan, made) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row.run_id, row.document_id, row.state, row.held_by, row.held_at, row.pid,
             row.process, json.dumps(asdict(row.plan)), json.dumps(asdict(row.made))),
        )  # fmt: skip

    def take_over_start(self, row: StartRow, by: StartRow) -> bool:
        """Let the run and the process of `by` hold it from now on, unless another one than `row`
        says does by now."""
        sql = """UPDATE starts SET held_by = ?, held_at = ?, pid = ?, process = ?
            WHERE run_id = ? AND held_by = ? RETURNING run_id"""
        args = (by.held_by, by.held_at, by.pid, by.process, row.run_id, row.held_by)
        return bool(self.execute(sql, args))

    def hold_start(self, row: StartRow) -> bool:
        """Say how far it is. False: the run that `row` says holds it does no more."""
        sql = """UPDATE starts SET state = ?, held_at = ?, made = ? WHERE run_id = ?
            AND held_by = ? RETURNING run_id"""
        made = json.dumps(asdict(row.made))
        return bool(self.execute(sql, (row.state, row.held_at, made, row.run_id, row.held_by)))

    def forget_start(self, run_id: str) -> None:
        self.execute("DELETE FROM starts WHERE run_id = ?", (run_id,))

    def forget_starts_made(self, before: str) -> bool:
        """Erase those that were made by `before`, as they are kept for Undo alone, with the
        questions they made tasks of; whether there were any."""
        sql = "DELETE FROM starts WHERE state = 'made' AND held_at <= ? RETURNING run_id"
        return bool(self.execute(sql, (before,)))
