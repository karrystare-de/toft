"""Who has a level open: a restore replaces the folders under them, so there must be nobody but
the session that restores (the design, "Settled when it was built (ticket 79): the
restore")."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import HandlerContext, Request
from toft_backup.base import waiting_jobs

SHOWN = 5


@dataclass(frozen=True)
class Holder:
    """Something that has the level open, and what ends it."""

    what: str
    fix: str


def holders(context: HandlerContext, request: Request) -> list[Holder]:
    """Each other session, job that runs or waits to be collected, running call and JupyterLab
    server of the level. What a damaged catalog can't tell is not told; a session's lock needs
    none."""
    return [
        *_sessions_and_jobs(context),
        *_calls(context, request),
        *_servers(context),
    ]


def in_use(found: list[Holder]) -> HandlerError:
    """LEVEL_IN_USE, naming each holder and what ends it."""
    what = "; ".join(h.what for h in found[:SHOWN])
    more = f"; and {len(found) - SHOWN} more" if len(found) > SHOWN else ""
    fixes = " ".join(dict.fromkeys(h.fix for h in found))
    return HandlerError(
        ErrorCategory.CONFLICT,
        "LEVEL_IN_USE",
        f"a level is restored while nobody else has it open, and it is: {what}{more}",
        f"{fixes} Then restore again.",
    )


def _sessions_and_jobs(context: HandlerContext) -> Iterator[Holder]:
    held = set(context.dispatch("storage.temp_held").report["sessions"])
    listed = context.read("sessions.list", check=False)
    known = {s["token"]: s for s in listed.report["sessions"]} if listed.ok else {}
    for token in sorted(held):
        session = known.get(token)
        if session is None:
            what = f"session {token}"
        else:
            notebook = f" of notebook {session['notebook']}" if session["notebook"] else ""
            what = f"session {token}{notebook} (process {session['pid']})"
        yield Holder(
            what, "Close each session where it runs: s.close(), or stop its kernel or program."
        )
    for session in known.values():
        for job in session["jobs"]:
            if job["worker"] != "gone":
                yield Holder(
                    f"job {job['run_id']} ({job['operation']})",
                    "Wait for each job, or cancel it: toft runs cancel RUN_ID.",
                )
    for job in waiting_jobs(context):
        where = f" --environment {job['environment']}" if job["environment"] else ""
        yield Holder(
            f"job {job['run_id']} ({job['operation']}), which has ended and whose files are not in "
            "place yet",
            f"Let a session put in place what the job made: toft --tenant "
            f"{context.tenant.name}{where} sessions list.",
        )


def _calls(context: HandlerContext, request: Request) -> Iterator[Holder]:
    """The calls that run in any process, but for this one and those it is a part of."""
    listed = context.read("runs.list", check=False, status="running", all=True, limit=1000)
    if not listed.ok:
        return
    parents = {r["run_id"]: r["parent"] for r in listed.report["runs"]}
    mine, run = set(), request.run_id
    while run is not None and run not in mine:
        mine.add(run)
        run = parents.get(run, request.parent_run_id if run == request.run_id else None)
    for row in listed.report["runs"]:
        if row["run_id"] not in mine and row["parent"] not in mine:
            yield Holder(f"{row['operation']} (run {row['run_id']})", "Wait for each call to end.")


def _servers(context: HandlerContext) -> Iterator[Holder]:
    listed = context.read("notebook.list", check=False)
    for server in listed.report["servers"] if listed.ok else ():
        yield Holder(
            f"JupyterLab (process {server['pid']})", "Stop JupyterLab: toft notebook stop."
        )
