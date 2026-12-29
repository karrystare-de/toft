"""The executor: what runs a `runs_in="runtime"` operation for main's Dispatcher.

One module provides it through `ModuleSpec.executor` (the `runtimes` module). The Dispatcher
builds it once, on the first runtime call, from that module's context, hands it every
runtime call as a `RuntimeCall`, and closes it with the Dispatcher.

A call that opens a cursor (fetch_many) stays open where it runs: `execute` returns its first
batch with `Outcome.cursor` set to the cursor's id (the call's run id), and the Dispatcher
then asks for each next batch (`next_batch`) and for its close (`close_cursor`). The step
that closes the cursor returns its final outcome, with `cursor` None; only that one carries
the cursor's effects, applied by then. A step that raises (a HandlerError, a bug, Ctrl-C)
must leave no cursor behind: the Dispatcher then forgets it and ends its run, so the
executor abandons it (its source closed, its effects dropped). Where the cursor lives (this
process, or a runtime's worker) is the executor's business: these calls are all the
Dispatcher sees.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

from toft.contracts import Issue
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.handler import Handler, Outcome, Request

if TYPE_CHECKING:
    from toft.dispatch.planner import Ending, Planner


type AfterEnd = Callable[[bool], Issue | None]


@dataclass(frozen=True)
class RuntimeCall:
    """One runtime call: the parsed request, the handler class that runs it, and the module
    configs main was given (the executor sends a runtime those it needs). `planner`: what main's
    own plan of it had heard when it said the call is a job (`Planner.as_job`); `ending`: what
    the operation it ends with is told, to which the executor adds how far the job got
    (`toft.dispatch.calls.keep_progress`), and, for any job, whether it was cancelled. `after_end`:
    what the executor leaves the Dispatcher to do once it has told of the call's end, with whether
    all that keeps it has it (run history, the operation the call ends with); a problem doing so is
    a warning of the call."""

    request: Request
    handler: type[Handler]
    configs: Mapping[str, ModuleConfig] = field(repr=False)
    planner: Planner | None = field(default=None, repr=False)
    ending: Ending | None = field(default=None, repr=False)
    after_end: list[AfterEnd] = field(default_factory=list, repr=False)

    @property
    def tells_its_end(self) -> bool:
        """Whether an operation is told how the call ended (`Handler.ends_with`), so what it had
        done until it was stopped matters."""
        return self.ending is not None and self.ending.params is not None


class Executor(Protocol):
    """Runs the runtime operations of one Dispatcher, each in a runtime."""

    def execute(self, call: RuntimeCall) -> Outcome:
        """Run the call in a runtime and return its outcome; for a call that opens a cursor,
        its first batch, with `Outcome.cursor` set while the cursor stays open."""
        ...

    def next_batch(self, cursor_id: str, size: int | None) -> Outcome:
        """The next batch of an open cursor: up to `size` rows (None: the cursor's own size)
        in `value`, `cursor` set while it stays open. The batch in which the source runs out
        closes the cursor: its outcome is the cursor's final one. CURSOR_NOT_FOUND for an id
        with no open cursor. Raising anything else abandons the cursor first: a
        KeyboardInterrupt too, which each step ends in once `Dispatcher.interrupted` is set."""
        ...

    def close_cursor(self, cursor_id: str) -> Outcome:
        """Close an open cursor: cancel its source and return its final outcome, its effects
        applied. CURSOR_NOT_FOUND for an id with no open cursor. Raising anything else
        abandons the cursor first."""
        ...

    def drain(self) -> None:
        """A safe point of main's Dispatcher, between its top-level calls: give back what
        the values and batches released since held (their temp scopes, their files). Never
        raises: what it cannot give back is logged, and the session's closing sweep takes it."""
        ...

    def close(self) -> None:
        """Release everything the executor holds (workers, temp space, cursors still open,
        whose effects are dropped: the Dispatcher closes its cursors first)."""
        ...


def no_executor(cls: type[Handler] | None) -> HandlerError:
    """The refusal of a runtime call, or of staging a file for one, where no module provides
    an executor."""
    what = f"{cls.name} runs" if cls else "this operation runs"
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "NO_EXECUTOR",
        f"{what} in a runtime, and no module here provides one",
        "Run it in a session opened with toft.init(): its runtimes module runs it in a runtime.",
    )


def cursor_not_found(cursor_id: str) -> HandlerError:
    """The refusal of a step on an id with no open cursor."""
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CURSOR_NOT_FOUND",
        f"no cursor {cursor_id} is open",
        "A cursor closes when its rows run out, when it is closed, when its session ends or "
        "changes environment, and when Ctrl-C answers the CLI's `more?`: open a new one with "
        "<module>.fetch_many(...).",
    )
