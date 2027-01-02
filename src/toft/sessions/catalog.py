"""The `sessions` catalog: one row per notebook's or script's session in the tenant, keyed by
its token (its id, a ULID). The token is not a password: it may be shown.

Its `jobs` table holds each job's grant record (the design, "Sessions": jobs outlive the
kernel that started them), keyed by ticket id: what the job may still have main do (its
deferred writes and their allocated ids), where it runs (its temp scope), the session that
holds it, and who runs it: its worker's identity and main's (`toft.core.processes`). A job is
`running` until its result is taken once (`done`), it is cancelled, or its worker ended
without a result (`lost`); a claim moves it from `running` only once, so two sessions
finishing the same job apply its effects once. It holds no secret and never the ticket.

Its end is taken before it is told (`told`): its effects applied, its run's history written, the
operation its own ends with told. Whoever took it may be killed in between, so until all of it is
told the job's temp scope stays, `job_effects` keeps what each deferred write gave, and a session
that carries on applies none twice (`untold_jobs`). `tries` counts the sessions that began to."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import astuple, dataclass, fields
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Self

from toft.core import ages
from toft.core.catalog import Catalog
from toft.core.processes import Liveness, ProcessIdentity, liveness
from toft.dispatch import OpenedBy

# A session expires after this long without a call (the design, "Sessions": owner).
IDLE = timedelta(hours=12)


class SessionStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"  # it closed itself (`s.close()`, the end of a `with` block)
    FINISHED = "finished"  # another session finished it: its process was gone


@dataclass(frozen=True)
class Opening:
    """A session as it opens: what `SessionsCatalog.opened` records of it."""

    token: str
    tenant: str
    environment: str | None
    notebook: str | None
    pid: int
    opened_by: OpenedBy | None = None


@dataclass(frozen=True)
class SessionRecord:
    """One session as its tenant records it. Times are ISO 8601 in UTC, to the second;
    `last_call_at` is None until its first call. `opened_by`: a notebook, a script or the
    console; None when it was recorded before toft kept it."""

    token: str
    tenant: str
    environment: str | None
    notebook: str | None
    pid: int
    opened_at: str
    last_call_at: str | None
    expires_at: str
    status: SessionStatus
    closed_at: str | None
    opened_by: OpenedBy | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", SessionStatus(self.status))

    @property
    def last_active(self) -> str:
        """When it last did something: its last call, else when it opened."""
        return self.last_call_at or self.opened_at

    def expired(self, now: datetime) -> bool:
        """Whether it has expired by `now`: 12 hours without a call, or an expiry that can't
        be trusted (`trusted_expiry`), so nothing resumes it."""
        expires = self.trusted_expiry(now)
        return expires is None or expires <= now

    def trusted_expiry(self, now: datetime) -> datetime | None:
        """When it expires; None when that can't be trusted: it can't be read, has no time
        zone, or lies further ahead than a call at `now` would set it (a clock that was
        ahead, a row changed by hand)."""
        try:
            expires = datetime.fromisoformat(self.expires_at)
        except (TypeError, ValueError):
            return None
        if expires.tzinfo is None or expires > now + IDLE:
            return None
        return expires


class JobStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"  # its result was taken, once: by main, or by a session that finished it
    CANCELLED = "cancelled"  # `toft runs cancel`, or Ctrl-C in main
    LOST = "lost"  # its worker ended without a result


@dataclass(frozen=True)
class JobRecord:
    """A job's grant record. `session` holds it (the one that started it, until a session
    that finishes that one takes it over); `grants` is JSON: the caller, when the call was
    planned and its deferred writes (`DeferredGrant`s, their ids included). A job that
    `ends_with_main` keeps none: one of them holds a secret (or main's job object let its
    worker not break away), so its worker ends with main and nothing of it is applied after.
    `tenant` and `environment` are the call's: only a session of both finishes it, or, for a
    read of personal's (`personal`), one of the tenant whose catalog this is; `runtime`
    and `installed` are where it ran, as its run's history keeps them. `tries`: how many
    sessions began to finish it since one last applied a deferred write of it, that one too
    (0: none ever began). `told`: all that keeps how a run ended has its end. A main that lives and
    could not tell all of it lets go of the job (`main_pid` 0), so its next call does."""

    ticket_id: str
    run_id: str
    operation: str
    session: str
    started_by: str
    tenant: str
    environment: str | None
    runtime: str
    installed: str
    temp_scope: str
    temp_folder: str
    grants: str
    ends_with_main: bool
    pid: int
    process_started: str
    job_object: str | None
    main_pid: int
    main_started: str
    status: JobStatus
    started_at: str
    ended_at: str | None = None
    tries: int = 0
    told: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", JobStatus(self.status))
        object.__setattr__(self, "ends_with_main", bool(self.ends_with_main))
        object.__setattr__(self, "told", bool(self.told))

    @property
    def worker(self) -> ProcessIdentity:
        return ProcessIdentity(self.pid, self.process_started, self.job_object)

    @property
    def main(self) -> ProcessIdentity:
        return ProcessIdentity(self.main_pid, self.main_started)

    @property
    def let_go(self) -> bool:
        """Whether its main left what is still to be told of its end to its next call."""
        return self.main_pid == 0

    @property
    def lives(self) -> tuple[Liveness, Liveness]:
        """Whether its worker and its main live; a main that let go of it counts as gone."""
        main = Liveness.GONE if self.let_go else liveness(self.main)
        return liveness(self.worker), main

    @property
    def ended(self) -> bool:
        """Whether its worker and its main are both gone, so a session finishes it: one that
        can't be told may still run."""
        return self.lives == (Liveness.GONE, Liveness.GONE)


