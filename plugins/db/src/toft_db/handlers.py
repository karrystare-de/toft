"""Handlers of the db module (light: no driver at import time).

`probe`, `list` and `show` run in a runtime (what keeps names is in `toft_db.names`).
Planning one, in main, resolves its profile (the planner adds the platform's feature,
`db[oracle]` for an oracle profile, and puts the secret in the ticket), checks the profile's
settings and connector values, and refuses a profile that is no database's. A server profile
connects with its settings and secret. An SQLite profile's file is opened by the child
`db.sqlite`, which takes it as an outside path: the planner checks it while planning the
child, as the Dispatcher checks every path from outside toft (another tenant's folder and
TOFT_HOME are refused), and the ticket carries what it found, so the runtime opens that file
only and refuses one swapped in since.

The fetch verbs (`DbFetch`, built on `FetchHandler`) and `download` run the caller's own
query: refused while planning unless it is one query (`toft_db.queries`), then run on a
connection that refuses writes, the profile's classification set on the rows. A download
stages each file in the call's temp scope and asks main to move it into place, one deferred
`storage.write_file` each, under the folder `download_targets` granted.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from toft.contracts import Issue
from toft.core.classification import Classification
from toft.core.days import DATE_NAMES, DATES, Dated
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.shell import word
from toft.core.sql_text import SQLITE
from toft.dispatch import (
    FetchHandler,
    Handler,
    HandlerContext,
    Outcome,
    Request,
    Returns,
    connector_schema_handler,
)
from toft.dispatch.downloads import Delivery, would_write
from toft.dispatch.profiles import level_from, level_of
from toft_db import downloads, reports
from toft_db import settings as profile_settings
from toft_db.engines import Database, DbObject, Login, ServerDatabase, engine
from toft_db.params import (
    WHOSE_NAMES,
    DownloadParams,
    FileParams,
    ListParams,
    ProbeParams,
    ScreenParams,
    ShowParams,
    SourceParams,
    Verb,
)
from toft_db.platforms import SERVERS, Platform, layered, platform_of
from toft_db.queries import refuse_changes, screen_sql, validate_binds, with_days

if TYPE_CHECKING:
    import pyarrow as pa

    from toft.dispatch import Planner
    from toft.dispatch.fetch import Ask

MODULE_NAME = "db"
FILE_OPERATION = "db.sqlite"
RESOLVE = "vault.resolve"
SECRET = "vault.secret"


def planned_profile(
    params: Any, planner: Planner, *, dry_run: bool = False
) -> tuple[Platform, Any]:
    """Plan a call's profile (planned already: its field completes profiles; this reads it
    again): its platform, with its settings checked (what the check gave: an SQLite file's
    path) and the call's connector values over the profile's (INVALID_CONFIG now); a server
    profile with no secret is NO_SECRET now, before a runtime is chosen. A `dry_run` reads
    nothing, so it is resolved only: no secret fetched, no driver feature added."""
    resolved = (
        planner.ask(RESOLVE, name=params.profile) if dry_run else planner.profile(params.profile)
    )
    platform = platform_of(params.profile, resolved)
    layered(platform.name, _connector(resolved), call_values(params))
    checked = platform.check(params.profile, resolved.get("settings") or {})
    if platform.server and not resolved.get("has_secret"):
        profile_settings.secret_of(params.profile, None)
    return platform, checked


@dataclass(frozen=True, kw_only=True)
class JobProfile:
    """The job's profile, as main resolved it (`vault.resolve`, answered from the ticket):
    its name, its platform and the answer, never its secret."""

    name: str
    platform: Platform
    resolved: Mapping[str, Any]

    @property
    def level(self) -> Classification:
        """The profile's classification: the level of everything read through it."""
        return level_of(self.resolved)

    @property
    def database_file(self) -> str | None:
        """The SQLite file a file platform's profile names, checked as the plan checked it,
        for its `db.sqlite` child; None for a server, which the job logs in to instead."""
        if self.platform.server:
            return None
        return self.platform.check(self.name, self.resolved.get("settings") or {})


