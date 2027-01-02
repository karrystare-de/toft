"""The fetch verbs every module that reads data shares: `fetch_one`, `fetch_many`, `fetch_all`.

A module writes one `FetchHandler` subclass with one method, `batches(params, context)`, that
yields `pyarrow.RecordBatch`es, and registers its `verbs()`: three runtime operations at S0
built from it, each returning a value. No module writes its own cursor.

- `<module>.fetch_one` returns the first row as a one-row table, then closes the source.
- `<module>.fetch_many` opens a cursor and returns its first `size` rows. The cursor
  (`SourceCursor`) stays where the call runs and keeps its place between batches; main asks
  for each next batch through `Dispatcher.next_batch`. A source that runs in main (dataset's
  lake rows, ADR 0004) opens its cursor in main when main calls it: main's Dispatcher holds
  it (`HeldCursor`) and serves its batches from memory, with no runtime.
- `<module>.fetch_all` returns every row up to `max_rows`. At the cap the call is PARTIAL
  with TRUNCATED, and the source is cancelled. With `to=` it writes every row to that lake
  table instead, through the `dataset.write` child its plan declares
  (`Planner.fetch_targets`, with `lake_write_params`): the rows go to it as a
  `pyarrow.RecordBatchReader`, read as the write asks, never all held at once, at the level
  the plan gave it (`planned_classification`): a source whose rows turn out stricter is
  CLASSIFICATION_NOT_PLANNED, and one with no records writes nothing (NO_RECORDS). The call
  returns that write's report as `written`. A child call may have them kept instead as a
  Parquet file in its caller's temp scope (`to_parquet`, `toft.dispatch.values.shared_file`),
  written as they come: every row, or the first `max_rows`.

A source that reads a file from outside toft stages it in `stage_source`, the plan's last
step: after the source's own `plan()` and fetch_all's write, so a call they refuse copies
nothing. A source that reads one remote file names its download instead (`remote_file`): the
call is then a shortcut, a child download into its temp scope and a child `files.fetch_*`
(`toft.dispatch.shortcuts`), and `batches` is never asked.

Closing the generator `batches` returned is how a verb cancels the source, so `batches` must
release what it opened in a `finally`. pyarrow is imported where it is used: main's CLI
imports this module and should start fast.
"""

from __future__ import annotations

import dataclasses
import functools
import inspect
import itertools
import logging
import math
import time
from abc import abstractmethod
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Literal, NamedTuple, Protocol

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.classification import LEVELS, Classification, strictest
from toft.core.config import ModuleConfig, at_least
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import last
from toft.core.params import Params
from toft.dispatch.downloads import call_scope
from toft.dispatch.handler import (
    Handler,
    HandlerContext,
    Outcome,
    Request,
    Returns,
    raised_or_errors,
)
from toft.dispatch.shortcuts import Calls, RemoteFile
from toft.dispatch.values import shared_file, write_parquet

if TYPE_CHECKING:
    import pyarrow as pa

    from toft.core.scoped_paths import ScopedPath
    from toft.dispatch.planner import Planner

log = logging.getLogger("toft.fetch")
worked_clock = time.perf_counter  # what a source's own seconds are read from

WriteMode = Literal["append", "overwrite", "merge"]
LAKE_WRITE = "dataset.write"  # what fetch_all(to=) plans: the dataset plugin's lake write
# a lake table (alias.table): the dataset plugin's artifact type, the field type its name
# completes as, and a type `@last` fills; core's, so main without the plugin knows it too
LAKE_TABLE = "lake_table"
WRITE_TO = "to"  # fetch_all's param naming the lake table its rows go to
# and the one, a child call's only, naming the file in its caller's temp scope that they go to
TO_PARQUET = "to_parquet"
TRUNCATED = "TRUNCATED"  # fetch_all's warning at max_rows


class Ask(Protocol):
    """`planner.ask` while planning, or a job's child dispatch answered from the ticket: a
    read's report, the same calls on both sides."""

    def __call__(self, operation: str, /, **params: Any) -> Mapping[str, Any]: ...


class Asking:
    """An `Ask` where a handler runs: its own child dispatch, a read's report (in a job,
    answered from the ticket, as the plan asked it)."""

    def __init__(self, context: HandlerContext) -> None:
        self._context = context

    def __call__(self, operation: str, /, **params: Any) -> Mapping[str, Any]:
        return self._context.dispatch(operation, **params).report


class LakeTarget(Protocol):
    """What `Planner.fetch_targets` reads of fetch_all's params: `to`, `mode`, `keys` and
    `allow_classification`."""

    @property
    def to(self) -> str | None: ...

    @property
    def mode(self) -> str: ...

    @property
    def keys(self) -> tuple[str, ...]: ...

    @property
    def allow_classification(self) -> Classification | None: ...


def lake_write_params(
    params: LakeTarget, classification: Classification | None, level_from: str | None = None
) -> dict[str, Any]:
    """The params of fetch_all's `dataset.write` child, with the rows' level and what set it:
    what `Planner.fetch_targets` plans and the job runs, the same on both sides, so the child
    that runs is the one granted."""
    return {
        "table": params.to,
        "mode": params.mode,
        "keys": params.keys,
        "allow_classification": params.allow_classification,
        "classification": classification,
        "level_from": level_from,
    }


