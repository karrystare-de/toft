"""A new pipeline, from a form to a notebook: `pipeline.new` is given a name, a source and a table,
and writes the notebook the pipeline is made in (`toft_pipeline.laid_out`). It saves no pipeline,
starts nothing and reads no row.

Everything that is wrong with the answers is told at once, each at its param, before anything is
written (`_Look`). `pipeline.new_look` is the same look for a form that is being filled in: it takes
the answers there are, and says what a person wants to know of them, such as the table that follows
from the name, what a table that is there holds, and names that would do. It looks at the table that
follows while none is given. It leaves no run.

The file is the notebook module's, asked for by child dispatch (`notebook.write`), which never
writes over one: of two calls for one name at one moment, the second is refused."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, fields
from functools import cache
from typing import Any

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.classification import (
    LEVELS,
    Classification,
    check_classification,
    lakes_seen,
    strictest,
    strictest_lake,
)
from toft.core.errors import ErrorCategory, HandlerError, about, close_names
from toft.core.names import free_names, same_name_key, slug, validate_segment
from toft.core.params import Params
from toft.core.personal import LevelName, from_tenant, personal_part
from toft.core.sql_text import LAKES, needs_profile, refuse_other_platform
from toft.dispatch import Handler, HandlerContext, Outcome, Request
from toft.dispatch.fetch import LAKE_TABLE
from toft.dispatch.files import format_of, is_pattern
from toft.dispatch.handler import without_child_run
from toft_pipeline._common import bad_args
from toft_pipeline.laid_out import PRODUCTION, FileSource, QuerySource, Source, cells
from toft_pipeline.saved import SavedPipelines, exists
from toft_pipeline.steps.sources import FileArgs

NOTEBOOKS = "notebooks"  # the scope of a level's notebooks, which the notebook module owns
SUFFIX = ".ipynb"
_LEVEL = "classification"
LONGEST = 100  # of a pipeline's name, and of a table's
NEAR = 4  # names offered for one that is not there
LISTED = 1000  # notebooks looked at in one go: the most `storage.browse` gives
# what a file is called that is read by its name alone. XML is, but for its records
ENDINGS = (".csv", ".json", ".jsonl", ".ndjson", ".parquet", ".xlsx", ".xlsm")
_FROM_QUERY, _FROM_FILE = ("query", "profile"), ("scope", "file")
_NEEDS = {
    "name": "a name",
    "table": "a table to write to",
    "query": "a saved query, to ask the profile's database for",
    "profile": "a profile, which connects to the query's database",
    "scope": "the scope that the file is in",
    "file": "a file of the scope",
}


def _asked(help: str, complete: str, **more: Any) -> dict[str, Any]:
    return {"help": help, "complete": complete, **more}


_NAME = {
    "help": "What the pipeline is called, and its notebook with it, e.g. orders_month.",
    "positional": True,
}
_QUERY = _asked("The saved query it reads with.", "query", ask=True, ask_unless=_FROM_FILE)
_PROFILE = _asked(
    "The profile that connects to the query's database. A query over the lakes needs none.",
    "profile",
    ask=True,
    ask_unless=_FROM_FILE,
)
_SCOPE = _asked(
    "Or, for a file: the scope the file is in.", "scope", ask=True, ask_unless=_FROM_QUERY
)
_FILE = _asked(
    "The file, by its path in the scope: 2026/rates.csv.",
    "file",
    ask=True,
    ask_unless=_FROM_QUERY,
)
_TABLE = _asked(
    "The lake table it writes, e.g. sales.orders_month: a new one, or one that is there, which "
    "gets more rows.",
    LAKE_TABLE,
)


@dataclass(frozen=True, kw_only=True)
class NewParams(Params):
    name: str = field(metadata=_NAME)
    query: str | None = field(default=None, metadata=_QUERY)
    profile: str | None = field(default=None, metadata=_PROFILE)
    scope: str | None = field(default=None, metadata=_SCOPE)
    file: str | None = field(default=None, metadata=_FILE)
    table: str = field(metadata=_TABLE)


@dataclass(frozen=True, kw_only=True)
class NewLookParams(NewParams):
    """The answers there are so far, each of them one that need not be given."""

    name: str | None = field(default=None, metadata=_NAME)  # type: ignore[assignment]
    table: str | None = field(  # type: ignore[assignment]
        default=None, metadata={**_TABLE, "help": "Left out: the one that follows from the name."}
    )
    whole: bool = field(
        default=False, metadata={"help": "Say what is missing too: every answer is given."}
    )


@dataclass(frozen=True)
class Problem:
    """Why an answer won't do, and names that would, for a form's button to put in its place."""

    error: HandlerError
    use: tuple[str, ...] = ()

    def said(self) -> dict[str, Any]:
        said = Issue.from_error(self.error).to_dict()
        return {**said, "use": list(self.use)}


@dataclass(kw_only=True)
class Known:
    """What is known of the answers, None for what is not given or won't do: the source and its
    level, what the query answers, the profile's platform and environment, a file's size, the
    table that follows from the name, and the lake table: whether it is there, how many rows it has
    and which pipelines write it."""

    source: Source | None = None
    level: Classification | None = None
    about: str | None = None
    platform: str | None = None
    environment: str | None = None
    bytes: int | None = None
    follows: str | None = None
    there: bool | None = None
    rows: int | None = None
    written_by: tuple[str, ...] = ()


class _Look:
    """The answers looked at, one by one: `known` of them, and the `problems`."""

    def __init__(self, context: HandlerContext, p: NewParams, *, whole: bool) -> None:
        self.context = context
        self.p = p
        self.whole = whole  # every answer is given: what is missing is wrong
        self.known = Known()
        self.problems: list[Problem] = []
        self.lakes = self._lakes()
        self._answer("name", p.name, self._name)
        self._from()  # before the table: its lake must hold what the source gives
        self.known.follows = self._in_lake(table_name(p.name or ""))
        table = self.known.follows if p.table is None else p.table
        if table is None and not self.lakes and (whole or p.name):
            self._problem("table", self._no_lake())
        else:
            self._answer("table", table, self._table)

    def _answer(self, param: str, given: str | None, look: Callable[[str], None]) -> None:
        with self._at(param):
            if given is not None:
                look(given)
            elif self.whole:
                raise _missing(f"it needs {_NEEDS[param]}", f"Give `{param}`.")

    @contextmanager
    def _at(self, param: str) -> Iterator[None]:
        """What is refused within is a problem of this param, whatever param the operation that
        refused it says it of: its own."""
        try:
            yield
        except _Instead as instead:
            self._problem(param, instead.error, instead.use)
        except HandlerError as error:
            self._problem(param, error)

    def _problem(self, param: str, error: HandlerError, use: Sequence[str] = ()) -> None:
        error.param = param
        # what was only read here has left no run that the hint could send anyone to
        error.hint = without_child_run(error.hint or "") or None
        self.problems.append(Problem(error, tuple(use)))

    # -- the name ------------------------------------------------------------------------------

    def _name(self, name: str) -> None:
        try:
            validate_segment(name, "pipeline name")
        except HandlerError as error:
            closest = slug(name.replace("đ", "d").replace("Đ", "D")).replace("-", "_")
            raise _Instead(error, [closest] if closest else []) from None
        saved = SavedPipelines(self.context)
        named = LevelName(name)
        if saved.named.active(named) is not None:
            raise _Instead(exists(named), self._free(name, saved))
        if (there := self._there(name)) is not None:
            raise self.taken(name, there)

    def taken(self, name: str, there: Mapping[str, Any] | None = None) -> _Instead:
        """The refusal of `name`, which the entry `there` of the notebooks has: looked for now,
        when it is not given."""
        there = there or self._there(name) or {"name": f"{name}{SUFFIX}", "kind": None}
        free = self._free(name, SavedPipelines(self.context))
        other = f"ake another name{f', such as `{free[0]}`' if free else ''}."
        opens = _opens(self.context, there["name"]) if there["kind"] == "file" else None
        return _Instead(
            HandlerError(
                ErrorCategory.CONFLICT,
                "FILE_EXISTS",
                f"{NOTEBOOKS}/{there['name']} is there already",
                f"Open that one: {opens}. Or t{other}" if opens else f"T{other}",
            ),
            free,
        )

    def _there(self, name: str) -> Mapping[str, Any] | None:
        """What has the name of the notebook `name`, in any case of its letters: a file system may
        hold two of them as one, and so do the artifacts."""
        found = self._listed(name).get("entries", ())
        wanted = same_name_key(f"{name}{SUFFIX}")
        return next((one for one in found if same_name_key(one["name"]) == wanted), None)

    def _listed(self, names: str) -> Mapping[str, Any]:
        """The notebooks that `names`, a pattern, matches. `storage.browse` takes a text without a
        mark of a pattern for a part of a name, so the ending is written as one; and it leaves out
        what marks a letter has."""
        found = self.context.read(
            "storage.browse", check=False, scope=NOTEBOOKS, name=f"{names}[.]ipynb", limit=LISTED
        )
        if not found.ok and found.errors[0].code != "SCOPE_NOT_FOUND":  # the first makes it
            raise found.errors[0].to_error()
        return found.report

    def _free(self, name: str, saved: SavedPipelines) -> list[str]:
        """A name like `name` that neither a pipeline nor a notebook has, or none."""
        pipelines = {one.name.name for one in saved.named.every(personal=False)[0]}

        @cache
        def notebooks(begins: str, digits: int) -> frozenset[str] | None:
            listed = self._listed(begins + "[0-9]" * digits)
            names = frozenset(same_name_key(one["name"]) for one in listed.get("entries", ()))
            return None if listed.get("more") else names

        def taken(one: str) -> bool:
            number = one.rpartition("_")[2]
            there = notebooks(one.removesuffix(number), len(number))
            return one in pipelines or there is None or same_name_key(f"{one}{SUFFIX}") in there

        return free_names(name, taken, 1, between="_", longest=LONGEST)

    # -- the source ----------------------------------------------------------------------------

    def _from(self) -> None:
        query = [one for one in _FROM_QUERY if getattr(self.p, one) is not None]
        file = [one for one in _FROM_FILE if getattr(self.p, one) is not None]
        if query and file:
            self._problem(file[0], bad_args(*_ONE_SOURCE))
            return
        if self.whole:
            asked = _FROM_FILE if file else _FROM_QUERY[:1]  # the query says of its profile
            if not query and not file:
                self._problem("query", _missing(*_NO_SOURCE))
                return
            for one in asked:
                if getattr(self.p, one) is None:
                    self._problem(one, _missing(f"it needs {_NEEDS[one]}", f"Give `{one}`."))
        if query:
            self._query(self.p.query, self.p.profile)
        elif file:
            self._file(self.p.scope, self.p.file)

    def _query(self, query: str | None, profile: str | None) -> None:
        asked: Mapping[str, Any] | None = None
        if query is not None:
            with self._at("query"):
                asked = self.context.read("query.show", name=query, limit=1, brief=True).report
                self.known.about = asked["description"]
            if asked is not None and (asked["engine"] == LAKES or (self.whole and not profile)):
                with self._at("profile"):
                    needs_profile(query, asked["engine"], profile)
                    self._over_lakes(query, asked["binds"])
                return
        if profile is None:
            return
        with self._at("profile"):
            row = self._profile(profile)
            self.known.level = strictest(row["classification"])
            self.known.platform, self.known.environment = row["platform"], row["environment"]
            if query is None or asked is None:
                return
            refuse_other_platform(query, asked["engine"], profile, row["platform"])
            self.known.source = QuerySource(
                query=query,
                profile=profile,
                binds=tuple(asked["binds"]),
                environment=row["environment"],
            )

    def _over_lakes(self, query: str, binds: Sequence[str]) -> None:
        """A query over the lakes: its rows are as strict as the strictest lake it can see."""
        seen = lakes_seen(self.context.read("storage.list", kind="lake").report["scopes"])
        levels = {row["alias"]: row["classification"] for row in seen}
        self.known.level, self.known.platform = strictest_lake(levels).level, LAKES
        self.known.source = QuerySource(query=query, binds=tuple(binds))

    def _profile(self, name: str) -> Mapping[str, Any]:
        rows = self.context.read("vault.list").report["profiles"]
        found = next((row for row in rows if row["name"] == name), None)
        if found is None:
            self.context.read("vault.resolve", name=name)  # it says why, and the closest one
            raise bad_args("it is no profile of this level", "List them: toft vault list")
        return found

    def _file(self, scope: str | None, file: str | None) -> None:
        if scope is None:
            return
        level = None
        with self._at("scope"):
            if from_tenant(self.context.tenant) and personal_part(scope) is not None:
                raise HandlerError(ErrorCategory.PERMISSION, "PERSONAL_NOT_COPIED", *_THEIRS)
            level = strictest(self.context.read("storage.show", scope=scope).report[_LEVEL])
        if level is None or file is None:
            return
        with self._at("file"):
            self.known.bytes = self._size(scope, file)
            self.known.source = FileSource(scope=scope, file=file)
            self.known.level = level

    def _size(self, scope: str, file: str) -> int:
        """The size of a file that a pipeline reads by its path alone."""
        name = file.rpartition("/")[2]
        kind = format_of(name)
        # one of no known kind may be there or be a folder: that is told first
        args = FileArgs(scope=scope, path=file, format=None if kind else "csv")
        if is_pattern(name):
            raise bad_args(
                "it is a pattern, or a file whose name reads as one: `*`, `?` and `[` stand for "
                "other characters",
                f"Name one file. The notebook takes a pattern: p.file({scope!r}, '2026/*.csv').",
            )
        if kind == "xml":
            raise bad_args(
                "an XML file is read by the elements that are its rows, and none is asked for here",
                "Make the notebook with another file, and name the elements in it: "
                "p.file(SCOPE, FILE, xml={'records': 'order'}).",
            )
        held = self.context.read("storage.contents", check=False, scope=scope, path=args.path)
        if not held.ok:
            error, near = held.errors[0].to_error(), self._files_near(scope, file)
            if near:  # the closest by its whole path, as it is given here
                error.hint = f"Did you mean `{near[0]}`? See its folder: toft storage show {scope}"
            raise _Instead(error, near)
        if held.report["kind"] != "file":
            raise bad_args("it is a folder", "Name a file in it: 2026/rates.csv.")
        if kind is None:
            raise HandlerError(ErrorCategory.INVALID_INPUT, "FORMAT_REQUIRED", *_NO_KIND)
        return held.report["held"][""][1]

    def _files_near(self, scope: str, file: str) -> list[str]:
        folder, slash, name = file.rpartition("/")
        found = self.context.read("storage.browse", check=False, scope=scope, dir=folder)
        names = [one["name"] for one in found.report.get("entries", ()) if one["kind"] == "file"]
        return [f"{folder}{slash}{one}" for one in close_names(name, names, most=NEAR)]

    # -- the table -----------------------------------------------------------------------------

    def _table(self, table: str) -> None:
        lake, _, own = table.partition(".")
        (fact,) = self.context.read("dataset.facts", tables=[table]).report["tables"]
        wrong = fact["problem"] or {}
        if wrong and wrong["code"] != "TABLE_NOT_FOUND":
            error = HandlerError(
                ErrorCategory.INVALID_INPUT, wrong["code"], wrong["message"], wrong["hint"]
            )
            would = self._in_lake(table_name(own or lake))
            raise _Instead(error, [would] if would else [])
        self._fits(lake, own)
        self.known.there, self.known.rows = not wrong, fact.get("rows")
        if self.known.there:
            using = self.context.read("pipeline.uses", table=table).report["pipelines"]
            self.known.written_by = tuple(one["name"] for one in using if one["writes"])

    def _no_lake(self) -> HandlerError:
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "LAKE_NOT_FOUND",
            "there is no lake here yet, and a table is in one",
            f"Make one: toft --tenant {self.context.tenant.name} storage create sales --kind lake",
        )

    def _fits(self, lake: str, own: str) -> None:
        """Refuse a lake that may not hold what the source gives, as the dry run would."""
        level, held = self.known.level, self.lakes.get(lake)
        if level is None or held is None:
            return
        try:
            check_classification(level, held.level, None, scope=held.scope)
        except HandlerError as error:
            fit = [one for one, of in self.lakes.items() if _holds(of.level, level)]
            error.hint = (
                f"A lake that holds it: {', '.join(fit)}."
                if fit
                else f"No lake here holds {level} data. Raise this one's level: toft storage mark "
                f"{held.scope} --classification {level}"
            )
            raise _Instead(error, [f"{one}.{own}" for one in fit[:1]]) from None

    def _in_lake(self, own: str) -> str | None:
        """The table called `own` in the first lake that holds what the source gives."""
        level = self.known.level or Classification.PUBLIC
        fit = (one for one, of in self.lakes.items() if _holds(of.level, level))
        lake = next(fit, next(iter(self.lakes), None))
        return f"{lake}.{own}" if own and lake else None

    def _lakes(self) -> dict[str, _Lake]:
        """The level's own lakes, by the name a table begins with, the least strict first: rows
        go to the first that may hold them, and not among stricter ones for no reason."""
        rows = self.context.read("storage.list", kind="lake").report["scopes"]
        found = {
            row["alias"]: _Lake(row["name"], strictest(row["classification"]))
            for row in rows
            if row["alias"]
        }
        return dict(sorted(found.items(), key=lambda one: (LEVELS.index(one[1].level), one[0])))


@dataclass(frozen=True)
class _Lake:
    scope: str
    level: Classification


_ONE_SOURCE = (
    "a pipeline that begins here reads one source, and this is a second one",
    "Give a query with its profile, or a scope and a file. The notebook takes more sources.",
)
_NO_KIND = (
    "its name does not say what kind of file it is",
    f"Here goes a file that ends in {', '.join(ENDINGS[:-1])} or {ENDINGS[-1]}. For this one, make "
    "the notebook with such a file and change the line in it, which can say the kind: "
    "p.file(SCOPE, FILE, format='csv', csv={'delimiter': '\\t'}).",
)
_THEIRS = (
    "a tenant's pipelines read only its own files, and that scope is personal's",
    "Copy the file into a scope of this tenant's first, and name it there.",
)
_NO_SOURCE = (
    "it needs a source",
    "Give a saved query, with a profile unless it is over the lakes, or a scope and a file.",
)


def _missing(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "VALUE_REQUIRED", message, hint)


class _Instead(Exception):
    """A refusal, with names that would do."""

    def __init__(self, error: HandlerError, use: Sequence[str]) -> None:
        super().__init__(str(error))
        self.error, self.use = error, tuple(use)


def _opens(context: HandlerContext, notebook: str) -> str:
    """The command that opens a notebook of this level."""
    return f"toft --tenant {context.tenant.name} notebook open {notebook}"


def _holds(lake: Classification, level: Classification) -> bool:
    return LEVELS.index(level) <= LEVELS.index(lake)


def table_name(name: str) -> str:
    """What a pipeline called `name` calls its table: a table's name has no dot."""
    return re.sub(r"[^a-z0-9_-]+", "_", slug(name)).strip("_-")[:LONGEST]