def resolved_profile(context: HandlerContext, profile: str) -> JobProfile:
    """The job's profile, as main resolved it (answered from the ticket)."""
    resolved = context.dispatch(RESOLVE, name=profile).report
    return JobProfile(name=profile, platform=platform_of(profile, resolved), resolved=resolved)


def server_login(context: HandlerContext, p: Any, profile: JobProfile) -> Login:
    """What a server engine connects with: the profile's settings, its secret (answered from
    the ticket) and the connector values layered for this call (`p`'s)."""
    secret = context.dispatch(SECRET, name=profile.name).report["secret"]
    return Login(
        profile=profile.name,
        settings=profile.resolved.get("settings") or {},
        secret=secret,
        config=layered(profile.platform.name, _connector(profile.resolved), call_values(p)),
    )


class DbHandler(Handler):
    """What probe, list and show share: the profile, planned and opened."""

    module = MODULE_NAME
    safety_tier = "S0"
    runs_in = "runtime"
    verb: ClassVar[Verb]

    @classmethod
    def plan(cls, params: Any, planner: Planner) -> None:
        platform, checked = planned_profile(params, planner)
        if not platform.server:
            planner.child(FILE_OPERATION, **file_call(cls.verb, params, checked))

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        profile = resolved_profile(self.context, p.profile)
        if (path := profile.database_file) is not None:
            done = self.context.dispatch(FILE_OPERATION, **file_call(self.verb, p, path))
            return Outcome(
                report=dict(done.report), warnings=done.warnings, metrics=dict(done.metrics)
            )
        with engine(profile.platform).opened(server_login(self.context, p, profile)) as db:
            return answer(self.verb, db, profile.platform.name, p)


class Probe(DbHandler):
    """Test a profile: log in, run one trivial call and say what the login may do.

    `toft vault test NAME` runs it for a profile on oracle, postgres or sqlite. The report
    names the server, the user and schema the database says, `may` (what the login may do,
    in short words), its roles and privileges; never the secret."""

    name = "db.probe"
    params_cls = ProbeParams
    verb = "probe"
    history_keys = ("platform", "ok", "server")  # never the login: it is sensitive, as in a dsn


class List(DbHandler):
    """List the objects at a profile's source: each one's schema, name and type.

    Every schema the login sees but the database's own, or one `schema`; `pattern` keeps the
    names it matches, in any case (`ORD*`). A report, not data: no row is read."""

    name = "db.list"
    params_cls = ListParams
    verb = "list"
    tables = {"objects": reports.OBJECTS}


class Show(DbHandler):
    """Show one object of a profile's source: its type, its columns and its DDL as text.

    `object` is NAME (in the login's own schema) or SCHEMA.NAME. A report, not data."""

    name = "db.show"
    params_cls = ShowParams
    verb = "show"
    history_keys = ("object", "type")
    tables = {"columns": reports.COLUMNS}


class Sqlite(Handler):
    """Probe, list, show or query an SQLite profile's database file, read only.

    The child of db.probe, db.list, db.show, the fetch verbs and db.download for an sqlite
    profile: its `database`, the profile's `path` setting, is an outside path, which main
    checks while planning (a file in TOFT_HOME or another tenant's is refused). The file alone
    is read, and nothing is made beside it: writes still in its -wal or -journal file are not
    read (DB_WRITES_NOT_READ), and a file changed during the read is DB_CHANGED. For `fetch`
    its value is the query's rows, open (`SqliteRows`), which the caller owns: it reads them
    and closes them (`with done.value as rows:`). For `names`
    and `columns` it is a list, and for the other verbs there is a report only."""

    name = FILE_OPERATION
    module = MODULE_NAME
    params_cls = FileParams
    safety_tier = "S0"
    runs_in = "runtime"
    returns = Returns.VALUE  # fetch's open rows
    hidden = True
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        from toft_db.types import sqlite

        p: FileParams = request.params
        if not p.database.is_file():
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "FILE_NOT_FOUND",
                f"the database file of profile {p.profile!r} is not there",
                f"Point the profile at its file: toft vault edit {word(p.profile)} --settings "
                "path=FILE",
            )
        unread = sqlite.writes_not_read(p.database, p.profile)
        if p.verb == "fetch":
            assert p.sql is not None, "a fetch's file call carries its query"
            rows = sqlite.SqliteRows(p.database, p.profile, p.sql, p.binds)
            return Outcome(value=rows, warnings=(unread,) if unread else ())
        with sqlite.opened(p.database, p.profile) as db:
            if p.verb == "names":  # the names themselves are its value: no report may hold them
                own = db.default_schema()
                done = Outcome(value=(own, [t for some in db.tables(own) for t in some]))
            elif p.verb == "columns":
                done = Outcome(value=db.columns(self._table(p)))
            else:
                done = answer(p.verb, db, SQLITE, p)
        return dataclasses.replace(done, warnings=(unread,) if unread else ())

    def _table(self, p: FileParams) -> DbObject:
        """The table that the number `p.table` stands for, as the ticket says it."""
        table = self.context.dispatch(WHOSE_NAMES, profile=p.profile, table=p.table).report["table"]
        return DbObject(table["schema"], table["name"], table["type"])


