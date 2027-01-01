"""The steps that bring rows in with a question: `file` reads one of a scope, `source` asks a
database, or the lakes with a saved query over their tables, and `api` an HTTP API.

Each goes through its own module's `fetch_all`, as a child of the run, so its profile, its level and
its refusals are those of any caller's. Those operations run in a runtime, beside their drivers: a
pipeline with one of these steps runs there whole, as one job. A query over the lakes takes no
profile and goes through dataset, which reads a lake in main as well as in a job, so it makes none.

What needs no profile is refused as the pipeline is saved, an option block's own keys too. What a
source is asked with holds no variable of the pipeline's: a value a run may give is a bind.

A saved query is run by the revision the pipeline was saved with (`pin_query`), and its text is read
as the run is planned (`resolve_query`).

Light: no driver."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from typing import Any, Literal

from toft.contracts import Issue
from toft.core.days import as_own_text
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.sql_text import (
    BIND_NAME,
    LAKES,
    ORACLE,
    POSTGRES,
    SQLITE,
    bind_label,
    bind_names,
    match_binds,
    needs_profile,
    refuse_other_platform,
)
from toft.dispatch.files import FileSource, ReadOptions, split_dir_name
from toft.dispatch.paging import Paginate
from toft_pipeline._common import bad_args
from toft_pipeline.ops import Ask, Call, Op, OpKind, SavedStep, register

QUERY_NOT_FOUND = "QUERY_NOT_FOUND"
QUERY_PIN_MOVED = "QUERY_PIN_MOVED"
_PLATFORMS = (ORACLE, POSTGRES, SQLITE)  # what db runs SQL on, as a query's engine is named
_OPTIONS = (ORACLE, POSTGRES)  # the args that hold a platform's own options
_READ = tuple(f.name for f in fields(ReadOptions))
_DRIVE = re.compile(r"[A-Za-z]:")
_SET_BY_SAVE = "saving the pipeline sets it"
_LOST = (
    "What became of the query before is in toft query list, and in toft artifacts find --type "
    "query --status all."
)


def _max_rows() -> Any:
    return field(
        default=None,
        metadata={"help": "Read this many rows and no more (default: every row there is)."},
    )


def _binds(where: str) -> Any:
    return field(
        default_factory=dict,
        metadata={
            "help": f"A value for each bind of {where}, by its name: text, a number, true, false "
            "or null. A run may give another, p.run(since='2026-03-01'), and one that is null "
            "here is given by each run. Never one of the pipeline's variables."
        },
    )


def _refuse_max_rows(most: int | None) -> None:
    if most is not None and most < 1:
        raise bad_args("`max_rows` must be 1 or more", "Leave it out to read every row.")


def _refuse_binds(binds: Mapping[str, Any]) -> None:
    for n, (name, value) in enumerate(binds.items(), 1):
        if not BIND_NAME.fullmatch(name):
            raise bad_args(
                f"`binds`: {bind_label(name, n)} is not named with letters, digits and _",
                "Name each as it is written where its value goes: binds={'region': 'EU'}.",
            )
        if isinstance(value, Mapping | list | tuple):
            raise bad_args(
                f"`binds`: {bind_label(name, n)} takes one value, and has several",
                "Give it text, a number, true, false or null.",
            )


# -- file ------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class _FilePlace(Params):
    scope: str = field(
        metadata={"help": "The storage scope that holds the file.", "complete": "scope"}
    )
    path: str = field(
        metadata={
            "help": "The file, by its path in the scope: 2026/rates.csv. Its name may be a "
            "pattern, 2026/rates_*.csv, for every file that matches. {date} in it is the day of "
            "the run: rates_{date}.csv."
        }
    )


@dataclass(frozen=True, kw_only=True)
class FileArgs(ReadOptions, _FilePlace):
    """Read a file of a scope: CSV, Excel, JSON, XML or Parquet."""

    add_file_column: str | None = field(
        default=None, metadata={"help": "A column that says which file each row came from."}
    )
    max_rows: int | None = _max_rows()

    def __post_init__(self) -> None:
        if self.path.startswith("/") or "\\" in self.path or _DRIVE.match(self.path):
            raise bad_args(
                "`path` is no path inside the scope: it starts at a root or a drive, or has a "
                "backslash",
                "Write it from the scope's own folder down, with / between: 2026/rates.csv. A "
                "file outside toft is put in a scope first (toft files --help).",
            )
        folder, name = split_dir_name(self.path)
        if not name:
            raise bad_args(
                "`path` names no file", "End it with the file's name, or a pattern: 2026/*.csv."
            )
        read = {option: getattr(self, option) for option in _READ}
        source = FileSource(scope=self.scope, dir=folder, name=name, **read)
        source.check()
        if not source.is_pattern():  # the files a pattern matches may say it
            source.source_format()
        _refuse_max_rows(self.max_rows)


def _file(args: FileArgs) -> Call:
    folder, name = split_dir_name(args.path or "")
    return Call(
        "files.fetch_all",
        {
            "scope": args.scope,
            "dir": folder,
            "name": name,
            **{option: getattr(args, option) for option in _READ},
            "add_file_column": args.add_file_column,
            "max_rows": args.max_rows,
        },
    )


# -- source ----------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class SourceArgs(Params):
    """Read rows of a database, with a query of your own or a saved one; or of the lake tables,
    with a saved query over them."""

    profile: str | None = field(
        default=None,
        metadata={
            "help": "The profile that connects to the database. Left out with a saved query over "
            "the lakes, which needs none.",
            "complete": "profile",
        },
    )
    query: str | None = field(
        default=None,
        metadata={
            "help": "The SQL of one query: select * from orders where day >= :since on Oracle and "
            "SQLite, %(since)s on PostgreSQL. A value that changes is a bind."
        },
    )
    saved_query: str | None = field(
        default=None,
        metadata={
            "help": "A saved query, by its name, instead of `query`. The pipeline keeps the "
            "revision it is saved with.",
            "complete": "query",
        },
    )
    binds: Mapping[str, Any] = _binds("the SQL")
    max_rows: int | None = _max_rows()
    oracle: Mapping[str, Any] = field(
        default_factory=dict, metadata={"help": "Oracle's own options for this query."}
    )
    postgres: Mapping[str, Any] = field(
        default_factory=dict, metadata={"help": "PostgreSQL's own options for this query."}
    )
    rev: int | None = field(
        default=None,
        metadata={
            "help": f"The saved query's revision: {_SET_BY_SAVE}.",
            "revision_of": "saved_query",
        },
    )
    sha256: str | None = field(
        default=None,
        metadata={
            "help": f"The sha256 of that revision's SQL: {_SET_BY_SAVE}.",
            "revision_of": "saved_query",
        },
    )

    def __post_init__(self) -> None:
        if (self.query is None) == (self.saved_query is None):
            raise bad_args(
                "it takes `query` or `saved_query`"
                + ("" if self.query is None else ", and was given both"),
                "Give the SQL itself, query='select ...', or the name of a saved query, "
                "saved_query='orders'.",
            )
        for name in ("query", "saved_query"):
            if getattr(self, name) is not None and not getattr(self, name).strip():
                raise bad_args(f"`{name}` is empty", "Give the SQL, or a saved query's name.")
        if self.profile is None:
            self._refuse_without_profile()
        for name in ("rev", "sha256"):
            if self.saved_query is None and getattr(self, name) is not None:
                raise bad_args(
                    f"`{name}` is a saved query's, and `query` holds the SQL itself",
                    f"Leave out `{name}`.",
                )
        _refuse_binds(self.binds)
        _refuse_max_rows(self.max_rows)

    def _refuse_without_profile(self) -> None:
        if self.saved_query is None:
            raise bad_args(
                "it takes a `profile` with `query`, the SQL of a database",
                "List the profiles: toft vault list. For SQL over the lakes, save it as a query "
                "(toft query save NAME --file q.sql --engine lakes) and give saved_query='NAME'.",
            )
        for name in _OPTIONS:
            if getattr(self, name):
                raise bad_args(
                    f"`{name}` has a database's options, and no profile says which database",
                    f"Give the `profile`, or leave `{name}` out.",
                )


def _source(args: SourceArgs) -> Call:
    """Db's call with the profile, or dataset's: only a saved query over the lakes has none."""
    if args.profile is None and args.saved_query is not None:
        over_lakes = {"sql": args.query, "binds": args.binds, "max_rows": args.max_rows}
        return Call("dataset.fetch_all", over_lakes)
    return Call(
        "db.fetch_all",
        {
            "profile": args.profile,
            "sql": args.query,
            "binds": args.binds,
            "oracle": args.oracle,
            "postgres": args.postgres,
            "max_rows": args.max_rows,
        },
    )


def resolve_query(
    args: SourceArgs, binds: Mapping[str, Any], saved: SavedStep | None, ask: Ask
) -> Mapping[str, Any]:
    """The SQL of a source step's call, and its binds as that SQL names them. A saved query is read
    at the revision its pipeline was `saved` with, or as it is now for a document that was never
    saved. Refused before the database or a lake is asked anything: a query on another platform
    than the profile's, or that needs a profile and has none, a revision that is gone, and binds
    that are not the SQL's."""
    platform = LAKES
    if args.profile is not None:
        platform = ask("vault.resolve", name=args.profile)["platform"]
    sql, of = args.query, "the step"
    if args.saved_query is not None:
        if saved is None:
            found = ask("query.text", name=args.saved_query)
        else:
            found = _pinned_text(args, saved, ask)
        of = f"the query `{found['name']}`"
        runs_on = needs_profile(found["name"], found["engine"], args.profile)
        if runs_on and platform in _PLATFORMS:
            refuse_other_platform(found["name"], found["engine"], args.profile, platform)
        sql = found["sql"]
    assert sql is not None  # the args take one of the two
    if platform in (*_PLATFORMS, LAKES):  # any other is db's to refuse
        binds = match_binds(bind_names(sql, platform), binds, platform=platform, of=of)
    # each is what it says by now, and db would read a date word in it again
    return {"sql": sql, "binds": {name: as_own_text(value) for name, value in binds.items()}}


