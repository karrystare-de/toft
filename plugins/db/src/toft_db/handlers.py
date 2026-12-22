"""Handlers of the db module (light: no driver at import time).

`probe`, `list` and `show` run in a runtime. Planning one, in main, resolves its profile (the
planner adds the platform's feature, `db[oracle]` for an oracle profile, and puts the secret
in the ticket), checks the profile's settings and connector values, and refuses a profile
that is no database's. A server profile connects with its settings and secret. An SQLite
profile's file is opened by the child `db.sqlite`, which takes it as an outside path: the
planner checks it while planning the child, as the Dispatcher checks every path from outside
toft (another tenant's folder and TOFT_HOME are refused), and the ticket carries what it
found, so the runtime opens that file only and refuses one swapped in since.

The fetch verbs (`DbFetch`, built on `FetchHandler`) and `download` run the caller's own
query: refused while planning unless it is one query (`toft_db.queries`), then run on a
connection that refuses writes, the profile's classification set on the rows. A download
stages each file in the call's temp scope and asks main to move it into place, one deferred
`storage.write_file` each, under the folder `download_targets` granted.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any, ClassVar

from toft.contracts import Issue
from toft.core.classification import Classification, check_classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.shell import word
from toft.dispatch import (
    FetchHandler,
    Handler,
    HandlerContext,
    Outcome,
    Request,
    Returns,
    connector_schema_handler,
)
from toft.dispatch.files import (
    fill_name_template,
    path_in_folder,
    planned_dir,
    planned_name,
    planned_path,
    safe_name,
)
from toft.dispatch.values import temp_scope
from toft_db import downloads, reports
from toft_db import settings as profile_settings
from toft_db.configs import SQLITE
from toft_db.engines import Database, Login, ServerDatabase, engine
from toft_db.params import (
    DownloadParams,
    FileParams,
    ListParams,
    ProbeParams,
    ShowParams,
    SourceParams,
    Verb,
)
from toft_db.platforms import SERVERS, Platform, layered, platform_of
from toft_db.queries import screen_sql, validate_binds

if TYPE_CHECKING:
    import pyarrow as pa

    from toft.dispatch import Planner
    from toft.dispatch.fetch import Ask

MODULE_NAME = "db"
FILE_OPERATION = "db.sqlite"
RESOLVE = "vault.resolve"
SECRET = "vault.secret"
WRITE_FILE = "storage.write_file"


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


def resolved_profile(context: HandlerContext, profile: str) -> tuple[Platform, Mapping[str, Any]]:
    """The job's profile, as main resolved it (answered from the ticket), and its platform."""
    resolved = context.dispatch(RESOLVE, name=profile).report
    return platform_of(profile, resolved), resolved


def server_login(context: HandlerContext, p: Any, platform: Platform, resolved: Any) -> Login:
    """What a server engine connects with: the profile's settings, its secret (answered from
    the ticket) and the connector values layered for this call."""
    secret = context.dispatch(SECRET, name=p.profile).report["secret"]
    return Login(
        profile=p.profile,
        settings=resolved.get("settings") or {},
        secret=secret,
        config=layered(platform.name, _connector(resolved), call_values(p)),
    )


