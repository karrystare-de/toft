"""Who has a level open: a restore replaces the folders under them, so there must be nobody but
the session that restores (the design, "Settled when it was built (ticket 79): the
restore")."""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import HandlerContext, Request
from toft_backup.base import shortened, waiting_jobs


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
    what = shortened([h.what for h in found], len(found))
    fixes = " ".join(dict.fromkeys(h.fix for h in found))
    return HandlerError(
        ErrorCategory.CONFLICT,
        "LEVEL_IN_USE",
        f"a level is restored while nobody else has it open, and it is: {what}",
        f"{fixes} Then restore again.",
    )


def _sessions_and_jobs(context: HandlerContext) -> Iterator[Holder]:
    held = set(context.dispatch("storage.temp_held").report["sessions"])
    listed = context.read("sessions.list", check=False)
    known = {s["token"]: s for s in listed.report["sessions"]} if listed.ok else {}
    for token in sorted(held):
        yield _session(token, known.get(token))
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


def _session(token: str, record: Mapping[str, Any] | None) -> Holder:
    """An open session by its `sessions.list` record; None when no record of it could be read."""
    fix = "Close each session where it runs: s.close(), or stop its kernel or program."
    if record is None:  # a command's or the capture window's own, which is listed nowhere
        window = "If toft's capture window is open, close it (Esc)."
        return Holder(f"session {token}", f"{fix} {window}")
    process = f"(process {record['pid']})"
    if record["opened_by"] != "console":
        notebook = f" of notebook {record['notebook']}" if record["notebook"] else ""
        return Holder(f"session {token}{notebook} {process}", fix)
    if record["pid"] == os.getpid():  # this restore is the console's too
        fix = "Wait for what the console runs there, or cancel it on the page that started it."
    else:
        fix = "Restore on the console's own Backups page, or stop the console where it runs."
    return Holder(f"the console's session {token} {process}", fix)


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
