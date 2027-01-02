"""How a screen's server part is written: a `Route` for each thing its page asks, answered by a
function that makes dispatches in the level's session, and nothing else.

A GET route's function gets an `Asked`, which can only read, with recording off, so browsing is
no run: the operations whose handler says it changes nothing (`Handler.reads_only`). A POST
route's gets an `Action`, whose `do` makes a recorded run, and whose `start` starts one that the
request does not wait for."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, suppress
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.cli.complete import LazyRunner, NameFinder
from toft.console.backs import Backs, reads_in
from toft.console.columns import Columns
from toft.console.cursors import Cursor, Cursors, Still
from toft.console.doctors import Doctors, Look, Tell
from toft.console.leaving import Leaving
from toft.console.levels import LevelSession, OpenReader, Worker
from toft.console.sizes import Sizes
from toft.console.starts import Saves, Started, Starts
from toft.console.transfers import Coming, Going
from toft.console.yeses import Yeses
from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import FieldInfo
from toft.core.personal import PERSONAL, PREFIX
from toft.dispatch import ModuleSpec, OperationInfo
from toft.session import resolve_shortcuts, shortcuts_of

type Report = dict[str, Any]

MOST = 1000  # rows of a list in one answer


@dataclass(frozen=True)
class Place:
    """The level a request asks, and what the console has for it beside its session."""

    level: str
    open_reader: OpenReader
    worker: Callable[[], Worker[LevelSession]]  # the level's own, once it has a session
    starts: Starts
    cursors: Cursors
    sizes: Sizes
    columns: Columns
    doctors: Doctors
    environment: str | None
    began: str  # when the console did
    leaving: Leaving
    held: Callable[[], AbstractContextManager[None]]  # nothing of the console's opens it meanwhile
    backs: Backs  # what takes back the changes it made
    yeses: Yeses  # those to production that hold for a while
    modules: Sequence[ModuleSpec]  # of each session of the console
    of_tenants: bool = False  # what is asked is about the tenants themselves, in no level
    untidied: Issue | None = None  # why `docs.gc` failed here as the console started


@dataclass
class Asked:
    """One request to a level, or to the tenant commands: the values its path names (`path`),
    what else it gives (`given`), and the session that answers it, to read from (None for a route
    `beside` it)."""

    _asked: LevelSession | None
    path: Mapping[str, str]
    given: Mapping[str, Any]
    _place: Place
    warnings: list[Issue] = field(default_factory=list)

    @property
    def _session(self) -> LevelSession:
        assert self._asked is not None, "a route beside the level's session makes no call in it"
        return self._asked

    def read(self, operation: str, /, *, from_cli: bool = True, **params: Any) -> Report:
        """The report of a read, recorded as no run; its error raised, with its hint, for the
        page to show. Text is read as the CLI reads it, unless `from_cli` is off: then every
        param is just what the page gave."""
        return self._report(self._session.read(operation, from_cli=from_cli, **params))

    def read_in(self, environment: str | None, operation: str, /, **params: Any) -> Report:
        """`read` in `environment`, as a run with a profile of it is made there: the vault gives
        such a profile to no session of another. None is the console's own environment."""
        if environment is None or environment == self.environment:
            return self.read(operation, **params)
        session = self._place.open_reader(self._place.level, environment)
        try:
            return self._report(session.read(operation, from_cli=True, **params))
        finally:
            session.close()

    def going(
        self, operation: str, /, *, saved: bool = False, framed: bool = False, **params: Any
    ) -> Going:
        """The file that a read finds, open for the browser. One that is deleted before it is
        open is looked for again, which says that it is not there. No run either."""
        for _ in range(2):
            result = self._session.read(operation, **params)
            report, path = self._report(result), result.value
            with suppress(FileNotFoundError):
                opened = path.open("rb", shared=True)
                size, media, name = report["bytes"], report["media"], report["name"]
                return Going(opened, size, media, name, saved=saved, framed=framed)
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "FILE_GONE",
            "the file was deleted just as it was to be given",
            "Load the page again: it shows what is there now.",
        )

    def meant(self, info: OperationInfo, params: Mapping[str, Any]) -> dict[str, Any]:
        """The params of a call of `info`, each shortcut word (`@last`) as the name it stands for
        now, as the session itself would find it."""
        return resolve_shortcuts(info, params, self._session.read, shortcuts_of(self.modules))

    def personal(self, operation: str, /, **params: Any) -> Report:
        """The report of a read of personal, as the level reaches it."""
        return self._report(self._session.personal.read(operation, from_cli=True, **params))

    @property
    def session(self) -> LevelSession:
        """The session that answers it, for what reads and changes a thing by itself (`Backs`)."""
        return self._session

    @property
    def backs(self) -> Backs:
        """What the console keeps of the changes it made."""
        return self._place.backs

    @property
    def level(self) -> str:
        return self._place.level

    @property
    def kept_as(self) -> str | None:
        """The level whose changes these are; None of one about the tenants themselves."""
        return None if self._place.of_tenants else self.level

    @property
    def environment(self) -> str | None:
        """The environment the console was started with."""
        return self._place.environment

    @property
    def began(self) -> str:
        """When the console did."""
        return self._place.began

    @property
    def sizes(self) -> Sizes:
        """What scopes take, counted beside the page: asking for it is no run."""
        return self._place.sizes

    @property
    def columns(self) -> Columns:
        """What is known of the columns of the levels' tables: asking for it is no run."""
        return self._place.columns

    def looked(self) -> Look | None:
        """The last look of Doctor at the level."""
        return self._place.doctors.last(self.level)

    @property
    def modules(self) -> Sequence[ModuleSpec]:
        """The modules that the console has."""
        return self._place.modules

    def operations(self) -> list[OperationInfo]:
        """Every operation a call here may name, as its module declares it."""
        return self._session.operations()

    def names(self, f: FieldInfo, given: Mapping[str, object], typed: str) -> list[str]:
        """The names a field takes, as the shell completes them; none when they can't be listed.
        They are listed as a Tab press lists them, by a session that records nothing."""
        reader = LazyRunner(lambda: self._place.open_reader(self._place.level))
        finder = NameFinder(self.modules, self.operations(), in_tenant=reader, tenantless=reader)
        try:
            return finder.names(f.listed, given, typed)
        finally:
            finder.close()

    def started(self, started_id: str) -> Started:
        """A call a page of this level started (`Action.start`)."""
        return self._place.starts.of(self._place.level, started_id)

    def taken(self, started_id: str) -> Started:
        """The same, whose answer the console keeps no longer than until the page has it."""
        return self._place.starts.take(self._place.level, started_id)

    def left(self, started_id: str) -> None:
        """The page that would ask for its answer is gone, and so is the answer."""
        self._place.starts.leave(self._place.level, started_id)

    def cursor(self, cursor_id: str) -> Cursor:
        """A cursor a page of this level opened (`Action.open`)."""
        return self._place.cursors.of(self._place.level, cursor_id)

    @property
    def starts(self) -> Starts:
        """The calls that the console's pages started, in every level."""
        return self._place.starts

    @property
    def leaving(self) -> Leaving:
        """What pages left as they closed, and the console could not keep at once."""
        return self._place.leaving

    @property
    def yeses(self) -> Yeses:
        """The yeses to production that hold for a while."""
        return self._place.yeses

    @property
    def untidied(self) -> Issue | None:
        return self._place.untidied

    def _report(self, result: ExecutionResult) -> Report:
        self.warnings += result.raise_for_error().warnings
        return dict(result.report)


