"""`PipelineCatalog`: a level's saved pipelines, their revisions and the run index
(`catalogs/pipeline.sqlite`).

A pipeline is kept under its artifact's id. Its name and status are the artifact's and are
not repeated here, so a rename or an archive changes one catalog and the two never disagree.
Each revision is a document's canonical JSON and its sha256, numbered from 1 and never
changed (`keep` puts back what a hand changed); `latest` is the number of the one saved last.
What a listing needs of a revision stands in columns of its own, before the document, so a
listing reads no document: SQLite reads a row only as far as the last column asked for.

The run index has one row for each real run, never a dry run's. The row is made as the run is
planned (`start_run`), and the run says in it what each step did as it ends (`run_went_on`), so a
run that is going, or whose process was killed, shows how far it came; `end_run` writes how it
ended, once. It holds ids, names, numbers and a run's error, and no row, no variable's value and no
rule's own text."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Self

from toft.core.ages import stamp
from toft.core.catalog import Catalog
from toft.core.errors import HandlerError
from toft.core.level_copy import caught_running
from toft.dispatch.named import RevNumbers, next_rev
from toft_pipeline.document import PipelineDocument, Step, digest, stored_steps

DESCRIPTION_CHARS = 200  # of a description, in a listing; the document has all of it
RUNNING = "running"  # the status of a run that has not ended
ENDED_WELL = "success"  # of one whose every step did its work
INTERRUPTED = "interrupted"  # of one that was cut short, as run history shows it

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
    # a run is there from its start, with what its steps did (ticket 85): SQLite can't let
    # `finished_at` be null in the table that is there
    """
    CREATE TABLE runs_from_their_start (
        run_id TEXT PRIMARY KEY,
        pipeline_id TEXT NOT NULL,
        rev INTEGER NOT NULL CHECK (rev > 0),
        status TEXT NOT NULL,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        steps TEXT NOT NULL DEFAULT '[]',
        writes TEXT NOT NULL DEFAULT '[]',
        error TEXT,
        FOREIGN KEY (pipeline_id, rev) REFERENCES revisions (pipeline_id, rev)
    ) STRICT;
    INSERT INTO runs_from_their_start
        (run_id, pipeline_id, rev, status, started_at, finished_at)
        SELECT run_id, pipeline_id, rev, status, started_at, finished_at FROM runs;
    DROP TABLE runs;
    ALTER TABLE runs_from_their_start RENAME TO runs;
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
    """One real run of a pipeline, as the run index keeps it: which revision ran, when, how it
    ended (None: it has not), what each of its steps did so far, what they wrote, and the error
    that ended it. Run history has the rest, under `run_id`."""

    run_id: str
    pipeline_id: str
    rev: int
    status: str
    started_at: str
    finished_at: str | None
    steps: tuple[Mapping[str, Any], ...] = ()
    writes: tuple[Mapping[str, Any], ...] = ()
    error: Mapping[str, Any] | None = None

    @classmethod
    def read(cls, *, steps: str, writes: str, error: str | None, **columns: Any) -> RunRow:
        ended_by = _records(f"[{error}]") if error is not None else ()
        return cls(
            steps=_records(steps),
            writes=_records(writes),
            error=ended_by[0] if ended_by else None,
            **columns,
        )


@dataclass(frozen=True, kw_only=True)
class LastRun:
    """One of a pipeline's newest runs, as a listing says it."""

    run_id: str
    status: str
    started_at: str
    finished_at: str | None


_COLUMNS = ("pipeline_id", "rev", "sha256", "saved_at", "schema_version", "ops", "description")
_REVISION = ", ".join(f"r.{name}" for name in _COLUMNS)
_RUN = "run_id, pipeline_id, rev, status, started_at, finished_at, steps, writes, error"
_NUMBERS = (
    RevNumbers("pipelines", "id", "latest"),
    RevNumbers("revisions", "pipeline_id", "rev"),
    RevNumbers("runs", "pipeline_id", "rev"),
)