def _reads_production(p: NewParams) -> Issue:
    return Issue(
        "PRODUCTION",
        f"`{p.profile}` is a profile of {PRODUCTION}: the notebook's dry run reads the production "
        "database",
        f"Its first cell opens a {PRODUCTION} session. Nothing is read until you run its cells.",
    )


class New(Handler):
    """Make the notebook of a new pipeline: its source, a place for steps, a rule and a table.

    It is laid out and runs as it is, up to a dry run that writes nothing. No pipeline is saved
    and nothing is started: the notebook's last cell saves it, `p.save()`. A notebook that is
    there is never written over. That the dry run will read production is said on stderr before the
    notebook is made, as a warning (PRODUCTION) with the answer, and in the notebook."""

    name = "pipeline.new"
    module = "pipeline"
    params_cls = NewParams
    safety_tier = "S1"
    history_keys = ("name", "notebook")

    def on_handle(self, request: Request[NewParams]) -> Outcome:
        p = request.params
        look = _Look(self.context, p, whole=True)
        if look.problems or look.known.source is None:
            return Outcome(
                status=Status.FAILED,
                errors=tuple(Issue.from_error(one.error) for one in look.problems),
            )
        known, source = look.known, look.known.source
        told = _reads_production(p) if source.production else None
        if told is not None:  # before anything is made, also of a call that asks nothing
            print(f"toft: {told.message}", file=sys.stderr, flush=True)
        laid_out = cells(p.name, source, p.table, there=bool(known.there))
        with about("name"):
            made = self._written(look, laid_out)
        notebook = made.report["notebook"]
        return Outcome(
            report={
                "name": p.name,
                "notebook": notebook,
                "path": made.report["path"],
                "table": p.table,
                "new_table": not known.there,
                "environment": known.environment,
                "production": source.production,
                "open": _opens(self.context, notebook),
            },
            warnings=(*made.warnings, *([told] if told else [])),
            artifacts=made.artifacts,
        )

    def _written(self, look: _Look, cells: Sequence[Mapping[str, str]]) -> ExecutionResult:
        name = look.p.name
        try:
            return self.context.dispatch("notebook.write", path=f"{name}{SUFFIX}", cells=cells)
        except HandlerError as error:
            if error.code != "FILE_EXISTS":
                raise
        raise look.taken(name).error  # another call made it since the look


class NewLook(Handler):
    """Say what `pipeline.new` would refuse of some answers, and what is known of them."""

    name = "pipeline.new_look"
    module = "pipeline"
    params_cls = NewLookParams
    safety_tier = "S0"
    reads_only = True
    hidden = True

    def on_handle(self, request: Request[NewLookParams]) -> Outcome:
        look = _Look(self.context, request.params, whole=request.params.whole)
        known, source = look.known, look.known.source
        said = {f.name: getattr(known, f.name) for f in fields(known)}
        del said["source"]
        return Outcome(
            report={
                "problems": [one.said() for one in look.problems],
                **said,
                "level": None if known.level is None else str(known.level),
                "written_by": list(known.written_by),
                "production": known.environment == PRODUCTION,
                "binds": list(source.binds) if source else [],
            }
        )
