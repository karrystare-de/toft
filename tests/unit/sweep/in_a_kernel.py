"""What the notebook of `test_kernel.py` has before its first cell: the sweep's level and its
stand-ins, in the kernel's own process."""

from __future__ import annotations

import contextlib
import pickle
import re
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from toft import session
from toft.api import method_name
from toft.core import catalog
from toft.core.errors import HandlerError
from toft.notebook import machine
from toft.storage import temp_sweep

from ..conftest import FakeMachine, watched
from .calls import VALUES
from .level import Level, Place, stand_ins

ROWS = pa.table({"id": [1, 2]})
# what a person types besides the sweep's calls, by the operation in whose level it is
MORE = {
    "a query of the lakes": (
        "dataset.fetch_all", "s.dataset.fetch_all(sql='SELECT id FROM sales.orders')"
    ),
    "a step on rows": ("pipeline.show", "s.pipeline.add(value, {'more': 'id + 100'})"),
}  # fmt: skip


class Notebook:
    """The level that a test process made (`kept`, pickled), for one call after the other."""

    def __init__(self, kept: str) -> None:
        self.level: Level = pickle.loads(Path(kept).read_bytes())
        self.at: Place | None = None
        self.stands = contextlib.ExitStack()

    def call(self, operation: str) -> str:
        """The cell that calls it, or one of `MORE`, as a person types it; `value` is what it takes
        besides its params."""
        operation, source = MORE.get(operation, (operation, ""))
        patch = self.stands.enter_context(pytest.MonkeyPatch.context())
        patch.setattr(catalog, "SYNCHRONOUS", "OFF")
        patch.setattr(temp_sweep, "clock", lambda: 0.0)
        self.stands.callback(machine.use, machine.use(FakeMachine()))
        self.stands.enter_context(stand_ins(patch, self.level.folder, self.level.behind))
        watch = self.stands.enter_context(watched())
        at = self.at = Place(self.level, operation, patch, watch)
        patch.setattr(session, "Session", lambda tenant, *_, **__: at.session(tenant))
        if source:
            return source
        given = [f"{name}={what!r}" for name, what in at.params.items()]
        given += ["value=value"] if operation in VALUES else []
        return f"s.{operation.partition('.')[0]}.{method_name(operation)}({', '.join(given)})"

    def value(self) -> Any:
        assert self.at is not None
        return VALUES.get(self.at.operation, ROWS)

    def done(self) -> None:
        assert self.at is not None
        self.at.closed()
        self.stands.close()


def as_arrow(answer: Any) -> Any:
    """What `answer.to_arrow()` gives, or what its refusal says to type instead."""
    if not hasattr(answer, "to_arrow"):
        return answer  # a fetch, which is a table
    try:
        return answer.to_arrow()
    except HandlerError as refused:
        typed = re.findall(r"[^ ]+\.to_arrow\(\)", refused.hint or "")
        assert refused.code == "RESULT_HAS_TABLES" and typed, refused
        return [eval(f"answer{one}", {"answer": answer}) for one in typed]
