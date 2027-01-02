"""The query operations. Every one runs in main, on the catalogs and files of the call's level;
the plugin starts no runtime and opens no connection. A fetch turns the saved query into the
call db takes (its SQL, the profile, its binds) and makes it: `fetch_one` and `fetch_all` as a
child, so db's screen, its read-only connection and the profile's level hold as for SQL typed by
hand; `fetch_many` hands its call off (`toft.dispatch.HandOff`), because the caller steps and
closes the cursor, and only a top-level call opens one. A query over the lake tables (engine
`lakes`) is dataset's call in the same way: its SQL and its binds, no profile, and dataset's
sandbox, its views of this level's lakes and their level.

A save and a rename name the query's artifact on their run, which `@last` reads. A read and a
fetch name none, as toft's other reads: looking at one query never moves `@last` off the one
just saved. Ported from debox dc3289409f21,
`debox.queries.handlers`."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Iterator, Sequence
from typing import Any, ClassVar

from toft.contracts import Issue
from toft.core.days import DATE_NAMES, DATES
from toft.core.diff import TextDiff, text_diff
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import last
from toft.core.params import has_date_word
from toft.core.personal import LevelName, from_tenant, refuse_change
from toft.core.search import INDEX_STALE, check_limit, search_words
from toft.core.sql_text import (
    LAKES,
    bind_key,
    bind_names,
    match_binds,
    needs_profile,
    refuse_other_platform,
)
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, HandOff, Outcome, Planner, Request, Returns
from toft.dispatch.fetch import FetchAll, FetchMany, FetchOne
from toft.dispatch.handler import raised_or_errors
from toft.dispatch.named import ranges, to_run
from toft_query.catalog import INDEX, BindRow, QueryCatalog, RevisionRow
from toft_query.configs import QueriesConfig
from toft_query.listing import LINE, Hit, Listed, found, levels
from toft_query.params import (
    BindsParams,
    CompareParams,
    DiffParams,
    FetchAllParams,
    FetchManyParams,
    FetchOneParams,
    FetchParams,
    ForgetParams,
    ListParams,
    RenameParams,
    SaveParams,
    SearchParams,
    ShowParams,
    TextParams,
)
from toft_query.saved import NOT_LISTED, QueryAt, SavedQueries, sql_in
from toft_query.saving import Saved, TypedAs
from toft_query.usage import COLUMNS, NEEDED, Usage

type Report = dict[str, Any]

_ITS_VERB = re.compile(r"\b(?:db|dataset)\.fetch_")
SEARCH_EXAMPLE = 'toft query search "orders region"'


class QueryHandler(Handler):
    module = "query"
    safety_tier = "S0"

    @property
    def saved(self) -> SavedQueries:
        return SavedQueries(self.context)


class Save(QueryHandler):
    """Keep SQL under a name: a new query, or a new revision of one when the text changed.

    A query is written for one engine, and its values are binds. Every revision is kept; the
    one saved last is what show, search and a fetch read."""

    name = "query.save"
    params_cls = SaveParams
    safety_tier = "S1"
    history_keys = ("name", "engine", "rev", "latest", "new", "changed", "sha256", "dry_run")

    def on_handle(self, request: Request[SaveParams]) -> Outcome:
        p, config = request.params, self.context.config
        assert isinstance(config, QueriesConfig)  # the spec's config_cls
        most = config.max_text_bytes
        sql = p.sql
        if sql is None:
            assert p.file is not None  # the params take one of the two
            sql = sql_in(p.file, most)
        binds = list(bind_names(sql, p.engine))
        secret = marked(p.secret, binds, p.engine)
        if p.dry_run:
            name, looked = self.saved.look(
                p.name, sql, p.engine, p.description, most, p.after, p.of
            )
            about = {"name": name.name, "engine": p.engine, "binds": binds, "dry_run": True}
            return Outcome(report=about | dataclasses.asdict(looked))
        typed_as = TypedAs(of=p.of, draft=p.draft, sent=p)
        name, saved = self.saved.save(
            p.name, sql, p.engine, p.description, most, p.after, typed_as, secret
        )
        report = {
            "name": name.name,
            "id": saved.id,
            "engine": p.engine,
            "rev": saved.revision.rev,
            "latest": saved.latest,
            "new": saved.new,
            "changed": saved.changed,
            "restored": saved.restored,
            "sha256": saved.revision.sha256,
            "bytes": saved.revision.bytes,
            "binds": binds,
            "secret_binds": list(saved.secret_binds),
            "saved_at": saved.revision.saved_at,
        }
        warnings = tuple(told(name, saved))
        return Outcome(report=report, warnings=warnings, artifacts=(saved.id,))


def marked(secret: Sequence[str] | None, binds: Sequence[str], engine: str) -> list[str] | None:
    """The binds of a text that are marked as `secret`, by their names there; None for no change.
    INVALID_PARAMS for one that the text has not: the mark of a name that was mistyped would keep
    nothing secret."""
    if secret is None:
        return None
    names = {bind_key(name, engine): name for name in binds}
    given = [name for name in secret if name]
    for place, name in enumerate(given, start=1):
        if bind_key(name, engine) not in names:
            there = f"Its binds: {', '.join(binds)}." if binds else "It has no bind."
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"`secret` {place} is no bind of this SQL",
                f"{there} Give each by its name, without the mark before it.",
            )
    return [names[bind_key(name, engine)] for name in given]


class Show(QueryHandler):
    """Show a query: its SQL, its binds, its engine, and its revisions, the newest first.

    With it come the profile that it runs on (`profile`) and that one's environment, its last five
    runs, a pipeline's too (`runs`), how often it ran in the last 30 days (`runs_30d`), and who uses
    it (`used_by`): pipelines, presets, notebooks, and the documents and tasks that link to it.
    `kept_binds` are the binds for which the console keeps what was typed last. Only the query's
    page there tells the values, and toft query forget takes them away. `secret_binds` are those
    for which none is ever kept: save the query with --secret BIND to make one so."""

    name = "query.show"
    full_help = True
    params_cls = ShowParams
    reads_only = True
    history_keys = ("name", "engine", "rev", "latest", "sha256")
    shows_first = {
        "runs": ("started_at", "status", "rows", "seconds", "opened_by", "opener", "code"),
        "used_by": ("kind", "name", "how", "status", "due", "times"),
        "revisions": ("rev", "saved_at", "added", "removed"),
    }

    def on_handle(self, request: Request[ShowParams]) -> Outcome:
        p, saved = request.params, self.saved
        check_limit(p.limit)
        name = saved.name(p.name)
        refuse_uncopied(saved, name, request)
        at = saved.at(name, p.rev)
        catalog = saved.catalog(personal=name.personal)
        assert catalog is not None  # `at` was read from it
        with catalog:
            revisions = catalog.revisions(at.query.id, p.limit)
            count = len(catalog.numbers(at.query.id))
            kept = catalog.binds(at.query) or []
        sql: str | None = None
        warnings: list[Issue] = []
        try:
            sql = saved.text(at)
        except HandlerError as exc:
            if exc.code != "QUERY_CORRUPT":
                raise
            warnings.append(Issue.from_error(exc))  # the rest of it is still worth showing
        binds = None if sql is None else bind_names(sql, at.query.engine)
        keys = {bind_key(one, at.query.engine) for one in binds or ()}
        kept = [bind for bind in kept if bind.key in keys]  # an earlier revision has others
        own = not name.personal and is_own_level(saved.tenant)
        report = {
            "name": name.shown,
            "id": at.artifact.shown_id,
            "engine": at.query.engine,
            "rev": at.revision.rev,
            "latest": at.query.latest,
            "description": at.artifact.description,
            "tags": list(at.artifact.tags),
            "sha256": at.revision.sha256,
            "bytes": at.revision.bytes,
            "saved_at": at.revision.saved_at,
            "binds": None if binds is None else list(binds),
            "secret_binds": [bind.name for bind in kept if bind.secret],
            "kept_binds": kept_binds(kept) if own else [],
            "sql": sql,
            **({} if p.brief else self.used(at, warnings)),
            "revisions": [revision_line(row) for row in revisions],
            "count": count,
        }
        return Outcome(report=report, warnings=tuple(warnings))

    def used(self, at: QueryAt, warnings: list[Issue]) -> Report:
        """How the query is used."""
        catalog = self.saved.catalog(personal=at.artifact.name.personal)
        assert catalog is not None  # `at` was read from it
        one = Listed(at.artifact, at.query, None)
        with catalog:
            used = Usage(self.context, warnings).whole(catalog, [one], alone=True)
        return used[one.artifact.id].told()


def is_own_level(tenant: TenantContext) -> bool:
    """Whether the level's own session asks, so that what was typed for its queries may be told of:
    not so of personal as a tenant reads it (`s.personal`)."""
    return from_tenant(tenant) or not tenant.read_only


def kept_binds(binds: Iterable[BindRow]) -> list[str]:
    """Of which of them a value is kept, by their names: who may have it asks `query.values`."""
    return [bind.name for bind in binds if bind.value is not None]


class Text(QueryHandler):
    """The SQL of a query's revision, for an operation or a job's plan that asks for it."""

    name = "query.text"
    params_cls = TextParams
    hidden = True
    child_only = True
    history_keys = ("name", "engine", "rev", "sha256")

    def on_handle(self, request: Request[TextParams]) -> Outcome:
        p, saved = request.params, self.saved
        name = saved.name(p.name)
        refuse_uncopied(saved, name, request)
        at = saved.at(name, p.rev)
        sql = saved.text(at)
        report = {
            "name": name.shown,
            "id": at.artifact.shown_id,
            "engine": at.query.engine,
            "rev": at.revision.rev,
            "sha256": at.revision.sha256,
            "binds": list(bind_names(sql, at.query.engine)),
            "sql": sql,
        }
        return Outcome(report=report)


class List(QueryHandler):
    """List the queries by name: the tenant's, then, from a tenant, personal's (personal:NAME).

    Each says what it runs on, how its last run went, a pipeline's too, how often it ran in the last
    30 days (`runs_30d`) and whether it is pinned. One of personal's runs in personal alone, so here
    it says only whether it is pinned."""

    name = "query.list"
    full_help = True
    params_cls = ListParams
    reads_only = True
    tables = {"queries": LINE | COLUMNS}
    shows_first = {"queries": ("name", *NEEDED)}

    def on_handle(self, request: Request[ListParams]) -> Outcome:
        p = request.params
        warnings: list[Issue] = []
        usage = Usage(self.context, warnings)
        rows = []
        for level in levels(self.saved, warnings):
            told = [one.told(p.wide) for one in level.queries]
            if not p.brief:
                used = usage.lines(level.catalog, level.queries)
                told = [
                    row | used[one.artifact.id].line()
                    for row, one in zip(told, level.queries, strict=True)
                ]
            rows += told
        report, metrics = {"queries": rows}, {"queries": len(rows)}
        return Outcome(report=report, warnings=tuple(warnings), metrics=metrics)


class Search(QueryHandler):
    """Search the queries' names, descriptions, tags and latest SQL for words, the best first.

    Each word must be in the query: part of its name, its description or a tag, or a word of
    its SQL, in any case and with or without its marks (doi soat finds Đối soát). `found_in` says in
    which of them a query has the words. What has the marks as you typed them comes first. Then the
    tenant's come, then, from a tenant, personal's."""

    name = "query.search"
    params_cls = SearchParams
    reads_only = True
    tables = {"queries": {**LINE, "found_in": list, "line": int, "snippet": str}}
    shows_first = {"queries": ("name", "found_in", "line", "snippet", "engine")}

    def on_handle(self, request: Request[SearchParams]) -> Outcome:
        p = request.params
        words = search_words(p.text, SEARCH_EXAMPLE)
        check_limit(p.limit)
        warnings: list[Issue] = []
        hits: list[Hit] = []
        ids = None if p.ids is None else {*p.ids}
        for level in levels(self.saved, warnings, p.level):
            try:
                hits += found(level, words, p.limit, starts=p.part, sql_alone=p.sql, ids=ids)
            except HandlerError as exc:
                if not level.personal or exc.code != INDEX_STALE:
                    raise
                what = f"personal's queries are left out: {exc.message}"
                warnings.append(Issue(exc.code, what, exc.hint, exc.category))
        hits.sort(key=lambda hit: not hit.as_typed)
        rows = [hit.told(p.wide) for hit in hits[: p.limit]]
        report, metrics = {"queries": rows}, {"queries": len(rows)}
        return Outcome(report=report, warnings=tuple(warnings), metrics=metrics)


class Diff(QueryHandler):
    """Compare two revisions of a query: what changed in its SQL from revision A to B."""

    name = "query.diff"
    params_cls = DiffParams
    reads_only = True
    history_keys = ("name", "a", "b", "added", "removed")  # never the SQL

    def on_handle(self, request: Request[DiffParams]) -> Outcome:
        p, saved = request.params, self.saved
        name = saved.name(p.name)
        refuse_uncopied(saved, name, request)
        one, other = saved.at(name, p.a), saved.at(name, p.b)
        diff = text_diff(
            saved.text(one),
            saved.text(other),
            before=f"{name.shown} revision {p.a}",
            after=f"{name.shown} revision {p.b}",
        )
        report = {
            "name": name.shown,
            "id": one.artifact.shown_id,
            "engine": one.query.engine,
            "a": p.a,
            "b": p.b,
            "added": diff.added,
            "removed": diff.removed,
            "coarse": diff.coarse,
            "diff": diff.text,
        }
        return Outcome(report=report, warnings=tuple(told_of_diff(diff, p.a, f"revision {p.b}")))


class Compare(QueryHandler):
    """Compare a text that is not saved with a revision of a query: what the edit changes."""

    name = "query.compare"
    params_cls = CompareParams
    hidden = True
    reads_only = True
    history_keys = ("name", "a", "added", "removed")  # never the SQL

    def on_handle(self, request: Request[CompareParams]) -> Outcome:
        p, saved = request.params, self.saved
        name = saved.name(p.name)
        refuse_uncopied(saved, name, request)
        at = saved.at(name, p.rev)
        rev = at.revision.rev
        diff = text_diff(
            saved.text(at),
            p.sql,
            before=f"{name.shown} revision {rev}",
            after=f"{name.shown} edited",
        )
        report = {
            "name": name.shown,
            "a": rev,
            "b": None,
            "added": diff.added,
            "removed": diff.removed,
            "coarse": diff.coarse,
            "diff": diff.text,
        }
        return Outcome(report=report, warnings=tuple(told_of_diff(diff, rev, "the edited text")))


class Binds(QueryHandler):
    """The binds that a text which is not saved names, for a form that asks for their values."""

    name = "query.binds"
    params_cls = BindsParams
    hidden = True
    reads_only = True
    history_keys = ()

    def on_handle(self, request: Request[BindsParams]) -> Outcome:
        p = request.params
        return Outcome(report={"binds": list(bind_names(p.sql, p.engine))})


class Rename(QueryHandler):
    """Give a query another name; its revisions, tags and links stay with it."""

    name = "query.rename"
    params_cls = RenameParams
    safety_tier = "S1"

    def on_handle(self, request: Request[RenameParams]) -> Outcome:
        p = request.params
        id_, name = self.saved.rename(p.name, p.to)
        return Outcome(report={"name": name.name, "id": id_}, artifacts=(id_,))


class Forget(QueryHandler):
    """Forget what was typed for a query's binds last: it is gone from the query's catalog.

    The console keeps it with the query, for its page to have again, and never for a bind that is
    secret. What was typed for an archived query of that name goes too. A backup that was made
    before has it still. To have none kept of a bind from now on, save the query with
    --secret BIND."""

    name = "query.forget"
    full_help = True
    params_cls = ForgetParams
    safety_tier = "S1"
    asks_first = (
        "What was typed for the query's binds last is forgotten. Only a backup that was made "
        "before has it still."
    )

    def on_handle(self, request: Request[ForgetParams]) -> Outcome:
        saved = self.saved
        name = saved.name(request.params.name)
        refuse_change(name.personal, self.name)
        called = saved.named.called(name) or [saved.named.found(name)]
        with QueryCatalog.for_tenant(saved.tenant) as catalog:
            with catalog.transaction():
                gone = sum(catalog.type_values(one.id, {}) for one in called)
            catalog.empty_log()  # it is overwritten in the file, and the log still has it
        return Outcome(report={"name": name.name, "forgotten": gone})


class QueryFetch(QueryHandler):
    """Base of the fetch verbs: the call a saved query is, db's on the profile it is given, or
    dataset's for one over the lakes, which takes no profile."""

    params_cls = FetchParams
    history_keys = ("query", "id", "rev", "engine", "read")
    tables = {"dates": DATES}
    result_names = DATE_NAMES
    verb: ClassVar[type[FetchOne] | type[FetchMany] | type[FetchAll]]

    @classmethod
    def runtime_call(cls, params: FetchParams, planner: Planner) -> tuple[str, dict[str, Any]]:
        """The call it is, for an explain, which refuses what `call` does."""
        query = planner.ask("query.text", name=params.name, rev=params.revision)
        refuse_another(query["name"], query["id"], params.id)
        if needs_profile(query["name"], query["engine"], params.profile):
            platform = planner.ask("vault.resolve", name=params.profile)["platform"]
            refuse_other_platform(query["name"], query["engine"], params.profile, platform)
        return cls.made(params, query["name"], query["engine"], query["sql"])

    @classmethod
    def made(cls, p: FetchParams, name: str, engine: str, sql: str) -> tuple[str, dict[str, Any]]:
        """The operation that runs `sql`, the text of the query `name`, and its params: its binds
        are given and no other, and the verb's own options are given on."""
        binds = match_binds(
            bind_names(sql, engine), p.binds, platform=engine, of=f"the query `{name}`"
        )
        options = {option: getattr(p, option) for option, *_ in cls.verb.own_fields()}
        if has_date_word(p.binds):  # the one that runs it works it out, and says so in its report
            options["today"] = p.today
        module, on = ("dataset", {}) if engine == LAKES else ("db", {"profile": p.profile})
        return f"{module}.{cls.verb.op}", {**on, "sql": sql, "binds": binds, **options}

    def call(self, request: Request) -> tuple[QueryAt, str, dict[str, Any]]:
        """The query's revision, and the operation that runs it with its params. Refused in this
        order: a query that may not run here, another than the one that was meant, a profile that
        is missing, on another platform or given for nothing, a text that is not the one saved,
        binds that are not the SQL's; all before db or dataset is asked anything."""
        p, saved = request.params, self.saved
        name = saved.name(p.name)
        self.refuse_personal(name)
        at = saved.at(name, p.revision)
        refuse_another(name.shown, at.artifact.id, p.id)
        engine = at.query.engine
        if needs_profile(name.shown, engine, p.profile):
            platform = self.context.dispatch("vault.resolve", name=p.profile).report["platform"]
            refuse_other_platform(name.shown, engine, p.profile, platform)
        return at, *self.made(p, name.shown, engine, saved.text(at))

    def refuse_personal(self, name: LevelName) -> None:
        """PERSONAL_NOT_COPIED for one of personal's queries in a tenant session, through the
        prefix or through `s.personal`: a tenant's runs use only its own (Copy to use)."""
        tenant = self.saved.tenant
        if name.personal or (not from_tenant(tenant) and tenant.read_only):
            raise self.saved.named.not_copied(name)

    def source(self, at: QueryAt) -> Report:
        """What a fetch's report says of the query it ran."""
        return {
            "query": at.artifact.name.shown,
            "id": at.artifact.id,  # a rename leaves it, so `runs.latest` finds the query's runs
            "rev": at.revision.rev,
            "engine": at.query.engine,
        }


