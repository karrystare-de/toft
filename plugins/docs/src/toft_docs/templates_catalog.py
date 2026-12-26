"""What the docs catalog keeps of a level's own templates (`toft_docs.own_templates`), and of what
else the owner says beside a text:

- `template_versions`: every text a template of the level had, with its own fields, numbered a
  template's name, on over a time in which the built-in one was used. Which one is used says the
  artifact, which is active then; none is ever changed or deleted.
- `own_fields`: what a document has of its kind's own fields, by kind: one that becomes another kind
  has them again as it comes back.
- `still_right`: when the owner last said of an artifact, of any type, that it is still right
  (`toft_docs.reviewing`).
- `kept_changes`: what Undo takes back of these, for an hour, each as `was` and `became`."""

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
    it, of the artifact `artifact_id`."""

    run_id: str
    operation: str
    artifact_id: str
    was: Any
    became: Any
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

    # -- writes: each in its caller's transaction ----------------------------------------------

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

    def changes_since(self, after: str) -> list[KeptChange]:
        sql = "SELECT * FROM kept_changes WHERE made_at > ?"
        return self.query(sql, (after,), row=_change)

    def keep_change(self, one: KeptChange) -> None:
        self.execute(
            "INSERT INTO kept_changes (run_id, operation, artifact_id, was, became, made_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (one.run_id, one.operation, one.artifact_id, json.dumps(one.was),
             json.dumps(one.became), one.made_at),
        )  # fmt: skip

    def drop_kept_change(self, run_id: str) -> None:
        self.execute("DELETE FROM kept_changes WHERE run_id = ?", (run_id,))

    def forget_kept_changes(self, before: str) -> None:
        """Forget those of `before` and earlier: nothing takes them back any more."""
        self.execute("DELETE FROM kept_changes WHERE made_at <= ?", (before,))
