"""Which lake tables a job has written to: `writes.json` in its temp scope.

A lake write commits inside the job, and what deltalake does hears no stop until it is done. So a
job that is stopped, ended, or crashes may leave rows in a table and no answer that says so; the
same append again would add them twice. So `dataset.write` says here that all its rows are handed
over (they may be committed from then on), and then at which version they are. Whoever tells of the
job's end without its answer says it from here (`left_in_tables`): main, a cancel, or the session
that finishes the job after main is gone.

It names tables, versions and runs, never a value. Beside a job there is no such file: there the
call that Ctrl-C ends says itself what it had committed (`interrupts.say_committed`), one that
writes to several tables what is in each (`say_left`), and `left_by` gives all of it."""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.interrupts import committed
from toft.dispatch.handler import Request
from toft.dispatch.progress import read_said, write_said

WRITES_FILE = "writes.json"
LEFT = ("COMMITTED_BEFORE_STOP", "MAY_BE_COMMITTED")  # the codes of `LakeWrite.left`

log = logging.getLogger("toft.jobs")


@dataclass(frozen=True)
class LakeWrite:
    """A write to a lake table by the run `run_id`: the `version` it made; None when it had handed
    over all its rows, and nobody knows whether they are committed."""

    table: str
    run_id: str
    version: int | None = None

    def left(self) -> Issue:
        """What to say of it when its call was ended before it could answer."""
        look = f"toft dataset history {self.table}"
        if self.version is None:
            return Issue(
                "MAY_BE_COMMITTED",
                f"the call ended as it wrote to {self.table}: its rows may be in the table",
                "Look before you run it again, as the same call would write them once more: "
                f"{look}. A version by run {self.run_id} is this call's.",
            )
        return Issue(
            "COMMITTED_BEFORE_STOP",
            f"version {self.version} of {self.table} was committed before the call ended: its rows "
            "are in the table",
            f"Look before you run it again, as the same call would write them once more: {look}.",
        )


def say_write(request: Request, table: str, version: int | None = None) -> None:
    """In a job: say that the write `request` has handed over all its rows for `table`, or, with
    `version`, that they are in it. What can't be said never ends the write."""
    _say(request, [LakeWrite(table, request.run_id, version)])


def say_no_write(request: Request) -> None:
    """In a job: say that the write `request` made no version after all."""
    _say(request, [])


def _say(request: Request, own: list[LakeWrite]) -> None:
    temp = request.planned.temp if request.planned is not None else None
    if temp is None:
        return
    said = [*(w for w in read_writes(temp) if w.run_id != request.run_id), *own]
    try:
        write_said(temp, WRITES_FILE, {"writes": [asdict(one) for one in said]})
    except (OSError, HandlerError) as exc:
        log.debug("a write is not in %s: %s", WRITES_FILE, type(exc).__name__)


def read_writes(folder: str) -> list[LakeWrite]:
    """The lake writes that the job whose temp scope is `folder` said, in their order; none when it
    said none, or its scope is gone."""
    said = read_said(folder, WRITES_FILE) or {}
    try:
        return [LakeWrite(w["table"], w["run_id"], w["version"]) for w in said.get("writes", ())]
    except (TypeError, KeyError):  # nothing toft wrote
        return []


def left_in_tables(folder: str) -> tuple[Issue, ...]:
    """What to say of the lake tables of a job that ended without its answer (`folder`: its temp
    scope)."""
    return tuple(write.left() for write in read_writes(folder))


def warn_of(left: Iterable[Issue]) -> tuple[Issue, ...]:
    """`left`, said on stderr, too: so it is in the run's log."""
    left = tuple(left)
    for issue in left:
        print(f"toft: warning: {issue.code}: {issue.message}", file=sys.stderr)
    return left


def say_left(stop: BaseException, left: Iterable[Issue]) -> None:
    """Say on `stop`, the Ctrl-C that ends a call, what the call left in lake tables, or its job
    did."""
    stop.toft_left = tuple(left)  # type: ignore[attr-defined]


def left_by(stop: BaseException) -> Sequence[Issue]:
    """What the call that `stop` ended left in lake tables."""
    left = getattr(stop, "toft_left", None)
    if left is not None:
        return left
    made = committed(stop)
    if made is None or "table" not in made:
        return ()
    return (LakeWrite(made["table"], "", made["version"]).left(),)