class ChildFetch(QueryFetch):
    """A verb whose rows are whole when it ends: the call it is is its child, and its result, the
    rows, their level, a partial one's error, is the child's."""

    returns = Returns.VALUE

    def on_handle(self, request: Request) -> Outcome:
        at, operation, params = self.call(request)
        done = last(self.context.dispatch)(operation, check=False, **params)
        done = dataclasses.replace(
            done,
            warnings=tuple(map(own, done.warnings)),
            errors=tuple(map(own, done.errors)),
        )
        return Outcome(
            status=done.status,
            report={**done.report, **self.source(at)},
            value=done.value,
            errors=raised_or_errors(done),
            warnings=done.warnings,
            metrics=done.metrics,
            classification=done.classification,
        )


class QueryFetchOne(ChildFetch):
    """Run a saved query and get its first row, as a one-row table."""

    name = "query.fetch_one"
    params_cls = FetchOneParams
    verb = FetchOne


class QueryFetchAll(ChildFetch):
    """Run a saved query and get every row, up to max_rows, or write them all to a lake table."""

    name = "query.fetch_all"
    params_cls = FetchAllParams
    changes_with = ("--to",)
    verb = FetchAll


class QueryFetchMany(QueryFetch):
    """Run a saved query and read its rows in batches, with a cursor to step and close.

    Two runs: this one, which finds the SQL and matches the binds, and the db.fetch_many it
    opens (dataset.fetch_many for a query over the lakes), which holds the rows and whose id the
    cursor is."""

    name = "query.fetch_many"
    params_cls = FetchManyParams
    returns = Returns.CURSOR
    verb = FetchMany

    def on_handle(self, request: Request) -> Outcome:
        at, operation, params = self.call(request)
        call = HandOff(operation, params, own)
        return Outcome(report=self.source(at), value=call)


