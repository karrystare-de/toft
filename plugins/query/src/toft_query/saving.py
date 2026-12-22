"""One save of a query, whole or not at all.

A save holds the query catalog's write lock over its three places: it registers the artifact (a
first save), writes the revision's file, and then the row that makes it count. A process that
dies on the way leaves an artifact with no revision, or a file no row names; the next save of
that name completes the one, and never writes over the other: it takes the file's number when it
holds the same text, and a later number when it does not (`toft_query.doctor` reads such a file
in as a revision). A save that fails takes back what it made.

**A broken search index stops no save.** SQLite fails a write to one in several ways, some only
when the transaction is committed, so the whole change is made again without it; the save then
says that a search does not find the text until the search index is made again."""

from __future__ import annotations

from dataclasses import dataclass

from toft.core.errors import ErrorCategory, HandlerError, add_hint
from toft.core.personal import LevelName
from toft.dispatch.named import NamedArtifact, NamedArtifacts
from toft_query.catalog import QueryCatalog, QueryRow, RevisionRow, digest, may_be_the_index
from toft_query.files import SqlFiles


@dataclass(frozen=True, kw_only=True)
class Saved:
    """What a save kept: the query's id, the revision that holds the text, and the query's
    latest one. `new`: the save made the revision. `restored`: it was there with its file
    damaged, and the save put the file back. `indexed`: a search finds the text. `unlisted`:
    the query's files that no row names, which the save left as they are."""

    id: str
    revision: RevisionRow
    latest: int
    new: bool = False
    restored: bool = False
    indexed: bool = True
    unlisted: tuple[int, ...] = ()


class Saving:
    """A save of `text` as the query `name`, and what it has made so far."""

    def __init__(
        self,
        named: NamedArtifacts,
        catalog: QueryCatalog,
        files: SqlFiles,
        *,
        name: LevelName,
        engine: str,
        text: bytes,
        description: str | None,
    ) -> None:
        self.named, self.catalog, self.files = named, catalog, files
        self.name, self.engine, self.text, self.description = name, engine, text, description
        self.sha256 = digest(text)
        self._made: str | None = None  # the artifact
        self._wrote: tuple[str, int] | None = None  # the file: a query's id and a number
        self._restored = False  # a damaged file is put back, by whichever attempt

    def run(self) -> Saved:
        try:
            try:
                return self._keep(indexed=True)
            except HandlerError as exc:
                if not may_be_the_index(exc):
                    raise
                return self._keep(indexed=False)
        except BaseException as exc:  # Ctrl-C too: no artifact stays without a revision
            self._take_back(exc)
            raise

    def _keep(self, *, indexed: bool) -> Saved:
        with self.catalog.transaction():
            # the lock first: another save of this name waits, and then finds the artifact
            held = self.named.active(self.name)
            query = None if held is None else self.catalog.entry(held.id)
            if held is not None and query is not None and query.engine != self.engine:
                raise _other_engine(held, query, self.engine)
            if held is None:
                self._made = self.named.register(self.name.name, self.description)
            saved = self._revision(self._made if held is None else held.id, query, indexed)
            if held is not None and self.description is not None:
                self.named.describe(held, self.description)
        return saved

    def _revision(self, query_id: str | None, query: QueryRow | None, indexed: bool) -> Saved:
        assert query_id is not None  # registered, or found
        kept = self.catalog.holding(query_id, self.sha256)
        if kept is not None and self.files.read(kept) is None:
            self.files.write(query_id, kept.rev, self.text)
            self._restored = True
            latest = query.latest if query is not None else kept.rev
            if latest != kept.rev and self.catalog.revision(query_id, latest) is not None:
                # an earlier revision mended: what a fetch runs stays what it was
                return Saved(id=query_id, revision=kept, latest=latest, restored=True)
        rev = kept.rev if kept is not None else self._new_file(query_id)
        row = self.catalog.keep(
            QueryRow(id=query_id, engine=self.engine, latest=rev),
            sha256=self.sha256,
            sql=self.text,
            indexed=indexed,
        )
        return Saved(
            id=query_id, revision=row, latest=rev, new=kept is None, restored=self._restored,
            indexed=indexed,
        )  # fmt: skip

    def _new_file(self, query_id: str) -> int:
        """The number of a new revision, whose file holds the text: that of a file no row names
        when it holds this very text (its save died), else one past every row and every file."""
        unlisted = self.files.unlisted(query_id, self.catalog.numbers(query_id))
        for number in unlisted:
            if self.files.text(query_id, number, len(self.text)) == self.text:
                return number
        rev = max([self.catalog.next_rev(query_id), *(number + 1 for number in unlisted)])
        self._wrote = (query_id, rev)
        self.files.write(query_id, rev, self.text)
        return rev

    def _take_back(self, exc: BaseException) -> None:
        """Undo the file and the artifact of a save that failed with `exc`, unless another save
        has taken them over since the lock was let go; when that fails too, `exc` says so."""
        if self._made is None and self._wrote is None:
            return
        try:
            with self.catalog.transaction():
                if self._wrote is not None and self.catalog.revision(*self._wrote) is None:
                    self.files.discard(*self._wrote)
                if self._made is not None and self.catalog.entry(self._made) is None:
                    self.named.take_back(self._made)
        except HandlerError:
            if self._made is not None:
                add_hint(
                    exc,
                    f"Its artifact {self._made} is left: saving `{self.name.name}` again "
                    "completes it.",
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
