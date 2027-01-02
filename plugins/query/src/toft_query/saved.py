"""The saved queries of a call's level: what the operations keep, find and read. A handler
makes one from its context: `SavedQueries(self.context)`.

**Three places.** A query's name, status, description and tags are its artifact's
(`toft.dispatch.named`); its engine and its revisions are in `QueryCatalog`, under the
artifact's id; each revision's SQL is a file (`toft_query.files`). `toft_query.saving` finds or
registers the artifact, and then changes the other two as one, under the query catalog's write
lock. A rename changes the artifact alone.

**What is stored is not trusted.** A revision's text is given only when its file is the one
saved (its size and its sha256); any other is QUERY_CORRUPT, and saving the text again puts the
file back.

**Levels.** From a tenant, `personal:NAME` is one of personal's: read, never changed or run."""

from __future__ import annotations

import codecs
import dataclasses
from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PERSONAL, PREFIX, LevelName, level_catalog, level_name, refuse_change
from toft.core.scoped_paths import OutsidePath
from toft.core.sql_text import bind_names
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext
from toft.dispatch.named import NamedArtifact, NamedArtifacts, ranges
from toft_query.catalog import QueryCatalog, QueryRow, RevisionRow, digest
from toft_query.credentials import with_credentials
from toft_query.drafts import NEW
from toft_query.files import SqlFiles
from toft_query.saving import Looked, Saved, Saving, TypedAs, refusal