def level_of(resolved: Mapping[str, Any]) -> Classification:
    """The profile's classification: the level of everything read through it."""
    return Classification(resolved["classification"])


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
        platform, resolved = resolved_profile(self.context, p.profile)
        if not platform.server:
            path = platform.check(p.profile, resolved.get("settings") or {})
            done = self.context.dispatch(FILE_OPERATION, **file_call(self.verb, p, path))
            return Outcome(
                report=dict(done.report), warnings=done.warnings, metrics=dict(done.metrics)
            )
        login = server_login(self.context, p, platform, resolved)
        with engine(platform).opened(login) as db:
            return answer(self.verb, db, platform.name, p)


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
    and closes them (`with done.value as rows:`). The other verbs give a report only."""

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
            done = answer(p.verb, db, SQLITE, p)
        return dataclasses.replace(done, warnings=(unread,) if unread else ())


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
    return call


class DbFetch(FetchHandler):
    """Run one query on a profile's database, read-only, and read its rows as Arrow.

    `sql` is one SELECT (or WITH ... SELECT); anything else is READ_ONLY_SQL before it
    reaches the server, and the connection refuses a write besides. Its values go in
    `binds` (:name on Oracle and SQLite, %(name)s on PostgreSQL), which reach only the
    database. The rows carry the profile's classification."""

    module = MODULE_NAME
    source_cls = SourceParams

    def __init__(self) -> None:
        super().__init__()
        self._warnings: list[Issue] = []
        self._source: dict[str, Any] = {}
        self._level: Classification | None = None

    @classmethod
    def plan(cls, params: SourceParams, planner: Planner) -> None:
        platform, checked = planned_profile(params, planner)
        screen_sql(params.sql, platform.name)
        validate_binds(params.binds, sql=params.sql, platform=platform.name)
        if not platform.server:
            planner.child(FILE_OPERATION, **file_call("fetch", params, checked))

    def batches(self, params: SourceParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        self._warnings = []
        platform, resolved = resolved_profile(context, params.profile)
        self._source = {"profile": params.profile, "platform": platform.name}
        self._level = level_of(resolved)
        screen_sql(params.sql, platform.name)
        validate_binds(params.binds, sql=params.sql, platform=platform.name)
        first = self.first_rows(params)
        yield from query_rows(context, params, platform, resolved, self._warnings, first)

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
        return f"profile {params.profile}, where they are read from"

    def source_label(self, params: Any) -> str:
        return f"the query on profile {params.profile!r}"

    def no_records_fix(self, params: Any) -> str:
        return (
            "Nothing to do if the query found no rows this time; otherwise check its filter "
            "and its binds, and run it again."
        )


def query_rows(
    context: HandlerContext,
    p: Any,
    platform: Platform,
    resolved: Mapping[str, Any],
    warnings: list[Issue],
    first: int | None = None,
) -> Iterator[pa.RecordBatch]:
    """The rows of `p.sql` on the profile's database, read-only: a server's through its
    engine, an SQLite file's through the child `db.sqlite`, which opens the file and hands
    the open rows over. `first`: how many rows the call reads first (None: every row).
    Closing the iterator ends the query and closes the connection."""
    if not platform.server:
        path = platform.check(p.profile, resolved.get("settings") or {})
        done = context.dispatch(FILE_OPERATION, **file_call("fetch", p, path))
        warnings.extend(done.warnings)
        with done.value as rows:  # the child's open rows are this call's to close
            yield from rows.batches(warnings, first)
        return
    with engine(platform).opened(server_login(context, p, platform, resolved)) as db:
        yield from db.query(p.sql, p.binds, warnings, first)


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

    @classmethod
    def plan(cls, params: DownloadParams, planner: Planner) -> None:
        dry_run = params.dry_run or planner.call_dry_run
        platform, checked = planned_profile(params, planner, dry_run=dry_run)
        downloads.check(params, run_id=planner.run_id, now=planner.planned_at)
        if params.sql is not None:
            screen_sql(params.sql, platform.name)
        validate_binds(params.binds, sql=params.sql, platform=platform.name)
        level = level_of(planner.ask(RESOLVE, name=params.profile))
        folder = planner.download_targets(params, classification=level)
        _refuse_level(params, planner, level)
        _refuse_existing(params, planner, folder)
        if platform.server or dry_run:
            return
        if params.sql is not None:
            planner.child(FILE_OPERATION, **file_call("fetch", params, checked))
        for obj in params.objects:
            planner.child(FILE_OPERATION, **_show_call(params.profile, checked, obj))

    def on_handle(self, request: Request) -> Outcome:
        p: DownloadParams = request.params
        files = downloads.planned_files(p)
        if p.dry_run:  # main checked the scope, the folder and every name: nothing is read
            folder = planned_dir(p, request)
            would = [
                {"source": f.source, "to_scope": p.to_scope, "to_dir": folder,
                 "to_name": planned_name(p, request, f.source_name)}
                for f in files
            ]  # fmt: skip
            return Outcome(report={"dry_run": True, "would_write": would, "format": p.format})
        platform, resolved = resolved_profile(self.context, p.profile)
        level = level_of(resolved)
        if p.sql is not None:
            return self._rows(request, platform, resolved, level, files[0])
        return self._ddl(request, platform, resolved, level, files)

    def _rows(
        self,
        request: Request,
        platform: Platform,
        resolved: Mapping[str, Any],
        level: Classification,
        planned: downloads.Planned,
    ) -> Outcome:
        p: DownloadParams = request.params
        warnings: list[Issue] = []
        staged = _staging(request, 0, planned)
        rows = query_rows(self.context, p, platform, resolved, warnings)
        try:
            with staged.open("wb") as sink:
                count = downloads.write_rows(p, rows, sink)
        finally:
            rows.close()
        self._write(request, staged, planned, level)
        report = {"profile": p.profile, "format": p.format, "rows": count, "dry_run": False}
        return Outcome(report=report, warnings=tuple(warnings), metrics={"rows": count},
                       classification=level)  # fmt: skip

    def _ddl(
        self,
        request: Request,
        platform: Platform,
        resolved: Mapping[str, Any],
        level: Classification,
        files: list[downloads.Planned],
    ) -> Outcome:
        p: DownloadParams = request.params
        texts = _ddl_texts(self.context, p, platform, resolved)
        for index, (planned, text) in enumerate(zip(files, texts, strict=True)):
            staged = _staging(request, index, planned)
            with staged.open("w", encoding="utf-8") as sink:
                sink.write(text)
            self._write(request, staged, planned, level)
        report = {"profile": p.profile, "format": p.format, "objects": len(files),
                  "dry_run": False}  # fmt: skip
        return Outcome(report=report, metrics={"objects": len(files)}, classification=level)

    def _write(
        self, request: Request, staged: Any, planned: downloads.Planned, level: Classification
    ) -> None:
        """Ask main to move `staged` into place: the deferred write the plan granted, with
        its exact if_exists and levels; only the path, the staged file and its source vary."""
        p: DownloadParams = request.params
        self.context.dispatch(
            WRITE_FILE,
            scope=p.to_scope,
            path=planned_path(p, request, planned.source_name),
            staged=str(staged.os_path_to_read()),
            if_exists=p.if_exists,
            classification=level,
            allow_classification=p.allow_classification,
            source_name=planned.source,
        )


def _staging(request: Request, index: int, planned: downloads.Planned) -> Any:
    """Where a download's file is staged: its own name in the call's temp scope."""
    folder = request.planned.temp if request.planned is not None else None
    if folder is None:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "NOT_PLANNED",
            "db.download has no temp scope to stage its files in",
            "Run it through the Dispatcher, which plans it (in tests, use "
            "toft.testing.inline_session).",
        )
    name = planned_name(request.params, request, planned.source_name)
    return temp_scope(folder, writable=True) / f"download-{index}-{name}"