@dataclass(frozen=True, kw_only=True)
class FetchConfig(ModuleConfig):
    """What every fetching module's config extends."""

    max_rows: int = field(
        default=1_000_000,
        metadata={"help": "fetch_all stops here: the call is then PARTIAL with TRUNCATED."},
    )
    fetch_size: int = field(
        default=10_000, metadata={"help": "fetch_many's rows per batch, when a call names none."}
    )
    cursor_idle_s: float = field(
        default=600,
        metadata={
            "help": "A cursor main holds (a source that runs in main) closes after this many "
            "seconds without a request, at the session's next call. A runtime's cursor follows "
            "the runtimes config's cursor_idle_s."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        for name in ("max_rows", "fetch_size"):
            at_least(self, name, 1)
        if not 0 < self.cursor_idle_s < math.inf:  # NaN is refused too
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_CONFIG",
                f"{type(self).__name__}.cursor_idle_s must be a number of seconds above 0",
                "Set `cursor_idle_s` above 0 (default: 600).",
            )


def _at_least_one(name: str, value: int | None) -> None:
    if value is not None and value < 1:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"`{name}` must be 1 or more",
            f"Pass `{name}` of 1 or more, or leave it out for the module's default.",
        )


class BatchReader:
    """A source's record batches, handed out `size` rows at a time: a batch larger than asked
    for is split, and its rest comes first in the next take."""

    def __init__(self, batches: Iterator[pa.RecordBatch]) -> None:
        import pyarrow as pa

        self._source = batches
        self._rest: pa.RecordBatch | None = None
        self._seen = False
        self._failed: BaseException | None = None  # a look ahead's failure, for the next take
        self.schema: pa.Schema = pa.schema([])  # the first batch's, once one came
        self.worked = 0.0  # the seconds that the source took, and not who reads it
        self.done = False  # the source has no more rows (or was closed)

    def take(self, size: int) -> pa.Table:
        """Up to `size` rows; fewer only when the source runs out, which sets `done`."""
        import pyarrow as pa

        parts: list[pa.RecordBatch] = []
        wanted = size
        while wanted > 0 and not self.done:
            batch = self._next()
            if batch is None:
                self.done = True
                break
            if batch.num_rows > wanted:
                batch, self._rest = batch.slice(0, wanted), batch.slice(wanted)
            parts.append(batch)
            wanted -= batch.num_rows
        return pa.Table.from_batches(parts, schema=self.schema)

    def batches(self) -> Iterator[pa.RecordBatch]:
        """The source's batches as they come, each whole, until it runs out (`done`)."""
        while not self.done:
            batch = self._next()
            if batch is None:
                self.done = True
                return
            yield batch

    def look_ahead(self) -> None:
        """Read the next rows now, so `done` is set by the batch in which the source runs
        out: that batch is the last one. A failure there is raised by the next take, so the
        rows already taken still go out."""
        while not self.done and self._rest is None and self._failed is None:
            try:
                batch = self._next()
            except Exception as exc:  # the next take raises it, as if it read it itself
                self._failed = exc
                return
            if batch is None:
                self.done = True
            elif batch.num_rows:
                self._rest = batch

    def _next(self) -> pa.RecordBatch | None:
        if self._failed is not None:
            failed, self._failed = self._failed, None
            raise failed
        if self._rest is not None:
            batch, self._rest = self._rest, None
            return batch
        began = worked_clock()
        try:
            batch = next(self._source)
        except StopIteration:
            return None
        finally:
            self.worked += worked_clock() - began
        if not self._seen:
            self.schema, self._seen = batch.schema, True
        elif not batch.schema.equals(self.schema):
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "SCHEMA_CHANGED",
                "the source's batches do not share one schema",
                "A module's batches() must yield every batch with the first batch's columns "
                "and types; report it to the plugin's author with the run id.",
            )
        return batch

    def close(self) -> Issue | None:
        """Close the source: a generator's `finally` runs, so a query is cancelled. A failure
        is a warning naming the error's type only: the rows already read are complete."""
        self.done, self._rest, self._failed = True, None, None
        close = getattr(self._source, "close", None)
        if close is None:  # a plain iterator holds nothing to release
            return None
        try:
            close()
        except Exception as exc:  # the source's own cleanup failed: its message may hold values
            return Issue(
                "SOURCE_NOT_CLOSED",
                f"{type(exc).__name__} while closing the source",
                "The rows read are complete. The source may hold a connection or a file "
                "until the runtime ends; if this repeats, report it with the run id.",
            )
        return None


