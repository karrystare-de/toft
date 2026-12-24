"""Finishing a session whose process is gone (the design, "Sessions": resuming after a kernel
restart, expiry): what the dead kernel held is let go, and the session is marked `finished`.

- **Gone, never live.** Storage proves the session is gone first: it takes the session's lock
  (`storage.temp_finish`), which a session holds from its start until it shuts down and the
  OS drops when its process dies. A session whose lock is held, in this process or another,
  is open there, or being finished: SESSION_LIVE, and nothing of it is touched. So a live
  session is never finished by naming its token, which is not a password.
- **One finisher.** The lock stays held until the finish is done (`storage.temp_release`),
  and the record is read again under it: a session another finisher ended meanwhile is
  SESSION_NOT_OPEN, as is one whose record is no longer open when it is marked.
- **Its temp scopes** go through the sweep's guarded delete, all of them (`temp_finish`) but
  those of its jobs still running, which the finishing session now holds.
- **Its jobs** still running are handed to the finishing session when that one is recorded
  and open (a notebook's, a script's), so it lists them and does not expire while they run;
  a CLI command's session is not recorded, so they stay with the finished one, and
  `sessions list` shows them as held by no open session. Either way any session finishes
  each once it ends (`runtimes.collect`), and their runs go on.
- **Its runs** still `running` end as `interrupted` (`runs.session_finished`), when run
  history is kept here, but its jobs'.
- **Its record** is marked `finished` last, so a finish that fails part way leaves it open,
  to be finished again.

Only the session's tenant's catalogs are touched: a session finishes only sessions of its
own tenant."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import HandlerContext
from toft.sessions.catalog import SessionRecord, SessionsCatalog, SessionStatus

TEMP_FINISH = "storage.temp_finish"  # proves the session is gone, then clears its temp scopes
TEMP_RELEASE = "storage.temp_release"  # lets go of its lock once the finish is done
RUNS_FINISHED = "runs.session_finished"  # ends the runs it left running
LIVE = "SESSION_LIVE"  # storage's refusal of a session that holds its lock
NOT_OPEN = "SESSION_NOT_OPEN"  # its record ended: closed, or finished by another
LAST = "@last"  # resume: the tenant's most recent session
LIST_HINT = "toft sessions list shows the open sessions and their tokens"

type Report = dict[str, Any]


def report_of(record: SessionRecord) -> Report:
    return {**dataclasses.asdict(record), "status": record.status.value}


@dataclass(frozen=True)
class Finished:
    """A session finished: its record now, the temp scopes discarded and left (the next sweep
    takes those), how many of its runs were ended, and a warning for what stayed."""

    record: SessionRecord
    discarded: tuple[str, ...] = ()
    left: tuple[str, ...] = ()
    interrupted: int = 0
    warnings: tuple[Issue, ...] = ()
    jobs: tuple[str, ...] = ()  # the runs of its jobs, taken over: each runs, or is untold

    def report(self) -> Report:
        return {
            **report_of(self.record),
            "temp_discarded": list(self.discarded),
            "temp_left": list(self.left),
            "runs_interrupted": self.interrupted,
            "jobs_taken": list(self.jobs),
        }


def _no_pause(token: str) -> None:
    """Nothing: the finish goes straight on."""


# Called while a finish holds the session's lock, right before it marks the record finished:
# the seam a test acts through in that window, with no timing.
pause: Callable[[str], None] = _no_pause


def finish(context: HandlerContext, record: SessionRecord) -> Finished:
    """Finish open session `record`, another than this Dispatcher's, holding its lock from
    start to end: SESSION_LIVE when someone holds it (its live process, or another finish),
    SESSION_NOT_OPEN when its record ended before this finish could mark it."""
    temp = context.dispatch(TEMP_FINISH, check=False, session=record.token).raise_for_error()
    try:
        done, interrupted, warnings, jobs = _while_held(context, record)
    finally:
        released = context.dispatch(TEMP_RELEASE, check=False, session=record.token)
    kept = tuple(Issue(e.code, e.message, e.hint) for e in released.errors)
    return Finished(
        done,
        tuple(temp.report["discarded"]),
        tuple(temp.report["left"]),
        interrupted,
        (*temp.warnings, *warnings, *kept),
        jobs,
    )


def _while_held(
    context: HandlerContext, record: SessionRecord
) -> tuple[SessionRecord, int, tuple[Issue, ...], tuple[str, ...]]:
    """The finish's steps under the session's lock: read its record again, take over its jobs
    (those that run, or whose end is still to be told), end its other runs, then mark it finished;
    its record now, how many runs ended, and the runs of the jobs taken over."""
    with SessionsCatalog.for_tenant(context.tenant) as catalog:
        now = catalog.record(record.token)
        if now is None or now.status is not SessionStatus.OPEN:
            raise not_open(now or record)
        heir = catalog.record(context.dispatcher.session_id or "")
        if heir is not None and heir.status is SessionStatus.OPEN:
            running = catalog.hand_over(record.token, heir.token)
        else:  # a session no record names (a CLI command's) would hide them: they stay
            running = catalog.untold_jobs(record.token)
    jobs = tuple(j.run_id for j in running)
    interrupted, warnings = _end_runs(context, record.token, jobs)
    pause(record.token)
    with SessionsCatalog.for_tenant(context.tenant) as catalog:
        done = catalog.finished(record.token)
        if done is None:  # it changed no row: its record ended meanwhile
            raise not_open(catalog.record(record.token) or record)
    return done, interrupted, warnings, jobs


def finish_if_gone(context: HandlerContext, record: SessionRecord) -> Finished | None:
    """`finish`, or None when the session is held (its live process, or another finish) or
    another finisher ended it first."""
    try:
        return finish(context, record)
    except HandlerError as exc:
        if exc.code in (LIVE, NOT_OPEN):
            return None
        raise


def _end_runs(
    context: HandlerContext, token: str, jobs: tuple[str, ...]
) -> tuple[int, tuple[Issue, ...]]:
    """End the runs session `token` left running, but those of its `jobs`, when run history
    is kept here, and what that warns of; a warning when it fails (they show as interrupted
    anyway once their process is gone)."""
    ended = context.dispatch(RUNS_FINISHED, check=False, session=token, keep=jobs)
    if ended.ok:
        return int(ended.report["interrupted"]), ended.warnings
    problem = ended.errors[0]
    if problem.code == "UNKNOWN_OPERATION":  # no runs module here: no run history to end
        return 0, ()
    warning = Issue(
        "SESSION_RUNS_NOT_ENDED",
        f"the runs session {token} left running were not ended ({problem.code}); they show "
        "as interrupted once their process is gone",
        problem.hint,
    )
    return 0, (warning,)


def by_activity(records: Sequence[SessionRecord]) -> list[SessionRecord]:
    """`records`, the most recently active first (their last call, else their opening)."""
    return sorted(records, key=lambda r: (r.last_active, r.token), reverse=True)


# -- refusals ---------------------------------------------------------------------------------


def not_found(what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "SESSION_NOT_FOUND",
        f"{what} is no session of this tenant",
        f"Pass the token of an open session: {LIST_HINT}. toft.init() opens a fresh one.",
    )


def not_open(record: SessionRecord) -> HandlerError:
    ended = "finished" if record.status is SessionStatus.FINISHED else "closed"
    return HandlerError(
        ErrorCategory.CONFLICT,
        NOT_OPEN,
        f"session {record.token} is {ended} already (at {record.closed_at})",
        f"Nothing to finish or resume: {LIST_HINT}. toft.init() opens a fresh one.",
    )


def expired(record: SessionRecord, now: datetime) -> HandlerError:
    """SESSION_EXPIRED: 12 hours without a call, or an expiry that can't be trusted."""
    if record.trusted_expiry(now) is None:
        why = (
            f"session {record.token} is refused: its expiry can't be trusted (it can't be "
            "read, or lies further ahead than a call could set it: a clock that was ahead, "
            "or a record changed by hand)"
        )
    else:
        why = f"session {record.token} expired at {record.expires_at}: 12 hours without a call"
    return HandlerError(
        ErrorCategory.CONFLICT,
        "SESSION_EXPIRED",
        why,
        "An expired session can't be resumed: open a fresh session with toft.init(), which "
        "also finishes this one.",
    )


def current(token: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "SESSION_CURRENT",
        f"session {token} is the session this call runs in",
        "A session never finishes itself: close it instead (s.close(), or the end of its "
        "`with` block).",
    )


def named(catalog: SessionsCatalog | None, token: str, mine: str | None) -> SessionRecord:
    """The open session `token` names in this tenant: SESSION_CURRENT for the calling
    session's own, SESSION_NOT_FOUND for none, SESSION_NOT_OPEN for one that ended. A token
    that is no session id is never repeated."""
    if token == mine:
        raise current(token)
    if not is_token(token):
        raise not_found("that token")
    record = catalog.record(token) if catalog is not None else None
    if record is None:
        raise not_found(f"session {token}")
    if record.status is not SessionStatus.OPEN:
        raise not_open(record)
    return record


def is_token(text: str) -> bool:
    """Whether `text` is shaped like a session's token: 26 letters and digits (a ULID)."""
    return len(text) == 26 and text.isascii() and text.isalnum()