def reached(asked: Asked, name: str) -> tuple[Callable[..., Report], str, str]:
    """How a thing that a page calls `name` is read, the level it is of, and its name there:
    personal's have `personal:` before theirs, from a tenant."""
    if asked.level != PERSONAL and name.startswith(PREFIX):
        return asked.personal, PERSONAL, name.removeprefix(PREFIX)
    return asked.read, asked.level, name


def of_personal(
    asked: Asked, listed: Callable[[Callable[..., Report]], list[Report]]
) -> list[Report]:
    """What `listed` reads of personal, from a tenant; none, with a warning, when it can't be
    read."""
    try:
        return listed(asked.personal)
    except HandlerError as exc:  # its catalog is older than this toft, say
        asked.warnings.append(Issue.from_error(exc))
        return []


def limit_of(asked: Asked) -> int:
    """How many rows the page shows of a list: its `limit`, 50 when it gives none."""
    given = str(asked.given.get("limit", ""))
    return min(int(given), MOST) if given.isascii() and given.isdecimal() and int(given) else 50


def limited(key: str, rows: Report, limit: int) -> Report:
    """The first `limit` of `rows`, which has one more when there are more."""
    return {key: rows[key][:limit], "more": len(rows[key]) > limit}


def warn_not_emptied(asked: Asked, what: str) -> None:
    """Say why `what` is still in the trash, though the console was to delete it as it started."""
    if (why := asked.untidied) is None:
        return
    asked.warnings.append(
        Issue(
            "TRASH_NOT_EMPTIED",
            f"{what} whose 30 days here are over were not deleted as the console started "
            f"({why.code}: {why.message})",
            f"{why.hint or ''} Then delete them: toft docs gc".strip(),
        )
    )