class SourceCursor:
    """fetch_many's open source, kept where the call runs until it closes (a ticket's run, or
    main's Dispatcher for a source that runs in main, `HeldCursor`): it hands out the next
    batch on each request and keeps its place. `idle_s`: how long main holds it without a
    request (its module's `cursor_idle_s`)."""

    def __init__(
        self,
        handler: FetchHandler,
        reader: BatchReader,
        size: int,
        first: pa.Table,
        *,
        idle_s: float,
    ) -> None:
        self.size = size  # rows per batch when a request names none
        self.first = first  # the batch taken when the cursor opened
        self.rows = first.num_rows  # rows handed out so far
        self.batches = int(first.num_rows > 0)  # batches handed out that held rows
        self.module = handler.module
        self.idle_s = idle_s
        self._handler = handler
        self._reader = reader
        self._look_ahead()  # a cursor whose first batch holds every row is done at once

    def __repr__(self) -> str:
        return f"SourceCursor({self._handler.name}, rows={self.rows}, done={self.done})"

    @property
    def done(self) -> bool:
        return self._reader.done

    def take(self, size: int | None = None) -> pa.Table:
        """The next batch: up to `size` rows (default: the cursor's own size). The batch in
        which the source runs out is the last one: `done` is set with it."""
        table = self._reader.take(size or self.size)
        self._look_ahead()
        self.rows += table.num_rows
        self.batches += int(table.num_rows > 0)
        return table

    def _look_ahead(self) -> None:
        if not self._handler.may_have_more():
            self._reader.look_ahead()

    @property
    def metrics(self) -> dict[str, float]:
        """What its run keeps of it: the rows and the batches handed out, and the seconds its
        source worked. Who reads may look at the first rows for minutes: that is no time of its
        query's."""
        seconds = round(self._reader.worked, 3)
        return {"rows": self.rows, "batches": self.batches, "seconds": seconds}

    def empty(self) -> pa.Table:
        """No rows, with the source's columns."""
        return self._reader.schema.empty_table()

    def abandon(self) -> None:
        """Close the source on the way out (Ctrl-C or a bug): a failure to close is logged,
        its code and type only."""
        problem = self._reader.close()
        if problem is not None:
            log.warning("%s in %s: %s", problem.code, self._handler.name, problem.message)

    def close(self) -> Outcome:
        """Close the source; the cursor's final report, warnings and `metrics`."""
        problem = self._reader.close()
        return Outcome(
            report=dict(self._handler.source_report()),
            warnings=(*((problem,) if problem else ()), *self._handler.source_warnings()),
            metrics=self.metrics,
        )


class HeldCursor:
    """A cursor main holds: fetch_many of a source that runs in main, called from main
    (dataset's lake rows, ADR 0004). Main's Dispatcher keeps it beside the cursor's run and
    serves each step from memory, as a runtime serves its own (`TicketRun`): the batch in
    which the source runs out closes it, as does `close()`. It is idle once no request came
    for its module's `cursor_idle_s`; the Dispatcher then closes it at the next safe point
    (the session's next call, or its end), as it closes a runtime's idle cursor. `opened` is
    the opening call's outcome, whose value is the source's cursor; `shut_down` shuts down
    the handler the cursor has to itself, once its source is closed, and says what failed."""

    def __init__(
        self, cursor_id: str, opened: Outcome, *, shut_down: Callable[[], Sequence[Issue]]
    ) -> None:
        assert isinstance(opened.value, SourceCursor)
        self.cursor_id = cursor_id
        self._opened = opened
        self._source: SourceCursor = opened.value
        self._shut_down = shut_down
        self._last = time.monotonic()  # the last request, which an idle wait counts from
        self._idled = False

    def __repr__(self) -> str:
        return f"HeldCursor({self.cursor_id}, {self._source!r})"

    def opening(self) -> Outcome:
        """The opening call's outcome, its first batch as the value: open (`cursor`), or
        closed at once when that batch held every row."""
        first = self._source.first
        if self._source.done:
            return dataclasses.replace(self.close(), value=first)
        return dataclasses.replace(self._opened, value=first, cursor=self.cursor_id)

    def step(self, size: int | None) -> Outcome:
        """The next batch, up to `size` rows (default: the cursor's own size). The batch the
        source runs out in closes it, as does a source that fails: FAILED with its error."""
        self._last = time.monotonic()
        try:
            table = self._source.take(size)
        except HandlerError as exc:  # the source failed: the cursor ends FAILED
            return dataclasses.replace(
                self.close(Issue.from_error(exc)), value=self._source.empty()
            )
        finally:
            self._last = time.monotonic()  # a long batch is not idle time
        if self._source.done:
            return dataclasses.replace(self.close(), value=table)
        return Outcome(value=table, cursor=self.cursor_id)

    def idle_reason(self, now: float) -> Issue | None:
        """Why the cursor is to close, once it got no request for `idle_s`: what a later
        step on its id says. None while it is in use."""
        idle_s = self._source.idle_s
        if now - self._last < idle_s:
            return None
        self._idled = True
        return Issue.from_error(
            HandlerError(
                ErrorCategory.NOT_FOUND,
                "CURSOR_NOT_FOUND",
                f"cursor {self.cursor_id} was closed: it got no request for {idle_s:g} s",
                f"See what it fetched: toft runs show {self.cursor_id}. Open a new one with "
                f"{self._source.module}.fetch_many; to keep cursors open longer, raise the "
                f"{self._source.module} config cursor_idle_s.",
            )
        )

    def close(self, failure: Issue | None = None) -> Outcome:
        """Close the source: the cursor's final outcome, the opening call's with the source's
        report, warnings and `metrics` added, FAILED with `failure` or with an error the source's
        report raised."""
        opened, source = self._opened, self._source
        report, warnings = dict(opened.report), list(opened.warnings)
        try:
            final = source.close()
        except HandlerError as exc:  # its report failed: the rows handed out are complete
            failure = failure or Issue.from_error(exc)
        else:
            report.update(final.report)
            warnings += final.warnings
        finally:
            warnings += self._shut_down()
        if self._idled:
            warnings.append(_idled(source))
        return dataclasses.replace(
            opened,
            status=Status.FAILED if failure else opened.status,
            report=report,
            warnings=tuple(warnings),
            errors=(*opened.errors, *((failure,) if failure else ())),
            metrics={**opened.metrics, **source.metrics},
            value=None,
            cursor=None,
        )

    def abandon(self) -> None:
        """Close the source and shut its handler down with nothing reported: Ctrl-C or a bug
        stopped a step, or the session ended while a close was stopped. What failed is
        logged."""
        try:
            self._source.abandon()
        finally:
            for problem in self._shut_down():
                log.warning("%s: %s", problem.code, problem.message)


