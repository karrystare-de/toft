"""Run history: one row per recorded run in the tenant's `catalogs/runs.sqlite`, and the log
of each call (what it wrote to stderr) beside it.

A row is written as `running` when the run starts and updated when it ends. A process that
dies mid-run leaves `running` behind; readers show such a row as `interrupted` once its
process (`pid`) is gone. Params arrive sanitized and results as history keeps them (the
handler's `history_keys`, every issue redacted) from the Dispatcher, and so does the log:
redacted and cut to its end. Logs older than `RunsConfig.keep_log_days` are pruned whenever
a new one is kept; the run's row stays."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Self

from toft.contracts import ExecutionResult
from toft.core.catalog import Catalog, CatalogPaths
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import RunLog

STATUSES = ("running", "success", "partial", "failed", "cancelled")
MAX_JSON_BYTES = 64 * 1024  # stored params larger than this keep a marker only
MIB = 1024 * 1024

MIGRATIONS = (
    """
    CREATE TABLE runs (
        id TEXT PRIMARY KEY,
        operation TEXT NOT NULL,
        module TEXT NOT NULL,
        safety_tier TEXT NOT NULL,
        tenant TEXT,
        environment TEXT,
        parent_run_id TEXT,
        caller TEXT,
        session_id TEXT,
        status TEXT NOT NULL
            CHECK (status IN ('running', 'success', 'partial', 'failed', 'cancelled')),
        pid INTEGER,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        params_json TEXT NOT NULL,
        result_json TEXT,
        artifacts_json TEXT NOT NULL DEFAULT '[]',
        log_written INTEGER
    );
    CREATE INDEX runs_started_at ON runs (started_at);
    CREATE INDEX runs_parent ON runs (parent_run_id);
    CREATE TABLE logs (
        run_id TEXT PRIMARY KEY REFERENCES runs (id) ON DELETE CASCADE,
        text TEXT NOT NULL,
        written INTEGER NOT NULL,
        cut INTEGER NOT NULL,
        kept_at TEXT NOT NULL
    );
    CREATE INDEX logs_kept_at ON logs (kept_at)
    """,
)


@dataclass(frozen=True, kw_only=True)
class RunsConfig(ModuleConfig):
    """How run history keeps each call's log."""

    max_log_bytes: int = field(
        default=MIB,
        metadata={
            "help": "The most of a call's log that is kept: the end of what it wrote to "
            "stderr, in bytes (default 1 MiB, 1048576). 0 keeps no log."
        },
    )
    keep_log_days: int = field(
        default=30,
        metadata={
            "help": "Days a log is kept; an older one is pruned, and its run stays in the "
            "history (default 30)."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.max_log_bytes < 0:
            raise _bad_config("max_log_bytes", "0 or more (0 keeps no log), e.g. 1048576")
        if self.keep_log_days < 1:
            raise _bad_config("keep_log_days", "1 or more, e.g. 30")


def _bad_config(name: str, wanted: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_CONFIG",
        f"RunsConfig.{name} is out of range",
        f"Set `{name}` to {wanted}.",
    )


class RunCatalog(Catalog):
    NAME = "runs"
    MIGRATIONS = MIGRATIONS

    @classmethod
    def existing(cls, tenant: CatalogPaths) -> Self | None:
        """The tenant's run history, or None when it has none yet: reading makes nothing,
        so a read of personal from a tenant session leaves personal as it was."""
        catalog = cls.for_tenant(tenant)
        return catalog if catalog.path.exists() else None


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso(t: datetime) -> str:
    """UTC with milliseconds: one fixed format, so stored times compare as text."""
    return t.astimezone(UTC).isoformat(timespec="milliseconds")


def log_cutoff(now: datetime, keep_log_days: int) -> str:
    """The time before which a kept log is pruned."""
    return iso(now - timedelta(days=keep_log_days))


def _fit(value: Any) -> Any:
    size = len(json.dumps(value, default=str).encode("utf-8"))
    return value if size <= MAX_JSON_BYTES else {"truncated": True, "bytes": size}


class RunHistory:
    """The RunStore a tenant session injects (`ModuleSpec.run_store`). Each event opens the
    catalog briefly, so the store works from any thread and holds no lock between runs.
    `clock` gives the time each event is stamped with (tests pass their own)."""

    def __init__(
        self,
        tenant: CatalogPaths,
        config: RunsConfig,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.tenant = tenant
        self.max_log_bytes = config.max_log_bytes
        self.keep_log_days = config.keep_log_days
        self._clock = clock

    def _now(self) -> str:
        return iso(self._clock())

    def started(
        self,
        *,
        run_id: str,
        operation: str,
        module: str,
        safety_tier: str,
        caller: str | None,
        parent_run_id: str | None,
        tenant: str | None,
        environment: str | None,
        session_id: str,
        params: dict[str, Any],
    ) -> None:
        with RunCatalog.for_tenant(self.tenant) as cat:
            cat.execute(
                "INSERT INTO runs (id, operation, module, safety_tier, tenant, environment, "
                "parent_run_id, caller, session_id, status, pid, started_at, params_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'running', ?, ?, ?)",
                (
                    run_id,
                    operation,
                    module,
                    safety_tier,
                    tenant,
                    environment,
                    parent_run_id,
                    caller,
                    session_id,
                    os.getpid(),
                    self._now(),
                    json.dumps(_fit(params), default=str),
                ),
            )

    def finished(self, result: ExecutionResult, *, log: RunLog | None = None) -> None:
        body = result.to_dict()
        self._ended(
            result.run_id,
            result.status.value,
            json.dumps(_fit(body), default=str),
            json.dumps(list(result.artifacts)),
            log,
        )

    def cancelled(self, run_id: str, reason: str, *, log: RunLog | None = None) -> None:
        body = json.dumps({"status": "cancelled", "reason": reason})
        self._ended(run_id, "cancelled", body, None, log)

    def _ended(
        self,
        run_id: str,
        status: str,
        result_json: str,
        artifacts_json: str | None,
        log: RunLog | None,
    ) -> None:
        moment = self._clock()
        with RunCatalog.for_tenant(self.tenant) as cat, cat.transaction():
            cat.execute(
                "UPDATE runs SET status = ?, finished_at = ?, result_json = ?, "
                "artifacts_json = coalesce(?, artifacts_json), log_written = ? WHERE id = ?",
                (
                    status,
                    iso(moment),
                    result_json,
                    artifacts_json,
                    log.written if log is not None else None,
                    run_id,
                ),
            )
            if log is not None and log.written:
                self._keep(cat, run_id, log, moment)

    def _keep(self, cat: RunCatalog, run_id: str, log: RunLog, moment: datetime) -> None:
        """Keep `log` for `run_id`, and prune the logs older than `keep_log_days`."""
        cat.execute(
            "INSERT OR REPLACE INTO logs (run_id, text, written, cut, kept_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (run_id, log.text, log.written, log.cut, iso(moment)),
        )
        cat.execute("DELETE FROM logs WHERE kept_at < ?", (log_cutoff(moment, self.keep_log_days),))


def status_of(row: Mapping[str, Any]) -> str:
    """The stored status, or `interrupted` for a `running` row whose process is gone."""
    if row["status"] == "running" and not pid_alive(row["pid"] or 0):
        return "interrupted"
    return str(row["status"])


def pid_alive(pid: int) -> bool:
    """Whether a process with this id exists. os.kill(pid, 0) would kill it on Windows."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        return _windows_pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # another user's process
        return True
    return True


def _windows_pid_alive(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5  # type: ignore[attr-defined]  # access denied: it exists
    try:
        code = wintypes.DWORD()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)
