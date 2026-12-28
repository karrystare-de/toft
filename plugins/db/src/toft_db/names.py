"""The names of a profile's tables and columns, for what an editor offers: loaded, read, forgotten.

`db.load_names` asks the server once for the tables and views that the profile's login sees, as one
job. It gets them in batches, own schema first, writes each batch to a file in the job's temp scope
and says how many it has. Main then puts them into the db catalog in one go (`db.keep_names`, the
job's one deferred write). So a load that fails, is stopped or is killed leaves the list that was
there, whole, and the runtime's worker never opens the catalog.

`db.load_columns` does the same for the columns of one table. The table is named by its number in
the catalog, and the job hears its name from the ticket: a table's name may be a secret (a
customer's), and run history keeps what a call is given. So no name is in a param, a report, a
message, a log or an error of any operation here but `db.names`, whose report is the names.

A list belongs to the profile it was loaded with and to where that pointed then (`points_at`: its
platform and settings). Of one that points somewhere else now, nothing is offered until the names
are loaded again.

Two loads may run at once, and what they read may be edited, forgotten or loaded again before they
end. Main asks as it keeps the names whether they are still the newest, and of where the profile
points now. What came too late is not kept: the job ends well all the same, with a warning that
says so (NAMES_NOT_KEPT).

Personal keeps none: what a server of an employer's calls its tables does not belong there."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import from_tenant
from toft.core.shell import word
from toft.core.sql_text import ORACLE, POSTGRES, SQLITE
from toft.dispatch import Handler, Outcome, Request, refuse_changes
from toft.dispatch.progress import write_progress
from toft.dispatch.values import temp_scope
from toft_db.catalog import (
    LARGEST,
    Columns,
    KeptTable,
    Late,
    Load,
    Named,
    NamesCatalog,
    NamesList,
    Whose,
)
from toft_db.engines import DbObject, engine
from toft_db.handlers import (
    FILE_OPERATION,
    MODULE_NAME,
    JobProfile,
    file_call,
    planned_profile,
    resolved_profile,
    server_login,
)
from toft_db.params import (
    WHOSE_NAMES,
    ForgetNamesParams,
    KeepColumnsParams,
    KeepNamesParams,
    LoadColumnsParams,
    LoadNamesParams,
    NamesDoctorParams,
    NamesParams,
    ObjectNamesParams,
    WhoseNamesParams,
)
from toft_db.platforms import platform_of

if TYPE_CHECKING:
    from toft.core.scoped_paths import ScopedPath
    from toft.dispatch import Planner

MOST_TABLES = 100_000  # of one profile, its own schema's first
LONGEST_NAME = 200  # no database but SQLite allows a longer one
LONGEST_TYPE = 100
MOST_OFFERED = 1_000  # that Tab takes at once
# a name that needs no quotes: Oracle reads one as upper case, PostgreSQL as lower case, and
# SQLite finds it in any
_PLAIN = {
    ORACLE: re.compile(r"[A-Z][A-Z0-9_$#]*"),
    POSTGRES: re.compile(r"[a-z_][a-z0-9_$]*"),
    SQLITE: re.compile(r"[A-Za-z_][A-Za-z0-9_$]*"),
}
NAMES_FILE = "names.jsonl"  # in the job's temp scope
COLUMNS_FILE = "columns.json"
KEEP_NAMES = "db.keep_names"
KEEP_COLUMNS = "db.keep_columns"
REPAIR = "toft db doctor --repair"


def points_at(profile: Mapping[str, Any]) -> str:
    """Where a profile points, as `vault.show` gives it: a digest of its id, its platform and its
    settings, so that the catalog can tell that it changed and holds none of them. A new secret, a
    connector value, a classification or a test of the profile changes nothing of it."""
    where = [profile["id"], profile["platform"], profile["settings"]]
    return hashlib.sha256(json.dumps(where, sort_keys=True).encode("utf-8")).hexdigest()


def load_command(profile: str) -> str:
    return f"toft db load-names {word(profile)}"


class NamesHandler(Handler):
    """An operation on the names that are kept, in main."""

    module = MODULE_NAME
    safety_tier = "S0"

    def database(self, profile: str) -> Mapping[str, Any]:
        """What `vault.show` says of the profile `profile`. NAMES_NOT_AT_PERSONAL at Personal, and
        NOT_A_DATABASE_PROFILE for one that can have none."""
        tenant = self.context.tenant
        assert tenant is not None  # every operation here needs one
        if not from_tenant(tenant):
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "NAMES_NOT_AT_PERSONAL",
                "Personal keeps no names of a database's tables: they belong to the tenant whose "
                "database it is",
                f"See them without keeping them: toft db list {word(profile)}. Or add the profile "
                "to a tenant, and load them there.",
            )
        shown = self.context.read("vault.show", name=profile).report
        platform_of(profile, shown)
        return shown

    def whose(self, profile: str) -> Whose:
        """The profile `profile`, as it is now; refused as `database` refuses it."""
        shown = self.database(profile)
        return Whose(shown["id"], points_at(shown))

    def whose_now(self, profile: str) -> Whose | None:
        """The same, None when no profile has that name any more."""
        try:
            return self.whose(profile)
        except HandlerError as exc:
            if exc.category is not ErrorCategory.NOT_FOUND:
                raise
            return None

    def catalog(self) -> NamesCatalog | None:
        """The level's catalog; None before the first load: a read makes none."""
        return NamesCatalog.existing(self.context.tenant)  # type: ignore[arg-type]