ARTIFACT_TYPE = "query"
SCOPE = "query"  # the module's own: ModuleSpec.scope
LIST = "toft query list"
NOT_FOUND = "QUERY_NOT_FOUND"
# opens personal's catalog where it can be written, which brings it up to date
UPGRADE = f"toft --tenant {PERSONAL} query list"
SAVE_AGAIN = "toft query save {name} --file FILE --engine {engine}"
NOT_LISTED = "REVISION_NOT_LISTED"
EVERY = 2**62  # as a limit of revisions: all there are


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
        self,
        name: str,
        sql: str,
        engine: str,
        description: str | None,
        most: int,
        after: int | None = None,
        typed_as: TypedAs | None = None,
        secret: Sequence[str] | None = None,
    ) -> tuple[LevelName, Saved]:
        """Keep `sql` as a revision of the query `name`, the latest from now on: a new one
        unless the query has kept that very text before. The first of a name makes the query
        and its artifact, for `engine`, which every later text of it is for too. An earlier
        revision whose file is damaged gets it back, and the latest one stays. `after`: the
        revision the text was made from (0: none, a new query): QUERY_CHANGED, or QUERY_EXISTS,
        when another one is the latest by now. The draft it was `typed_as` goes with the save;
        QUERY_REPLACED when it was typed for another query than the one that has the name now.
        `secret`: the binds that are so from now on, None for those that were."""
        named = self.name(name)
        refuse_change(named.personal, "query.save")
        text = kept_text(sql, engine, most, description)
        files = self.files(personal=False, write=True)
        assert files is not None  # a path to write makes the scope
        typed_as = typed_as or TypedAs()
        with QueryCatalog.for_tenant(self.tenant) as catalog:
            if typed_as.draft not in (None, NEW) and catalog.entry(typed_as.draft) is None:
                raise self.named.not_found(
                    "`draft` is no query of this level",
                    f"Pass the `of` of toft query drafts, or the `id` of {LIST}.",
                )
            saving = Saving(
                self.named, catalog, files,
                name=named, engine=engine, text=text, description=description, after=after,
                typed_as=typed_as, secret=secret,
            )  # fmt: skip
            saved = saving.run()
            lost = unlisted(files, saved.id, catalog.revisions(saved.id, EVERY), most)
            row = QueryRow(id=saved.id, engine=engine, latest=saved.latest)
            marks = [b.name for b in catalog.binds(row) or () if b.secret and b.place is not None]
        return named, dataclasses.replace(saved, unlisted=tuple(lost), secret_binds=tuple(marks))

    def look(
        self,
        name: str,
        sql: str,
        engine: str,
        description: str | None,
        most: int,
        after: int | None = None,
        of: str | None = None,
    ) -> tuple[LevelName, Looked]:
        """What `save` would do, or its refusal: nothing is kept, and no name is registered."""
        named = self.name(name)
        refuse_change(named.personal, "query.save")
        text = kept_text(sql, engine, most, description)
        if after or of:
            self.named.found(named)
        found = self.named.look(named, description)
        query, kept, rev = None, None, 1
        catalog = self.catalog(personal=False) if found is not None else None
        if found is not None and catalog is not None:
            with catalog:
                query = catalog.entry(found.id)
                kept = catalog.holding(found.id, digest(text))
                rev = kept.rev if kept is not None else catalog.next_rev(found.id)
            if why := refusal(found, query, kept, engine=engine, after=after, of=of):
                raise why
        return named, Looked(
            id=found.id if found is not None else None,
            rev=rev,
            new=kept is None,
            sha256=digest(text),
            bytes=len(text),
        )

    def rename(self, name: str, to: str) -> tuple[str, LevelName]:
        """Give a query another name, in the artifacts catalog; its id and its new name. Its
        revisions and their files are not touched, and it needs no lock of theirs: a save of
        either name at the same moment keeps its text under the query it found."""
        old, new = self.name(name), self.name(to)
        try:
            return self.named.rename(old, new).id, new
        except HandlerError as exc:
            if exc.code != "ARTIFACT_EXISTS":
                raise
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "QUERY_EXISTS",
                f"there is a query `{new.name}` here already",
                f"Pick another name, or rename that one first: toft query rename {new.name} NAME",
            ) from None

    # -- one query ---------------------------------------------------------------------------

    def at(self, name: LevelName, rev: int | None = None) -> QueryAt:
        """The query `name` at its latest revision, or at `rev`. QUERY_NOT_FOUND, with the
        closest name or the revisions there are; QUERY_CORRUPT when the latest, or each of them,
        is gone from the catalog."""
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
        if rev is None or not numbers:
            raise latest_gone(found, query, numbers)
        raise self.named.not_found(
            f"the query `{found.name.shown}` has no revision {rev}",
            f"Its revisions: {ranges(numbers)}. Without one, it is the latest.",
        )

    def text(self, at: QueryAt) -> str:
        """The SQL of a revision, exactly as it was saved. QUERY_CORRUPT when its file is gone
        or is another than was saved."""
        files = self.files(personal=at.artifact.name.personal)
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
            at.query,
            others,
            keeps_latest=rev != at.query.latest,
        )

    def catalog(self, *, personal: bool) -> QueryCatalog | None:
        """The level's catalog, for the caller to open and close; None when it has none yet."""
        return level_catalog(QueryCatalog, self.tenant, UPGRADE, personal=personal)

    def files(self, *, personal: bool, write: bool = False) -> SqlFiles | None:
        """The level's SQL files; None when it has none yet, or its scope is gone."""
        scope = PREFIX + SCOPE if personal else SCOPE
        try:
            if write:
                found = self.context.dispatch("storage.path", scope=scope, write=True)
            else:  # which leaves no run where the call itself leaves none
                found = self.context.dispatch("storage.read_path", scope=scope)
            return SqlFiles(found.value)
        except HandlerError as exc:
            if write or exc.code != "SCOPE_NOT_FOUND":
                raise
            return None

    def _unfinished(self, found: NamedArtifact) -> HandlerError:
        issue = unfinished(found)
        return self.named.not_found(issue.message, issue.hint or "")


def unlisted(files: SqlFiles, query_id: str, rows: Sequence[RevisionRow], most: int) -> list[int]:
    """The numbers of a query's files that are no revision's, and hold a text that is none's
    either (or more than `most` bytes: no revision holds as much)."""
    known = {row.sha256 for row in rows}
    found = files.unlisted(query_id, [row.rev for row in rows])
    texts = ((number, files.text(query_id, number, most)) for number in found)
    return [number for number, text in texts if text is None or digest(text) not in known]


def unfinished(found: NamedArtifact) -> Issue:
    """A query with a name and no revision: its first save has not finished."""
    return Issue(
        NOT_FOUND,
        f"the query `{found.name.shown}` has no revision: its first save has not finished",
        f"Save it again as {found.where}, which completes it, or archive it: "
        f"{found.artifacts} set_status {found.id} archived",
    )


