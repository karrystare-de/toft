"""How far a job got, as it says itself: `progress.json` in its temp scope.

A job of an operation that keeps how its runs end (`Handler.ends_with`: a pipeline's run) writes
it as it goes (`write_progress`), each time all of it. While the job runs, `toft runs show` has it
(`progress`), whether the main that started the job lives or not. As the call ends, the operation
it ends with is told of it when there is no result to tell: its worker crashed, or the call was
stopped, be it only as main cleaned up after the job.

It is JSON the operation makes: names, counts and codes. No secret and no value of the call goes
in, and no error's message, which may quote one. Never a plan or a result: what reads it holds it
for what the job said, as it holds its log."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from toft.core.errors import HandlerError
from toft.dispatch.handler import Request
from toft.dispatch.values import temp_scope
from toft.dispatch.wire import to_json

PROGRESS_FILE = "progress.json"


def write_progress(request: Request, progress: Mapping[str, Any]) -> None:
    """Keep `progress`, all that the job of `request` has done so far, in its temp scope: staged,
    then moved into place, so a reader never sees half of it. OSError or a HandlerError when it
    can't be."""
    assert request.planned is not None and request.planned.temp is not None  # a job has one
    data = json.dumps(to_json(progress, "a job's progress"), ensure_ascii=False).encode("utf-8")
    with (temp_scope(request.planned.temp, writable=True) / PROGRESS_FILE).open("wb") as sink:
        sink.write(data)


def read_progress(folder: str) -> dict[str, Any] | None:
    """What the job whose temp scope is `folder` last wrote; None when it wrote nothing, its
    scope is gone, or what is there is no JSON object."""
    try:
        raw = (temp_scope(folder, writable=False) / PROGRESS_FILE).read_bytes()
        found = json.loads(raw)
    except (OSError, HandlerError, ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) else None