class Names(NamesHandler):
    """Show the names of a profile's tables that are kept, with the day they were read.

    They are what an editor offers as you type. No server is asked: `db.load_names` reads them, and
    `db.list` shows what is there now without keeping it."""

    name = "db.names"
    params_cls = NamesParams
    reads_only = True
    history_keys = ("state", "count", "loaded_at")
    tables = {
        "tables": {
            "number": int,
            "schema": str,
            "own": bool,
            "name": str,
            "type": str,
            "columns": list,
            "left_out": int,
        }
    }

    def on_handle(self, request: Request) -> Outcome:
        p: NamesParams = request.params
        whose = self.whose(p.profile)
        cat = self.catalog()
        if cat is None:
            return Outcome(report=_none(p.profile))
        with cat:
            held = cat.of(whose.profile)
            if held is None:
                return Outcome(report=_none(p.profile))
            count = cat.count(held.id)
            report: dict[str, Any] = {
                "profile": p.profile,
                "state": "kept",
                "count": count,
                "loaded_at": held.loaded_at,
                "more": held.more,
                "left_out": held.left_out,
                "mark": f"{held.id}.{held.filled}",
                "whole": True,
                "tables": [],
            }
            if held.points_at != whose.points_at:
                report |= {"state": "elsewhere", "mark": None, "note": _elsewhere(p.profile)}
                return Outcome(report=report, metrics={"tables": count})
            if p.table is not None:
                one = cat.table(held.id, p.table)
                if one is None:
                    raise _names_changed(p.profile, p.table)
                return Outcome(report=report | {"whole": False, "tables": [_shown(one)]})
            since = _since(p.since, held)
            report["whole"] = since is None
            report["tables"] = [_shown(t) for t in cat.tables(held.id, since)]
        return Outcome(report=report, metrics={"tables": count})


def _since(mark: str | None, held: NamesList) -> int | None:
    """How many tables of `held` the answer with `mark` had seen; None for no answer of it."""
    list_id, _, text = (mark or "").partition(".")
    if list_id != str(held.id) or not (text.isascii() and text.isdecimal()):
        return None
    filled = int(text[:20])
    return filled if filled <= held.filled else None