@dataclass
class Action(Asked):
    """A request that changes something, or starts a job. `run_id`: the last run it made. `file`:
    the one the page sends (`Route.brings`), which the operation it does gets as its value.
    `runs_made`: the changes it made, which its page is told of for Ctrl+Z. `undoing`: the runs
    that it takes back itself, which is no change to go back through. `changes`: whether it did
    anything but read, so that a request that arrives twice does it once (`toft.console.answered`):
    every way there is to do something says so first."""

    run_id: str | None = None
    file: Coming | None = None
    runs_made: list[Report] = field(default_factory=list)
    undoing: tuple[str, ...] | None = None
    changes: bool = False

    @property
    def session(self) -> LevelSession:
        self.changes = True  # what is done with it is not seen here
        return super().session

    def do(
        self, operation: str, /, *, from_cli: bool = True, personal: bool = False, **params: Any
    ) -> Report:
        """The report of a change, a recorded run of the level. Text is read as the CLI reads
        it, or not at all without `from_cli`: `none` is then the word. `personal`: at personal,
        as the level reaches it, where a change is PERSONAL_READ_ONLY."""
        session = self._session.personal if personal else self._session
        given = params if self.file is None else params | {"value": self.file}
        self.changes = True
        backs = self.backs
        result = backs.call(
            self.kept_as, operation, params, reads_in(session),
            lambda: session.dispatch(operation, from_cli=from_cli, **given), self.undoing,
        )  # fmt: skip
        self.run_id = result.run_id
        report = self._report(result)
        if (change := backs.change_of(self.kept_as, operation, params, result)) is not None:
            self.runs_made.append(change)
        return report

    def start(
        self,
        operation: str,
        params: Mapping[str, Any],
        once: str,
        environment: str | None = None,
        *,
        personal: bool = False,
        alone: bool = False,
        alike: str | None = None,
        dry: bool | None = None,
        saves: Saves | None = None,
    ) -> Started:
        """Start a recorded run, in `environment` when it needs one, and wait for nothing:
        `started` says how it went. The same `once` again starts nothing more. `personal`: at
        personal, as `do` has it; the run is the level's. `alone`: it must have the level to
        itself (`OperationInfo.needs_level_alone`), so nothing of the console's stays in its way,
        and it is made in the level's own session. `alike`: a call that still runs and was
        started with the same words is this one (`Starts.start`). `dry`: it only says what it would
        do, which its `dry_run` says too. `saves`: the draft that it saves."""
        self.changes = True
        starts = self._place.starts
        dry = bool(params.get("dry_run")) if dry is None else dry
        saves = None if dry else saves
        if not alone:
            return starts.start(
                self.level,
                operation,
                params,
                once,
                environment,
                personal=personal,
                alike=alike,
                dry=dry,
                undoing=self.undoing,
                saves=saves,
            )
        own = self._place.worker()
        self._place.sizes.give_way(self.level)
        self._place.columns.forget(self.level)
        return starts.start(
            self.level,
            operation,
            params,
            once,
            own=own,
            held=self._place.held,
            dry=dry,
            saves=saves,
        )

    def open(
        self,
        operation: str,
        params: Mapping[str, Any],
        once: str,
        environment: str | None,
        *,
        personal: bool = False,
        still: Still | None = None,
    ) -> str:
        """Open a cursor (a `fetch_many`) in a session of its own, in `environment`, and wait for
        nothing: its id, for `cursors/ID`. The same `once` again opens no other. `personal`: it
        reads personal, and is a run of the level's. `still`: whether what it reads is what the
        page was asked about (`production.unchanged`)."""
        self.changes = True
        environment = environment or self.environment
        return self._place.cursors.start(
            self._place.level, environment, operation, params, once, personal=personal, still=still
        )

    def look(self, ops: Sequence[OperationInfo], once: str, tell: Tell) -> Look:
        """Run every doctor among `ops`, each a recorded run, and wait for none of them."""
        self.changes = True
        return self._place.doctors.look(self.level, ops, once, tell)


