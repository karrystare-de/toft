"""The calls in progress of one Dispatcher: which one a thread is in and a context acts in, which
contexts are genuine, and what a handler marks on its call."""

from __future__ import annotations

import contextlib
import re
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any

from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import stopped_by
from toft.core.params import Params, secret_values, texts_of
from toft.core.redact import Scrubber
from toft.dispatch._registry import internal_error
from toft.dispatch.executor import AfterEnd
from toft.dispatch.grants import Grants
from toft.dispatch.handler import HandlerContext
from toft.dispatch.planner import local_now
from toft.dispatch.runlog import Capture, RunLog, capturing
from toft.dispatch.scrubbing import Scrub


@dataclass
class _Telling:
    """How telling of a call's end goes: `whole` until something that keeps how it ended could not
    be told (its run's history, the operation it ends with); `cancelled`: it was a job, and its
    run is no failed one; `after`: what the executor does then (`RuntimeCall.after_end`)."""

    whole: bool = True
    cancelled: bool = False
    after: list[AfterEnd] = field(default_factory=list)


@dataclass(frozen=True)
class _Frame:
    """A call in progress: the runs it is inside (its own last), those of them recorded, and
    its call's capture (the log and secrets of the outermost recorded run; None for an
    unrecorded call that no recorded one holds). `owns_log`: this run keeps the log.
    `quiet`: a read with recording off (`Dispatcher.read`), whose reads are not recorded
    either. `started`: when the last recorded run started. `module` and `caller`: whose operation
    it is, and who called it (`Request.caller`). `applied`: the runs whose runtime result was
    applied in this call (`record_imported`), so none is applied twice. `operation`: the last
    run's; "" for a finished job, whose result main applies, and `tenant` the level that one was
    called at. `bounds`: what main's plan of the call allows its handler
    (`Handler.planned_in_main`); None when it had none. `telling`: how telling of its end goes.
    `at`: the call's one time (`Dispatcher.call_time`), and `days`: its params that have a day
    nobody gave it now: that one (`toft.core.params.on_day`), or the one it had before. `notes`:
    warnings for its result that its handler does not give: what went wrong around the call, though
    not in it, and what a child told its caller of (`Handler.warns_caller`). `made`: what the calls
    that it made in its caller's place gave (`Dispatcher.dispatch_as_called`)."""

    runs: tuple[str, ...]
    recorded: tuple[str, ...]
    capture: Capture | None
    module: str
    caller: str | None
    owns_log: bool = False
    quiet: bool = False
    started: datetime | None = None
    applied: set[str] = field(default_factory=set, compare=False)
    operation: str = ""
    tenant: str | None = None
    bounds: Grants | None = None
    telling: _Telling = field(default_factory=_Telling, compare=False)
    at: datetime = field(default_factory=local_now)
    days: frozenset[str] = frozenset()
    notes: list[Issue] = field(default_factory=list, compare=False)
    made: list[ExecutionResult] = field(default_factory=list, compare=False)

    def log(self) -> RunLog | None:
        """The call's log, for the run that keeps it."""
        return self.capture.log() if self.owns_log and self.capture is not None else None

    @property
    def scrub(self) -> Scrub:
        """What takes the call's secrets out of a text."""
        return (self.capture.scrubber if self.capture is not None else Scrubber()).scrub


