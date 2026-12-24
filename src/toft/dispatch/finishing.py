"""What a session says of the jobs it finishes for sessions that are gone (`runtimes.collect`,
as it opens and before each call): a line for each, and one while it takes long. All of it goes
to stderr: under the cell in a notebook, beside a command's output; never to stdout, which
`--json` fills."""

from __future__ import annotations

import contextlib
import sys
import threading
from collections.abc import Iterator, Mapping
from typing import Any

from toft.core.interrupts import start_thread, unbroken

SLOW_S = 1.5  # how long finishing one may take before the session says what it does
MOST_PLACES = 3  # how many of the folders files went to a line names
LEFT = "left by a session that is gone"


@contextlib.contextmanager
def said_when_slow(operation: str) -> Iterator[None]:
    """Around a job of `operation` being finished: say so once that has taken `SLOW_S`."""
    timer = threading.Timer(SLOW_S, say, (working(operation),))
    timer.daemon = True
    start_thread(timer)
    try:
        yield
    finally:
        unbroken(timer.cancel)()  # it sets an event


def say(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def working(operation: str) -> str:
    return (
        f"toft: finishing {operation}, {LEFT}: what it made is put in place. If you stop it "
        "(Ctrl-C), the next call or session goes on with it"
    )


def finished(row: Mapping[str, Any]) -> str:
    """The line for a job that was finished (a row of `runtimes.collect`'s `collected`): a
    warning when it did not end whole. `late`: the session's own call, whose end the owner saw,
    but which could not be written everywhere then."""
    operation, status = row["operation"], row["status"]
    if row.get("late"):
        return f"toft: how {operation} ended ({status}) is written now: a catalog was not free then"
    files = _files(row.get("files", ()))
    if status == "success":
        return f"toft: finished {operation}, {LEFT}: {files or 'success'}"
    return (
        f"toft: warning: {operation}, {LEFT}, ended {status}{f' ({files})' if files else ''}. "
        f"See why: toft runs show {row['run_id']}"
    )


def waiting(count: int, tenant: str) -> str:
    """The line for jobs that have ended in archived `tenant`, which no session there finishes."""
    one = count == 1
    return (
        f"toft: {_counted(count, 'job')} {'has' if one else 'have'} ended and "
        f"{'waits' if one else 'wait'} to be collected: {tenant} is archived, so what "
        f"{'it' if one else 'they'} made stays where it is. Bring {tenant} back, and the next "
        f"session puts it in place: toft tenant unarchive {tenant}"
    )


def _files(rows: list[Mapping[str, Any]]) -> str:
    """How many files were written, and where; and how many were there and kept."""
    written = [row for row in rows if row["action"] != "skipped"]
    kept = len(rows) - len(written)
    places = sorted({f"{r['to_scope']}{f':{r["to_dir"]}' if r['to_dir'] else ''}" for r in written})
    parts = []
    if written:
        more = f" and {len(places) - MOST_PLACES} more" if len(places) > MOST_PLACES else ""
        files = _counted(len(written), "file")
        parts.append(f"{files} in {', '.join(places[:MOST_PLACES])}{more}")
    if kept:
        parts.append(f"{_counted(kept, 'file')} there already, kept")
    return ", ".join(parts)


def _counted(n: int, what: str) -> str:
    return f"{n} {what}" if n == 1 else f"{n} {what}s"
