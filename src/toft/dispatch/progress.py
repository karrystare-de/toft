"""How far a job got, as it says itself: `progress.json` in its temp scope.

A job of an operation that keeps how its runs end (`Handler.ends_with`: a pipeline's run), or that
counts what it reads (`db.load_names`), writes it as it goes (`write_progress`), each time all of
it. While the job runs, `toft runs show` has it (`progress`), whether the main that started the job
lives or not. As the call ends, the operation it ends with, if any, is told of it when there is no
result to tell: its worker crashed, or the call was stopped, be it only as main cleaned up after the
job.

It is JSON the operation makes: names, counts and codes. No secret and no value of the call goes
in, and no error's message, which may quote one. Never a plan or a result: what reads it holds it
for what the job said, as it holds its log.

It has a `schema_version`, as main may be another toft than the one that started the job: a
progress it can't read is none, and the job's end is told all the same."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from typing import Any

from toft.core.errors import HandlerError
from toft.core.paths import while_held
from toft.dispatch.handler import Request
from toft.dispatch.values import temp_scope
from toft.dispatch.wire import to_json

PROGRESS_FILE = "progress.json"
SAID_VERSION = 1  # of each file in which a job says something of itself


def write_progress(request: Request, progress: Mapping[str, Any]) -> None:
    """Keep `progress`, all that the job of `request` has done so far, in its temp scope: staged,
    then moved into place, so a reader never sees half of it. OSError or a HandlerError when it
    can't be."""
    temp = request.planned.temp if request.planned is not None else None
    assert temp is not None  # a job has one
    write_said(temp, PROGRESS_FILE, to_json(progress, "a job's progress"))


def read_progress(folder: str) -> dict[str, Any] | None:
    """What the job whose temp scope is `folder` last wrote; None when it wrote nothing, its
    scope is gone, or what is there is no JSON object of this schema version."""
    return read_said(folder, PROGRESS_FILE)


def write_said(folder: str, file: str, said: Mapping[str, Any]) -> None:
    """Write what a job says of itself, JSON already, into the `file` of its temp scope `folder`: as
    `write_progress` does."""
    data = json.dumps({"schema_version": SAID_VERSION, **said}, ensure_ascii=False).encode("utf-8")
    _at_last(lambda: (temp_scope(folder, writable=True) / file).write_bytes(data))


def read_said(folder: str, file: str) -> dict[str, Any] | None:
    """What `write_said` wrote; None as for `read_progress`."""
    try:
        raw = _at_last(lambda: (temp_scope(folder, writable=False) / file).read_bytes())
        found = json.loads(raw)
    except (OSError, HandlerError, ValueError, RecursionError):
        return None
    if not isinstance(found, dict) or found.pop("schema_version", None) != SAID_VERSION:
        return None
    return found


def _at_last[T](do: Callable[[], T]) -> T:
    """`do()`, again while Windows refuses it for a moment. It replaces no file that someone reads
    just then, and opens none that is being replaced: access denied, which is not `held_open`."""
    return while_held(do, passing=lambda _: os.name == "nt")