def _idled(source: SourceCursor) -> Issue:
    return Issue(
        "CURSOR_IDLE_CLOSED",
        f"the cursor got no request for {source.idle_s:g} s, so it was closed; what it "
        "fetched until then is complete",
        f"To keep cursors open longer, raise the {source.module} config cursor_idle_s.",
    )


class FetchHandler(Handler):
    """Base of a module's fetch verbs. Subclass it once per module: set `module` and
    `source_cls` (the params that name what to read), write `batches()`, and register
    `verbs()`. Each verb's params are `source_cls` plus the verb's own."""

    runs_in = "runtime"
    safety_tier = "S0"
    returns = Returns.VALUE
    source_cls: ClassVar[type[Params]] = Params
    # whether `source_report` is whole once the first batch is read: an open cursor then has it too
    reports_at_once: ClassVar[bool] = False
    _request: Request | None = None  # the call being read, while its verb runs

    @property
    def request(self) -> Request:
        """The call being read: set by its verb before `batches` runs, and cleared when the
        call ends. What a source finds by the call's own params needs it
        (`files.staged_file(self.request, params.outside)`). REQUEST_OUTSIDE_A_CALL outside
        a call: a value kept from an earlier call would be another call's."""
        if self._request is None:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "REQUEST_OUTSIDE_A_CALL",
                f"{type(self).__name__}.request was read outside a call",
                "Read it in batches(), which a verb runs while its call reads the source.",
            )
        return self._request

    def batches(self, params: Params, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        """Yield the source's rows as record batches with one schema; with no rows, one
        empty batch with the schema. Release what you open in a `finally`: closing the
        generator is how a verb cancels the source. The call is `self.request`. Only a source
        whose `remote_file` names a file for every call leaves it out."""
        raise NotImplementedError(f"{type(self).__name__} reads rows only through remote_file()")

    def source_report(self) -> Mapping[str, Any]:
        """Optional: what the call's report says about the source, asked once it is closed, and
        for `reports_at_once` as a cursor opens."""
        return {}

    def first_rows(self, params: Params) -> int | None:
        """How many rows the call reads first, for a source that reads ahead (a database's
        fetch size, a scan that types the columns) to read no more: fetch_one 1, fetch_many
        its first batch, fetch_all max_rows and one more (which says the source has more).
        None: every row (fetch_all(to=)). Set by each verb; fetch_many reads on past it."""
        return None

    def may_have_more(self) -> bool:
        """Optional: True while the source may have rows after those it gave and can say so
        without reading on (an API's answer that names its next page). A cursor then reads on
        only for the batch that needs it, and its last batch may hold no rows. False, the
        default: a cursor reads one batch ahead, so the batch the source runs out in says so."""
        return False

    def source_warnings(self) -> Sequence[Issue]:
        """Optional: problems the source met without stopping (a part it could not read and
        skipped), asked once it is closed, as `source_report`; the call's warnings. Name
        what was skipped and the error's type, never its message: it can hold values."""
        return ()

    def refuse_write(self, params: Params, write: Mapping[str, Any]) -> None:
        """Optional: refuse `to=`'s write (`write`: its params, the rows' planned level in
        them) before any row is read, when the source can tell it would be refused (a lake
        source knows the lakes' levels): raise its HandlerError. The write checks again."""

    def source_classification(self, params: Params) -> Classification | None:
        """Optional: the level of the data the source gives (the scope's or the lake's, the
        profile's), set on what fetch_one and fetch_all return (`Outcome.classification`) and
        on a cursor's run, which main gets when the cursor closes. Asked once the first rows
        are read. None: the source names none."""
        return None

    @classmethod
    def planned_classification(cls, params: Params, ask: Ask) -> Classification | None:
        """Optional: the level `source_classification` will give, known while planning, from
        main's answers (`ask`: `planner.ask` in the plan, the ticket's answers in the job, so
        both agree). fetch_all(to=) plans its write at this level, and refuses rows that turn
        out stricter (CLASSIFICATION_NOT_PLANNED). Ask only what `plan()` asks. None: the plan
        knows none (then any level the source reports is refused for `to=`)."""
        return None

    @classmethod
    def classification_origin(cls, params: Params, ask: Ask) -> str | None:
        """Optional: what sets the rows' level, in a few words (`lake sales, where they are
        read from`), asked as `planned_classification` is; a write's CLASSIFICATION_BLOCKED
        hint starts with it."""
        return None

    def source_label(self, params: Params) -> str:
        """What a message calls the source (`the source`; a file source names its file)."""
        return "the source"

    def no_records_fix(self, params: Params) -> str:
        """NO_RECORDS's hint: how to fix a source that held no records, in its own terms (a
        file source: check the file and its records option; a query: check its filter)."""
        return (
            "Nothing to do if the source was empty this time; otherwise check that the call "
            "reads what you meant (its params), and run it again."
        )

    @classmethod
    def remote_file(cls, params: Params) -> RemoteFile | None:
        """Optional: the remote file this call downloads, then reads with `files.fetch_*`
        (a shortcut). Its rows' level is `planned_classification`, set by
        `classification_origin`; both children are planned, so this source's own `plan()`
        and `batches` are never asked. None: `batches` reads the rows."""
        return None

    @classmethod
    def stage_source(cls, params: Params, planner: Planner) -> None:
        """Optional: copy what the source reads from outside toft into the call's temp scope
        (`planner.stage(params.outside)`). The verbs plan it last, after the source's own
        `plan()` and fetch_all's `to=` write, so a call those refuse copies nothing."""

    @classmethod
    def verbs(cls) -> tuple[type[Handler], type[Handler], type[Handler]]:
        """`<module>.fetch_one`, `fetch_many` and `fetch_all`, built from this source, which
        reads rows itself (`batches`) or names a remote file (`remote_file`): TypeError for one
        that does neither."""
        own, base = (cls.batches, cls.remote_file.__func__), FetchHandler
        if own == (base.batches, base.remote_file.__func__):
            raise TypeError(f"{cls.__name__} has neither batches() nor remote_file()")
        return (_verb(cls, FetchOne), _verb(cls, FetchMany), _verb(cls, FetchAll))


class _Verb(FetchHandler):
    """What the three verbs share; `verbs()` combines one with the module's source."""

    op: ClassVar[str]
    help_line: ClassVar[str]  # the first line of the operation's help

    @classmethod
    def own_fields(cls) -> list[tuple[str, Any, Any]]:
        """The verb's own params, made fresh for each module (a dataclass field is not
        shared between classes)."""
        return []

    @classmethod
    def validate_params(cls, params: Any) -> None:
        """The verb's own refusals of its params, which need no answer: asked while planning
        and again where the call runs (main runs a main source's verbs unplanned)."""
        _no_target_level(params, cls.module)

    @classmethod
    def plan(cls, params: Any, planner: Planner) -> None:
        cls.validate_params(params)
        file = cls.remote_file(params)
        if file is not None:
            cls._calls(file, params, planner.config, planner.call_scope, planner.ask).plan(planner)
            return
        super().plan(params, planner)  # the source's own plan
        cls._plan_write(params, planner)
        cls.stage_source(params, planner)

    @classmethod
    def _plan_write(cls, params: Any, planner: Planner) -> None:
        """What the verb writes: fetch_all's `to=`."""

    @classmethod
    def limits(cls, params: Any, config: FetchConfig) -> dict[str, Any]:
        """The verb's own params with `config`'s defaults filled in: what a shortcut's
        `files.fetch_*` of the same verb takes, so its module's config sets no limit."""
        return {}

    @classmethod
    def _calls(
        cls, file: RemoteFile, params: Any, config: ModuleConfig, scope: str, ask: Ask
    ) -> Calls:
        """A shortcut's two child calls, made the same in the plan and in the job."""
        return Calls(
            file=file,
            scope=scope,
            verb=cls.op,
            limits=cls.limits(params, _fetch_config(config, cls.module)),
            classification=cls.planned_classification(params, ask),
            level_from=cls.classification_origin(params, ask),
        )

    def on_handle(self, request: Request) -> Outcome:
        file = self.remote_file(request.params)
        if file is None:
            return self.read_source(request)
        self.validate_params(request.params)
        temp = None if request.planned is None else request.planned.temp
        calls = self._calls(
            file, request.params, self.context.config, call_scope(temp), Asking(self.context)
        )
        got, read = calls.run(self.context)
        report = {k: v for k, v in got.report.items() if k != "dry_run"}
        return Outcome(
            read.status,
            {**report, **read.report},
            (*got.warnings, *(self._own(w, calls.limits) for w in read.warnings)),
            metrics={**got.metrics, **read.metrics},
            value=read.value,
            classification=calls.classification,
        )

    @classmethod
    def _own(cls, warning: Issue, limits: Mapping[str, Any]) -> Issue:
        """A shortcut's read's warning, in the words of the call that was made."""
        return warning

    @abstractmethod
    def read_source(self, request: Request) -> Outcome:
        """Run the verb over the source's own `batches`."""

    def _config(self) -> FetchConfig:
        return _fetch_config(self.context.config, self.module)

    def _open(self, params: Params) -> BatchReader:
        self._config()  # every verb refuses a module without a FetchConfig, alike
        return BatchReader(self.batches(params, self.context))

    def _reading(self, request: Request, read: Callable[[Params, BatchReader], Outcome]) -> Outcome:
        """Open the source of `request` and `read` it. A source error fails the call with the
        source closed (`_failed`); a bug or Ctrl-C closes it on the way out (`_abort`)."""
        self._request, params = request, request.params
        try:
            self.validate_params(params)
            reader = self._open(params)
            try:
                return read(params, reader)
            except HandlerError as exc:
                return self._failed(exc, reader)
            except BaseException:
                self._abort(reader)
                raise
        finally:
            self._request = None

    def _failed(
        self,
        exc: HandlerError,
        reader: BatchReader,
        classification: Classification | None = None,
    ) -> Outcome:
        """The source failed while it was read, or its rows were refused (`classification`:
        their level, which the failed call keeps): close it, and keep both problems."""
        problem = reader.close()
        return Outcome(
            Status.FAILED,
            dict(self.source_report()),
            warnings=(*((problem,) if problem else ()), *self.source_warnings()),
            errors=(Issue.from_error(exc),),
            classification=classification,
        )

    def _abort(self, reader: BatchReader) -> None:
        """A bug or Ctrl-C while reading: close the source on the way out. The exception
        goes on; a failure to close is logged (its code and type only), not dropped."""
        problem = reader.close()
        if problem is not None:
            log.warning("%s in %s: %s", problem.code, self.name, problem.message)

    def _outcome(
        self,
        params: Params,
        table: pa.Table,
        warnings: list[Issue],
        status: Status = Status.SUCCESS,
    ) -> Outcome:
        return Outcome(
            status,
            dict(self.source_report()),
            (*warnings, *self.source_warnings()),
            metrics={"rows": table.num_rows},
            value=table,
            classification=self.source_classification(params),
        )


class IntoTable(NamedTuple):
    """What became of `into_lake_table`'s write: its result, its errors as the caller's own, and how
    many rows it was sent."""

    done: ExecutionResult
    errors: tuple[Issue, ...]
    rows: int


def into_lake_table(
    context: HandlerContext,
    schema: pa.Schema,
    batches: Iterator[pa.RecordBatch],
    write: Mapping[str, Any],
) -> IntoTable:
    """Every row of `batches`, as they come, to a lake table through the `dataset.write` child that
    `write` gives the params of: in a job the one its plan declared. A source that fails on the way
    raises its own error, not the write's."""
    import pyarrow as pa

    sent = _Sent()
    rows = pa.RecordBatchReader.from_batches(schema, sent.counted(batches))
    done = last(context.dispatch)(LAKE_WRITE, rows, check=False, **write)
    if not done.ok and sent.failed is not None:
        raise sent.failed
    return IntoTable(done, raised_or_errors(done), sent.rows)


@dataclass
class _Sent:
    """What a write to a lake table read of the source: its rows, and the source's own error,
    should it fail as the write reads it."""

    rows: int = 0
    failed: HandlerError | None = None

    def counted(self, batches: Iterator[pa.RecordBatch]) -> Iterator[pa.RecordBatch]:
        try:
            for batch in batches:
                self.rows += batch.num_rows
                yield batch
        except HandlerError as exc:
            self.failed = exc
            raise


def _fetch_config(config: ModuleConfig, module: str) -> FetchConfig:
    if not isinstance(config, FetchConfig):
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "NOT_A_FETCH_CONFIG",
            f"module {module!r} has a {type(config).__name__}, not a FetchConfig",
            f"Make the config class of `{module}` extend toft.dispatch.FetchConfig.",
        )
    return config