def _shown(table: KeptTable) -> dict[str, Any]:
    columns = table.columns
    return {
        "number": table.id,
        "schema": table.schema,
        "own": table.own,
        "name": table.name,
        "type": table.type,
        "columns": None if columns is None else [{"name": n, "type": t} for n, t in columns],
        "left_out": table.left_out,
    }


def _none(profile: str) -> dict[str, Any]:
    return {
        "profile": profile,
        "state": "none",
        "count": 0,
        "loaded_at": None,
        "more": False,
        "left_out": 0,
        "mark": None,
        "whole": True,
        "tables": [],
        "note": f"no names of profile {profile} are kept: {load_command(profile)} reads them once",
    }


def _elsewhere(profile: str) -> str:
    return (
        f"profile {profile} points somewhere else since they were loaded, so they are not offered: "
        f"{load_command(profile)} reads the ones it has now"
    )


def _names_changed(profile: str, number: int) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "NAMES_CHANGED",
        f"the names that are kept of profile {profile!r} have no table {number}",
        "They were loaded again or forgotten since, or the profile points somewhere else now. See "
        f"what is kept: toft db names {word(profile)}",
    )


class ObjectNames(NamesHandler):
    """List the names that are kept of a profile's tables, for completion, as a call takes them.

    It only looks: no server is asked, and no catalog is made or brought up to date."""

    name = "db.object_names"
    params_cls = ObjectNamesParams
    reads_only = True
    hidden = True
    history_keys = ()

    def on_handle(self, request: Request) -> Outcome:
        p: ObjectNamesParams = request.params
        shown, tenant = self.database(p.profile), self.context.tenant
        assert tenant is not None  # `database` refuses a call without one
        kept = NamesCatalog.existing(replace(tenant, read_only=True))
        found: list[tuple[str, ...]] = []
        if kept is not None:
            with kept as cat:
                held = cat.of(shown["id"])
                if held is not None and held.points_at == points_at(shown):
                    found = cat.starting(held.id, p.typed.replace('"', ""), MOST_OFFERED)
        plain = _PLAIN[shown["platform"]]
        names = [_to_type(parts, plain, p.typed) for parts in found]
        return Outcome(report={"objects": [{"name": name} for name in names]})


def _to_type(parts: tuple[str, ...], plain: re.Pattern[str], typed: str) -> str:
    """A table's name as a call takes it: each part quoted that the database would read as
    another, and when none is, in the case it was `typed` in so far, as either finds it."""
    if all(plain.fullmatch(part) for part in parts):
        name = ".".join(parts)
        cases = (name, name.lower(), name.upper())
        return next((one for one in cases if one.startswith(typed)), name)
    quoted = ('"' + part.replace('"', '""') + '"' for part in parts)
    return ".".join(
        part if plain.fullmatch(part) else q for part, q in zip(parts, quoted, strict=True)
    )


class WhoseNames(NamesHandler):
    """Say whose names a job is to load, and the table that a number stands for."""

    name = WHOSE_NAMES
    params_cls = WhoseNamesParams
    reads_only = True
    hidden = True
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        p: WhoseNamesParams = request.params
        whose = self.whose(p.profile)
        cat = self.catalog()
        table = held = None
        if cat is not None:
            with cat:
                held = cat.of(whose.profile)
                if held is not None and p.table is not None and held.points_at == whose.points_at:
                    table = cat.table(held.id, p.table)
        report: dict[str, Any] = {"profile": whose.profile, "points_at": whose.points_at}
        report["list"] = held.id if held is not None else None
        if p.table is None:
            return Outcome(report=report)
        if table is None:
            raise _names_changed(p.profile, p.table)
        found = {"schema": table.schema, "name": table.name, "type": table.type}
        return Outcome(report={**report, "table": found, "seen": table.changed})


# -- the jobs ---------------------------------------------------------------------------------