def refuse_another(name: str, id_: str, meant: str | None) -> None:
    """QUERY_REPLACED when `name` is by now another query's than the one that was `meant`."""
    if meant not in (None, id_):
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "QUERY_REPLACED",
            f"the name `{name}` is another query's by now, not of the one that was to run: "
            "nothing ran",
            "The one that was to run was renamed or archived. See what there is: toft query list. "
            f"To run the one called `{name}` now, leave out `id`.",
        )


def own(issue: Issue) -> Issue:
    """What the call it is says, in this module's words: db and dataset name their own verbs (`read
    it in batches with db.fetch_many`), and the caller ran this module's, which take the same
    params."""
    said = (issue.message, issue.hint)
    message, hint = (text and _ITS_VERB.sub("query.fetch_", text) for text in said)
    return dataclasses.replace(issue, message=message, hint=hint)


def told_of_diff(diff: TextDiff, a: int, other: str) -> Iterator[Issue]:
    """What a reader of the text of the diff between revision `a` and `other` would not see."""
    if diff.coarse:
        yield Issue(
            "DIFF_COARSE",
            "the texts have too many equal lines to compare every pair: the diff is true, but "
            "its blocks of changed lines hold lines that did not change",
        )
    if diff.endings:
        which = f"line{'s' * (len(diff.endings) > 1)} {ranges(diff.endings)} of {other}"
        differ = "differ" if len(diff.endings) > 1 else "differs"
        yield Issue(
            "LINE_ENDINGS",
            f"{which} {differ} from revision {a}'s only in how a line ends: `\\r\\n` or `\\n`",
        )