def corrupt(
    message: str,
    why: str,
    found: NamedArtifact,
    query: QueryRow,
    others: list[int],
    *,
    keeps_latest: bool = False,
) -> HandlerError:
    """QUERY_CORRUPT, with what still works: saving the text again (`keeps_latest`: it is an
    earlier revision's, so the latest one stays), another revision."""
    or_else = "restore the level from a backup (toft backup restore NAME)"
    if others:
        or_else = f"Read another revision by its number ({ranges(others)}), or {or_else}"
    stays = f", and revision {query.latest} stays the latest" if keeps_latest else ""
    return HandlerError(
        ErrorCategory.RESOURCE,
        "QUERY_CORRUPT",
        message,
        f"{why}Save its text again as {found.where}, which puts it back{stays}: "
        f"{SAVE_AGAIN.format(name=found.name.name, engine=query.engine)}. "
        f"{or_else[0].upper()}{or_else[1:]}.",  # `capitalize` would write NAME small
    )


def latest_gone(found: NamedArtifact, query: QueryRow, others: list[int]) -> HandlerError:
    """A query whose catalog has no row for its latest revision."""
    return corrupt(
        f"the query `{found.name.shown}`: its latest revision, {query.latest}, is gone",
        "Something outside toft changed its catalog. ",
        found,
        query,
        others,
    )


def kept_text(sql: str, engine: str, most: int, description: str | None = None) -> bytes:
    """`sql` as a revision keeps it, in UTF-8, once nothing refuses it: its size, a blank text
    or one that is no Unicode, a credential in it or in what is said of it, binds that can't be
    read."""
    text = _utf8(sql, most)
    _refuse_credential(sql, engine, description)
    bind_names(sql, engine)
    return text


def _utf8(sql: str, most: int) -> bytes:
    """The text's bytes; QUERY_TOO_LARGE for more than `most`, INVALID_PARAMS for a text that
    is blank or no valid Unicode."""
    text = as_bytes(sql)
    if len(text) > most:
        raise too_large(len(text), most)
    if not sql.strip():
        raise _no_text("is blank", "Pass the SQL to keep: one SELECT.")
    return text


def as_bytes(text: str, name: str = "sql") -> bytes:
    """A text that was given as `name`, in UTF-8; INVALID_PARAMS when it is no valid Unicode."""
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        raise _no_text(
            "is not valid Unicode (it has a lone surrogate)", "Fix its text.", name
        ) from None


def too_large(size: int, most: int) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "QUERY_TOO_LARGE",
        f"the query's SQL is {size} bytes, and one is saved with at most {most}",
        "Save a shorter one: a list of values belongs in a table the query joins. Or allow "
        f"more: toft.init(query=QueriesConfig(max_text_bytes={size}))",
    )


def sql_in(file: OutsidePath, most: int) -> str:
    """The SQL in a file of the caller's, exactly, without the byte order mark a Windows editor
    starts UTF-8 with. SQL_NOT_UTF8 for any other encoding: read as UTF-8, or as a guess, it
    would be saved as another text."""
    try:
        if not file.is_file():
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "FILE_NOT_FOUND",
                "`file` names no file",
                "Check the path; a relative one is taken from the folder you run toft in.",
            )
        with file.open("rb") as opened:
            data = opened.read(most + len(codecs.BOM_UTF8) + 1)
        size = max(len(data), file.stat().st_size)
    except OSError as exc:  # its text may name more than the file: its type only
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "FILE_NOT_READ",
            f"could not read `file` ({type(exc).__name__})",
            "Check that you can read it: a file another program holds open can refuse it.",
        ) from None
    data = data.removeprefix(codecs.BOM_UTF8)
    if len(data) > most:
        raise too_large(size, most)
    try:
        sql = data.decode("utf-8")
    except UnicodeDecodeError:
        sql = None
    if sql is None or "\0" in sql:  # UTF-16 without its mark is UTF-8 with NULs
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SQL_NOT_UTF8",
            "`file` is no UTF-8 text",
            "Save it as UTF-8 and run this again: an editor's Save As asks for the encoding, "
            "and Windows PowerShell's `>` writes another one (Set-Content -Encoding utf8 is "
            "right).",
        )
    return sql


def _no_text(what: str, hint: str, name: str = "sql") -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", f"`{name}` {what}", hint)


def _refuse_credential(sql: str, engine: str, description: str | None) -> None:
    """SECRET_IN_TEXT: a saved query is kept in the clear, listed and shown."""
    if found := with_credentials(sql, engine, [("description", description)]):
        what = "SQL" if found[0] == "sql" else found[0]
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SECRET_IN_TEXT",
            f"the query's {what} holds what looks like a password or a token; it was not saved",
            "Take it out: a query runs with a profile, whose secret stays in the vault, and a "
            "value it needs is a bind.",
        )
