"""The saved queries of a call's level: what the operations keep, find and read. A handler
makes one from its context: `SavedQueries(self.context)`.

**Three places.** A query's name, status, description and tags are its artifact's
(`toft.dispatch.named`); its engine and its revisions are in `QueryCatalog`, under the
artifact's id; each revision's SQL is a file (`toft_query.files`). A save holds the query
catalog's write lock over all of it, so two saves of one name at once make one query and two
revisions. In the lock it registers the artifact (a first save), writes the file, and then the
row that makes it count; a rename waits for the same lock. A process that dies on the way
leaves an artifact with no revision, or a file no row names, and the next save of that name
completes the one and writes over the other. A first save that fails takes its artifact and its
file back.

**What is stored is not trusted.** A revision's text is given only when its file is the one
saved (its size and its sha256); any other is QUERY_CORRUPT, and saving the text again puts the
file back.

**Levels.** From a tenant, `personal:NAME` is one of personal's: read, never changed or run."""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError, add_hint
from toft.core.personal import PERSONAL, PREFIX, LevelName, level_catalog, level_name, refuse_change
from toft.core.redact import holds_unmistakable_credential
from toft.core.sql_text import bind_names
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext
from toft.dispatch.named import NamedArtifact, NamedArtifacts, ranges
from toft_query.catalog import QueryCatalog, QueryRow, RevisionRow
from toft_query.files import SqlFiles, digest

ARTIFACT_TYPE = "query"
SCOPE = "query"  # the module's own: ModuleSpec.scope
LIST = "toft query list"
NOT_FOUND = "QUERY_NOT_FOUND"
# opens personal's catalog where it can be written, which brings it up to date
UPGRADE = f"toft --tenant {PERSONAL} query list"
SAVE_AGAIN = "toft query save {name} SQL --engine {engine}"


@dataclass(frozen=True, kw_only=True)
class Saved:
    """What a save kept: the query's id, the revision that holds the text, whether the save
    made it (`new`), and the binds the text declares."""

    id: str
    engine: str
    revision: RevisionRow
    new: bool
    binds: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class QueryAt:
    """A query at one revision: its artifact, its engine and its latest revision's number, and
    the revision asked for."""

    artifact: NamedArtifact
    query: QueryRow
    revision: RevisionRow

    @property
    def which(self) -> str:
        return f"revision {self.revision.rev} of the query `{self.artifact.name.shown}`"