def _allow_classification_field(help: str) -> tuple[str, Any, Any]:
    return (
        "allow_classification",
        Classification | None,
        field(default=None, metadata={"help": help}),
    )


# fetch_one and fetch_many write nothing: they take the param to say so, and refuse any value
_NOT_HERE = (
    "Only for fetch_all with `to`. Leave it out: rows are returned whatever their classification."
)


def _no_target_level(params: Any, module: str) -> None:
    """INVALID_PARAMS for `allow_classification` without `to`: levels are checked only
    where data is written, so it says something only of the target `to=` writes."""
    if params.allow_classification is not None and getattr(params, "to", None) is None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "`allow_classification` lets the target `to=` writes take stricter data, "
            "and no `to` is given",
            f"Leave out allow_classification: a fetch returns its rows whatever their "
            f"classification. Pass it with {module}.fetch_all(..., to=<lake table>) to write them.",
        )


class FetchOne(_Verb):
    op = "fetch_one"
    help_line = "Fetch the first row alone, as a table of one row."

    @classmethod
    def own_fields(cls) -> list[tuple[str, Any, Any]]:
        return [_allow_classification_field(_NOT_HERE)]

    def first_rows(self, params: Params) -> int | None:
        return 1

    def read_source(self, request: Request) -> Outcome:
        return self._reading(request, self._first)

    def _first(self, params: Params, reader: BatchReader) -> Outcome:
        table = reader.take(1)
        problem = reader.close()
        return self._outcome(params, table, [problem] if problem else [])


