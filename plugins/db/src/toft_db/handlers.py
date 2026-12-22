"""Handlers of the db module (light: no driver at import time).

`probe`, `list` and `show` run in a runtime. Planning one, in main, resolves its profile (the
planner adds the platform's feature, `db[oracle]` for an oracle profile, and puts the secret
in the ticket), checks the profile's settings and connector values, and refuses a profile
that is no database's. A server profile connects with its settings and secret. An SQLite
profile's file is opened by the child `db.sqlite`, which takes it as an outside path: the
planner checks it while planning the child, as the Dispatcher checks every path from outside
toft (another tenant's folder and TOFT_HOME are refused), and the ticket carries what it
found, so the runtime opens that file only and refuses one swapped in since.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, ClassVar

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.shell import word
from toft.dispatch import Handler, Outcome, Request, connector_schema_handler
from toft_db import reports
from toft_db import settings as profile_settings
from toft_db.configs import CONNECTORS, ORACLE, POSTGRES, SQLITE, layered
from toft_db.engines import Database, Login, engine
from toft_db.params import FileParams, ListParams, ProbeParams, ShowParams, Verb

if TYPE_CHECKING:
    from toft.dispatch import Planner

MODULE_NAME = "db"
FILE_OPERATION = "db.sqlite"
RESOLVE = "vault.resolve"
SECRET = "vault.secret"


class DbHandler(Handler):
    """What probe, list and show share: the profile, planned and opened."""

    module = MODULE_NAME
    safety_tier = "S0"
    runs_in = "runtime"
    verb: ClassVar[Verb]

    @classmethod
    def plan(cls, params: Any, planner: Planner) -> None:
        # the profile is planned already (its field completes profiles); this reads it again
        resolved = planner.profile(params.profile)
        platform = platform_of(params.profile, resolved)
        layered(platform, _connector(resolved), call_values(params))  # INVALID_CONFIG now
        if platform == SQLITE:
            planner.child(FILE_OPERATION, **file_call(cls.verb, params, resolved))
            return
        if platform == ORACLE:
            profile_settings.oracle(params.profile, resolved.get("settings") or {})
        else:
            profile_settings.postgres(params.profile, resolved.get("settings") or {})
        if not resolved.get("has_secret"):  # NO_SECRET now, before a runtime is chosen
            profile_settings.secret_of(params.profile, None)

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        resolved = self.context.dispatch(RESOLVE, name=p.profile).report
        platform = platform_of(p.profile, resolved)
        if platform == SQLITE:
            done = self.context.dispatch(FILE_OPERATION, **file_call(self.verb, p, resolved))
            return Outcome(
                report=dict(done.report), warnings=done.warnings, metrics=dict(done.metrics)
            )
        secret = self.context.dispatch(SECRET, name=p.profile).report["secret"]
        login = Login(
            profile=p.profile,
            settings=resolved.get("settings") or {},
            secret=secret,
            config=layered(platform, _connector(resolved), call_values(p)),
        )
        with engine(platform).opened(login) as db:
            return answer(self.verb, db, platform, p)


class Probe(DbHandler):
    """Test a profile: log in, run one trivial call and say what the login may do.

    `toft vault test NAME` runs it for a profile on oracle, postgres or sqlite. The report
    names the server, the user and schema the database says, `may` (what the login may do,
    in short words), its roles and privileges; never the secret."""

    name = "db.probe"
    params_cls = ProbeParams
    verb = "probe"
    history_keys = ("platform", "ok", "server", "user")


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
    """Probe, list or show an SQLite profile's database file, read only.

    The child of db.probe, db.list and db.show for an sqlite profile: its `database`, the
    profile's `path` setting, is an outside path, which main checks while planning (a file in
    TOFT_HOME or another tenant's is refused). The file alone is read, and nothing is made
    beside it: writes still in its -wal or -journal file are not read (DB_WRITES_NOT_READ),
    and a file changed during the read is DB_CHANGED."""

    name = FILE_OPERATION
    module = MODULE_NAME
    params_cls = FileParams
    safety_tier = "S0"
    runs_in = "runtime"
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
        with sqlite.opened(p.database, p.profile) as db:
            done = answer(p.verb, db, SQLITE, p)
        return dataclasses.replace(done, warnings=(unread,) if unread else ())


def answer(verb: Verb, db: Database, platform: str, p: Any) -> Outcome:
    """The outcome of `verb` on the open database `db`."""
    if verb == "probe":
        return Outcome(report=reports.probe_report(platform, db.access()))
    if verb == "list":
        report = reports.list_report(db, p.profile, p.schema, p.pattern)
        return Outcome(report=report, metrics={"objects": len(report["objects"])})
    report = reports.show_report(db, p.profile, p.object)
    return Outcome(report=report, metrics={"columns": len(report["columns"])})


def platform_of(profile: str, resolved: Mapping[str, Any]) -> str:
    """The profile's platform; NOT_A_DATABASE_PROFILE for one no db engine connects to."""
    platform = resolved.get("platform")
    if platform not in CONNECTORS:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NOT_A_DATABASE_PROFILE",
            f"profile {profile!r} is on platform {platform!r}, which is no database's",
            f"Use a profile on {', '.join(CONNECTORS)}; toft vault list shows each profile's "
            "platform.",
        )
    return str(platform)


def call_values(p: Params) -> dict[str, Mapping[str, Any]]:
    """The call's own connector values by platform (none for a probe). Each is checked
    against its platform's config, so a misspelt one is refused whatever the profile is."""
    values = {ORACLE: getattr(p, ORACLE, {}), POSTGRES: getattr(p, POSTGRES, {})}
    for platform, given in values.items():
        if given:
            CONNECTORS[platform].from_dict(given)
    return values


def file_call(verb: Verb, p: Any, resolved: Mapping[str, Any]) -> dict[str, Any]:
    """`db.sqlite`'s params for `verb` on an sqlite profile: the plan grants exactly these,
    so the job's call makes the same."""
    path = profile_settings.sqlite_path(p.profile, resolved.get("settings") or {})
    call: dict[str, Any] = {"profile": p.profile, "database": path, "verb": verb}
    if verb == "list":
        call.update(schema=p.schema, pattern=p.pattern)
    elif verb == "show":
        call["object"] = p.object
    return call


def _connector(resolved: Mapping[str, Any]) -> Mapping[str, Any]:
    return resolved.get("connector") or {}


HANDLERS: tuple[type[Handler], ...] = (
    Probe,
    List,
    Show,
    Sqlite,
    connector_schema_handler(MODULE_NAME),
)