class LoadNames(Handler):
    """Read the names of a profile's tables and views once, and keep them for the editor.

    An editor of the console then offers them as you type. They are kept in the tenant alone, with
    the day they were read; loading them again takes the place of the old ones, and
    `toft db forget-names` forgets them. The names and kinds of tables and views are kept, the
    login's own schema first, and no row, comment or setting. A table's columns are read when the
    editor needs them."""

    name = "db.load_names"
    module = MODULE_NAME
    params_cls = LoadNamesParams
    safety_tier = "S1"
    runs_in = "runtime"
    full_help = True
    history_keys = ("tables", "more", "left_out")

    @classmethod
    def plan(cls, params: LoadNamesParams, planner: Planner) -> None:
        # first: a profile that is edited between the two then points elsewhere, and keeps none
        whose = planner.ask(WHOSE_NAMES, profile=params.profile)
        platform, checked = planned_profile(params, planner)
        if not platform.server:
            planner.child(FILE_OPERATION, **file_call("names", params, checked))
        planner.defer(
            KEEP_NAMES,
            profile=params.profile,
            profile_id=whose["profile"],
            points_at=whose["points_at"],
            seen=whose["list"],
            loaded_at=stamp(planner.planned_at),
            folder=planner.temp_scope,
        )

    def on_handle(self, request: Request) -> Outcome:
        p: LoadNamesParams = request.params
        profile = resolved_profile(self.context, p.profile)
        written = _Written(request)
        warnings: tuple[Issue, ...] = ()
        if (path := profile.database_file) is not None:
            done = self.context.dispatch(FILE_OPERATION, **file_call("names", p, path))
            schema, found = done.value
            warnings = done.warnings
            written.write(_named([found], schema, None))
        else:
            with engine(profile.platform).opened(server_login(self.context, p, profile)) as db:
                own = db.default_schema()
                written.write(_named(db.tables(own), own, _user(profile)))
        whose = self.context.dispatch(WHOSE_NAMES, profile=p.profile).report
        assert request.planned is not None  # a job's
        self.context.dispatch(
            KEEP_NAMES,
            profile=p.profile,
            profile_id=whose["profile"],
            points_at=whose["points_at"],
            seen=whose["list"],
            loaded_at=stamp(request.planned.at),
            folder=request.planned.temp,
        )
        report = {"profile": p.profile, **written.said()}
        return Outcome(report=report, warnings=warnings, metrics={"tables": written.tables})


def _user(profile: JobProfile) -> str | None:
    """Who the profile's login is, as its settings say it."""
    user = (profile.resolved.get("settings") or {}).get("user")
    return user if isinstance(user, str) else None


def _named(
    batches: Iterable[Sequence[DbObject]], own: str, user: str | None
) -> Iterator[list[Named]]:
    """Each batch as it is kept. The login's own schema is often called what its user is, which is
    a setting of the profile: it is then left out, and `own` says which one it is."""
    shown = None if user is not None and own.casefold() == user.casefold() else own
    for batch in batches:
        yield [
            Named(shown if (mine := t.schema == own) else t.schema, mine, t.name, t.type)
            for t in batch
        ]


class _Written:
    """The names a job wrote for main: `tables` of them so far, whether there are `more` than are
    kept, and how many are `left_out` as nobody could type them."""

    def __init__(self, request: Request) -> None:
        self._request = request
        self.tables = 0
        self.more = False
        self.left_out = 0

    def said(self) -> dict[str, Any]:
        return {"tables": self.tables, "more": self.more, "left_out": self.left_out}

    def write(self, batches: Iterator[list[Named]]) -> None:
        """Each batch as it comes, a line of its own, and at the end what the whole of it is
        (main reads them: `KeepNames`). The file is staged: one that is there is whole."""
        with _in_temp(self._request, NAMES_FILE).open("x", encoding="utf-8") as sink:
            for batch in batches:
                plain = [t for t in batch if _plain(t.name) and _plain(t.schema or "-")]
                fits = plain[: MOST_TABLES - self.tables]
                self.more = len(fits) < len(plain)
                self.left_out += len(batch) - len(plain)
                self.tables += len(fits)
                sink.write(json.dumps([[t.schema, t.own, t.name, t.type] for t in fits]) + "\n")
                write_progress(self._request, {"tables": self.tables})
                if self.more:
                    break  # the rest is not kept
            sink.write(json.dumps(self.said()) + "\n")