class FetchMany(_Verb):
    op = "fetch_many"
    returns = Returns.CURSOR
    help_line = (
        "Fetch the rows in batches of `size`: a cursor gives the next one until it is closed."
    )

    @classmethod
    def own_fields(cls) -> list[tuple[str, Any, Any]]:
        size = field(
            default=None,
            metadata={
                "help": "Rows per batch (default: the module's fetch_size).",
                "only_how": True,
            },
        )
        return [("size", int | None, size), _allow_classification_field(_NOT_HERE)]

    @classmethod
    def validate_params(cls, params: Any) -> None:
        _at_least_one("size", params.size)
        super().validate_params(params)

    def first_rows(self, params: Any) -> int | None:
        return params.size or self._config().fetch_size

    @classmethod
    def limits(cls, params: Any, config: FetchConfig) -> dict[str, Any]:
        return {"size": params.size or config.fetch_size}

    def read_source(self, request: Request) -> Outcome:
        size = request.params.size or self._config().fetch_size
        return self._reading(request, functools.partial(self._cursor, size=size))

    def _cursor(self, params: Params, reader: BatchReader, *, size: int) -> Outcome:
        first = reader.take(size)
        # the cursor's run keeps the level: main reads it from the call when it closes
        level = self.source_classification(params)
        idle_s = self._config().cursor_idle_s
        cursor = SourceCursor(self, reader, size, first, idle_s=idle_s)
        report = dict(self.source_report()) if self.reports_at_once else {}
        return Outcome(value=cursor, report=report, classification=level)