def told(name: LevelName, saved: Saved) -> Iterator[Issue]:
    """What the owner should know of a save that kept the text."""
    rev, latest = saved.revision.rev, saved.latest
    if rev != latest:
        yield Issue(
            "LATEST_KEPT",
            f"revision {rev} of the query `{name.shown}` holds this text, and its file was "
            f"damaged: the file is put back, and revision {latest} stays the latest",
            f"To make revision {rev} the latest, save its text once more.",
        )
    if not saved.indexed:
        yield Issue(
            INDEX_STALE,
            f"the query `{name.shown}` is saved, but the search index can't be written: a "
            "search does not find this text",
            f"Make the search index again: {INDEX.repair}",
        )
    if saved.unlisted:
        yield Issue(
            NOT_LISTED,
            f"the query `{name.shown}` has files its catalog has no revision for, which "
            f"this save left as they are: {ranges(saved.unlisted)}",
            f"Read them in as revisions of it: {INDEX.repair}",
        )
    yield from saved.undescribed


def revision_line(row: RevisionRow) -> Report:
    line = {"rev": row.rev, "saved_at": row.saved_at, "bytes": row.bytes, "sha256": row.sha256}
    return {**line, **vars(row.change)}


def refuse_uncopied(saved: SavedQueries, name: LevelName, request: Request) -> None:
    """PERSONAL_NOT_COPIED for one of personal's queries asked for by another operation or a
    job's plan in a tenant, as lookups refuse it: a person reads it, and nothing runs it."""
    if name.personal and to_run(request.caller):
        raise saved.named.not_copied(name)


HANDLERS: tuple[type[Handler], ...] = (
    Save,
    Show,
    Text,
    List,
    Search,
    Diff,
    Compare,
    Binds,
    Rename,
    Forget,
    QueryFetchOne,
    QueryFetchMany,
    QueryFetchAll,
)