class PipelineCatalog(Catalog):
    NAME = "pipeline"
    MIGRATIONS = MIGRATIONS

    def carry_over(self, today: Self | None) -> None:
        """A run the backup caught running is ended as cut short, as run history ends its own
        row of it. None of today's is taken: no job runs while a level is restored."""
        why = caught_running()
        error = {"code": why.code, "message": why.message, "hint": why.hint}
        for run in self._runs("finished_at IS NULL"):
            self.end_run(run.run_id, INTERRUPTED, error)

    def keep(self, pipeline_id: str, document: PipelineDocument) -> tuple[RevisionRow, bool]:
        """The revision of pipeline `pipeline_id` that holds `document`, made when none does
        (the next number), and whether it was made. It is the latest from now on. The one
        change a revision ever sees is here: what was changed by hand in the row whose
        sha256 this document has is put back. Runs in the caller's transaction, so two saves
        at once take two numbers."""
        text = document.to_json()
        sha256 = digest(text.encode("utf-8"))
        held = self.holding(pipeline_id, sha256)
        rev = held if held is not None else self.next_rev(pipeline_id)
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

    def holding(self, pipeline_id: str, sha256: str) -> int | None:
        """The number of the revision with the document of this sha256, if there is one."""
        found = self.one(
            "SELECT rev FROM revisions WHERE pipeline_id = ? AND sha256 = ?", (pipeline_id, sha256)
        )
        return None if found is None else found["rev"]

    def next_rev(self, pipeline_id: str) -> int:
        """The number a new revision of the pipeline takes, as far as its latest, its revisions
        and its runs tell; 1 when it never had one."""
        return next_rev(self, pipeline_id, _NUMBERS)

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

    def steps(self, row: RevisionRow | None) -> tuple[Step, ...] | None:
        """The steps of a revision; None of one that is gone or can't be read, or that is not the
        text that was saved."""
        stored = b"" if row is None else self.document(row)
        if row is None or digest(stored) != row.sha256:
            return None
        try:
            return stored_steps(stored.decode("utf-8"))
        except (HandlerError, UnicodeDecodeError):
            return None

    # -- the run index -----------------------------------------------------------------------

    def start_run(self, run_id: str, pipeline_id: str, rev: int) -> None:
        """Keep a real run that begins now; the same run again changes nothing."""
        self.execute(
            "INSERT INTO runs (run_id, pipeline_id, rev, status, started_at)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT (run_id) DO NOTHING",
            (run_id, pipeline_id, rev, RUNNING, stamp(datetime.now(UTC))),
        )

    def run_went_on(
        self, run_id: str, steps: Sequence[Mapping[str, Any]], writes: Sequence[Mapping[str, Any]]
    ) -> bool:
        """What a run's steps have done so far, all of them: whether there is such a run, and it
        has not ended. One that has ended takes them too when it has none: who was first to tell
        of a job's end may have known only that it was over."""
        found = self.execute(
            "UPDATE runs SET steps = ?, writes = ? WHERE run_id = ? AND (finished_at IS NULL"
            " OR (steps = '[]' AND writes = '[]')) RETURNING run_id",
            (_json(steps), _json(writes), run_id),
        )
        return bool(found)

    def end_run(self, run_id: str, status: str, error: Mapping[str, Any] | None = None) -> bool:
        """Say how a run ended, once: whether there was such a run, and it had not."""
        ended = self.execute(
            "UPDATE runs SET status = ?, finished_at = ?, error = ?"
            " WHERE run_id = ? AND finished_at IS NULL RETURNING run_id",
            (status, stamp(datetime.now(UTC)), None if error is None else _json(error), run_id),
        )
        return bool(ended)

    def run(self, run_id: str) -> RunRow | None:
        found = self._runs("run_id = ?", run_id)
        return found[0] if found else None

    def runs(self, pipeline_id: str, limit: int) -> Sequence[RunRow]:
        """A pipeline's runs, the one that came last first, up to `limit`."""
        return self._runs("pipeline_id = ? ORDER BY rowid DESC LIMIT ?", pipeline_id, limit)

    def _runs(self, where: str, *args: Any) -> list[RunRow]:
        return self.query(
            f"SELECT {_RUN} FROM runs WHERE {where}",
            args,
            row=RunRow.read,
        )

    def revisions_run(self, arg: str) -> list[RevisionRow]:
        """The revisions that ever ran, of those whose document has the word `arg` between quotes,
        as it names an argument: whether a step has that one, the document says."""
        return self._revisions(
            "instr(r.document, ?) AND EXISTS (SELECT 1 FROM runs"
            " WHERE pipeline_id = r.pipeline_id AND rev = r.rev)",
            f'"{arg}"',
        )

    def runs_with(
        self, pipeline_id: str, rev: int, record: str, *, since: str, limit: int
    ) -> tuple[int, list[tuple[int, RunRow]]]:
        """Of a revision's runs, those with a step whose record begins so: how many began `since`
        then, and the newest up to `limit`, each with its row's number, which says who came last."""
        these = "pipeline_id = ? AND rev = ?"
        count = self.one(
            f"SELECT count(*) AS n FROM runs WHERE {these} AND started_at >= ? AND instr(steps, ?)",
            (pipeline_id, rev, since, record),
        )

        def newest(having: str, *args: Any) -> list[dict[str, Any]]:
            return self.query(
                f"SELECT rowid AS came, {_RUN} FROM runs WHERE rowid IN (SELECT rowid FROM runs"
                f" WHERE {these}{having} ORDER BY rowid DESC LIMIT ?) ORDER BY rowid DESC",
                (pipeline_id, rev, *args, limit),
            )

        # almost every run came to the step, so the last ones are looked at before all of them are
        rows = newest("")
        if any(record not in row["steps"] for row in rows):
            rows = newest(" AND instr(steps, ?)", record)
        told = [(row.pop("came"), RunRow.read(**row)) for row in rows]
        return 0 if count is None else count["n"], told

    def runs_needed(self) -> list[str]:
        """Each pipeline's last run, and those whose end the index was not told: only run history
        knows it."""
        rows = self.query(
            "SELECT run_id FROM runs WHERE finished_at IS NULL OR rowid IN "
            "(SELECT max(rowid) FROM runs GROUP BY pipeline_id)"
        )
        return [row["run_id"] for row in rows]

    def every_last_good_run(self) -> dict[str, RunRow]:
        """Each pipeline's last run that ended well, by the pipeline's id: of those that did, the
        one that came last, whatever this computer's clock said then. A run that a clock dated
        years ahead would else be the last one until that day.

        The one dated last is found at once. Whether any came after it, the index alone tells,
        however many runs there are."""
        rows = self._runs(
            "rowid IN (WITH dated AS MATERIALIZED (SELECT p.id, (SELECT rowid FROM runs"
            " WHERE pipeline_id = p.id AND status = ?1 ORDER BY started_at DESC, run_id DESC"
            " LIMIT 1) AS last FROM pipelines p),"
            " later AS MATERIALIZED (SELECT d.id, r.rowid AS came FROM dated d CROSS JOIN runs r"
            " ON r.pipeline_id = d.id AND r.rowid > d.last)"
            " SELECT coalesce((SELECT max(l.came) FROM later l JOIN runs r ON r.rowid = l.came"
            " WHERE l.id = d.id AND r.status = ?1), d.last) FROM dated d)",
            ENDED_WELL,
        )
        return {row.pipeline_id: row for row in rows}

    def every_recent_run(self, limit: int) -> dict[str, list[LastRun]]:
        """Each pipeline's last runs, by the pipeline's id, the one that came last first and up to
        `limit` of each; none for one that never ran."""
        rows = self.query(
            "SELECT p.id, r.run_id, r.status, r.started_at, r.finished_at FROM pipelines p"
            " JOIN runs r ON r.rowid IN (SELECT rowid FROM runs WHERE pipeline_id = p.id"
            " ORDER BY rowid DESC LIMIT ?)"
            " ORDER BY r.rowid DESC",
            (limit,),
        )
        found: dict[str, list[LastRun]] = {}
        for row in rows:
            found.setdefault(row.pop("id"), []).append(LastRun(**row))
        return found


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _records(text: str) -> tuple[Mapping[str, Any], ...]:
    """The records a JSON list holds: none of a text something outside toft wrote there, so one
    such row hides no other."""
    try:
        found = json.loads(text)
    except ValueError:
        return ()
    return tuple(r for r in found if isinstance(r, dict)) if isinstance(found, list) else ()


def _ops(document: PipelineDocument) -> str:
    """The ops the document's steps name, each once, with a space between (no op has one)."""
    return " ".join(sorted({step.op for step in document.steps}))


def _start(document: PipelineDocument) -> str | None:
    text = document.description
    if text is None or len(text) <= DESCRIPTION_CHARS:
        return text
    return text[: DESCRIPTION_CHARS - 1] + "…"