class SavedQueries:
    """The saved queries a handler reaches from its call's level (see the module)."""

    def __init__(self, context: HandlerContext) -> None:
        self.context = context
        self.tenant = cast(TenantContext, context.tenant)  # every query operation needs one
        self.named = NamedArtifacts(context, ARTIFACT_TYPE, NOT_FOUND, LIST)

    def name(self, text: str) -> LevelName:
        """What `text` names; BAD_QUERY_NAME, with the rule, when no query can have the name."""
        try:
            return level_name(text, "the query's name", from_tenant=self.named.from_tenant)
        except HandlerError as exc:
            raise HandlerError(exc.category, "BAD_QUERY_NAME", exc.message, exc.hint) from None

    # -- changes -----------------------------------------------------------------------------

    def save(
        self, name: str, sql: str, engine: str, description: str | None, most: int
    ) -> tuple[LevelName, Saved]:
        """Keep `sql` as a revision of the query `name`, the latest from now on: a new one
        unless the query has kept that very text before. The first of a name makes the query
        and its artifact, for `engine`, which every later text of it is for too."""
        named = self.name(name)
        refuse_change(named.personal, "query.save")
        text = _utf8(sql, most)
        _refuse_credential(sql)
        binds = bind_names(sql, engine)
        files = self._files(personal=False, write=True)
        assert files is not None  # a path to write makes the scope
        with QueryCatalog.for_tenant(self.tenant) as catalog:
            made: str | None = None
            try:
                with catalog.transaction():
                    # the lock first: another save of this name waits, and then finds the artifact
                    held = self.named.active(named)
                    query = None if held is None else catalog.entry(held.id)
                    if held is not None and query is not None and query.engine != engine:
                        raise _other_engine(held, query, engine)
                    if held is None:
                        made = self.named.register(named.name, description)
                    query_id = made if held is None else held.id
                    kept = catalog.holding(query_id, digest(text))
                    rev = kept.rev if kept is not None else catalog.next_rev(query_id)
                    if kept is None or files.read(kept) is None:
                        files.write(query_id, rev, text)
                    row = catalog.keep(
                        QueryRow(id=query_id, engine=engine, latest=rev),
                        sha256=digest(text),
                        sql=text,
                    )
                    if held is not None and description is not None:
                        self.named.describe(held, description)
            except BaseException as exc:  # Ctrl-C too: no artifact stays without a revision
                if made is not None:
                    self._take_back(catalog, files, made, named.name, exc)
                raise
        saved = Saved(id=query_id, engine=engine, revision=row, new=kept is None, binds=binds)
        return named, saved

    def rename(self, name: str, to: str) -> tuple[str, LevelName]:
        """Give a query another name, in the artifacts catalog; its id and its new name. Its
        revisions and their files are not touched. It holds a save's lock: a save that found no
        query of the new name would otherwise fail to register the one it makes."""
        old, new = self.name(name), self.name(to)
        refuse_change(old.personal or new.personal, "query.rename")
        try:
            with QueryCatalog.for_tenant(self.tenant) as catalog, catalog.transaction():
                found = self.named.found(old)
                self.context.dispatch("artifacts.rename", id=found.id, name=new.name)
        except HandlerError as exc:
            if exc.code != "ARTIFACT_EXISTS":
                raise
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "QUERY_EXISTS",
                f"there is a query `{new.name}` here already",
                f"Pick another name, or rename that one first: toft query rename {new.name} NAME",
            ) from None
        return found.id, new

    def _take_back(
        self, catalog: QueryCatalog, files: SqlFiles, made: str, name: str, exc: BaseException
    ) -> None:
        """Undo the artifact and the file of a first save that failed with `exc`, unless
        another save has taken the query over since the lock was let go; when that fails too,
        `exc` says that it is left."""
        try:
            with catalog.transaction():
                if catalog.entry(made) is None:
                    files.discard(made, 1)
                    self.named.take_back(made)
        except HandlerError:
            add_hint(exc, f"Its artifact {made} is left: saving `{name}` again completes it.")

    # -- one query ---------------------------------------------------------------------------

    def at(self, name: LevelName, rev: int | None = None) -> QueryAt:
        """The query `name` at its latest revision, or at `rev`. QUERY_NOT_FOUND, with the
        closest name or the revisions there are."""
        found = self.named.found(name)
        catalog = self.catalog(personal=found.name.personal)
        if catalog is None:
            raise self._unfinished(found)
        with catalog:
            query = catalog.entry(found.id)
            if query is None:
                raise self._unfinished(found)
            row = catalog.revision(found.id, query.latest if rev is None else rev)
            if row is not None:
                return QueryAt(artifact=found, query=query, revision=row)
            numbers = catalog.numbers(found.id)
        if rev is None:
            raise corrupt(
                f"the query `{found.name.shown}`: its latest revision, {query.latest}, is gone",
                "Something outside toft changed its catalog. ",
                found,
                query.engine,
                numbers,
            )
        raise self.named.not_found(
            f"the query `{found.name.shown}` has no revision {rev}",
            f"Its revisions: {ranges(numbers)}. Without one, it is the latest.",
        )

    def text(self, at: QueryAt) -> str:
        """The SQL of a revision, exactly as it was saved. QUERY_CORRUPT when its file is gone
        or is another than was saved."""
        files = self._files(personal=at.artifact.name.personal)
        sql = None if files is None else files.read(at.revision)
        if sql is not None:
            return sql
        found, rev = at.artifact, at.revision.rev
        catalog = self.catalog(personal=found.name.personal)
        assert catalog is not None  # `at` was read from it
        with catalog:
            others = [n for n in catalog.numbers(found.id) if n != rev]
        raise corrupt(
            f"{at.which} is not the text that was saved: its file is gone, or does not match "
            "its sha256",
            "Something outside toft changed it. ",
            found,
            at.query.engine,
            others,
        )

    def catalog(self, *, personal: bool) -> QueryCatalog | None:
        """The level's catalog, for the caller to open and close; None when it has none yet."""
        return level_catalog(QueryCatalog, self.tenant, UPGRADE, personal=personal)

    def _files(self, *, personal: bool, write: bool = False) -> SqlFiles | None:
        """The level's SQL files; None when it has none yet, or its scope is gone."""
        scope = PREFIX + SCOPE if personal else SCOPE
        try:
            return SqlFiles(self.context.dispatch("storage.path", scope=scope, write=write).value)
        except HandlerError as exc:
            if write or exc.code != "SCOPE_NOT_FOUND":
                raise
            return None

    def _unfinished(self, found: NamedArtifact) -> HandlerError:
        issue = unfinished(found)
        return self.named.not_found(issue.message, issue.hint or "")


