"""The operations of what was typed and is not saved: a query's draft, or the Scratch page's text,
kept as it is typed (`toft_query.drafts`), and read again after a reload, a crash or a restart."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PERSONAL, from_tenant, personal_part, refuse_change
from toft.dispatch import Handler, Outcome, Request, refuse_unless_console
from toft.dispatch.named import NamedArtifact
from toft_query.catalog import BindRow, DraftRow, Given, QueryCatalog, QueryRow, Typed, typed_values
from toft_query.configs import QueriesConfig
from toft_query.drafts import NEW, OF_NO_QUERY, SAID_MAX, SCRATCH, keep, late
from toft_query.given import NotKept, sorted_out
from toft_query.handlers import QueryHandler, Report, is_own_level
from toft_query.params import DraftParams, DraftsParams, RememberParams, TypedParams
from toft_query.saved import LIST, NOT_FOUND, as_bytes, too_large

# a draft as `query.drafts` lists it: its columns and their types
LINE = {
    "of": str,
    "name": str,
    "status": str,
    "engine": str,
    "after": int,
    "bytes": int,
    "typed_at": str,
}
# what goes with the text of a query, of the new one, and of the Scratch page
WITH_A_QUERY, WITH_THE_NEW, WITH_SCRATCH = (
    ("after", "rev"),
    ("name", "engine", "description"),
    ("engine",),
)

PAGE = "Open the query's page in the console: toft console start. Its values are typed there."


class Change(QueryHandler):
    """Base of what changes a row of a query, by its id, and leaves no run."""

    safety_tier = "S1"
    recorded = False

    def changed(self, of: str) -> str:
        """What `of` names at its own level; PERSONAL_READ_ONLY for one of personal's in a
        tenant."""
        personal = personal_part(of)
        refuse_change(personal is not None and from_tenant(self.saved.tenant), self.name)
        return of if personal is None else personal


class Draft(Change):
    """Keep what was typed for a query, the new one or Scratch as its one draft, or throw it away.

    It is made to be called every few seconds: it takes the id alone, adds nothing to run
    history, and changes one row. query save keeps the text as a revision and drops the draft. A
    text that comes after a later one of its writer's is not kept, and the report says so. Nor is a
    line that holds a password (`left_out`): the rest is kept without it."""

    name = "query.draft"
    params_cls = DraftParams

    def on_handle(self, request: Request[DraftParams]) -> Outcome:
        p = request.params
        of = self.changed(p.of)
        typed = self.typed(p, of)
        with QueryCatalog.for_tenant(self.saved.tenant) as catalog:
            query = of_query(catalog, of)
            engine = p.engine
            if query is not None:
                engine = query.engine
                if typed is not None:
                    after = p.after or query.latest
                    typed = Typed(sql=typed.sql, after=after, rev=p.rev or after)
            done = keep(catalog, of, typed, p, engine, self.called)
        report: Report = {
            "of": of,
            "kept": done.kept,
            "draft": done.row.typed is not None,
            "edit": done.row.edit,
            "typed_at": done.row.typed_at,
            "left_out": None,
        }
        warnings = [late(of, done.row)] if done.late and not done.kept else []
        if (out := done.left_out) is not None:
            report["left_out"] = {"lines": list(out.lines), "texts": list(out.texts)}
            warnings.append(out.issue)
        return Outcome(report=report, warnings=tuple(warnings))

    def called(self, name: str) -> NamedArtifact | None:
        """The active query of this level that `name` names, if it is a name at all."""
        try:
            named = self.saved.name(name.strip())  # as the console saves it
        except HandlerError:
            return None
        return None if named.personal else self.saved.named.active(named)

    def typed(self, p: DraftParams, of: str) -> Typed | None:
        """What was typed for `of`, once it is something a catalog can hold; None to throw the
        draft away."""
        config = self.context.config
        assert isinstance(config, QueriesConfig)  # the spec's config_cls
        takes = {NEW: WITH_THE_NEW, SCRATCH: WITH_SCRATCH}.get(of, WITH_A_QUERY)
        every = dict.fromkeys((*WITH_A_QUERY, *WITH_THE_NEW))
        if odd := [n for n in every if n not in takes and getattr(p, n) is not None]:
            which = "a query that is there" if odd[0] in WITH_A_QUERY else "the new query"
            raise invalid(f"only {which} has `{odd[0]}`", "Leave it out.")
        if p.sql is None:
            return None
        if (size := len(as_bytes(p.sql))) > config.max_text_bytes:
            raise too_large(size, config.max_text_bytes)
        for name in ("name", "description"):
            if len(as_bytes(getattr(p, name) or "", name)) > SAID_MAX:
                raise invalid(f"`{name}` is over {SAID_MAX:,} bytes", "Shorten it.")
        return Typed(sql=p.sql, name=p.name, engine=p.engine, description=p.description)


class Remember(Change):
    """Keep what the runs of a query, or of Scratch, were given last, for its page to have again.

    Each time it is given all of it: the profile, the rows at a time, how each value was typed and
    what. They are the query's, and no revision of it. Only a page of the console may give a value
    (CONSOLE_ONLY): what is not kept tells of it, and a module or a cell could ask of guess after
    guess. It is kept in the query's own catalog alone, and not each one is (`toft_query.given`):
    `not_kept` says of which binds none is, and why. Of a query that is not there yet, and of
    Scratch, none is ever kept."""

    name = "query.remember"
    params_cls = RememberParams
    hidden = True

    def on_handle(self, request: Request[RememberParams]) -> Outcome:
        p = request.params
        if p.values:
            refuse_unless_console(request, self.name, PAGE)
        of = self.changed(p.of)
        given = Given(profile=p.profile, size=p.size, kinds=p.kinds)
        kept: dict[str, str] = {}
        why: dict[str, NotKept] = {}
        binds: Sequence[BindRow] = ()
        with QueryCatalog.for_tenant(self.saved.tenant) as catalog:
            query = of_query(catalog, of)
            if query is None and of == NEW:
                raise not_found("a query that is not there yet has no run")
            if query is not None and p.values:
                binds = self.binds(catalog, query)
                kept, why = sorted_out(p.values, binds, query.engine, self.in_vault)
            with catalog.transaction():
                catalog.remember(of, given)
                if query is not None:  # a bind that became secret meanwhile takes none
                    catalog.type_values(of, kept)
            if catalog.a_value_went or catalog.log_is_due:
                catalog.empty_log(waits=False)  # the next run's does, when someone reads now
        names = [bind.name for bind in binds if bind.key in kept]
        report = {"of": of, "run": dataclasses.asdict(given), "kept": names, "not_kept": why}
        return Outcome(report=report)

    def binds(self, catalog: QueryCatalog, query: QueryRow) -> Sequence[BindRow]:
        """The binds of its latest revision, read from its file when the catalog has another's."""
        if (held := catalog.binds(query)) is not None:
            return held
        row, files = catalog.revision(query.id, query.latest), self.saved.files(personal=False)
        sql = files.read(row) if files is not None and row is not None else None
        if sql is None:
            return ()  # its page says what is wrong with the file
        with catalog.transaction():
            catalog.bind(query, sql)
        return catalog.binds(query) or ()

    def in_vault(self, texts: tuple[str, ...]) -> Sequence[bool] | None:
        """Whether each has one of the level's secrets in it; None when the keyring won't tell."""
        told = self.context.dispatch("vault.holds_secret", texts, check=False)
        return list(told.report["holds"]) if told.ok else None