class Frames:
    @contextlib.contextmanager
    def _in(self, module: str, frame: _Frame) -> Iterator[None]:
        """Run the block as `frame`, a call of `module`'s: on this thread, and as the call a
        thread one of `module`'s handlers starts belongs to."""
        token = self._frame.set(frame)
        with self._lock:
            self._calls.setdefault(module, []).append(frame)
        try:
            with stopped_by(self.interrupted):
                yield
        finally:
            with self._lock:
                self._calls[module].remove(frame)
            self._frame.reset(token)

    def _frame_of(self, context: HandlerContext) -> _Frame | None:
        """The call `context` acts in: this thread's, else (a thread its handler started) its
        module's latest call in progress. THREAD_HAS_NO_CALL when there are several and one is
        held to a plan: nothing tells which of them started the thread, and it must neither get
        another's answers nor do what no plan named."""
        frame = self._frame.get()
        if frame is not None:
            return frame
        calls = self._calls_of(context.module)
        several = len({call.runs[-1:] for call in calls}) > 1
        if several and any(call.bounds is not None for call in calls):
            raise internal_error(
                "THREAD_HAS_NO_CALL",
                f"a thread that a handler of {context.module} started has no call of its own, "
                f"and {context.module} has several in progress, one of them held to its plan",
                "Start the thread with its call's context: "
                "contextvars.copy_context().run(work), or pool.submit(copy_context().run, work).",
            )
        return calls[-1] if calls else None

    def _calls_of(self, module: str) -> list[_Frame]:
        """The calls of `module` in progress on any thread, the latest last."""
        with self._lock:
            return list(self._calls.get(module) or ())

    def mark_secret(self, context: HandlerContext, value: str) -> None:
        """Redact `value` from the log and history of the call `context` acts in: what
        `HandlerContext.mark_secret` calls, for a secret a handler resolved. A context this
        Dispatcher did not give is NOT_A_HANDLER_CONTEXT."""
        for capture in self._captures_of(context):
            capture.add_secrets((value,))

    def mark_planned(self, context: HandlerContext, params: Params) -> None:
        """What `params` keep secret, those of a call that is planned in the one `context` acts in,
        is a secret of that one too (`Planner.child`). Its plan, a job's record and its result say
        where the files of such a call go, long before it runs."""
        values = secret_values(params)
        for capture in self._captures_of(context):
            capture.add_planned(values)

    def secrets_of(self, context: HandlerContext) -> frozenset[str]:
        """Every secret the call `context` acts in has met so far, for who writes down what of it
        run history does not (a job's record)."""
        return frozenset().union(*(c.secrets for c in self._captures_of(context)))

    def mark_names(self, context: HandlerContext, names: Collection[str]) -> None:
        """What `HandlerContext.mark_names` calls, for each way a name is said (`_said_as`). Give
        them all at once: the call's scrubber is made again for what is new."""
        for capture in self._captures_of(context):
            scrub = capture.scrubber.scrub
            texts = {text for name in names if scrub(name) != name for text in _said_as(name)}
            capture.add_secrets([text for text in texts if scrub(text) != text])

    def _captures_of(self, context: HandlerContext) -> list[Capture]:
        """The capture of the call `context` acts in. On a thread of its own, nothing says for sure
        which that is, and a secret must stay in none: every one of its module's."""
        if not self._gave(context):
            raise _not_a_handler_context(context.module)
        frame = self._frame.get()
        calls = self._calls_of(context.module) if frame is None else (frame,)
        return [call.capture for call in calls if call.capture is not None]

    def mark_open(self, context: HandlerContext, values: Iterable[Any]) -> None:
        """What `HandlerContext.mark_open` calls, for the call `context` acts in; nothing on a
        thread that can't say which that is, where a value that is redacted for nothing does no
        harm."""
        if not self._gave(context):
            raise _not_a_handler_context(context.module)
        frame = self._frame.get()
        if frame is not None and frame.capture is not None:
            frame.capture.mark_open({text for value in values for text in texts_of(value)})

    def _gave(self, context: HandlerContext) -> bool:
        """Whether `context` is the one this Dispatcher gave its module."""
        with self._lock:
            return self._contexts.get(context.module) is context


@contextlib.contextmanager
def _caught(frame: _Frame | None, *, joined: bool = False) -> Iterator[None]:
    """Catch what this thread writes to stderr in the call's log: from the run that keeps
    it, or (`joined`) from a thread a handler started, for the child it runs."""
    if frame is None or frame.capture is None or not (frame.owns_log or joined):
        yield
        return
    with capturing(frame.capture):
        yield


def _said_as(name: str) -> tuple[str, ...]:
    """What is said of a file at `name`: the path, each folder on the way, its last name, and the
    two parts of that which storage puts a number between for a free name (`a-2.tar.gz`)."""
    last = re.split(r"[/\\]", name)[-1]
    cut = last.find(".", 1)
    parts = () if cut == -1 else (last[:cut], last[cut:])
    return (name, *map(str, PurePosixPath(name).parents), last, *parts)


def _not_a_handler_context(module: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "NOT_A_HANDLER_CONTEXT",
        f"a call as module {module!r} came with a context this Dispatcher did not give",
        "Dispatch a child call (or plan one) from a handler, through its own context: "
        "self.context.dispatch(operation, ...).",
    )
