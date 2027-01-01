"""Putting documents away: the trash, the archive, and deleting for good.

**The trash** is `trashed_at` in the docs catalog, in UTC: a document can be restored for 30 times
24 hours after it. Its artifact is archived beside it, as a trashed scope's is, so no list, search
or completion of artifacts shows it and its title is free; its links stay, and lead to an archived
artifact until `docs.gc` deletes both. **Archiving** is the artifact's own status alone.

Deleting marks the docs catalog first and restoring clears it last, so a call that stops halfway
leaves the document in the trash, whole. `docs.doctor` finds one whose artifact is still active, and
puts it all the way in the trash; restoring it again brings it all the way back."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from itertools import batched
from typing import Any

from toft.contracts import Issue, Status
from toft.core.ages import own_stamp, stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.search import INDEX_STALE
from toft.core.sizes import human_size
from toft.dispatch import Outcome, Request
from toft_docs import clock, library_trash
from toft_docs.base import DocsChange
from toft_docs.catalog import UNREADABLE, DocsCatalog, DocumentRow
from toft_docs.documents import (
    RENAME,
    TRASH_DAYS,
    Document,
    Documents,
    not_trashed,
    past_restoring,
    restore_by,
)
from toft_docs.library_catalog import LibraryRow
from toft_docs.linking import linked_to
from toft_docs.params import DocParams, GcParams, RestoreParams, UnarchiveParams
from toft_docs.titles import activate, first_stage, put_away, rename

AT_ONCE = 200  # documents `docs.gc` deletes in one transaction
RESTORE_AS = "Bring it back under another title: toft docs restore {id} --as NEW-TITLE"


class Delete(DocsChange):
    """Move a document to the trash; docs restore brings it back within 30 days."""

    name = "docs.delete"
    params_cls = DocParams
    history_keys = ("id", "restore_by")
    asks_first = f"It goes to the trash. toft docs restore puts it back within {TRASH_DAYS} days."

    def change(self, request: Request[DocParams]) -> Outcome:
        documents = self.documents
        found = documents.to_change(request.params.doc, self.name)
        report: dict[str, Any] = {"id": found.id, "title": found.title}
        if found.row is None:  # nothing to bring back: it never had a text
            self.context.dispatch("artifacts.remove", id=found.id)
            report["note"] = "it had no text (making it stopped halfway), so it is gone"
            return Outcome(report=report)
        at = own_stamp(clock.now())
        with documents.to_write() as catalog:
            catalog.set_trashed(found.id, at)
        if found.about["status"] == "active":
            put_away(documents, found.id, found.title, trashed=True)
        report["restore_by"] = stamp(restore_by(at))
        return Outcome(report=report, artifacts=(found.id,))


class Restore(DocsChange):
    """Bring a document back from the trash, its text and every version, within 30 days."""

    name = "docs.restore"
    params_cls = RestoreParams
    history_keys = ("id", "version", "status")

    def change(self, request: Request[RestoreParams]) -> Outcome:
        p, documents = request.params, self.documents
        title = documents.new_title(p.as_, self.name, "as_") if p.as_ is not None else None
        found = documents.to_change(p.doc, self.name, trashed=True)
        row = in_trash(found)
        self.bring_back(documents, found, title)
        with documents.to_write() as catalog:
            catalog.set_trashed(found.id, None)
        back = documents.by_id(found.id)
        assert back is not None  # it was just brought back
        report = {
            "id": back.id,
            "title": back.title,
            "kind": back.kind.name,
            "status": back.about["status"],
            "version": row.latest,
            "draft": row.draft_at is not None,
        }
        return Outcome(report=report, artifacts=(back.id,))

    @staticmethod
    def bring_back(documents: Documents, found: Document, title: str | None) -> None:
        """Make its artifact active again, under `title` when one is given; one archived on
        purpose before it was deleted stays archived."""
        listed = found.about["archived_because"] == "gone"
        if title is not None:
            rename(documents, found.id, title, found.title, active=listed)
        elif listed:
            activate(documents, found.id, found.title, RESTORE_AS.format(id=found.id))


def in_trash(found: Document) -> DocumentRow:
    """The row of a document that can be brought back: DOCUMENT_NOT_TRASHED, or RESTORE_TOO_LATE."""
    row = found.whole
    if row.trashed_at is None:
        raise not_trashed()
    if clock.now() > restore_by(row.trashed_at):
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "RESTORE_TOO_LATE",
            f"that document was deleted more than {TRASH_DAYS} days ago",
            "Its text can be read until toft docs gc deletes it for good: toft docs show "
            f"{found.id}. Make a new document of what you still need: toft docs new TITLE.",
        )
    return row


class Archive(DocsChange):
    """Hide a document from lists, without deleting it; docs unarchive shows it again."""

    name = "docs.archive"
    params_cls = DocParams
    history_keys = ("id", "status")

    def change(self, request: Request[DocParams]) -> Outcome:
        documents = self.documents
        found = documents.to_change(request.params.doc, self.name)
        if found.about["status"] != "archived":
            put_away(documents, found.id, found.title)
        report = {"id": found.id, "title": found.title, "status": "archived"}
        return Outcome(report=report, artifacts=(found.id,))


class Unarchive(DocsChange):
    """Show an archived document in lists again."""

    name = "docs.unarchive"
    params_cls = UnarchiveParams
    history_keys = ("id", "status")

    def change(self, request: Request[DocParams]) -> Outcome:
        documents = self.documents
        found = documents.to_change(request.params.doc, self.name)
        if found.about["status"] == "active":
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "DOCUMENT_NOT_ARCHIVED",
                "that document is not archived",
                "A title names the active document before an archived one: pass the id of the "
                "archived one (toft docs list --status archived).",
            )
        activate(documents, found.id, found.title, RENAME.format(id=found.id))
        now = documents.by_id(found.id)
        assert now is not None  # it was just changed
        first_stage(documents, now)
        report = {"id": found.id, "title": found.title, "status": "active"}
        return Outcome(report=report, artifacts=(found.id,))


class Gc(DocsChange):
    """Delete for good the documents and library files in the trash for more than 30 days."""

    name = "docs.gc"
    params_cls = GcParams
    history_keys = ("deleted", "files", "dry_run")
    asks_first = (
        f"Each document deleted more than {TRASH_DAYS} days ago goes for good, with its versions, "
        "and each library file with its stored file."
    )
    deletes_for_good = ("documents", "library")
    tables = {
        "documents": {"id": str, "title": str, "deleted_at": str},
        "library": {"id": str, "title": str, "bytes": int, "size": str, "deleted_at": str},
    }

    def change(self, request: Request[GcParams]) -> Outcome:
        if request.params.dry_run:
            return Outcome(report=self.would_go())
        documents, warnings = self.documents, list[Issue]()
        files, size = library_trash.empty(documents, past_restoring(), warnings)
        done = self.of_documents()
        report = {**done.report, "files": files, "size": human_size(size)}
        return replace(done, report=report, warnings=(*warnings, *done.warnings))

    def would_go(self) -> dict[str, Any]:
        """What a run would delete, by its titles: nobody knows a document by a number."""
        catalog, before = self.documents.catalog(), past_restoring()
        documents: dict[str, DocumentRow] = {}
        library: list[LibraryRow] = []
        if catalog is not None:
            with catalog:
                documents = catalog.documents(catalog.trashed_before(before))
                library = catalog.library_trashed_before(before)
        titles = self.documents.titles([*documents, *(row.id for row in library)])
        return {
            "deleted": len(documents),
            "dry_run": True,
            "documents": [
                {"id": id_, "title": titles.get(id_), "deleted_at": row.trashed_at}
                for id_, row in documents.items()
            ],
            "library": [
                {
                    "id": row.id,
                    "title": titles.get(row.id),
                    "bytes": row.bytes,
                    "size": human_size(row.bytes),
                    "deleted_at": row.trashed_at,
                }
                for row in library
            ],
            "files": len(library),
            "size": human_size(sum(row.bytes for row in library)),
        }

    def of_documents(self) -> Outcome:
        documents = self.documents
        catalog = documents.catalog()
        if catalog is None:
            return Outcome(report={"deleted": 0, "dry_run": False})
        gone, before = 0, past_restoring()
        warnings: list[Issue] = []
        errors: tuple[Issue, ...] = ()
        with catalog:
            old = catalog.trashed_before(before)
            try:
                # with none too: each clears the words that an earlier one left
                for some in list(batched(old, AT_ONCE)) or [()]:
                    gone += self.delete(catalog, some, before, warnings)
                catalog.empty_log()
            except HandlerError as exc:
                if not gone:
                    raise
                hint = f"{exc.hint} Then delete the rest: toft docs gc"
                errors = (Issue(exc.code, exc.message, hint, exc.category),)
            if catalog.left.index_broken:
                what = "the search index is damaged, and may hold words of deleted documents"
                hint = f"Make it again from the documents: {documents.repair}"
                warnings.append(Issue(INDEX_STALE, what, hint, ErrorCategory.RESOURCE))
        status = Status.PARTIAL if errors else Status.SUCCESS
        return Outcome(status, {"deleted": gone, "dry_run": False}, tuple(warnings), errors)

    def delete(
        self, catalog: DocsCatalog, ids: Iterable[str], before: str, warnings: list[Issue]
    ) -> int:
        """Delete those that were in the trash by `before`; how many are gone now."""
        going = []
        for id_ in ids:
            if not catalog.was_trashed_before(id_, before):  # it is back meanwhile
                continue
            linked = linked_to(self.documents, id_)
            # its artifact first: with its text still here, this can be done again
            removed = self.context.dispatch("artifacts.remove", check=False, id=id_)
            if not removed.ok and removed.errors[0].code != "ARTIFACT_NOT_FOUND":
                warnings += removed.errors
                continue
            self.documents.left.linked.update(linked)  # its title names nothing now
            going.append(id_)
        return self.delete_for_good(catalog, going, before, warnings)

    def delete_for_good(
        self, catalog: DocsCatalog, ids: list[str], before: str, warnings: list[Issue]
    ) -> int:
        """All of them in one transaction, or each in its own when a page of one is damaged."""
        try:
            return catalog.delete_trashed(ids, before)
        except HandlerError as exc:
            if exc.code not in UNREADABLE:
                raise
            if len(ids) == 1:
                message = f"the document {ids[0]} can't be deleted: {exc.message}"
                warnings.append(Issue(exc.code, message, exc.hint, exc.category))
                return 0
        return sum(self.delete_for_good(catalog, [id_], before, warnings) for id_ in ids)


HANDLERS = (Delete, Restore, Archive, Unarchive, Gc)