class Values(QueryHandler):
    """Give the page of a query what was typed for its binds last, by their names (console only).

    Nobody else gets it (CONSOLE_ONLY), and it leaves no run: query show says of which binds a value
    is kept, and query forget takes them away."""

    name = "query.values"
    params_cls = TypedParams
    reads_only = True
    hidden = True
    recorded = False
    history_keys = ()

    def on_handle(self, request: Request[TypedParams]) -> Outcome:
        refuse_unless_console(request, self.name, PAGE)
        of, saved = request.params.of, self.saved
        if personal_part(of) is not None or not is_own_level(saved.tenant):
            raise not_found("what was typed is told at the query's own level alone")
        catalog = saved.catalog(personal=False)
        if catalog is None or of in OF_NO_QUERY:
            raise not_found()
        with catalog:
            query = of_query(catalog, of)
            kept = catalog.binds(query) if query is not None else None
        return Outcome(report={"of": of, "values": typed_values(kept or ())})


class Drafts(QueryHandler):
    """List what was typed and is not saved: a draft of a query, archived ones too, or of no query.

    `of` is the query's id, `new` for the one that is not there yet, and `scratch` for the text of
    the console's Scratch page."""

    name = "query.drafts"
    params_cls = DraftsParams
    reads_only = True
    tables = {"drafts": LINE}
    history_keys = ()

    def on_handle(self, request: Request[DraftsParams]) -> Outcome:
        saved = self.saved
        catalog = saved.catalog(personal=False)
        rows: list[Report] = []
        if catalog is not None:
            with catalog:
                drafts = [(row, catalog.entry(row.of)) for row in catalog.drafts()]
            named = self.artifacts() if drafts else {}
            rows = [line(row, query, named.get(row.of)) for row, query in drafts]
        return Outcome(report={"drafts": rows}, metrics={"drafts": len(rows)})

    def artifacts(self) -> dict[str, NamedArtifact]:
        """The level's queries by id, whatever their status."""
        return {one.id: one for one in self.saved.named.every(personal=False, status="all")[0]}


