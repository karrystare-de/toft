"""`query.doctor`, which `toft doctor` runs: what is out of step in the saved queries of a level."""

from __future__ import annotations

from collections.abc import Iterator
from functools import partial

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PERSONAL
from toft.core.search import INDEX_STALE
from toft.dispatch import Outcome, Request, refuse_changes
from toft.dispatch.doctor import DoctorNote, Finding, of_personal, report_of
from toft.dispatch.named import NamedArtifact, ranges
from toft_query.catalog import INDEX, QueryCatalog, RevisionRow, digest
from toft_query.configs import QueriesConfig
from toft_query.drafts import OF_NO_QUERY
from toft_query.files import SqlFiles
from toft_query.handlers import QueryHandler
from toft_query.params import DoctorParams
from toft_query.saved import (
    EVERY,
    NOT_LISTED,
    SAVE_AGAIN,
    UPGRADE,
    SavedQueries,
    corrupt,
    kept_text,
    latest_gone,
    unlisted,
)


def gone(error: HandlerError) -> Finding:
    """A text only the owner has: the finding says what a read of it would."""
    return Finding(error.code, error.message, error.hint or "")


class Doctor(QueryHandler):
    """List what is out of step in the level's queries, each with its fix; --repair fixes it.

    SEARCH_INDEX_STALE: the search index is missing, damaged, or holds other text than the
    queries; repair makes it again from them. REVISION_NOT_LISTED: a query has files that its
    catalog has no revision for (a save died, or the catalog was lost); repair reads them in as
    revisions, and the latest stays. QUERY_CORRUPT: a revision's file is gone or changed; only
    its text saved again puts it back. CATALOG_OUTDATED: from a tenant, personal's catalog is
    older than this toft, so list and search leave personal out. VALUES_LEFT: what was typed for
    the binds of a query that is gone for good is still kept; repair forgets it. It notes
    DRAFT_LEFT too: what was typed for a query that is not active any more is kept."""

    name = "query.doctor"
    params_cls = DoctorParams
    changes_with = ("--repair",)
    history_keys = ("found",)

    def on_handle(self, request: Request[DoctorParams]) -> Outcome:
        if request.params.repair:
            refuse_changes(self.saved.tenant, self.name)
        return report_of(self.findings(), repair=request.params.repair, notes=self.notes())

    def findings(self) -> Iterator[Finding]:
        """Each query's files, then the search index, then personal's catalog."""
        saved = self.saved
        files = saved.files(personal=False)
        catalog = saved.catalog(personal=False)
        for one in saved.named.every(personal=False)[0]:
            yield from self.of_files(saved, files, one)
        if catalog is not None:
            yield from self.of_index(saved, catalog)
            yield from self.of_values(saved, catalog)
        if saved.named.from_tenant:
            yield from of_personal(QueryCatalog, UPGRADE, "queries")

    def of_files(
        self, saved: SavedQueries, files: SqlFiles | None, one: NamedArtifact
    ) -> Iterator[Finding]:
        """A query's revisions whose file is not the one saved, and its files that are none's."""
        catalog = saved.catalog(personal=False)
        query, rows = None, []
        if catalog is not None:
            with catalog:
                query, rows = catalog.entry(one.id), catalog.revisions(one.id, EVERY)
        name = one.name.shown
        lost = [] if files is None else unlisted(files, one.id, rows, self.most)
        if lost:
            what = f"the query `{name}` has files its catalog has no revision for: {ranges(lost)}"
            fix, mend = INDEX.repair, partial(self.read_in, one, lost)
            if query is None:  # only a save says which engine they are for
                again = SAVE_AGAIN.format(name=one.name.name, engine="ENGINE")
                fix, mend = f"Save it again ({again}), then run: {INDEX.repair}", None
            yield Finding(NOT_LISTED, what, fix, mend)
        if query is None:
            return
        numbers = sorted(row.rev for row in rows)
        damaged = sorted(row.rev for row in rows if files is None or files.read(row) is None)
        if damaged:
            whole = [number for number in numbers if number not in damaged]
            what = "file of revision {} is" if len(damaged) == 1 else "files of revisions {} are"
            yield gone(
                corrupt(
                    f"the query `{name}`: the {what.format(ranges(damaged))} gone or changed",
                    "", one, query, whole, keeps_latest=query.latest not in damaged,
                )
            )  # fmt: skip
        if query.latest not in {*numbers, *lost}:
            yield gone(latest_gone(one, query, numbers))

    def notes(self) -> Iterator[DoctorNote]:
        """The drafts of queries that are archived, or gone: nothing is wrong, and only the owner
        can let one go."""
        saved = self.saved
        catalog = saved.catalog(personal=False)
        if catalog is None:
            return
        with catalog:
            drafts = [row for row in catalog.drafts() if row.of not in OF_NO_QUERY]
        every = saved.named.every(personal=False, status="all")[0] if drafts else ()
        artifacts = {one.id: one for one in every}
        for row in drafts:
            one = artifacts.get(row.of)
            if one is not None and one.status == "active":
                continue
            what, back = "a query that is gone", ""
            if one is not None:
                what = f"the query `{one.name.shown}`, which is {one.status},"
                back = f"Go on with it: {one.artifacts} set_status {one.id} active. "
            yield DoctorNote(
                code="DRAFT_LEFT",
                message=f"what was typed for {what} is kept, and its page is not there to show it",
                hint=f"See it: toft query typed {row.of}. {back}Throw it away: toft query draft "
                f"{row.of} --discard --base {row.edit}",
            )

    def of_index(self, saved: SavedQueries, catalog: QueryCatalog) -> Iterator[Finding]:
        with catalog:
            problem = catalog.index_problem()
        if problem is not None:
            personal = saved.tenant.name == PERSONAL and saved.tenant.read_only
            yield Finding(
                INDEX_STALE,
                f"{problem}: a search may miss queries, or fail; the queries are whole",
                INDEX.personal_repair if personal else INDEX.repair,
                self.make_index,
            )

    def of_values(self, saved: SavedQueries, catalog: QueryCatalog) -> Iterator[Finding]:
        """What was typed for queries that have no artifact any more: no name asks to forget it."""
        with catalog:
            kept = catalog.typed_of()
        if not kept:
            return
        every = saved.named.every(personal=False, status="all")[0]
        for id_ in sorted(kept - {one.id for one in every}):
            yield Finding(
                "VALUES_LEFT",
                f"what was typed for the binds of query {id_}, which is gone, is still kept",
                INDEX.repair,
                partial(self.forget, id_),
            )

    # -- what --repair does ------------------------------------------------------------------

    def forget(self, query_id: str) -> None:
        with QueryCatalog.for_tenant(self.saved.tenant) as catalog:
            with catalog.transaction():
                catalog.type_values(query_id, {})
            catalog.empty_log()

    def make_index(self) -> None:
        files = self.saved.files(personal=False)
        with QueryCatalog.for_tenant(self.saved.tenant) as catalog:
            catalog.make_index(files.read if files is not None else lambda row: None)

    def read_in(self, one: NamedArtifact, numbers: list[int]) -> None:
        """Files `numbers` of the query as revisions of it, each under its own number, saved when
        the file was written. One that a save would refuse is left where it is, and said."""
        files = self.saved.files(personal=False)
        assert files is not None  # they were read from it
        left: list[tuple[int, HandlerError]] = []
        with QueryCatalog.for_tenant(self.saved.tenant) as catalog, catalog.transaction():
            query = catalog.entry(one.id)
            assert query is not None  # a finding with a mend has one, and no query is removed
            for number in numbers:
                try:
                    text = self.text_of(files, one.id, number, query.engine)
                except HandlerError as exc:
                    left.append((number, exc))
                    continue
                at = files.written_at(one.id, number)
                catalog.add(RevisionRow(one.id, number, digest(text), len(text), at))
        if left:
            number, exc = left[0]
            raise HandlerError(
                exc.category,
                exc.code,
                f"file {ranges(n for n, _ in left)} of the query `{one.name.shown}` was not read "
                f"in: {exc.message}",
                f"It is {one.id}/{number}.sql in the scope query. Make it a text that a save "
                f"takes, or remove it, then run this again. {exc.hint or ''}".rstrip(),
            )

    def text_of(self, files: SqlFiles, query_id: str, number: int, engine: str) -> bytes:
        held = files.text(query_id, number, self.most)
        if held is None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "QUERY_TOO_LARGE",
                f"it is no file, or more than {self.most} bytes",
                "",
            )
        try:
            sql = held.decode("utf-8")
        except UnicodeDecodeError:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", "it is no UTF-8", ""
            ) from None
        return kept_text(sql, engine, self.most)

    @property
    def most(self) -> int:
        config = self.context.config
        assert isinstance(config, QueriesConfig)  # the spec's config_cls
        return config.max_text_bytes