def answer(verb: Verb, db: Database, platform: str, p: Any) -> Outcome:
    """The outcome of `verb` on the open database `db`."""
    if verb == "probe":
        access = db.access()
        return Outcome(report=reports.probe_report(platform, access), warnings=access.warnings)
    if verb == "list":
        report = reports.list_report(db, p.profile, p.schema, p.pattern)
        return Outcome(report=report, metrics={"objects": len(report["objects"])})
    report = reports.show_report(db, p.profile, p.object)
    return Outcome(report=report, metrics={"columns": len(report["columns"])})


def call_values(p: Params) -> dict[str, Mapping[str, Any]]:
    """The call's own connector values by platform (none for a probe). Each is checked
    against its platform's config, so a misspelt one is refused whatever the profile is."""
    values = {s.name: getattr(p, s.name, {}) for s in SERVERS}
    for platform in SERVERS:
        if values[platform.name]:
            platform.config.from_dict(values[platform.name])
    return values


def file_call(verb: Verb, p: Any, path: str) -> dict[str, Any]:
    """`db.sqlite`'s params for `verb` on an sqlite profile's file `path` (its checked `path`
    setting): the plan grants exactly these, so the job's call makes the same."""
    call: dict[str, Any] = {"profile": p.profile, "database": path, "verb": verb}
    if verb == "list":
        call.update(schema=p.schema, pattern=p.pattern)
    elif verb == "show":
        call["object"] = p.object
    elif verb == "fetch":
        call.update(sql=p.sql, binds=dict(p.binds))
    elif verb == "columns":
        call["table"] = p.table
    return call