def _plain(name: str) -> bool:
    """A name somebody can type: printable, and of a length a database has one."""
    return 0 < len(name) <= LONGEST_NAME and name.isprintable()


def _shown_type(name: str) -> str:
    """A type as a list shows it, in one line: SQLite keeps whatever stood there."""
    line = " ".join(name.split())
    return "".join(c if c.isprintable() else " " for c in line)[:LONGEST_TYPE].strip()


def _in_temp(request: Request, name: str) -> ScopedPath:
    assert request.planned is not None and request.planned.temp is not None  # a job has one
    return temp_scope(request.planned.temp, writable=True) / name


class LoadColumns(Handler):
    """Read the names and types of one table's columns, and keep them with the profile's names.

    An editor does this at a table's first dot. The table is given by its number, which `toft db
    names` shows, as its name may be a secret and run history keeps what a call is given."""

    name = "db.load_columns"
    module = MODULE_NAME
    params_cls = LoadColumnsParams
    safety_tier = "S1"
    runs_in = "runtime"
    full_help = True
    history_keys = ("columns", "left_out")

    @classmethod
    def plan(cls, params: LoadColumnsParams, planner: Planner) -> None:
        whose = planner.ask(WHOSE_NAMES, profile=params.profile, table=params.table)
        platform, checked = planned_profile(params, planner)
        if not platform.server:
            planner.child(FILE_OPERATION, **file_call("columns", params, checked))
        planner.defer(
            KEEP_COLUMNS,
            profile=params.profile,
            list=whose["list"],
            table=params.table,
            seen=whose["seen"],
            folder=planner.temp_scope,
        )

    def on_handle(self, request: Request) -> Outcome:
        p: LoadColumnsParams = request.params
        profile = resolved_profile(self.context, p.profile)
        whose = self.context.dispatch(WHOSE_NAMES, profile=p.profile, table=p.table).report
        warnings: tuple[Issue, ...] = ()
        if (path := profile.database_file) is not None:
            done = self.context.dispatch(FILE_OPERATION, **file_call("columns", p, path))
            found, warnings = done.value, done.warnings
        else:
            table = whose["table"]
            with engine(profile.platform).opened(server_login(self.context, p, profile)) as db:
                schema = table["schema"] or db.default_schema()
                found = db.columns(DbObject(schema, table["name"], table["type"]))
        columns = [(c.name, _shown_type(c.type)) for c in found if _plain(c.name)]
        left_out = len(found) - len(columns)
        if not found:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "NO_COLUMNS",
                f"the server gave no column of this table of profile {p.profile!r}",
                "The table is gone since its name was read, or this login may not see it. Load "
                f"the names again: {load_command(p.profile)}",
            )
        with _in_temp(request, COLUMNS_FILE).open("x", encoding="utf-8") as sink:
            json.dump({"columns": columns, "left_out": left_out}, sink)
        assert request.planned is not None  # a job's
        self.context.dispatch(
            KEEP_COLUMNS,
            profile=p.profile,
            list=whose["list"],
            table=p.table,
            seen=whose["seen"],
            folder=request.planned.temp,
        )
        report = {"profile": p.profile, "table": p.table, "columns": len(columns)}
        report["left_out"] = left_out
        return Outcome(report=report, warnings=warnings, metrics={"columns": len(columns)})


# -- main keeps what a job read ---------------------------------------------------------------


_WHY_NOT: Mapping[Late, str] = {
    "newer": "newer ones came while the job ran",
    "forgotten": "they were forgotten while the job ran",
    "elsewhere": "the profile points somewhere else since the job began",
    "gone": "the profile was archived while the job ran",
}


