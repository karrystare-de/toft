"""The calls in progress of one Dispatcher: which one a thread is in and a context acts in, which
contexts are genuine, and what a handler marks on its call."""

from __future__ import annotations

import contextlib
import functools
import re
import threading
from collections.abc import Callable, Collection, Iterable, Iterator
from contextlib import AbstractContextManager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any

from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import stopped_by, surrounds
from toft.core.params import Params, secret_values, texts_of
from toft.core.redact import Scrubber
from toft.dispatch._history import History
from toft.dispatch._registry import internal_error
from toft.dispatch.executor import AfterEnd
from toft.dispatch.grants import Grants
from toft.dispatch.handler import HandlerContext
from toft.dispatch.planner import local_now
from toft.dispatch.runlog import Capture, RunLog, capturing
from toft.dispatch.scrubbing import Scrub
from toft.dispatch.writes import left_by


@dataclass
class _Telling:
    """How telling of a call's end goes: `whole` until something that keeps how it ended could not
    be told (its run's history, the operation it ends with); `cancelled`: it was a job, and its
    run is no failed one; `after`: what the executor does then (`RuntimeCall.after_end`)."""

    whole: bool = True
    cancelled: bool = False
    after: list[AfterEnd] = field(default_factory=list)


@dataclass(frozen=True)
class Frame:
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

    def write_end(self, history: History, result: ExecutionResult) -> Issue | None:
        """Finish the run of `result`, one of the call's, in `history`, with the call's log and its
        secrets taken out. A problem recording it, as a warning to add; the call then knows that
        its end was not kept (`telling.whole`)."""
        failed = history.end(
            result, scrub=self.scrub, log=self.log(), cancelled=self.telling.cancelled
        )
        self.telling.whole &= failed is None
        return failed

    def write_cancelled(
        self, history: History, run_id: str, exc: BaseException, *, recorded: bool = True
    ) -> None:
        """Ctrl-C or SIGTERM stopped run `run_id`: record it cancelled, with its log, and name
        it on `exc`. Each level names its run on the way out, so the outermost's is left. When
        that could not be recorded, the call knows that its end was not kept (`telling.whole`)."""
        if recorded:
            failed = history.cancel(run_id, type(exc).__name__, log=self.log, warnings=left_by(exc))
            self.telling.whole &= failed is None
        with contextlib.suppress(AttributeError):
            exc.toft_run_id = run_id  # type: ignore[attr-defined]