JOB_COLUMNS = ", ".join(f.name for f in fields(JobRecord))


def now() -> datetime:
    return ages.now().replace(microsecond=0)


def _text(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


class SessionsCatalog(Catalog):
    """Every statement on the sessions table."""

    NAME = "sessions"
    MIGRATIONS = (
        """CREATE TABLE sessions (
            token TEXT PRIMARY KEY,
            tenant TEXT NOT NULL,
            environment TEXT,
            notebook TEXT,
            pid INTEGER NOT NULL,
            opened_at TEXT NOT NULL,
            last_call_at TEXT,
            expires_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            closed_at TEXT
        )""",
        """CREATE TABLE jobs (
            ticket_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            operation TEXT NOT NULL,
            session TEXT NOT NULL,
            started_by TEXT NOT NULL,
            tenant TEXT NOT NULL,
            environment TEXT,
            runtime TEXT NOT NULL,
            installed TEXT NOT NULL,
            temp_scope TEXT NOT NULL,
            temp_folder TEXT NOT NULL,
            grants TEXT NOT NULL,
            ends_with_main INTEGER NOT NULL,
            pid INTEGER NOT NULL,
            process_started TEXT NOT NULL,
            job_object TEXT,
            main_pid INTEGER NOT NULL,
            main_started TEXT NOT NULL,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            ended_at TEXT
        );
        CREATE INDEX jobs_by_run ON jobs (run_id);
        CREATE INDEX jobs_by_status ON jobs (status, session)""",
        "ALTER TABLE sessions ADD COLUMN opened_by TEXT",
        """ALTER TABLE jobs ADD COLUMN tries INTEGER NOT NULL DEFAULT 0;
        CREATE TABLE job_effects (
            ticket_id TEXT NOT NULL,
            place INTEGER NOT NULL,
            result TEXT NOT NULL,
            PRIMARY KEY (ticket_id, place)
        )""",
        """ALTER TABLE jobs ADD COLUMN told INTEGER NOT NULL DEFAULT 0;
        UPDATE jobs SET told = 1 WHERE status != 'running';
        CREATE INDEX jobs_untold ON jobs (session) WHERE told = 0""",
    )
    COLUMNS = (
        "token, tenant, environment, notebook, pid, opened_at, last_call_at, expires_at, "
        "status, closed_at, opened_by"
    )

    def carry_over(self, today: Self | None) -> None:
        """Sessions and jobs are processes, with their scratch in `temp/`: today's stay as
        they are, and a job that ran when the backup was made runs no more."""
        with self.transaction():
            self.execute("DELETE FROM job_effects")
            self.execute("DELETE FROM jobs")
            if today is not None:
                for table in ("sessions", "jobs", "job_effects"):
                    self.take_rows(today, table)

    def record(self, token: str) -> SessionRecord | None:
        return self.one(
            f"SELECT {self.COLUMNS} FROM sessions WHERE token = ?", (token,), row=SessionRecord
        )

    def open_sessions(self) -> list[SessionRecord]:
        """Every open session, the newest first."""
        return self.query(
            f"SELECT {self.COLUMNS} FROM sessions WHERE status = ? ORDER BY opened_at DESC, "
            "token DESC",
            (SessionStatus.OPEN.value,),
            row=SessionRecord,
        )

    def notebooks(self) -> dict[str, list[str]]:
        """Each notebook that a session ran in, by its whole path, with the tokens of those."""
        rows = self.query(
            "SELECT notebook, json_group_array(token) AS tokens FROM sessions"
            " WHERE notebook IS NOT NULL GROUP BY notebook"
        )
        return {row["notebook"]: json.loads(row["tokens"]) for row in rows}

    def opened(self, opening: Opening) -> SessionRecord | None:
        """Record the session as opened now; when it is recorded and open, bring its
        environment, notebook and process up to date and keep when it opened. None when it
        is recorded and no longer open."""
        moment = now()
        found = self.execute(
            f"""INSERT INTO sessions (token, tenant, environment, notebook, pid, opened_at,
                    expires_at, status, opened_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (token) DO UPDATE SET environment = excluded.environment,
                    notebook = excluded.notebook, pid = excluded.pid
                WHERE status = '{SessionStatus.OPEN.value}'
                RETURNING {self.COLUMNS}""",
            (
                opening.token,
                opening.tenant,
                opening.environment,
                opening.notebook,
                opening.pid,
                _text(moment),
                _text(moment + IDLE),
                SessionStatus.OPEN.value,
                opening.opened_by,
            ),
            row=SessionRecord,
        )
        return found[0] if found else None

    def called(self, token: str) -> SessionRecord | None:
        """Record a call of open session `token` now, which moves its expiry; None when it is
        not open."""
        moment = now()
        found = self.execute(
            f"""UPDATE sessions SET last_call_at = ?, expires_at = ?
                WHERE token = ? AND status = ? RETURNING {self.COLUMNS}""",
            (_text(moment), _text(moment + IDLE), token, SessionStatus.OPEN.value),
            row=SessionRecord,
        )
        return found[0] if found else None

    def closed(self, token: str) -> SessionRecord | None:
        """Mark session `token` closed now, if it is open; its record, or None when there is
        none (closing twice is fine)."""
        return self._ended(token, SessionStatus.CLOSED) or self.record(token)

    def finished(self, token: str) -> SessionRecord | None:
        """Mark session `token` finished now; its record, or None when it was not open (two
        finishing it at once: only the first marks it)."""
        return self._ended(token, SessionStatus.FINISHED)

    def _ended(self, token: str, status: SessionStatus) -> SessionRecord | None:
        found = self.execute(
            f"""UPDATE sessions SET status = ?, closed_at = ?
                WHERE token = ? AND status = ? RETURNING {self.COLUMNS}""",
            (status.value, _text(now()), token, SessionStatus.OPEN.value),
            row=SessionRecord,
        )
        return found[0] if found else None

    # -- jobs -----------------------------------------------------------------------------

    def job_started(self, job: JobRecord) -> None:
        marks = ", ".join("?" * len(fields(JobRecord)))
        self.execute(f"INSERT INTO jobs ({JOB_COLUMNS}) VALUES ({marks})", astuple(job))

    def job(self, ticket_id: str) -> JobRecord | None:
        return self.one(
            f"SELECT {JOB_COLUMNS} FROM jobs WHERE ticket_id = ?", (ticket_id,), row=JobRecord
        )

    def job_of_run(self, run_id: str) -> JobRecord | None:
        """The job of run `run_id`, the latest if there were several; None if it is none."""
        return self.one(
            f"SELECT {JOB_COLUMNS} FROM jobs WHERE run_id = ? ORDER BY started_at DESC LIMIT 1",
            (run_id,),
            row=JobRecord,
        )

    def running_jobs(self, session: str | None = None) -> list[JobRecord]:
        """Every running job (those `session` holds), the oldest first."""
        where, args = ("AND session = ?", (session,)) if session else ("", ())
        return self.query(
            f"SELECT {JOB_COLUMNS} FROM jobs WHERE status = ? {where} "
            "ORDER BY started_at, ticket_id",
            (JobStatus.RUNNING.value, *args),
            row=JobRecord,
        )

    def untold_jobs(self, session: str | None = None) -> list[JobRecord]:
        """Every job (those `session` holds) whose end is still to be told, the running ones too,
        the oldest first."""
        where, args = ("AND session = ?", (session,)) if session else ("", ())
        return self.query(
            f"SELECT {JOB_COLUMNS} FROM jobs WHERE told = 0 {where} ORDER BY started_at, ticket_id",
            args,
            row=JobRecord,
        )

    def runs_of_jobs(self, session: str, limit: int) -> list[str]:
        """The runs of the jobs that `session` holds, or held as they ended, the newest first."""
        rows = self.query(
            "SELECT run_id FROM jobs WHERE session = ? GROUP BY run_id "
            "ORDER BY max(started_at) DESC, run_id DESC LIMIT ?",
            (session, limit),
        )
        return [row["run_id"] for row in rows]

    def job_ended(self, ticket_id: str, status: JobStatus) -> JobRecord | None:
        """Move running job `ticket_id` to `status` now: its record, or None when it was not
        running (another took it first), or can't be cancelled any more: a session began to
        apply its result. Its end is still to be told."""
        begun = " AND tries = 0" if status is JobStatus.CANCELLED else ""
        found = self.execute(
            f"""UPDATE jobs SET status = ?, ended_at = ? WHERE ticket_id = ? AND status = ?
                {begun} RETURNING {JOB_COLUMNS}""",
            (status.value, _text(now()), ticket_id, JobStatus.RUNNING.value),
            row=JobRecord,
        )
        return found[0] if found else None

    def job_told(self, ticket_id: str, status: JobStatus | None = None) -> JobRecord | None:
        """All of the end of job `ticket_id` was told; `status`: how it ended, for one whose end
        nobody took yet. Its record, or None when it was told before, or runs."""
        moment = None if status is None else _text(now())
        with self.transaction():
            if status is not None:
                self.execute(
                    "UPDATE jobs SET status = ?, ended_at = ? WHERE ticket_id = ? AND status = ?",
                    (status.value, moment, ticket_id, JobStatus.RUNNING.value),
                )
            found = self.execute(
                f"""UPDATE jobs SET told = 1 WHERE ticket_id = ? AND told = 0 AND status != ?
                    RETURNING {JOB_COLUMNS}""",
                (ticket_id, JobStatus.RUNNING.value),
                row=JobRecord,
            )
            if found:
                self.execute("DELETE FROM job_effects WHERE ticket_id = ?", (ticket_id,))
        return found[0] if found else None

    def job_let_go(self, ticket_id: str) -> None:
        """Main, which lives, leaves what is still to be told of the end of job `ticket_id` to its
        next call, or to a later session."""
        self.execute(
            "UPDATE jobs SET main_pid = 0, main_started = '' WHERE ticket_id = ? AND told = 0",
            (ticket_id,),
        )

    def job_finishing(self, ticket_id: str) -> JobRecord | None:
        """A session begins to finish job `ticket_id`: its record, this try counted; None when
        all of its end was told."""
        found = self.execute(
            f"""UPDATE jobs SET tries = tries + 1 WHERE ticket_id = ? AND told = 0
                RETURNING {JOB_COLUMNS}""",
            (ticket_id,),
            row=JobRecord,
        )
        return found[0] if found else None

    def keep_effects(self, ticket_id: str, first: int, results: Sequence[str]) -> None:
        """Keep what the deferred writes of job `ticket_id` from place `first` on gave (JSON)."""
        with self.transaction():
            for place, result in enumerate(results, first):
                self.execute("INSERT INTO job_effects VALUES (?, ?, ?)", (ticket_id, place, result))
            self.execute("UPDATE jobs SET tries = 1 WHERE ticket_id = ?", (ticket_id,))

    def effects_applied(self, ticket_id: str) -> list[tuple[int, str]]:
        """Each deferred write of job `ticket_id` applied so far: its place, what it gave."""
        kept = "SELECT place, result FROM job_effects WHERE ticket_id = ? ORDER BY place"
        return [(row["place"], row["result"]) for row in self.query(kept, (ticket_id,))]

    def hand_over(self, session: str, to: str) -> list[JobRecord]:
        """Give the jobs session `session` holds, those whose end is still to be told, to session
        `to`; those jobs."""
        return self.execute(
            f"UPDATE jobs SET session = ? WHERE session = ? AND told = 0 RETURNING {JOB_COLUMNS}",
            (to, session),
            row=JobRecord,
        )
