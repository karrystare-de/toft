"""Putting documents away: the trash, the archive, and deleting for good.

**The trash** is `trashed_at` in the docs catalog, in UTC: a document can be restored for 30 times
24 hours after it. Its artifact is archived beside it, as a trashed scope's is, so no list, search
or completion of artifacts shows it and its title is free; its links stay, and lead to an archived
artifact until `docs.gc` deletes both. **Archiving** is the artifact's own status alone.

Deleting marks the docs catalog first and restoring clears it last, so a call that stops halfway
leaves the document in the trash, whole. `docs.doctor` finds one whose artifact is still active, and
puts it all the way in the trash; restoring it again brings it all the way back."""

from __future__ import annotations

from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange
from toft_docs.catalog import DocsCatalog
from toft_docs.documents import (
    RENAME,
    TRASH_DAYS,
    Document,
    Documents,
    not_trashed,
    past_restoring,
    rename,
    restore_by,
    taken,
)
from toft_docs.linking import after, linked_to
from toft_docs.params import DocParams, GcParams, RestoreParams

RESTORE_AS = "Bring it back under another title: toft docs restore {id} --as NEW-TITLE"


class Delete(DocsChange):
    """Move a document to the trash; docs restore brings it back within 30 days."""

    name = "docs.delete"
    params_cls = DocParams
    history_keys = ("id", "restore_by")
    asks_first = f"It goes to the trash. toft docs restore puts it back within {TRASH_DAYS} days."

    def on_handle(self, request: Request[DocParams]) -> Outcome:
        documents = self.documents
        found = documents.to_change(request.params.doc, self.name)
        report: dict[str, Any] = {"id": found.id, "title": found.title}
        if found.row is None:  # nothing to bring back: it never had a text
            self.context.dispatch("artifacts.remove", id=found.id)
            report["note"] = "it had no text (making it stopped halfway), so it is gone"
            return Outcome(report=report)
        at = stamp(clock.now())
        with documents.to_write() as catalog:
            catalog.set_trashed(found.id, at)
        if found.about["status"] == "active":
            documents.hide(found.id)
        report["restore_by"] = stamp(restore_by(at))
        warnings = after(documents, found.title)
        return Outcome(report=report, warnings=warnings, artifacts=(found.id,))


class Restore(DocsChange):
    """Bring a document back from the trash, its text and every version, within 30 days."""

    name = "docs.restore"
    params_cls = RestoreParams
    history_keys = ("id", "version", "status")

    def on_handle(self, request: Request[RestoreParams]) -> Outcome:
        p, documents = request.params, self.documents
        title = documents.new_title(p.as_, self.name, "as_") if p.as_ is not None else None
        found = documents.to_change(p.doc, self.name, trashed=True)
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
        warnings = after(documents, found.title, back.title)
        return Outcome(report=report, warnings=warnings, artifacts=(back.id,))

    def bring_back(self, documents: Documents, found: Document, title: str | None) -> None:
        """Make its artifact active again, under `title` when one is given; one archived on
        purpose before it was deleted stays archived."""
        if title is not None:
            rename(documents, found.id, title, found.title)
        if found.about["archived_because"] != "gone":
            return
        try:
            activate(documents, found.id, title or found.title)
        except HandlerError as exc:
            if title is not None:  # in the trash, under the title it had
                rename(documents, found.id, found.title, title)
            if exc.code != "ARTIFACT_EXISTS":
                raise
            another = RESTORE_AS.format(id=found.id)
            raise taken(documents, title or found.title, another) from None


def activate(documents: Documents, id_: str, title: str) -> None:
    documents.with_title(title)  # a refusal would name the one that has it
    documents.context.dispatch("artifacts.set_status", id=id_, status="active")


class Archive(DocsChange):
    """Hide a document from lists, without deleting it; docs unarchive shows it again."""

    name = "docs.archive"
    params_cls = DocParams
    history_keys = ("id", "status")

    def on_handle(self, request: Request[DocParams]) -> Outcome:
        documents = self.documents
        found = documents.to_change(request.params.doc, self.name)
        if found.about["status"] != "archived":
            self.context.dispatch("artifacts.set_status", id=found.id, status="archived")
        report = {"id": found.id, "title": found.title, "status": "archived"}
        warnings = after(documents, found.title)
        return Outcome(report=report, warnings=warnings, artifacts=(found.id,))


class Unarchive(DocsChange):
    """Show an archived document in lists again."""

    name = "docs.unarchive"
    params_cls = DocParams
    history_keys = ("id", "status")

    def on_handle(self, request: Request[DocParams]) -> Outcome:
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
        try:
            activate(documents, found.id, found.title)
        except HandlerError as exc:
            if exc.code != "ARTIFACT_EXISTS":
                raise
            raise taken(documents, found.title, RENAME.format(id=found.id)) from None
        now = documents.by_id(found.id)
        assert now is not None  # it was just changed
        documents.first_stage(now)
        report = {"id": found.id, "title": found.title, "status": "active"}
        warnings = after(documents, found.title)
        return Outcome(report=report, warnings=warnings, artifacts=(found.id,))


class Gc(DocsChange):
    """Delete for good the documents that have been in the trash for more than 30 days."""

    name = "docs.gc"
    params_cls = GcParams
    history_keys = ("deleted", "dry_run")
    asks_first = (
        f"Each document deleted more than {TRASH_DAYS} days ago goes for good, with its versions."
    )

    def on_handle(self, request: Request[GcParams]) -> Outcome:
        dry_run, documents = request.params.dry_run, self.documents
        catalog = documents.catalog()
        if catalog is None:
            return Outcome(report={"deleted": 0, "dry_run": dry_run})
        warnings: list[Issue] = []
        gone = 0
        before = past_restoring()
        naming_them: set[str] = set()
        with catalog:
            try:
                for id_ in catalog.trashed_before(before):
                    linked = [] if dry_run else linked_to(documents, id_)
                    if dry_run or self.is_deleted(catalog, id_, before, warnings):
                        gone += 1
                        naming_them.update(linked)
            finally:
                if gone and not dry_run:  # also when a Ctrl-C ends it
                    catalog.forget_words()
        warnings += after(documents, also=naming_them)  # its title names nothing now
        return Outcome(report={"deleted": gone, "dry_run": dry_run}, warnings=tuple(warnings))

    def is_deleted(
        self, catalog: DocsCatalog, id_: str, before: str, warnings: list[Issue]
    ) -> bool:
        """Delete one, if it was in the trash by `before`; whether it is gone now."""
        if not catalog.was_trashed_before(id_, before):  # it is back meanwhile
            return False
        # its artifact first: with its text still here, this can be done again
        removed = self.context.dispatch("artifacts.remove", check=False, id=id_)
        if not removed.ok and removed.errors[0].code != "ARTIFACT_NOT_FOUND":
            warnings += removed.errors
            return False
        return catalog.delete_trashed(id_, before)


HANDLERS = (Delete, Restore, Archive, Unarchive, Gc)
