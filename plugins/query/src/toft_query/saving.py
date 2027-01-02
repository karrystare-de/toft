"""One save of a query, each step whole.

A save finds the query's artifact, or registers it (a first save), and then holds the query
catalog's write lock over the two places that are its own: it writes the revision's file, and
then the row that makes it count. The description comes last. A process that dies on the way
leaves an artifact with no revision, or a file no row names; the next save of that name completes
the one, and never writes over the other: it takes the file's number when it holds the same text,
and a later number when it does not (`toft_query.doctor` reads such a file in as a revision).

A save that fails takes back its file, under the lock, and never the artifact: another save may
have just found it (`toft.dispatch.named`).

**A broken search index stops no save.** SQLite fails a write to one in several ways, some only
when the transaction is committed, so the whole change is made again without it; the save then
says that a search does not find the text until the search index is made again."""

from __future__ import annotations

import contextlib
import dataclasses
from collections.abc import Sequence
from dataclasses import dataclass

from toft.contracts import Issue
from toft.core.diff import text_diff
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import LevelName
from toft.dispatch.named import NamedArtifact, NamedArtifacts
from toft.dispatch.writing import Writing
from toft_query.catalog import (
    NO_CHANGE,
    Change,
    QueryCatalog,
    QueryRow,
    RevisionRow,
    digest,
    may_be_the_index,
)
from toft_query.drafts import saved_as
from toft_query.files import SqlFiles

CHANGED_MAX = 120  # characters of the first changed line, as a list shows it


@dataclass(frozen=True, kw_only=True)
class Saved:
    """What a save kept: the query's id, the revision that holds the text, and the query's
    latest one. `new`: the save made the revision. `changed`: another one is the latest than
    before. `restored`: it was there with its file damaged, and the save put the file back.
    `indexed`: a search finds the text. `unlisted`: the query's files that no row names, which the
    save left as they are. `secret_binds`: those of its latest revision whose value is never kept.
    `undescribed`: why the description was not changed."""

    id: str
    revision: RevisionRow
    latest: int
    new: bool = False
    changed: bool = False
    restored: bool = False
    indexed: bool = True
    unlisted: tuple[int, ...] = ()
    secret_binds: tuple[str, ...] = ()
    undescribed: tuple[Issue, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Looked:
    """What a save would keep: `id` and `rev` are the query's and the revision's, and `new` says
    that the revision, and with no `id` the query, is not there yet."""

    id: str | None
    rev: int
    new: bool
    sha256: str
    bytes: int


@dataclass(frozen=True, kw_only=True)
class TypedAs:
    """Which text a page saves (`toft_query.drafts`): for which query it was typed, None for
    whichever has the name; of which draft, None for that query's own; and where it comes from."""

    of: str | None = None
    draft: str | None = None
    sent: Writing = Writing()


class Saving:
    """A save of `text` as the query `name`, and what it has made so far. `after`: the revision
    the text was made from, 0 for a new query; None: whichever is the latest. `typed_as`: the
    draft it takes the place of. `secret`: the binds that the owner marks so, None for those that
    are."""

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
        after: int | None = None,
        typed_as: TypedAs,
        secret: Sequence[str] | None = None,
    ) -> None:
        self.named, self.catalog, self.files = named, catalog, files
        self.name, self.engine, self.text, self.description = name, engine, text, description
        self.after, self.typed_as, self.secret = after, typed_as, secret
        self.sha256 = digest(text)
        self._wrote: tuple[str, int] | None = None  # the file: a query's id and a number
        self._restored = False  # a damaged file is put back, by whichever attempt

    def run(self) -> Saved:
        if self.after or self.typed_as.of:
            self.named.found(self.name)  # one renamed meanwhile: its old name makes no new query
        with self.named.for_save(self.name, self.description) as artifact:
            try:
                kept = self._keep(artifact)
                if self.catalog.a_value_went:  # of a bind that is secret now, or is no more
                    self.catalog.empty_log()
            except BaseException:  # Ctrl-C too
                self._take_back()
                raise
        if isinstance(kept, HandlerError):  # after the block: its hint is for a name not completed
            raise kept
        undescribed = self.named.describe(artifact, self.description)
        return dataclasses.replace(kept, undescribed=undescribed)

    def _keep(self, artifact: NamedArtifact) -> Saved | HandlerError:
        """What the save kept, or why the query there is takes this text not: then nothing."""
        try:
            return self._keep_once(artifact, indexed=True)
        except HandlerError as exc:
            if not may_be_the_index(exc):
                raise
            return self._keep_once(artifact, indexed=False)

    def _keep_once(self, artifact: NamedArtifact, *, indexed: bool) -> Saved | HandlerError:
        with self.catalog.transaction():
            # read here, also for an artifact just made: another save may have completed it
            query = self.catalog.entry(artifact.id)
            kept = self.catalog.holding(artifact.id, self.sha256)
            why = refusal(
                artifact, query, kept,
                engine=self.engine, after=self.after, of=self.typed_as.of,
            )  # fmt: skip
            if why:
                return why
            kept_as = self._revision(artifact.id, query, indexed)
            draft = self.typed_as.draft or artifact.id
            saved_as(self.catalog, draft, self.text.decode("utf-8"), self.typed_as.sent)
            return kept_as

    def _revision(self, query_id: str, query: QueryRow | None, indexed: bool) -> Saved:
        kept = self.catalog.holding(query_id, self.sha256)
        if kept is not None and self.files.read(kept) is None:
            self.files.write(query_id, kept.rev, self.text)
            self._restored = True
            latest = query.latest if query is not None else kept.rev
            if latest != kept.rev and self.catalog.revision(query_id, latest) is not None:
                # an earlier revision mended: what a fetch runs stays what it was, and so do its
                # binds, but for those that are marked from now on
                if query is not None:
                    self.catalog.mark(query, self.secret or ())
                return Saved(id=query_id, revision=kept, latest=latest, restored=True)
        rev = kept.rev if kept is not None else self._new_file(query_id)
        row = self.catalog.keep(
            QueryRow(id=query_id, engine=self.engine, latest=rev),
            sha256=self.sha256,
            sql=self.text,
            change=self._change(query_id, rev) if kept is None else NO_CHANGE,
            indexed=indexed,
            marked=self.secret,
        )
        return Saved(
            id=query_id, revision=row, latest=rev, new=kept is None,
            changed=query is None or query.latest != rev, restored=self._restored, indexed=indexed,
        )  # fmt: skip

    def _change(self, query_id: str, rev: int) -> Change:
        """What revision `rev`, a new one, changes in the one before it."""
        before = [number for number in self.catalog.numbers(query_id) if number < rev]
        row = self.catalog.revision(query_id, before[-1]) if before else None
        old = self.files.read(row) if row is not None else None
        if old is None:  # there is none, or its file is damaged
            return NO_CHANGE
        new = self.text.decode("utf-8")
        diff = text_diff(old, new, before="", after="", context=0)
        lines = diff.text.split("\n")[2:]  # after its two header lines
        first = [said for sign in "+-" for x in lines if x[:1] == sign and (said := x[1:].strip())]
        line = first[0] if first else None
        if line is not None and len(line) > CHANGED_MAX:
            line = f"{line[: CHANGED_MAX - 1]}…"
        return Change(diff.added, diff.removed, line)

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

    def _take_back(self) -> None:
        """Remove the file of a save that failed, unless another save has made it a revision
        since the lock was let go. One that can't be removed is as a dead save's: no row names
        it, and the next save leaves it as it is and says so."""
        if self._wrote is None:
            return
        with contextlib.suppress(HandlerError), self.catalog.transaction():
            if self.catalog.revision(*self._wrote) is None:
                self.files.discard(*self._wrote)