def _pinned_text(args: SourceArgs, saved: SavedStep, ask: Ask) -> Mapping[str, Any]:
    """The saved query at the revision its pipeline keeps, told by the sha256 of its SQL. One that
    isn't there any more is refused, and the hint says what is there now, as saving the pipeline
    again helps only when a query has the name, and then runs that one."""
    name = args.saved_query
    where = (
        f"The pipeline `{saved.pipeline}` was saved with revision {args.rev} of the query "
        f"`{name}` in its step `{saved.step}`."
    )
    try:
        found = ask("query.text", name=name, rev=args.rev)
    except HandlerError as exc:
        if exc.code != QUERY_NOT_FOUND:
            raise
        gone = exc
    else:
        if args.sha256 in (None, found["sha256"]):
            return found
        gone = HandlerError(
            ErrorCategory.NOT_FOUND,
            QUERY_NOT_FOUND,
            f"revision {args.rev} of the query `{found['name']}` is not the one the pipeline was "
            "saved with: another query has the name now",
        )
    try:
        now = ask("query.text", name=name)
    except HandlerError as exc:
        if exc.code != QUERY_NOT_FOUND:
            raise
        hint = (
            f"{where} Bring that query back, or name another one in the step and save the "
            f"pipeline. {exc.hint or ''}"
        )
        raise HandlerError(exc.category, exc.code, exc.message, hint.rstrip()) from None
    hint = (
        f"{where} {_LOST} Saving the pipeline again makes the step run revision {now['rev']} of "
        f"the query that has the name now, so look at it first: toft query show {name}. Then: "
        f"p = toft.pipeline.load({saved.pipeline!r}); p.save()."
    )
    raise HandlerError(gone.category, gone.code, gone.message, hint)