def unfinished(found: NamedArtifact) -> Issue:
    """A query with a name and no revision: its first save has not finished."""
    return Issue(
        NOT_FOUND,
        f"the query `{found.name.shown}` has no revision: its first save has not finished",
        f"Save it again as {found.where}, which completes it, or archive it: "
        f"{found.artifacts} set_status {found.id} archived",
    )


def corrupt(
    message: str, why: str, found: NamedArtifact, engine: str, others: list[int]
) -> HandlerError:
    """QUERY_CORRUPT, with what still works: saving the text again, another revision."""
    read = f"Read another revision by its number ({ranges(others)}), " if others else ""
    restore = "restore the tenant from a backup (toft backup restore NAME)"
    return HandlerError(
        ErrorCategory.RESOURCE,
        "QUERY_CORRUPT",
        message,
        f"{why}Save its text again as {found.where}, which puts it back: "
        f"{SAVE_AGAIN.format(name=found.name.name, engine=engine)}. "
        f"{read + 'or ' + restore if read else restore.capitalize()}.",
    )


def _utf8(sql: str, most: int) -> bytes:
    """The text's bytes; QUERY_TOO_LARGE for more than `most`, INVALID_PARAMS for a text that
    is blank or no valid Unicode."""
    try:
        text = sql.encode("utf-8")
    except UnicodeEncodeError:
        raise _no_text("is not valid Unicode (it has a lone surrogate)", "Fix its text.") from None
    if len(text) > most:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "QUERY_TOO_LARGE",
            f"the query's SQL is {len(text)} bytes, and one is saved with at most {most}",
            "Save a shorter one: a list of values belongs in a table the query joins. Or allow "
            f"more: toft.init(query=QueriesConfig(max_text_bytes={len(text)}))",
        )
    if not sql.strip():
        raise _no_text("is blank", "Pass the SQL to keep: one SELECT.")
    return text


def _no_text(what: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", f"`sql` {what}", hint)


def _refuse_credential(sql: str) -> None:
    """SECRET_IN_TEXT: a saved query is kept in the clear, listed and shown."""
    if holds_unmistakable_credential(sql):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SECRET_IN_TEXT",
            "the query's SQL holds what looks like a password or a token; it was not saved",
            "Take it out: a query runs with a profile, whose secret stays in the vault, and a "
            "value it needs is a bind.",
        )


def _other_engine(held: NamedArtifact, query: QueryRow, engine: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "ENGINE_MISMATCH",
        f"the query `{held.name.shown}` is written for {query.engine}, not {engine}",
        f"Save the text under another name, or with --engine {query.engine}. To give this name "
        f"to a query for {engine}, archive this one first: {held.artifacts} set_status "
        f"{held.id} archived",
    )