@dataclass(frozen=True)
class Route:
    """What a page may ask of a level: `GET` or `POST` to `/api/levels/LEVEL/<path>`, whose
    `{name}` parts are the function's `path`, and the names it `takes` besides (a GET's query, a
    POST's JSON fields). Any other name is refused.

    One `of` the tenants is about the levels themselves and not in one: it is asked at
    `/api/<path>`, and the tenant commands answer it.

    A GET that `opens` nothing is answered without a session of the level's own while it has
    none: what Global asks of every level. A POST that carries a text may be larger than any
    other request: `body` is how many bytes. A GET that is `exact` says a text that the page sends
    back, so it is refused where another answer has the console's link taken out of it.

    A POST that `insists` is sent once, by a page that closes: when it fails and gives one of those
    names, the console does it again by itself (`Leaving`, by the path's `id`).

    `meanwhile`: what it answers while a call has the level to itself, so that there is no session
    to ask; None when there is one.

    A route `beside` asks only what the console itself holds for the level's pages (its cursors),
    so it waits for no call of the level's. One `apart` only reads, and may take long: a reader of
    its own answers it (`Levels.apart`), whatever the level's session does meanwhile. One `of` the
    tenants reads every level, or the `{level}` of its path (`Levels.across`).

    A POST that `brings` a file has it in its body, after a line of JSON (`toft.console.transfers`),
    and is answered in a session of its own, too. A GET that `gives` one answers with the file
    itself, `{"file": Going(...)}`. One `of` a frame is asked at `/pdf/LEVEL/<path>`, the only
    address that a page may show inside itself: a PDF, and nothing else."""

    method: Literal["GET", "POST"]
    path: str
    answer: Callable[[Any], Report]
    takes: tuple[str, ...] = ()
    opens: bool = True
    of: Literal["level", "tenants", "frame"] = "level"
    beside: bool = False
    apart: bool = False
    brings: bool = False
    gives: bool = False
    body: int = 0
    exact: bool = False
    insists: tuple[str, ...] = ()
    meanwhile: Callable[[Place, Mapping[str, str]], Report | None] | None = None

    def match(self, parts: list[str]) -> dict[str, str] | None:
        """The values of the path's `{name}` parts, when `parts` is this route's path."""
        wanted = self.path.split("/")
        if len(wanted) != len(parts):
            return None
        found = {}
        for want, part in zip(wanted, parts, strict=True):
            if want.startswith("{"):
                found[want.strip("{}")] = part
            elif want != part:
                return None
        return found