class FetchAll(_Verb):
    op = "fetch_all"
    help_line = "Fetch all rows as one table, up to `max_rows`, or write them to a lake table."
    changes_with = (f"--{WRITE_TO}",)

    @classmethod
    def own_fields(cls) -> list[tuple[str, Any, Any]]:
        def meta(default: Any, text: str) -> Any:
            return field(default=default, metadata={"help": text})

        cap = "Stop after this many rows (default: the module's max_rows). Not with `to`."
        to = "Write every row to this lake table (alias.table) instead of returning them."
        return [
            ("max_rows", int | None, meta(None, cap)),
            # completes as the lake tables, @last too, once the dataset module lists them
            (
                WRITE_TO,
                str | None,
                field(default=None, metadata={"help": to, "complete": LAKE_TABLE, "makes": True}),
            ),
            ("mode", WriteMode, meta("append", "How `to` is written (merge: by `keys`).")),
            ("keys", tuple[str, ...], meta((), "The key columns of a merge into `to`.")),
            _allow_classification_field(
                "Let the lake table of `to` take data up to this classification, for "
                "this call. Not without `to`."
            ),
            (TO_PARQUET, str | None, field(default=None, metadata={"internal": True})),
        ]

    @classmethod
    def validate_params(cls, params: Any) -> None:
        _at_least_one("max_rows", params.max_rows)
        if params.to is not None and params.to_parquet is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "the rows go to a lake table (`to`) or to a file (`to_parquet`), not to both",
                "Pass one of them.",
            )
        if params.to is None and (params.mode != "append" or params.keys):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "`mode` and `keys` say how `to` is written, and no `to` is given",
                "Leave out mode and keys to get the table, or pass to=<lake table>.",
            )
        if params.to is not None and params.max_rows is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "`max_rows` caps the table fetch_all returns, and `to` writes every row",
                "Leave out max_rows to write every row to the lake table, or read the first "
                f"rows with {cls.module}.fetch_many.",
            )
        super().validate_params(params)

    @classmethod
    def _plan_write(cls, params: Any, planner: Planner) -> None:
        """`to=`'s write, at the level the source will give and with what sets it."""
        if params.to is None:
            return
        planned = cls.planned_classification(params, planner.ask)
        origin = cls.classification_origin(params, planner.ask)
        planner.fetch_targets(params, classification=planned, level_from=origin)

    def first_rows(self, params: Any) -> int | None:
        if params.to is not None:
            return None
        if params.to_parquet is not None:
            return params.max_rows
        return (params.max_rows or self._config().max_rows) + 1

    @classmethod
    def limits(cls, params: Any, config: FetchConfig) -> dict[str, Any]:
        if params.to_parquet is not None:
            return {"max_rows": params.max_rows, TO_PARQUET: params.to_parquet}
        if params.to is None:
            return {"max_rows": params.max_rows or config.max_rows}
        names = (WRITE_TO, "mode", "keys", "allow_classification")
        return {name: getattr(params, name) for name in names}

    @classmethod
    def _own(cls, warning: Issue, limits: Mapping[str, Any]) -> Issue:
        return cls._truncated(limits["max_rows"]) if warning.code == TRUNCATED else warning

    def read_source(self, request: Request) -> Outcome:
        if request.params.to is not None:
            return self._reading(request, self._write)
        if request.params.to_parquet is not None:
            file = shared_file(self.context, request, request.params.to_parquet)
            return self._reading(request, functools.partial(self._keep, file=file))
        cap = request.params.max_rows or self._config().max_rows
        return self._reading(request, functools.partial(self._all, cap=cap))

    def _write(self, params: Any, reader: BatchReader) -> Outcome:
        """Every row to the lake table `to`, through the `dataset.write` child the plan
        declared, with the same params (`lake_write_params`), so it is the one granted. A
        write the source can tell is refused (`refuse_write`) is refused before a row is read.
        The rows go as a `pyarrow.RecordBatchReader`: the first batch is read now, for the schema
        and the level the source reports, the rest as the write reads them. A level stricter
        than the planned one is CLASSIFICATION_NOT_PLANNED, and a first batch with no
        columns writes nothing (NO_RECORDS), both before the write is dispatched. A source
        that fails on the way fails the call with its own error, not the write's. The
        write's warnings (TIMESTAMP_TRUNCATED) are the call's, and so is a failure it
        returned with a report (CONTRACT_FAILED): `written` keeps its verdicts."""
        ask = Asking(self.context)
        planned = self.planned_classification(params, ask)
        origin = self.classification_origin(params, ask)
        write = lake_write_params(params, planned, origin)
        self.refuse_write(params, write)  # known now: a refused write reads nothing
        batches = reader.batches()
        first = next(batches, None)
        level = self.source_classification(params)
        if level is not None and (planned is None or LEVELS.index(level) > LEVELS.index(planned)):
            # the call keeps the source's level: what it read is that level, written or not
            return self._failed(_not_planned(level, planned, self.name), reader, level)
        if not reader.schema.names:  # no table can take rows with no columns
            return self._no_records(params, reader, planned)
        every = itertools.chain(() if first is None else (first,), batches)
        done, errors, sent = into_lake_table(self.context, reader.schema, every, write)
        problem = reader.close()
        return Outcome(
            status=done.status,
            report={**self.source_report(), "written": dict(done.report)},
            errors=errors,
            # the write's own (a cut timestamp, a contract's) are the call's too
            warnings=(*((problem,) if problem else ()), *self.source_warnings(), *done.warnings),
            metrics={**done.metrics, "rows": sent},  # the write's, its batches too
            classification=(
                strictest(planned, level, done.classification)
                if planned or level or done.classification
                else None
            ),
        )

    def _no_records(
        self, params: Any, reader: BatchReader, level: Classification | None
    ) -> Outcome:
        """NO_RECORDS: the source's first batch has no columns, so nothing is written and the
        table stays as it was. `written` has a write's keys: no version was made."""
        problem = reader.close()
        said = f"{self.source_label(params)} holds no records: nothing was written to {params.to}"
        if params.mode == "overwrite":  # true whether the table exists or not
            said += "; an overwrite with no records leaves any earlier rows in place"
        empty = Issue("NO_RECORDS", said, self.no_records_fix(params))
        written = {
            "table": params.to,
            "version": None,
            "rows": 0,
            "mode": params.mode,
            "created": False,
            "dry_run": False,
        }
        return Outcome(
            report={**self.source_report(), "written": written},
            warnings=(empty, *((problem,) if problem else ()), *self.source_warnings()),
            metrics={"rows": 0},
            classification=level,
        )

    def _keep(self, params: Any, reader: BatchReader, *, file: ScopedPath) -> Outcome:
        """The rows into Parquet file `file`, `fetch_size` at a time and never all held at once:
        every row, or the first `max_rows`. That many is what the caller asked for, so the source
        is asked for no row after it, and nothing says whether it has one. Records with no
        columns are NO_RECORDS: no reader takes a file of them."""
        size, cap = self._config().fetch_size, params.max_rows

        def pieces() -> Iterator[pa.Table]:
            taken = 0
            while not reader.done and taken != cap:
                piece = reader.take(size if cap is None else min(size, cap - taken))
                if not reader.schema.names:
                    said = f"{self.source_label(params)} holds no records: there is nothing to keep"
                    raise HandlerError(
                        ErrorCategory.INVALID_INPUT,
                        "NO_RECORDS",
                        said,
                        self.no_records_fix(params),
                    )
                taken += piece.num_rows
                yield piece

        rows = write_parquet(file, pieces())
        problem = reader.close()
        return Outcome(
            report=dict(self.source_report()),
            warnings=(*((problem,) if problem else ()), *self.source_warnings()),
            metrics={"rows": rows},
            classification=self.source_classification(params),
        )

    def _all(self, params: Params, reader: BatchReader, *, cap: int) -> Outcome:
        table = reader.take(cap)
        more = not reader.done and reader.take(1).num_rows > 0
        problem = reader.close()
        warnings = [problem] if problem else []
        if not more:
            return self._outcome(params, table, warnings)
        return self._outcome(params, table, [self._truncated(cap), *warnings], Status.PARTIAL)

    @classmethod
    def _truncated(cls, cap: int) -> Issue:
        return Issue(
            TRUNCATED,
            f"{cls.name} stopped at max_rows={cap:_}: the source has more rows",
            f"Read it in batches with {cls.module}.fetch_many, write every row to a lake "
            "table with to=<alias.table>, or pass a larger max_rows.",
        )


