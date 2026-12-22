"""`PipelineCatalog`: a level's saved pipelines, their revisions and the run index
(`catalogs/pipeline.sqlite`).

A pipeline is kept under its artifact's id. Its name and status are the artifact's and are
not repeated here, so a rename or an archive changes one catalog and the two never disagree.
Each revision is a document's canonical JSON and its sha256, numbered from 1 and never
changed (`keep` puts back what a hand changed); `latest` is the number of the one saved last.
What a listing needs of a revision stands in columns of its own, before the document, so a
listing reads no document: SQLite reads a row only as far as the last column asked for. The
run index has one row for each real run (never a dry run's)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from toft.core.ages import stamp
from toft.core.catalog import Catalog
from toft_pipeline.document import PipelineDocument, digest

DESCRIPTION_CHARS = 200  # of a description, in a listing; the document has all of it

# STRICT: SQLite otherwise keeps a text in an INTEGER column, or bytes in a TEXT one, and one
# such row, put there by hand, would break a listing of every pipeline
MIGRATIONS = (
    """
    CREATE TABLE pipelines (
        id TEXT PRIMARY KEY,
        latest INTEGER NOT NULL CHECK (latest > 0),
        created_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE revisions (
        pipeline_id TEXT NOT NULL REFERENCES pipelines (id),
        rev INTEGER NOT NULL CHECK (rev > 0),
        sha256 TEXT NOT NULL,
        saved_at TEXT NOT NULL,
        schema_version INTEGER NOT NULL CHECK (schema_version > 0),
        ops TEXT NOT NULL,
        description TEXT,
        document TEXT NOT NULL,
        PRIMARY KEY (pipeline_id, rev),
        UNIQUE (pipeline_id, sha256)
    ) STRICT;
    CREATE TABLE runs (
        run_id TEXT PRIMARY KEY,
        pipeline_id TEXT NOT NULL,
        rev INTEGER NOT NULL CHECK (rev > 0),
        status TEXT NOT NULL,
        started_at TEXT NOT NULL,
        finished_at TEXT NOT NULL,
        FOREIGN KEY (pipeline_id, rev) REFERENCES revisions (pipeline_id, rev)
    ) STRICT;
    CREATE INDEX runs_of_a_pipeline ON runs (pipeline_id, started_at, rev)
    """,
)


@dataclass(frozen=True, kw_only=True)
class RevisionRow:
    """A revision without its document: its number, the sha256 of its document's text, when it
    was saved, and what a listing says of it (the document's schema version, the ops its steps
    name, each once, and the start of its description)."""

    pipeline_id: str
    rev: int
    sha256: str
    saved_at: str
    schema_version: int
    ops: tuple[str, ...]
    description: str | None

    @classmethod
    def read(cls, *, ops: str, **columns: Any) -> RevisionRow:
        return cls(ops=tuple(ops.split()), **columns)


@dataclass(frozen=True, kw_only=True)
class RunRow:
    """One real run of a pipeline, as the run index keeps it: which revision ran, how it
    ended, and when. Run history has the rest, under `run_id`."""

    run_id: str
    pipeline_id: str
    rev: int
    status: str
    started_at: str
    finished_at: str


_COLUMNS = ("pipeline_id", "rev", "sha256", "saved_at", "schema_version", "ops", "description")
_REVISION = ", ".join(f"r.{name}" for name in _COLUMNS)


class PipelineCatalog(Catalog):
    NAME = "pipeline"
    MIGRATIONS = MIGRATIONS

    def keep(self, pipeline_id: str, document: PipelineDocument) -> tuple[RevisionRow, bool]:
        """The revision of pipeline `pipeline_id` that holds `document`, made when none does
        (the next number), and whether it was made. It is the latest from now on. The one
        change a revision ever sees is here: what was changed by hand in the row whose
        sha256 this document has is put back. Runs in the caller's transaction, so two saves
        at once take two numbers."""
        text = document.to_json()
        sha256 = digest(text.encode("utf-8"))
        held = self.one(
            "SELECT rev FROM revisions WHERE pipeline_id = ? AND sha256 = ?", (pipeline_id, sha256)
        )
        rev = held["rev"] if held is not None else self.last(pipeline_id) + 1
        now = stamp(datetime.now(UTC))
        self.execute(
            "INSERT INTO pipelines (id, latest, created_at) VALUES (?, ?, ?)"
            " ON CONFLICT (id) DO UPDATE SET latest = excluded.latest"
            " WHERE latest != excluded.latest",
            (pipeline_id, rev, now),
        )
        said = (document.schema_version, _ops(document), _start(document), text)
        if held is None:
            self.execute(
                "INSERT INTO revisions (pipeline_id, rev, sha256, saved_at, schema_version, ops,"
                " description, document) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (pipeline_id, rev, sha256, now, *said),
            )
        else:
            self.execute(
                "UPDATE revisions SET schema_version = ?, ops = ?, description = ?, document = ?"
                " WHERE pipeline_id = ? AND rev = ? AND NOT (schema_version IS ? AND ops IS ?"
                " AND description IS ? AND document IS ?)",
                (*said, pipeline_id, rev, *said),
            )
        kept = self.revision(pipeline_id, rev)
        assert kept is not None  # it was just written, or found
        return kept, held is None

    def last(self, pipeline_id: str) -> int:
        """The highest number a revision of the pipeline has had, as far as its latest, its
        revisions and its runs tell; 0 when it never had one. The next is one more, so a
        number whose row was lost never comes to mean another document."""
        found = self.one(
            "SELECT max("
            "(SELECT coalesce(max(latest), 0) FROM pipelines WHERE id = ?),"
            "(SELECT coalesce(max(rev), 0) FROM revisions WHERE pipeline_id = ?),"
            "(SELECT coalesce(max(rev), 0) FROM runs WHERE pipeline_id = ?)) AS last",
            (pipeline_id,) * 3,
        )
        return 0 if found is None else found["last"]

    def latest(self, pipeline_id: str) -> int | None:
        """The number of the revision saved last, or None for no such pipeline."""
        found = self.one("SELECT latest FROM pipelines WHERE id = ?", (pipeline_id,))
        return None if found is None else found["latest"]

    def every_latest(self) -> dict[str, tuple[int, RevisionRow | None]]:
        """Each pipeline's latest number and revision, by the pipeline's id; None for a
        revision that is gone."""
        rows = self.query(
            f"SELECT p.id, p.latest, {_REVISION} FROM pipelines p LEFT JOIN revisions r"
            " ON r.pipeline_id = p.id AND r.rev = p.latest"
        )
        found: dict[str, tuple[int, RevisionRow | None]] = {}
        for row in rows:
            id_, latest = row.pop("id"), row.pop("latest")
            gone = row["pipeline_id"] is None
            found[id_] = (latest, None if gone else RevisionRow.read(**row))
        return found

    def numbers(self, pipeline_id: str) -> list[int]:
        """The numbers of a pipeline's revisions, the first first."""
        rows = self.query(
            "SELECT rev FROM revisions WHERE pipeline_id = ? ORDER BY rev", (pipeline_id,)
        )
        return [r["rev"] for r in rows]

    def revisions(self, pipeline_id: str, limit: int) -> list[RevisionRow]:
        """A pipeline's revisions, the newest first, up to `limit`."""
        return self._revisions("r.pipeline_id = ? ORDER BY r.rev DESC LIMIT ?", pipeline_id, limit)

    def revision(self, pipeline_id: str, rev: int) -> RevisionRow | None:
        """Revision `rev`, or None when there is none (nor could be: SQLite's numbers end)."""
        if not 0 < rev < 2**63:
            return None
        found = self._revisions("r.pipeline_id = ? AND r.rev = ?", pipeline_id, rev)
        return found[0] if found else None

    def _revisions(self, where: str, *args: Any) -> list[RevisionRow]:
        return self.query(
            f"SELECT {_REVISION} FROM revisions r WHERE {where}", args, row=RevisionRow.read
        )

    def document(self, row: RevisionRow) -> bytes:
        """The document of `row` exactly as it is stored: the bytes its sha256 is of."""
        found = self.one(
            "SELECT CAST(document AS BLOB) AS document FROM revisions"
            " WHERE pipeline_id = ? AND rev = ?",
            (row.pipeline_id, row.rev),
        )
        return b"" if found is None else found["document"]

    # -- the run index -----------------------------------------------------------------------

    def add_run(self, run: RunRow) -> None:
        """Keep one real run; the same run again changes nothing, so it is recorded once."""
        self.execute(
            "INSERT INTO runs (run_id, pipeline_id, rev, status, started_at, finished_at)"
            " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (run_id) DO NOTHING",
            (run.run_id, run.pipeline_id, run.rev, run.status, run.started_at, run.finished_at),
        )

    def runs(self, pipeline_id: str, limit: int) -> Sequence[RunRow]:
        """A pipeline's runs, the newest first, up to `limit`."""
        return self.query(
            "SELECT run_id, pipeline_id, rev, status, started_at, finished_at FROM runs"
            " WHERE pipeline_id = ? ORDER BY started_at DESC, run_id DESC LIMIT ?",
            (pipeline_id, limit),
            row=RunRow,
        )


def _ops(document: PipelineDocument) -> str:
    """The ops the document's steps name, each once, with a space between (no op has one)."""
    return " ".join(sorted({step.op for step in document.steps}))


def _start(document: PipelineDocument) -> str | None:
    text = document.description
    if text is None or len(text) <= DESCRIPTION_CHARS:
        return text
    return text[: DESCRIPTION_CHARS - 1] + "…"