def _ddl_texts(
    context: HandlerContext, p: DownloadParams, platform: Platform, resolved: Mapping[str, Any]
) -> list[str]:
    """Each object's DDL, in the order named: an SQLite file's through `db.sqlite`'s show, a
    server's on one connection."""
    if not platform.server:
        path = platform.check(p.profile, resolved.get("settings") or {})
        calls = [_show_call(p.profile, path, obj) for obj in p.objects]
        return [context.dispatch(FILE_OPERATION, **call).report["ddl"] for call in calls]
    db: ServerDatabase
    with engine(platform).opened(server_login(context, p, platform, resolved)) as db:
        return [db.ddl(reports.find(db, p.profile, obj)) for obj in p.objects]


def _show_call(profile: str, path: str, obj: str) -> dict[str, Any]:
    """`db.sqlite`'s show of one object of a download, as planned and as run."""
    return {"profile": profile, "database": path, "verb": "show", "object": obj}


def _planned_name(p: DownloadParams, planner: Planner, planned: downloads.Planned) -> str:
    """The name the job will give a planned file (`files.planned_name`'s rule), filled with
    the plan's run id and time."""
    source = safe_name(planned.source_name)
    if p.to_name is None:
        return source
    return fill_name_template(
        p.to_name, source_name=source, run_id=planner.run_id, now=planner.planned_at
    )


def _refuse_level(params: DownloadParams, planner: Planner, level: Classification) -> None:
    """CLASSIFICATION_BLOCKED while planning, from the profile's level and the scope's, so
    nothing is read for a file storage would refuse; storage's own gate rules again as it
    moves each file into place."""
    held = planner.ask("storage.show", scope=params.to_scope).get("classification")
    try:
        check_classification(level, held, params.allow_classification, scope=params.to_scope)
    except HandlerError as exc:
        why = f"The rows are {level} because of profile {params.profile!r}, where they are read. "
        raise HandlerError(exc.category, exc.code, exc.message, why + (exc.hint or "")) from None


def _refuse_existing(p: DownloadParams, planner: Planner, folder: str) -> None:
    """FILE_EXISTS while planning, listing every file of the download already there, when
    `if_exists` is fail: nothing runs, and nothing is asked twice."""
    if p.if_exists != "fail":
        return
    there = []
    for planned in downloads.planned_files(p):
        name = _planned_name(p, planner, planned)
        path = planner.path(p.to_scope, path_in_folder(folder, name))
        if path.lexists():
            there.append(path_in_folder(folder, name))
    if there:
        listed = ", ".join(there)
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "FILE_EXISTS",
            f"{len(there)} file(s) of this download already exist in scope {p.to_scope!r}: "
            f"{listed}",
            "Pass --if-exists overwrite (if_exists='overwrite') to replace them, --if-exists "
            "skip to keep them, or give to_dir or to_name another name.",
        )


def _connector(resolved: Mapping[str, Any]) -> Mapping[str, Any]:
    return resolved.get("connector") or {}


HANDLERS: tuple[type[Handler], ...] = (
    Probe,
    List,
    Show,
    Sqlite,
    *DbFetch.verbs(),
    Download,
    connector_schema_handler(MODULE_NAME),
)