def _not_planned(
    level: Classification, planned: Classification | None, operation: str
) -> HandlerError:
    """CLASSIFICATION_NOT_PLANNED: the source's rows are stricter than the level the plan
    gave the write (or the plan gave none), so the write is never dispatched."""
    saw = f"planned {planned}" if planned is not None else "planned no level"
    return HandlerError(
        ErrorCategory.PERMISSION,
        "CLASSIFICATION_NOT_PLANNED",
        f"the rows of {operation} are {level}, and its write was {saw}: nothing was written",
        "The source's level changed after the call was planned (its scope or lake was marked "
        "meanwhile): run the call again. If it repeats, report it to the plugin's author: its "
        "planned_classification must give the level its rows have.",
    )


VERBS: tuple[type[_Verb], ...] = (FetchOne, FetchMany, FetchAll)


def fetches_of(module: str) -> tuple[str, ...]:
    """The operations that fetch from a module's source: `query.fetch_one` and the other two."""
    return tuple(f"{module}.{verb.op}" for verb in VERBS)


def _verb_params() -> list[str]:
    """What the verbs add to a source's params, each once: a source param named like one
    clashes."""
    return list(dict.fromkeys(name for verb in VERBS for name, _, _ in verb.own_fields()))


def _verb(source: type[FetchHandler], verb: type[_Verb]) -> type[Handler]:
    """One verb over `source`: its params are the source's plus the verb's own."""
    own = verb.own_fields()
    taken = {f.name for f in dataclasses.fields(source.source_cls)}
    clash = sorted(taken & {name for name, _, _ in own})
    if clash:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "FETCH_PARAM_CLASH",
            f"{source.source_cls.__name__}.{clash[0]} clashes with a param of {verb.op}",
            f"Rename it: the fetch verbs add {', '.join(_verb_params())}.",
        )
    params = dataclasses.make_dataclass(
        f"{verb.__name__}Params",
        own,
        bases=(source.source_cls,),
        frozen=True,
        kw_only=True,
        module=source.__module__,
    )
    about = inspect.cleandoc(source.__doc__ or "")
    attrs = {
        "__doc__": f"{verb.help_line}\n\n{about}".strip(),
        "__module__": source.__module__,
        "name": f"{source.module}.{verb.op}",
        "params_cls": params,
    }
    return type(f"{source.__name__}{verb.__name__}", (verb, source), attrs)