class Frames:
    """The calls in progress of one Dispatcher, on every thread, and the one context that each of
    its modules acts with. A thread that a handler started is in no call by itself: `of` says which
    of its module's it acts in, and what it marks goes to each that it may be of.

    `lock`: the Dispatcher's own RLock (`Registry` says why it is the one). Every look at the list
    of calls or at the contexts takes it, and each change: every method does but `now` and `join`,
    and `of` on a thread that has its call. `interrupted`: set from any thread, it ends what waits
    in a call (`Dispatcher.interrupt`).

    A press of Ctrl-C waits for what `running` does as a call begins and as it ends (`surrounds`):
    between two of these steps it would leave the call in the list, or its thread in the call, after
    the call is over. So also where nothing around it `finishes`, as in the block of a handler."""

    def __init__(
        self, *, lock: AbstractContextManager[object], interrupted: threading.Event
    ) -> None:
        self._lock = lock
        self._interrupted = interrupted
        # given to its module's handlers, its executor and the planner acting for it: a child call
        # is taken only from one of these
        self._contexts: dict[str, HandlerContext] = {}
        # the call this thread is inside: a child's parent is its last run
        self._frame: ContextVar[Frame | None] = ContextVar(f"toft-call-{id(self)}", default=None)
        # each module's calls in progress, oldest first: a thread a handler started has no
        # frame of its own, and takes its module's latest
        self._calls: dict[str, list[Frame]] = {}

    @surrounds
    def running(self, module: str, frame: Frame) -> Iterator[None]:
        """Run the block as `frame`, a call of `module`'s: on this thread, and as the call a
        thread one of `module`'s handlers starts belongs to."""
        token = self._frame.set(frame)
        with self._lock:
            self._calls.setdefault(module, []).append(frame)
        try:
            with stopped_by(self._interrupted):
                yield
        finally:
            with self._lock:
                self._calls[module].remove(frame)
            self._frame.reset(token)

    def now(self) -> Frame | None:
        """The call that this thread is in. None outside any, and on a thread that a handler started
        without its call's context, but while it has joined one (`of` says which it acts in)."""
        return self._frame.get()

    def join(self, frame: Frame | None) -> Callable[[], object]:
        """Have this thread act in `frame`, which `of` gave, until what this gives is called, in a
        `finally`. That is a function of C's, which a press of Ctrl-C comes after: one of toft's own
        could be stopped at its first step, and the thread would stay in the call."""
        leave = functools.partial(self._frame.set, self._frame.get())
        try:
            self._frame.set(frame)
        except BaseException:  # a press that came right after it
            leave()
            raise
        return leave

    def of(self, context: HandlerContext) -> Frame | None:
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

    def _calls_of(self, module: str) -> list[Frame]:
        """The calls of `module` in progress on any thread, the latest last."""
        with self._lock:
            return list(self._calls.get(module) or ())

    def mark_secret(self, context: HandlerContext, value: str) -> None:
        """Redact `value` from the log and history of the call `context` acts in."""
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
        """Redact each of `names` in which a secret of the call stands, whole, and each way it is
        said (`_said_as`). Give them all at once: the call's scrubber is made again for what is
        new."""
        for capture in self._captures_of(context):
            scrub = capture.scrubber.scrub
            texts = {text for name in names if scrub(name) != name for text in _said_as(name)}
            capture.add_secrets([text for text in texts if scrub(text) != text])

    def _captures_of(self, context: HandlerContext) -> list[Capture]:
        """The capture of the call `context` acts in. On a thread of its own, nothing says for sure
        which that is, and a secret must stay in none: every one of its module's."""
        self.refuse_forged(context)
        frame = self._frame.get()
        calls = self._calls_of(context.module) if frame is None else (frame,)
        return [call.capture for call in calls if call.capture is not None]

    def mark_open(self, context: HandlerContext, values: Iterable[Any]) -> None:
        """Redact nothing for `values`, binds of calls that the one `context` acts in makes; nothing
        on a thread that can't say which that is, where a value that is redacted for nothing does
        no harm."""
        self.refuse_forged(context)
        frame = self._frame.get()
        if frame is not None and frame.capture is not None:
            frame.capture.mark_open({text for value in values for text in texts_of(value)})

    def refuse_forged(self, context: HandlerContext) -> None:
        """NOT_A_HANDLER_CONTEXT unless `context` is the one that its module was given here: any
        other could act as a module that it is not of."""
        with self._lock:
            genuine = self._contexts.get(context.module) is context
        if not genuine:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "NOT_A_HANDLER_CONTEXT",
                f"a call as module {context.module!r} came with a context this Dispatcher did not "
                "give",
                "Dispatch a child call (or plan one) from a handler, through its own context: "
                "self.context.dispatch(operation, ...).",
            )

    def context(self, module: str, make: Callable[[str], HandlerContext]) -> HandlerContext:
        """The context that acts as `module`: one per module, so planning many calls keeps no more
        of them, made with `make` on first use. `make` is not kept: it is the Dispatcher's own, and
        a closed one would stay in memory until the garbage collector finds it."""
        with self._lock:
            context = self._contexts.get(module)
            if context is None:
                context = self._contexts[module] = make(module)
            return context

    def forget_contexts(self) -> None:
        """Take none of the contexts given so far any more (the Dispatcher closes)."""
        with self._lock:
            self._contexts.clear()


@contextlib.contextmanager
def caught(frame: Frame | None, *, joined: bool = False) -> Iterator[None]:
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
