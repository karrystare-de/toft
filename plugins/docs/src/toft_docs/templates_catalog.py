"""What the docs catalog keeps of a level's own templates (`toft_docs.own_templates`), and of what
else the owner says beside a text:

- `template_versions`: every text a template of the level had, with its own fields, numbered a
  template's name, on over a time in which the built-in one was used. Which one is used says the
  artifact, which is active then; none is ever changed or deleted.
- `own_fields`: what a document has of its kind's own fields, by kind: one that becomes another kind
  has them again as it comes back.
- `still_right`: when the owner last said of an artifact, of any type, that it is still right
  (`toft_docs.reviewing`).
- `question_ticks`: which open question a run ticked in a document's text, or unticked again, and at
  which of its edits: for Undo, and for a text that was typed before it (`toft_docs.meanwhile`).
- `kept_changes`: what Undo takes back of these, for an hour, each as `was` and `became`. `came`
  says which of two came last, here and in `design_changes`: the ids of their runs and their times
  are the clock's, which may be put back, and two processes may have it at one millisecond."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.catalog import Catalog

MIGRATION = """
    CREATE TABLE template_versions (
        template TEXT NOT NULL,
        version INTEGER NOT NULL CHECK (version > 0),
        artifact_id TEXT NOT NULL,
        saved_at TEXT NOT NULL,
        fields TEXT NOT NULL CHECK (json_valid(fields)),
        bytes INTEGER NOT NULL CHECK (bytes >= 0),
        text TEXT NOT NULL,
        PRIMARY KEY (template, version)
    ) STRICT;
    CREATE INDEX template_versions_of ON template_versions (artifact_id, version);
    CREATE TABLE own_fields (
        document_id TEXT NOT NULL REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        kind TEXT NOT NULL,
        name TEXT NOT NULL,
        value TEXT NOT NULL,
        PRIMARY KEY (document_id, kind, name)
    ) STRICT, WITHOUT ROWID;
    CREATE TABLE still_right (
        artifact_id TEXT NOT NULL PRIMARY KEY,
        said_at TEXT NOT NULL
    ) STRICT, WITHOUT ROWID;
    CREATE TABLE question_ticks (
        run_id TEXT NOT NULL PRIMARY KEY,
        document_id TEXT NOT NULL REFERENCES documents (id) ON UPDATE CASCADE ON DELETE CASCADE,
        edit INTEGER NOT NULL,
        undoes TEXT,
        question TEXT NOT NULL,
        made_at TEXT NOT NULL
    ) STRICT, WITHOUT ROWID;
    CREATE INDEX question_ticks_of ON question_ticks (document_id, edit);
    CREATE TABLE kept_changes (
        run_id TEXT NOT NULL PRIMARY KEY,
        operation TEXT NOT NULL,
        artifact_id TEXT NOT NULL,
        was TEXT NOT NULL CHECK (json_valid(was)),
        became TEXT NOT NULL CHECK (json_valid(became)),
        made_at TEXT NOT NULL
    ) STRICT, WITHOUT ROWID;
    ALTER TABLE designs ADD COLUMN template_version INTEGER CHECK (template_version > 0);
    """

# 0 in a row that an older toft kept: which of those came last, nothing says
KEPT_IN_ORDER = """
    ALTER TABLE design_changes ADD COLUMN came INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE kept_changes ADD COLUMN came INTEGER NOT NULL DEFAULT 0
    """


def next_of(table: str) -> str:
    """The `came` of a new row of `table`, as SQL: above that of every row there is."""
    return f"(SELECT ifnull(max(came), 0) + 1 FROM {table})"


@dataclass(frozen=True, kw_only=True)
class TemplateRow:
    """A version of a template of the level's own. `fields`: those it has of its own, each as
    `KindField.line` gives it."""

    template: str
    version: int
    artifact_id: str
    saved_at: str
    fields: tuple[Mapping[str, Any], ...]
    bytes: int
    text: str


@dataclass(frozen=True, kw_only=True)
class KeptChange:
    """What a run changed that is no text: what it was and what it became, as the operation reads
    it, of the artifact `artifact_id`. `came`: the catalog's number for it, which a later one has
    above it; `keep_change` gives it."""

    run_id: str
    operation: str
    artifact_id: str
    was: Any
    became: Any
    made_at: str
    came: int = 0


@dataclass(frozen=True, kw_only=True)
class TickRow:
    """That a run ticked an open question of a document, at its `edit`; or, when it `undoes` such
    a run, unticked it. `question` is which one (`checklist.tick_all`), with no word of it."""

    run_id: str
    document_id: str
    edit: int
    undoes: str | None
    question: str
    made_at: str


def _template(*, fields: str, **columns: Any) -> TemplateRow:
    return TemplateRow(fields=tuple(json.loads(fields)), **columns)


def _change(*, was: str, became: str, **columns: Any) -> KeptChange:
    return KeptChange(was=json.loads(was), became=json.loads(became), **columns)


class TemplatesTable(Catalog):
    """The part of `DocsCatalog` that has them."""

    def own_templates(self) -> dict[str, TemplateRow]:
        """The last version of each template there was, by its artifact's id."""
        sql = """SELECT * FROM template_versions t WHERE version =
            (SELECT max(version) FROM template_versions WHERE artifact_id = t.artifact_id)"""
        return {row.artifact_id: row for row in self.query(sql, row=_template)}

    def template_version(self, template: str, version: int) -> TemplateRow | None:
        if not 0 < version < 2**63:  # where SQLite's numbers end
            return None
        sql = "SELECT * FROM template_versions WHERE template = ? AND version = ?"
        return self.one(sql, (template, version), row=_template)

    def template_versions(self, template: str, limit: int) -> list[TemplateRow]:
        """The newest first."""
        sql = "SELECT * FROM template_versions WHERE template = ? ORDER BY version DESC LIMIT ?"
        return self.query(sql, (template, limit), row=_template)

    def last_template(self, template: str) -> int:
        """The number of its last version; 0 when the level never had one of its own."""
        sql = "SELECT max(version) AS last FROM template_versions WHERE template = ?"
        row = self.one(sql, (template,))
        return 0 if row is None or row["last"] is None else int(row["last"])

    def own_fields(self, id_: str, kind: str) -> dict[str, str]:
        """What a document has of its kind's own fields."""
        sql = "SELECT name, value FROM own_fields WHERE document_id = ? AND kind = ? ORDER BY name"
        return {row["name"]: row["value"] for row in self.query(sql, (id_, kind))}

    def said_still_right(self) -> dict[str, str]:
        """When each artifact was last said to be still right, by its id."""
        return {r["artifact_id"]: r["said_at"] for r in self.query("SELECT * FROM still_right")}

    def ticks_since(self, id_: str, edit: int) -> list[TickRow]:
        """The questions that were ticked in a document, and unticked by an Undo, after its edit
        `edit`, in order."""
        sql = "SELECT * FROM question_ticks WHERE document_id = ? AND edit > ? ORDER BY edit"
        return self.query(sql, (id_, edit), row=TickRow)

    def ticks_to_undo(self, after: str) -> list[TickRow]:
        """Those since `after` that are not undone."""
        sql = """SELECT * FROM question_ticks t WHERE undoes IS NULL AND made_at > ?
            AND NOT EXISTS (SELECT 1 FROM question_ticks u WHERE u.undoes = t.run_id)"""
        return self.query(sql, (after,), row=TickRow)

    # -- writes: each in its caller's transaction ----------------------------------------------

    def say_still_right(self, id_: str, at: str | None) -> None:
        """Keep that it was said of an artifact `at` that time; None: never, for all that is
        known."""
        self.execute("DELETE FROM still_right WHERE artifact_id = ?", (id_,))
        if at is not None:
            sql = "INSERT INTO still_right (artifact_id, said_at) VALUES (?, ?)"
            self.execute(sql, (id_, at))

    def keep_tick(self, row: TickRow) -> None:
        self.execute(
            "INSERT INTO question_ticks (run_id, document_id, edit, undoes, question, made_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (row.run_id, row.document_id, row.edit, row.undoes, row.question, row.made_at),
        )

    def forget_ticks(self, before: str) -> None:
        """Forget those of `before` and earlier: no text that was typed before one comes yet."""
        self.execute("DELETE FROM question_ticks WHERE made_at <= ?", (before,))

    def add_template(self, row: TemplateRow) -> None:
        self.execute(
            "INSERT INTO template_versions (template, version, artifact_id, saved_at, fields, "
            "bytes, text) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (row.template, row.version, row.artifact_id, row.saved_at,
             json.dumps([dict(one) for one in row.fields]), row.bytes, row.text),
        )  # fmt: skip

    def set_own_fields(self, id_: str, kind: str, values: Mapping[str, str]) -> None:
        """Set these, each to its value; an empty one is not set from then on."""
        for name, value in values.items():
            if not value:
                self.execute(
                    "DELETE FROM own_fields WHERE document_id = ? AND kind = ? AND name = ?",
                    (id_, kind, name),
                )
                continue
            self.execute(
                "INSERT INTO own_fields (document_id, kind, name, value) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (document_id, kind, name) DO UPDATE SET value = excluded.value",
                (id_, kind, name, value),
            )

    # -- what Undo takes back ------------------------------------------------------------------

    def kept_change(self, run_id: str, after: str) -> KeptChange | None:
        """What a run changed; None when it did so by then."""
        sql = "SELECT * FROM kept_changes WHERE run_id = ? AND made_at > ?"
        return self.one(sql, (run_id, after), row=_change)

    def made_again(self, one: KeptChange) -> bool:
        """Whether a later run that is not undone made the same of it: then it is as `one` left it,
        and still changed since. What is compared may be a time, which two changes of one
        millisecond share."""
        its = {"artifact_id": one.artifact_id, "operation": one.operation,
               "became": json.dumps(one.became)}  # fmt: skip
        return self.is_after("kept_changes", one.came, its)

    def is_after(self, table: str, came: int, its: Mapping[str, Any]) -> bool:
        """Whether `table` has a row that came after the one with this `came`, with `its` values
        (column: value)."""
        same = " AND ".join(f"{column} IS ?" for column in its)
        sql = f"SELECT 1 FROM {table} WHERE {same} AND came > ?"
        return self.one(sql, (*its.values(), came)) is not None

    def changes_since(self, after: str) -> list[KeptChange]:
        sql = "SELECT * FROM kept_changes WHERE made_at > ?"
        return self.query(sql, (after,), row=_change)

    def keep_change(self, one: KeptChange) -> None:
        self.execute(
            "INSERT INTO kept_changes (run_id, operation, artifact_id, was, became, made_at, came) "
            f"VALUES (?, ?, ?, ?, ?, ?, {next_of('kept_changes')})",
            (one.run_id, one.operation, one.artifact_id, json.dumps(one.was),
             json.dumps(one.became), one.made_at),
        )  # fmt: skip

    def became(self, run_id: str, now: Any) -> None:
        """Say anew what a kept change became, as its end is there."""
        self.execute("UPDATE kept_changes SET became = ? WHERE run_id = ?",
                     (json.dumps(now), run_id))  # fmt: skip

    def drop_kept_change(self, run_id: str) -> None:
        self.execute("DELETE FROM kept_changes WHERE run_id = ?", (run_id,))

    def forget_kept_changes(self, before: str) -> None:
        """Forget those of `before` and earlier: nothing takes them back any more."""
        self.execute("DELETE FROM kept_changes WHERE made_at <= ?", (before,))