def _not_kept(why: Late) -> tuple[Issue, ...]:
    """What a job that came too late says: what is kept is right, so it ended well."""
    hint = "What is kept is as it was. Load the names again if they are missed."
    return (Issue("NAMES_NOT_KEPT", f"what was read is not kept: {_WHY_NOT[why]}", hint),)


class KeepNames(NamesHandler):
    """Put the names a job read in the place of the profile's old ones, unless it came too late."""

    name = KEEP_NAMES
    params_cls = KeepNamesParams
    safety_tier = "S1"
    hidden = True
    child_only = True
    history_keys = ("kept",)

    def on_handle(self, request: Request) -> Outcome:
        p: KeepNamesParams = request.params
        *lines, last = _lines(p.folder, NAMES_FILE)
        end = _end(last)
        whose, batches = Whose(p.profile_id, p.points_at), _batches(lines, end["tables"])
        load = Load(whose, p.loaded_at, p.seen, end["more"], end["left_out"], batches)
        now = self.whose_now(p.profile)
        with NamesCatalog.for_tenant(self.context.tenant) as cat:  # type: ignore[arg-type]
            late = cat.keep(load, now)
        warnings = _not_kept(late) if late else ()
        return Outcome(report={"kept": late or "kept"}, warnings=warnings)


class KeepColumns(NamesHandler):
    """Keep the columns a job read of one table, unless it came too late."""

    name = KEEP_COLUMNS
    params_cls = KeepColumnsParams
    safety_tier = "S1"
    hidden = True
    child_only = True
    history_keys = ("kept",)

    def on_handle(self, request: Request) -> Outcome:
        p: KeepColumnsParams = request.params
        said = _read("".join(_lines(p.folder, COLUMNS_FILE)))
        if not isinstance(said, dict):
            raise _not_whole()
        columns = [(_name(n), _type(t)) for n, t in _rows(said.get("columns"), 2)]
        read = Columns(p.list, p.table, p.seen, columns, _count(said.get("left_out")))
        if not columns and not read.left_out:
            raise _not_whole()
        late: Late | None = "forgotten"
        now = self.whose_now(p.profile)
        if (cat := self.catalog()) is not None:
            with cat:
                late = cat.keep_columns(read, now)
        return Outcome(report={"kept": late or "kept"}, warnings=_not_kept(late) if late else ())


def _lines(folder: str | None, name: str) -> list[str]:
    """The lines a job wrote into the file `name` of its temp scope."""
    if folder is None:  # only a plan that explains has none, and nothing runs of that
        raise _not_whole()
    file: ScopedPath = temp_scope(folder, writable=False) / name
    try:
        lines = file.read_text().splitlines()
    except (OSError, UnicodeError):
        raise _not_whole() from None
    if not lines:
        raise _not_whole()
    return lines


def _end(line: str) -> Mapping[str, Any]:
    """The last line of the names: how many there are, whether there are more, and how many are
    left out. Without it the job was cut off."""
    end = _read(line)
    if not isinstance(end, dict) or not isinstance(end.get("more"), bool):
        raise _not_whole()
    return {**end, "tables": _count(end.get("tables")), "left_out": _count(end.get("left_out"))}


def _batches(lines: Sequence[str], tables: int) -> Iterator[list[Named]]:
    """What a job read, looked at again: main believes nothing of a runtime's that it can test, and
    keeps nothing that it could not give again."""
    found = 0
    for line in lines:
        batch = [
            Named(None if s is None else _name(s), own is True, _name(n), _type(t))
            for s, own, n, t in _rows(_read(line), 4)
        ]
        found += len(batch)
        yield batch
    if found != tables or found > MOST_TABLES:
        raise _not_whole()


def _rows(rows: Any, width: int) -> list[Any]:
    if not isinstance(rows, list) or any(
        not isinstance(row, list) or len(row) != width for row in rows
    ):
        raise _not_whole()
    return rows