def pin_query(
    args: SourceArgs, before: Mapping[str, Any], ask: Ask
) -> tuple[Mapping[str, Any], Issue | None]:
    """What a pipeline that is saved keeps of a saved query, beside its name: the revision it is at
    now, and the sha256 of its SQL. Whatever the document said of them gives way, with a warning
    when the step ran other SQL before (`_moved`). Binds that are not the query's are refused here
    already, and so are a profile that the query needs and has not, or has and doesn't need, and
    options no such database takes, which only db knows."""
    for platform in _OPTIONS:
        if given := getattr(args, platform):
            ask("db.connector_schema", platform=platform, values=given)
    if args.saved_query is None:
        return {}, None
    found = ask("query.show", name=args.saved_query, limit=1, brief=True)
    if found["sql"] is None:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "QUERY_CORRUPT",
            f"the text of the query `{found['name']}` is not the one that was saved",
            f"See what is wrong with it: toft query show {found['name']}.",
        )
    needs_profile(found["name"], found["engine"], args.profile)
    match_binds(
        found["binds"], args.binds, platform=found["engine"], of=f"the query `{found['name']}`"
    )
    return {"rev": found["rev"], "sha256": found["sha256"]}, _moved(args, before, found, ask)


def _moved(
    args: SourceArgs, before: Mapping[str, Any], found: Mapping[str, Any], ask: Ask
) -> Issue | None:
    """The warning that a step runs other SQL than it did: than the document says, or without its
    word the last saved step (`before`). The sha256 decides, as another query that got the name has
    revisions of the same numbers; the numbers do where no sha256 is known."""
    was, held = args.rev, args.sha256
    if before.get("saved_query") == args.saved_query and was in (None, before.get("rev")):
        was, held = before.get("rev"), held or before.get("sha256")
    if held == found["sha256"] or (held is None and was in (None, found["rev"])):
        return None
    name, rev = found["name"], found["rev"]
    if was is not None and _is_at(name, was, held, ask):
        return Issue(
            QUERY_PIN_MOVED,
            f"it runs revision {rev} of the query `{name}` from now on, and ran revision {was} "
            "before",
            f"See what changed: toft query diff {name} {was} {rev}. An earlier revision of the "
            "pipeline runs the one it was saved with.",
        )
    return Issue(
        QUERY_PIN_MOVED,
        f"it runs another query from now on, revision {rev} of the one that is called `{name}` "
        "now, and not the one it ran before",
        f"See what it runs: toft query show {name}. {_LOST} An earlier revision of the pipeline "
        "is not run while another query has the name.",
    )