def refusal(
    artifact: NamedArtifact,
    query: QueryRow | None,
    kept: RevisionRow | None,
    *,
    engine: str,
    after: int | None,
    of: str | None,
) -> HandlerError | None:
    """Why the query there is (None: it has no revision yet) takes no text for `engine` made from
    revision `after`, typed for the query `of`; `kept` is its revision with that very text."""
    if of is not None and artifact.id != of:
        return _replaced(artifact)
    if query is None:
        return None
    if query.engine != engine:
        return _other_engine(artifact, query, engine)
    if after in (None, query.latest) or (after and kept is not None and kept.rev == query.latest):
        return None
    return _changed(artifact, query, after or 0)


def _replaced(held: NamedArtifact) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "QUERY_REPLACED",
        f"the name `{held.name.shown}` is another query's by now, not of the one that this text "
        "was typed for: nothing was saved",
        "Save it under another name. The one it was typed for was renamed or archived, and keeps "
        "what was typed: toft query drafts lists it, and toft query typed ID gives the text.",
    )


def _changed(held: NamedArtifact, query: QueryRow, after: int) -> HandlerError:
    name = held.name.shown
    if not after:
        return HandlerError(
            ErrorCategory.CONFLICT,
            "QUERY_EXISTS",
            f"there is a query `{name}` here already",
            f"Give the new one another name, or save the text as a revision of `{name}`.",
        )
    return HandlerError(
        ErrorCategory.CONFLICT,
        "QUERY_CHANGED",
        f"revision {query.latest} of the query `{name}` was saved meanwhile, and this text was "
        f"made from revision {after}: nothing was saved",
        f"See what changed: toft query diff {name} {after} {query.latest}. Then save this text "
        f"over it, from revision {query.latest}, or take over what changed first.",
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
