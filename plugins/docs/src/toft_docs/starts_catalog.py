"""What the docs catalog keeps of the projects that are started from designs (`toft_docs.starts`):
per start the run that asked for it, how far it is, and what it makes. A start is

- `making` until all of it is made. One at a time per design: a second one is refused;
- `made` then, for as long as Undo can take it back;
- `back` while it is being taken back, as it failed;
- `undoing` while it is being taken back as the owner asked for it, which can turn out to come too
  late: then it is `made` again.

`held_by` is the run that is at it, and `held_at` when it last did something. One that did nothing
for a minute was killed, and another run may take it over: the first finds that out before its next
step."""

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
        begun_at TEXT NOT NULL,
        held_by TEXT NOT NULL,
        held_at TEXT NOT NULL,
        what TEXT NOT NULL CHECK (json_valid(what))
    ) STRICT, WITHOUT ROWID;
    CREATE UNIQUE INDEX starts_open ON starts (document_id) WHERE state != 'made';
    """


@dataclass(frozen=True, kw_only=True)
class Plan:
    """What a start makes: the project's name and kind, a task for each of `tasks` (the line of the
    question, its title and its description), the initiatives all of these belong to as the design
    does, and, when it `moves` the design, from which stage. `project_id` once the project is
    there."""

    name: str
    kind: str
    tasks: tuple[Mapping[str, Any], ...] = ()
    initiatives: tuple[str, ...] = ()
    stage_was: str | None = None
    moves: bool = False
    project_id: str | None = None


@dataclass(frozen=True, kw_only=True)
class StartRow:
    run_id: str
    document_id: str
    state: str
    begun_at: str
    held_by: str
    held_at: str
    plan: Plan


def _start(row: Mapping[str, Any]) -> StartRow:
    kept = {name: value for name, value in row.items() if name != "what"}
    what = json.loads(row["what"])
    lists = {name: tuple(what[name]) for name in ("tasks", "initiatives")}
    return StartRow(plan=Plan(**{**what, **lists}), **kept)


class StartsTable(Catalog):
    """The part of `DocsCatalog` that has them."""

    def start(self, run_id: str) -> StartRow | None:
        return self._starts("run_id = ?", run_id).get(run_id)

    def open_start(self, id_: str) -> StartRow | None:
        """The start from the design `id_` that is not at its end."""
        return next(iter(self._starts("document_id = ? AND state != 'made'", id_).values()), None)

    def open_starts(self) -> list[StartRow]:
        return list(self._starts("state != 'made'").values())

    def _starts(self, where: str, *args: Any) -> dict[str, StartRow]:
        found = self.query(f"SELECT * FROM starts WHERE {where} ORDER BY run_id", args)
        return {row["run_id"]: _start(row) for row in found}

    # -- writes: each in its caller's transaction ----------------------------------------------

    def begin_start(self, run_id: str, id_: str, at: str, plan: Plan) -> None:
        self.execute(
            "INSERT INTO starts (run_id, document_id, state, begun_at, held_by, held_at, what) "
            "VALUES (?, ?, 'making', ?, ?, ?, ?)",
            (run_id, id_, at, run_id, at, json.dumps(asdict(plan))),
        )

    def take_over_start(self, run_id: str, was: str, by: str, at: str) -> bool:
        """Let the run `by` hold it from now on, unless another one than `was` does by now."""
        sql = """UPDATE starts SET held_by = ?, held_at = ? WHERE run_id = ? AND held_by = ?
            RETURNING run_id"""
        return bool(self.execute(sql, (by, at, run_id, was)))

    def hold_start(self, run_id: str, by: str, at: str, state: str, plan: Plan) -> bool:
        """Say how far it is. False: the run `by` holds it no more."""
        sql = """UPDATE starts SET state = ?, held_at = ?, what = ? WHERE run_id = ?
            AND held_by = ? RETURNING run_id"""
        return bool(self.execute(sql, (state, at, json.dumps(asdict(plan)), run_id, by)))

    def forget_start(self, run_id: str) -> None:
        self.execute("DELETE FROM starts WHERE run_id = ?", (run_id,))

    def forget_starts_made(self, before: str) -> bool:
        """Erase those that were made by `before`, as they are kept for Undo alone, with the
        questions they made tasks of; whether there were any."""
        sql = "DELETE FROM starts WHERE state = 'made' AND held_at <= ? RETURNING run_id"
        return bool(self.execute(sql, (before,)))