class TypedText(Drafts):
    """Show the draft of a query, of new or of scratch: its text, and the revision it is from.

    With it comes what the query's runs were last given in the console (`run`)."""

    name = "query.typed"
    params_cls = TypedParams
    tables = {}
    history_keys = ("of", "edit")

    def on_handle(self, request: Request[TypedParams]) -> Outcome:
        saved = self.saved
        personal = personal_part(request.params.of)
        if personal is not None and from_tenant(saved.tenant):
            raise not_found("a draft is read at its own level, and this one is personal's")
        of = request.params.of if personal is None else personal
        catalog = saved.catalog(personal=False)
        row, query, run = DraftRow(of=of), None, None
        if catalog is not None:
            with catalog:
                query, row = of_query(catalog, of), catalog.draft(of)
                run = catalog.remembered(of)
        elif of not in OF_NO_QUERY:
            raise not_found()
        about = line(row, query, self.artifacts().get(of) if query is not None else None)
        typed = row.typed
        said = {key: getattr(typed, key, None) for key in ("rev", "description", "sql")}
        given = None if run is None else dataclasses.asdict(run)
        return Outcome(report={**about, **said, "edit": row.edit, "run": given})


def line(row: DraftRow, query: QueryRow | None, artifact: NamedArtifact | None) -> Report:
    """A draft as a list gives it: with the query's own name and engine, or those typed for the
    new one."""
    typed = row.typed
    name, engine = (None, None) if typed is None else (typed.name, typed.engine)
    return {
        "of": row.of,
        "name": artifact.name.name if artifact is not None else name,
        "status": artifact.status if artifact is not None else None,
        "engine": query.engine if query is not None else engine,
        "after": None if typed is None else typed.after,
        "bytes": None if typed is None else len(typed.sql.encode("utf-8")),
        "typed_at": row.typed_at,
    }


def of_query(catalog: QueryCatalog, of: str) -> QueryRow | None:
    """The query `of` names by its id, whatever its status; None for what is of none."""
    if of in OF_NO_QUERY:
        return None
    query = catalog.entry(of)
    if query is None:
        raise not_found()
    return query


def not_found(message: str = "no query of this level has that id") -> HandlerError:
    drafts = f"toft query drafts, or toft --tenant {PERSONAL} query drafts"
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        NOT_FOUND,
        message,
        f"Pass the `id` of {LIST}, new or scratch. The drafts there are: {drafts}.",
    )


def invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


HANDLERS: tuple[type[Handler], ...] = (Draft, Drafts, TypedText, Remember, Values)