class DbFetch(FetchHandler):
    """Run one query on a profile's database, read-only, and read its rows as Arrow.

    `sql` is one SELECT (or WITH ... SELECT); anything else is READ_ONLY_SQL before it
    reaches the server, and the connection refuses a write besides. Its values go in
    `binds` (:name on Oracle and SQLite, %(name)s on PostgreSQL), which reach only the
    database. A date word there (`@last-month`) is the day it is, and the report says which
    (`dates`). The rows carry the profile's classification."""

    module = MODULE_NAME
    source_cls = SourceParams
    tables = {"dates": DATES}
    result_names = DATE_NAMES

    def __init__(self) -> None:
        super().__init__()
        self._warnings: list[Issue] = []
        self._source: dict[str, Any] = {}
        self._level: Classification | None = None

    @classmethod
    def plan(cls, params: SourceParams, planner: Planner) -> None:
        platform, checked = planned_profile(params, planner)
        screen_sql(params.sql, platform.name)
        params = planned_days(params, planner, platform)
        if not platform.server:
            planner.child(FILE_OPERATION, **file_call("fetch", params, checked))

    def batches(self, params: SourceParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        self._warnings = []
        profile = resolved_profile(context, params.profile)
        platform = profile.platform.name
        self._source = {"profile": params.profile, "platform": platform}
        self._level = profile.level
        screen_sql(params.sql, platform)
        validate_binds(params.binds, sql=params.sql, platform=platform)
        params, dates = with_days(params)
        self._source.update(told_days(context, dates))
        first = self.first_rows(params)
        yield from query_rows(context, params, profile, self._warnings, first)

    def source_report(self) -> Mapping[str, Any]:
        return dict(self._source)

    def source_warnings(self) -> tuple[Issue, ...]:
        return tuple(self._warnings)

    def source_classification(self, params: Params) -> Classification | None:
        return self._level

    @classmethod
    def planned_classification(cls, params: Any, ask: Ask) -> Classification | None:
        return level_of(ask(RESOLVE, name=params.profile))

    @classmethod
    def classification_origin(cls, params: Any, ask: Ask) -> str | None:
        return level_from(params.profile)

    def source_label(self, params: Any) -> str:
        return f"the query on profile {params.profile!r}"

    def no_records_fix(self, params: Any) -> str:
        return (
            "Nothing to do if the query found no rows this time. If it should have, look at "
            "its WHERE clause and its binds, then run it again."
        )


def planned_days[P: SourceParams](params: P, planner: Planner, platform: Platform) -> P:
    """`params` as the job has them, with the day of each date word in their binds (`with_days`).
    Nothing keeps the day of a call without one."""
    validate_binds(params.binds, sql=params.sql, platform=platform.name)
    params, dates = with_days(params)
    if dates:
        planner.mark_open(*(one.day for one in dates))
    else:
        planner.day_unused("today")
    return params


def told_days(context: HandlerContext, dates: Sequence[Dated]) -> dict[str, Any]:
    """What a call's report says of its date words, each with its day, which is no secret; nothing
    when it had none."""
    context.mark_open(*(one.day for one in dates))
    return {"dates": [one.to_dict() for one in dates]} if dates else {}


def query_rows(
    context: HandlerContext,
    p: Any,
    profile: JobProfile,
    warnings: list[Issue],
    first: int | None = None,
) -> Iterator[pa.RecordBatch]:
    """The rows of `p.sql` on the profile's database, read-only: a server's through its
    engine, an SQLite file's through the child `db.sqlite`, which opens the file and hands
    the open rows over. `first`: how many rows the call reads first (None: every row).
    Closing the iterator ends the query and closes the connection."""
    if (path := profile.database_file) is not None:
        done = context.dispatch(FILE_OPERATION, **file_call("fetch", p, path))
        warnings.extend(done.warnings)
        with done.value as rows:  # the child's open rows are this call's to close
            yield from rows.batches(warnings, first)
        return
    with engine(profile.platform).opened(server_login(context, p, profile)) as db:
        yield from db.query(p.sql, p.binds, warnings, first)


class Screen(Handler):
    """Say whether a text only reads: READ_ONLY_SQL for one that shows it does more.

    It is told by the text alone, with no profile and no server: the console asks it before it asks
    a person for a yes on production. What a function that the text calls does, no text tells: the
    connection refuses a write, and the login does what is left (the plugin's README)."""

    name = "db.screen"
    module = MODULE_NAME
    params_cls = ScreenParams
    safety_tier = "S0"
    reads_only = True
    hidden = True
    history_keys = ()

    def on_handle(self, request: Request[ScreenParams]) -> Outcome:
        refuse_changes(request.params.sql, request.params.platform)
        return Outcome(report={})


class Download(Handler):
    """Write the rows of a query, or the DDL of objects, as files into a scope.

    The rows of `sql` (format parquet or csv) go into one file, `to_name`; the DDL of each of
    `objects` (format sql) into one file each, {object}.sql unless `to_name` says otherwise.
    Each file is staged in the call's temp scope and moved into place by storage, which
    checks the scope's classification and `if_exists`; `dry_run` lists what would be
    written and writes nothing. The query runs read-only, as a fetch's does."""

    name = "db.download"
    module = MODULE_NAME
    params_cls = DownloadParams
    safety_tier = "S1"
    runs_in = "runtime"
    history_keys = ("format", "rows", "dry_run")
    tables = {"dates": DATES}
    result_names = DATE_NAMES

    @classmethod
    def plan(cls, params: DownloadParams, planner: Planner) -> None:
        dry_run = params.dry_run or planner.call_dry_run
        platform, checked = planned_profile(params, planner, dry_run=dry_run)
        downloads.validate(params)
        if params.sql is not None:
            screen_sql(params.sql, platform.name)
        params = planned_days(params, planner, platform)
        level = level_of(planner.ask(RESOLVE, name=params.profile))
        sources = [f.source_name for f in downloads.planned_files(params)]
        planner.download_targets(
            params, classification=level, sources=sources, level_from=level_from(params.profile)
        )
        if platform.server or dry_run:
            return
        if params.sql is not None:
            planner.child(FILE_OPERATION, **file_call("fetch", params, checked))
        for obj in params.objects:
            planner.child(FILE_OPERATION, **_show_call(params.profile, checked, obj))

    def on_handle(self, request: Request) -> Outcome:
        p, dates = with_days(request.params)
        days = told_days(self.context, dates)
        files = downloads.planned_files(p)
        if p.dry_run:  # main checked the scope, the folder and every name: nothing is read
            rows = would_write(request, [f.source_name for f in files])
            would = [{**row, "source": f.source} for row, f in zip(rows, files, strict=True)]
            report = {"dry_run": True, "would_write": would, "format": p.format, **days}
            return Outcome(report=report)
        profile = resolved_profile(self.context, p.profile)
        if p.sql is None:
            return self._ddl(request, profile, files)
        done = self._rows(request, p, profile, files[0])
        return dataclasses.replace(done, report={**done.report, **days})

    def _rows(
        self,
        request: Request,
        p: DownloadParams,
        profile: JobProfile,
        planned: downloads.PlannedFile,
    ) -> Outcome:
        level = profile.level
        warnings: list[Issue] = []
        delivery = Delivery(self.context, request, classification=level)
        staged = delivery.staging()
        rows = query_rows(self.context, p, profile, warnings)
        try:
            with staged.open("wb") as sink:
                count = downloads.write_rows(p, profile.platform, rows, sink)
        finally:
            rows.close()
        delivery.put(staged, planned.source_name, source=planned.source)
        report = {"profile": p.profile, "format": p.format, "rows": count, "dry_run": False}
        return Outcome(report=report, warnings=tuple(warnings), metrics={"rows": count},
                       classification=level)  # fmt: skip

    def _ddl(
        self, request: Request, profile: JobProfile, files: list[downloads.PlannedFile]
    ) -> Outcome:
        p: DownloadParams = request.params
        level = profile.level
        texts = _ddl_texts(self.context, p, profile)
        delivery = Delivery(self.context, request, classification=level)
        for planned, text in zip(files, texts, strict=True):
            staged = delivery.staging()
            with staged.open("w", encoding="utf-8") as sink:
                sink.write(text)
            delivery.put(staged, planned.source_name, source=planned.source)
        report = {"profile": p.profile, "format": p.format, "objects": len(files),
                  "dry_run": False}  # fmt: skip
        return Outcome(report=report, metrics={"objects": len(files)}, classification=level)


def _ddl_texts(context: HandlerContext, p: DownloadParams, profile: JobProfile) -> list[str]:
    """Each object's DDL, in the order named: an SQLite file's through `db.sqlite`'s show, a
    server's on one connection."""
    if (path := profile.database_file) is not None:
        calls = [_show_call(p.profile, path, obj) for obj in p.objects]
        return [context.dispatch(FILE_OPERATION, **call).report["ddl"] for call in calls]
    db: ServerDatabase
    with engine(profile.platform).opened(server_login(context, p, profile)) as db:
        return [db.ddl(reports.find(db, p.profile, obj)) for obj in p.objects]


def _show_call(profile: str, path: str, obj: str) -> dict[str, Any]:
    """`db.sqlite`'s show of one object of a download, as planned and as run."""
    return {"profile": profile, "database": path, "verb": "show", "object": obj}


def _connector(resolved: Mapping[str, Any]) -> Mapping[str, Any]:
    return resolved.get("connector") or {}


HANDLERS: tuple[type[Handler], ...] = (
    Probe,
    List,
    Show,
    Sqlite,
    *DbFetch.verbs(),
    Screen,
    Download,
    connector_schema_handler(MODULE_NAME),
)