def _is_at(name: str, rev: int, sha256: str | None, ask: Ask) -> bool:
    """Whether the query `name` has `sha256` at `rev`, or has a `rev` at all when none is known."""
    try:
        found = ask("query.show", name=name, rev=rev, limit=1, brief=True)
    except HandlerError as exc:
        if exc.code != QUERY_NOT_FOUND:
            raise
        return False
    return sha256 in (None, found["sha256"])


# -- api -------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class _Request(Params):
    profile: str = field(
        metadata={
            "help": "The profile of the API: one on the http platform.",
            "complete": "profile",
        }
    )
    path: str = field(
        metadata={
            "help": "The path, added to the profile's base_url: v1/orders. {{name}} in it, in "
            "`params` or in `body` is filled from `binds`, and {{lookup:NAME}} from a lookup.",
            "lookups": True,
        }
    )
    method: Literal["GET", "POST"] = field(
        default="GET", metadata={"help": "GET, or POST for an API that is asked with a body."}
    )
    params: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "The query's parameters, such as {'since': '{{since}}'}.",
            "names_only": True,  # as history keeps those of `httpapi.fetch_all`
            "lookups": True,
        },
    )
    body: Mapping[str, Any] | tuple[Any, ...] | None = field(
        default=None,
        metadata={
            "help": "The body of a POST: a JSON object or a list.",
            "unrecorded": True,
            "lookups": True,
        },
    )
    binds: Mapping[str, Any] = _binds("the request")
    repeat_post: bool = field(
        default=False,
        metadata={"help": "This POST only reads, so it may be sent again after a failure."},
    )
    paginate: Paginate | dict[str, Any] | None = field(
        default=None,
        metadata={
            "help": "How the next page is asked for (default: there is one page), such as "
            "{'style': 'link_header'} or {'style': 'page', 'param': 'page'}."
        },
    )


@dataclass(frozen=True, kw_only=True)
class ApiArgs(ReadOptions, _Request):
    """Read the records an HTTP API gives: JSON, page by page, or one file with `format`."""

    max_rows: int | None = _max_rows()

    def __post_init__(self) -> None:
        if isinstance(self.paginate, Mapping):
            Paginate.from_dict(self.paginate)
        if self.paginate is not None and self.format is not None:
            raise bad_args(
                "`paginate` is given with `format`, and a file is one answer",
                "Leave out `paginate`, or read JSON pages: leave out `format`.",
            )
        self.check_options(self.format or "json")
        _refuse_binds(self.binds)
        _refuse_max_rows(self.max_rows)


_REQUEST = tuple(f.name for f in fields(_Request))


def _api(args: ApiArgs) -> Call:
    asked = {name: getattr(args, name) for name in (*_REQUEST, *_READ, "max_rows")}
    return Call("httpapi.fetch_all", asked)


register(
    Op(
        "file",
        OpKind.SOURCE,
        FileArgs,
        min_inputs=0,
        max_inputs=0,
        call=_file,
        in_runtime=True,
        dated="path",
    )
)
register(
    Op(
        "source",
        OpKind.SOURCE,
        SourceArgs,
        min_inputs=0,
        max_inputs=0,
        sql="query",
        call=_source,
        in_runtime=True,
        runtime_arg="profile",
        binds="binds",
        resolve=resolve_query,
        pin=pin_query,
    )
)
register(
    Op(
        "api",
        OpKind.SOURCE,
        ApiArgs,
        min_inputs=0,
        max_inputs=0,
        call=_api,
        in_runtime=True,
        binds="binds",
    )
)