def _name(value: Any) -> str:
    if not isinstance(value, str) or not _plain(value):
        raise _not_whole()
    return value


def _type(value: Any) -> str:
    if not isinstance(value, str) or len(value) > LONGEST_TYPE or not value.isprintable():
        raise _not_whole()
    return value


def _count(value: Any) -> int:
    if type(value) is not int or not 0 <= value <= LARGEST:
        raise _not_whole()
    return value


def _read(line: str) -> Any:
    try:
        return json.loads(line)
    except ValueError:
        raise _not_whole() from None


def _not_whole() -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NAMES_NOT_WHOLE",
        "what the job wrote of the names can't be read, so none of it is kept",
        "The names that were kept before are as they were. Load them again; if it repeats, the "
        "runtime may be another toft's: toft runtimes doctor",
    )


# -- forgetting -------------------------------------------------------------------------------


class ForgetNames(NamesHandler):
    """Forget the names that are kept of a profile's tables and columns.

    The editor then offers none of them, and nothing of them is left in the catalog's file. An
    older backup still has them. Loading them again brings them back. A load that runs as they are
    forgotten keeps nothing; one that runs before any were kept goes on, and keeps its own."""

    name = "db.forget_names"
    params_cls = ForgetNamesParams
    safety_tier = "S1"
    full_help = True
    history_keys = ("forgotten",)

    def on_handle(self, request: Request) -> Outcome:
        p: ForgetNamesParams = request.params
        whose = self.whose(p.profile)
        cat, forgotten = self.catalog(), 0
        if cat is not None:
            with cat:
                forgotten = cat.forget(whose.profile)
        return Outcome(report={"profile": p.profile, "forgotten": forgotten})


class Doctor(NamesHandler):
    """List the names that are kept of profiles that are gone; --repair forgets them.

    NAMES_LEFT: names of a profile that was archived, or is no more. Nothing offers them, and no
    profile's name reaches them."""

    name = "db.doctor"
    params_cls = NamesDoctorParams
    changes_with = ("--repair",)
    history_keys = ("found",)

    def on_handle(self, request: Request) -> Outcome:
        p: NamesDoctorParams = request.params
        if p.repair:
            refuse_changes(self.context.tenant, self.name)
        cat = self.catalog()
        if cat is None:
            nothing: dict[str, Any] = {"found": 0, "findings": []}
            return Outcome(report=nothing | ({"repaired": []} if p.repair else {}))
        with cat:
            there = self._there()
            gone = [id_ for id_ in cat.profiles() if id_ not in there]
            tables = 0
            for id_ in gone:
                held = cat.of(id_)
                tables += 0 if held is None else cat.count(held.id)
            findings = [_left(len(gone), tables)] if gone else []
            report: dict[str, Any] = {
                "found": len(findings),
                "findings": [{"code": f.code, "what": f.message, "fix": f.hint} for f in findings],
            }
            if not p.repair:
                return Outcome(report=report, warnings=tuple(findings))
            for id_ in gone:
                cat.forget(id_)
        report["repaired"] = [{"code": f.code, "outcome": "fixed", "hint": None} for f in findings]
        return Outcome(report=report)

    def _there(self) -> frozenset[str]:
        """The ids of the level's active profiles."""
        rows = self.context.read("vault.list").report["profiles"]
        shown = (self.context.read("vault.show", name=row["name"]).report for row in rows)
        return frozenset(row["id"] for row in shown)


def _left(profiles: int, tables: int) -> Issue:
    of = "a profile that is" if profiles == 1 else f"{profiles} profiles that are"
    return Issue(
        "NAMES_LEFT",
        f"the names of {tables} tables are kept of {of} archived or gone: nothing offers them",
        REPAIR,
    )


NAME_HANDLERS: tuple[type[Handler], ...] = (
    LoadNames,
    LoadColumns,
    Names,
    ObjectNames,
    ForgetNames,
    WhoseNames,
    KeepNames,
    KeepColumns,
    Doctor,
)
