"""The `sessions` catalog: one row per notebook's or script's session in the tenant, keyed by
its token (its id, a ULID). The token is not a password: it may be shown."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Self

from toft.core.catalog import Catalog, CatalogPaths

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


@dataclass(frozen=True)
class SessionRecord:
    """One session as its tenant records it. Times are ISO 8601 in UTC, to the second;
    `last_call_at` is None until its first call."""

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


def now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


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
    )
    COLUMNS = (
        "token, tenant, environment, notebook, pid, opened_at, last_call_at, expires_at, "
        "status, closed_at"
    )

    @classmethod
    def existing(cls, tenant: CatalogPaths) -> Self | None:
        """The tenant's sessions catalog, or None when it has none yet: reading makes
        nothing, so a read of personal from a tenant session leaves personal as it was."""
        catalog = cls.for_tenant(tenant)
        return catalog if catalog.path.exists() else None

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

    def opened(self, opening: Opening) -> SessionRecord | None:
        """Record the session as opened now; when it is recorded and open, bring its
        environment, notebook and process up to date and keep when it opened. None when it
        is recorded and no longer open."""
        moment = now()
        found = self.execute(
            f"""INSERT INTO sessions (token, tenant, environment, notebook, pid, opened_at,
                    expires_at, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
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
